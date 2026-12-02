from pathlib import Path
import uuid

from .fields import CONSTRUCTION_REGISTRY_FIELDS
from .protocols import collect_method_protocols, collect_task_suite
from ..utils import LOCAL_PATH_TOKENS, ensure_dir, read_csv, read_json, read_text, write_csv


TEXT_SUFFIXES = {".csv", ".json", ".md", ".txt", ".yaml", ".yml", ".html"}
FORBIDDEN_PHYSICAL_TOKENS = [
    "physical_logic_modified=yes",
    "contact_formulation modified",
    "friction_law modified",
    "material_model modified",
    "time_integration_scheme modified",
    "collision_response_logic modified",
    "solver_stopping_criteria modified",
]


def _norm(value):
    return str(value or "").strip().lower()


def _rel(path, root):
    try:
        return Path(path).relative_to(root).as_posix()
    except Exception:
        return str(path)


def _json_status(path):
    path = Path(path)
    if not path.exists():
        return "missing"
    try:
        return str(read_json(path).get("status", "unavailable"))
    except Exception:
        return "unavailable"


def _csv_rows(path):
    try:
        return read_csv(Path(path))
    except Exception:
        return []


def _agent_dirs(root):
    candidates = []
    for base in [Path(root) / "workspace" / "agent_runs", Path(root) / "agent_runs"]:
        if base.exists():
            candidates.extend(sorted(path for path in base.iterdir() if path.is_dir()))
    return candidates


def _first_existing(paths):
    for path in paths:
        if Path(path).exists():
            return Path(path)
    return Path(paths[0]) if paths else None


def _first_nonempty_file(paths):
    for path in paths:
        path = Path(path)
        if path.exists() and path.is_file() and path.stat().st_size > 0:
            return path
    return None


def _collect_text(root):
    root = Path(root)
    parts = []
    scan_roots = [
        root / "contracts",
        root / "workspace" / "agent_runs",
        root / "agent_runs",
        root / "scene_verification",
        root / "claim_gate",
        root / "paper_tables",
        root / "execution_provenance",
        root / "run_cards",
        root / "dashboard",
        root / "public_release",
    ]
    for scan_root in scan_roots:
        if not scan_root.exists():
            continue
        for path in scan_root.rglob("*"):
            if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES:
                parts.append(read_text(path, ""))
    return "\n".join(parts)


def _scene_action_status(root):
    rows = _csv_rows(Path(root) / "scene_verification" / "scene_action_summary.csv")
    if not rows:
        rows = _csv_rows(Path(root) / "paper_tables" / "table_scene_action_verification.csv")
    if not rows:
        return "missing"
    statuses = {_norm(row.get("scene_action_status")) for row in rows}
    if "fail_after_repair" in statuses:
        return "FAIL_AFTER_REPAIR"
    if "fail_scene_action" in statuses:
        return "FAIL_SCENE_ACTION"
    if "warn_requires_author_review" in statuses:
        return "WARN_REQUIRES_AUTHOR_REVIEW"
    if "pass_scene_action" in statuses:
        return "PASS_SCENE_ACTION"
    if "insufficient_evidence" in statuses:
        return "INSUFFICIENT_EVIDENCE"
    return rows[0].get("scene_action_status", "unavailable")


def _bounded_repair_status(root):
    rows = _csv_rows(Path(root) / "scene_verification" / "bounded_repair_policy_check.csv")
    if not rows:
        rows = _csv_rows(Path(root) / "paper_tables" / "table_bounded_repair_policy_check.csv")
    if not rows:
        return "missing"
    statuses = {_norm(row.get("status") or row.get("repair_policy_status")) for row in rows}
    if "fail" in statuses:
        return "FAIL"
    if "warn" in statuses:
        return "WARN"
    return "PASS"


def _execution_limited_status(root):
    paths = [agent / "execution_limited_summary.csv" for agent in _agent_dirs(root)]
    paths.extend([
        Path(root) / "execution_limited" / "execution_limited_summary.csv",
        Path(root) / "paper_tables" / "table_execution_limited_summary.csv",
    ])
    rows = []
    for path in paths:
        rows.extend(_csv_rows(path))
    if not rows:
        return "missing"
    limited = [
        row for row in rows
        if _norm(row.get("execution_limited_status")) not in {"", "not_limited", "completed", "success"}
    ]
    return "WARN" if limited else "PASS"


def _execution_status(root):
    manifests = [Path(root) / "run_case_manifest.json"]
    manifests.extend(agent / "run_manifest.json" for agent in _agent_dirs(root))
    existing = [path for path in manifests if path.exists()]
    if not existing:
        return "missing"
    text = "\n".join(read_text(path, "") for path in existing).lower()
    if "timeout" in text:
        return "timeout"
    if "manual_setup_required" in text or "manual setup" in text:
        return "manual_setup_required"
    if "returncode\": 0" in text or "returncode=0" in text or "agent_execution_returncode\": 0" in text:
        return "completed"
    if "returncode" in text:
        return "failed"
    return "started"


def _telemetry_status(root):
    files = []
    for agent in _agent_dirs(root):
        files.extend(sorted(agent.glob("normalized_telemetry*.csv")))
    telemetry_root = Path(root) / "normalized_telemetry"
    if telemetry_root.exists():
        files.extend(sorted(telemetry_root.glob("*.csv")))
    if not files:
        return "missing"
    text = "\n".join(read_text(path, "") for path in files).lower()
    return "WARN" if "unavailable" in text or "not recorded" in text else "PASS"


def _typed_claim_status(root):
    report = Path(root) / "claim_gate" / "typed_claim_gate_report.csv"
    validation = Path(root) / "claim_gate" / "typed_claim_gate_validation_report.json"
    inventory = Path(root) / "claim_gate" / "typed_claim_inventory.csv"
    if not report.exists():
        return {
            "typed_claim_gate_status": "missing",
            "claim_safety_status": "missing",
            "blocked_main_claim_count": 0,
            "blocked_non_main_claim_count": 0,
            "pending_main_claim_count": 0,
            "insufficient_main_claim_count": 0,
        }
    if validation.exists():
        status = str(read_json(validation).get("status", "unavailable")).upper()
        typed_status = "PASS" if status == "PASS" else "FAIL" if status == "FAIL" else "WARN"
    else:
        typed_status = "WARN"
    claims = {row.get("claim_id"): row for row in _csv_rows(inventory)}
    rows = _csv_rows(report)

    def is_main(row):
        return _norm(claims.get(row.get("claim_id"), {}).get("paper_use_level")) in {"main_text", "main_text_candidate"}

    blocked_main = [row for row in rows if row.get("rule_status") == "BLOCK" and is_main(row)]
    blocked_non_main = [row for row in rows if row.get("rule_status") == "BLOCK" and not is_main(row)]
    pending_main = [row for row in rows if row.get("rule_status") in ("REQUIRES_AUTHOR_DECISION", "REVIEW") and is_main(row)]
    insufficient_main = [row for row in rows if row.get("rule_status") == "INSUFFICIENT_EVIDENCE" and is_main(row)]
    unsafe_allowed = [
        row for row in rows
        if row.get("claim_type") in {"C_PHYSICAL_CORRECTNESS", "C_STRICT_NONPENETRATION", "C_GENERAL_SOLVER_RANKING"}
        and row.get("rule_status") != "BLOCK"
    ]
    if blocked_main or insufficient_main or unsafe_allowed:
        claim_safety = "FAIL"
    elif pending_main or any(row.get("rule_status") == "BLOCK" for row in rows):
        claim_safety = "WARN"
    else:
        claim_safety = "PASS" if typed_status == "PASS" else typed_status
    return {
        "typed_claim_gate_status": typed_status,
        "claim_safety_status": claim_safety,
        "blocked_main_claim_count": len(blocked_main),
        "blocked_non_main_claim_count": len(blocked_non_main),
        "pending_main_claim_count": len(pending_main),
        "insufficient_main_claim_count": len(insufficient_main),
    }


def _run_card_status(root):
    path = Path(root) / "run_cards" / "run_card_summary.csv"
    rows = _csv_rows(path)
    if not rows:
        return "missing", "unavailable"
    decisions = {_norm(row.get("paper_use_decision")) for row in rows}
    if "blocked_until_rewritten" in decisions:
        return "FAIL", "blocked_until_rewritten"
    if "requires_author_decision" in decisions:
        return "WARN", "requires_author_decision"
    if "main_text_candidate" in decisions:
        return "PASS", "main_text_candidate"
    return "WARN", sorted(decisions)[0] if decisions else "unavailable"


def _dashboard_status(root):
    summary = Path(root) / "dashboard" / "dashboard_summary.json"
    matrix = Path(root) / "dashboard" / "solver_case_matrix.csv"
    if summary.exists() and matrix.exists():
        return "PASS"
    if summary.exists() or matrix.exists():
        return "WARN"
    return "missing"


def _human_review_status(root):
    paths = [
        Path(root) / "paper_tables" / "table_human_review_final_status.csv",
        Path(root) / "workspace" / "paper_tables" / "table_human_review_final_status.csv",
        Path(root) / "human_review" / "agent_review_assist" / "author_decision_template.csv",
    ]
    rows = []
    for path in paths:
        rows = _csv_rows(path)
        if rows:
            break
    if not rows:
        return "missing"
    statuses = {_norm(row.get("final_status") or row.get("author_decision") or row.get("recommended_final_status")) for row in rows}
    if "accepted" in statuses or "accepted with wording revision" in statuses:
        return "accepted"
    if "requires final author confirmation" in statuses:
        return "requires final author confirmation"
    if "not used in main text" in statuses or "rejected" in statuses:
        return "not used in main text"
    return sorted(statuses)[0] if statuses else "unavailable"


def _native_driver_status(root):
    agent_dirs = _agent_dirs(root)
    files = []
    for agent in agent_dirs:
        files.extend([
            agent / "selected_reference_driver.md",
            agent / "reference_driver_discovery_report.md",
            agent / "native_driver_candidates.csv",
        ])
    found = _first_nonempty_file(files)
    if found:
        return "PASS"
    graph_files = []
    for agent in agent_dirs:
        graph_files.append(agent / "solver_capability_graph.json")
    text = "\n".join(read_text(path, "") for path in graph_files if path.exists())
    if "framework_synthesized_from_inventories" in text:
        return "WARN"
    if "NativeDriver" in text or "native_driver" in text or "Runner" in text:
        return "PASS"
    return "missing"


def _capability_graph_status(root):
    statuses = []
    created_by = []
    for agent in _agent_dirs(root):
        validation = agent / "capability_graph_validation_report.json"
        graph = agent / "solver_capability_graph.json"
        if validation.exists():
            statuses.append(_json_status(validation))
        elif graph.exists():
            statuses.append("WARN" if "framework_synthesized_from_inventories" in read_text(graph, "") else "PASS")
        if graph.exists():
            try:
                created_by.append(read_json(graph).get("created_by", "unavailable"))
            except Exception:
                created_by.append("unavailable")
    if not statuses:
        return "missing", "unavailable"
    if any(_norm(status) == "fail" for status in statuses):
        return "FAIL", "; ".join(created_by) or "unavailable"
    if any(_norm(status) == "warn" for status in statuses):
        return "WARN", "; ".join(created_by) or "unavailable"
    return "PASS", "; ".join(created_by) or "unavailable"


def _preflight_status(root):
    rows = _csv_rows(Path(root) / "preflight" / "preflight_check_summary.csv")
    if not rows:
        rows = _csv_rows(Path(root) / "preflight" / "preflight_check_report.csv")
    if not rows:
        return "unavailable"
    statuses = {_norm(row.get("status")) for row in rows}
    blocking_fail = [
        row for row in rows
        if _norm(row.get("status")) == "fail" and _norm(row.get("blocking")) in {"yes", "true", "blocking"}
    ]
    if blocking_fail:
        return "FAIL"
    if "fail" in statuses:
        return "WARN"
    if "warn" in statuses or "requires author verification" in statuses:
        return "WARN"
    return "PASS"


def _local_path_status(root):
    text = _collect_text(root)
    return "FAIL" if any(token in text for token in LOCAL_PATH_TOKENS) else "PASS"


def _forbidden_physical_modification_status(root):
    text = _collect_text(root)
    lowered = text.lower()
    if any(token in lowered for token in FORBIDDEN_PHYSICAL_TOKENS):
        return "FAIL"
    if "physical_logic_modified=requires author verification" in lowered or "physical_logic_modified,requires author verification" in lowered:
        return "WARN"
    if "physical_logic_modified=no" in lowered or "physical_logic_modified,no" in lowered or '"physical_logic_modified": "no"' in lowered:
        return "PASS"
    return "unavailable"


def _public_release_status(root):
    return "PASS" if (Path(root) / "public_release" / "manifest_public.csv").exists() else "missing"


def _infer_metadata(run_dir, artifact_pack):
    root = Path(run_dir or artifact_pack)
    manifest = {}
    manifest_path = root / "run_case_manifest.json"
    if manifest_path.exists():
        manifest = read_json(manifest_path)
    cards = _csv_rows(root / "run_cards" / "run_card_summary.csv")
    first_card = cards[0] if cards else {}
    scene_rows = _csv_rows(root / "scene_verification" / "scene_action_summary.csv")
    first_scene = scene_rows[0] if scene_rows else {}
    return {
        "solver": first_card.get("solver") or first_scene.get("solver") or manifest.get("solver_name", "unavailable"),
        "case_slug": first_card.get("case_slug") or first_scene.get("case_slug") or manifest.get("case", "unavailable"),
        "combo_id": first_card.get("combo_id") or first_scene.get("combo_id") or "case_level",
        "agent_backend": manifest.get("agent_backend", "unavailable"),
        "run_label": manifest.get("run_label", root.name),
    }


def collect_run_evidence(run_dir=None, artifact_pack=None):
    if not run_dir and not artifact_pack:
        return {"available": "no", "root": "unavailable"}
    root = Path(run_dir or artifact_pack)
    metadata = _infer_metadata(run_dir, artifact_pack)
    capability_status, capability_created_by = _capability_graph_status(root)
    typed = _typed_claim_status(root)
    run_card_status, paper_decision = _run_card_status(root)
    evidence = {
        "available": "yes" if root.exists() else "no",
        "root": str(root),
        "root_label": root.name,
        "contract_status": _json_status(root / "contracts" / "contract_validation_report.json"),
        "capability_graph_status": capability_status,
        "capability_graph_created_by": capability_created_by,
        "native_driver_evidence_status": _native_driver_status(root),
        "scene_action_status": _scene_action_status(root),
        "bounded_repair_status": _bounded_repair_status(root),
        "execution_status": _execution_status(root),
        "execution_classification_status": _execution_limited_status(root),
        "telemetry_status": _telemetry_status(root),
        "run_card_status": run_card_status,
        "dashboard_status": _dashboard_status(root),
        "human_review_status": _human_review_status(root),
        "local_path_safety_status": _local_path_status(root),
        "forbidden_physical_modification_status": _forbidden_physical_modification_status(root),
        "public_release_status": _public_release_status(root),
        "one_shot_preflight_status": _preflight_status(root),
        "paper_use_decision": paper_decision,
    }
    evidence.update(metadata)
    evidence.update(typed)
    return evidence


def collect_registry(registry_csv: Path):
    return _csv_rows(Path(registry_csv))


def _existing_eval_ids(rows):
    return {row.get("eval_run_id") for row in rows}


def _unique_eval_id(base, existing):
    candidate = base
    idx = 2
    while candidate in existing:
        candidate = "{}_{:02d}".format(base, idx)
        idx += 1
    return candidate


def add_registry_run(evaluation_root, method_id, task_id, run_dir=None, artifact_pack=None, evidence_basis="measured_run", solver=None, case_slug=None, combo_id=None, agent_backend=None, run_label=None, notes=""):
    evaluation_root = ensure_dir(Path(evaluation_root))
    registry = evaluation_root / "construction_run_registry.csv"
    rows = collect_registry(registry)
    evidence = collect_run_evidence(run_dir=run_dir, artifact_pack=artifact_pack) if (run_dir or artifact_pack) else {}
    solver = solver or evidence.get("solver", "unavailable")
    case_slug = case_slug or evidence.get("case_slug", "unavailable")
    combo_id = combo_id or evidence.get("combo_id", "case_level")
    agent_backend = agent_backend or evidence.get("agent_backend", "unavailable")
    run_label = run_label or evidence.get("run_label") or (Path(run_dir or artifact_pack).name if (run_dir or artifact_pack) else "not_run")
    base_id = "{}_{}_{}".format(method_id, task_id, uuid.uuid4().hex[:8])
    eval_run_id = _unique_eval_id(base_id, _existing_eval_ids(rows))
    row = {
        "eval_run_id": eval_run_id,
        "method_id": method_id,
        "task_id": task_id,
        "solver": solver,
        "case_slug": case_slug,
        "combo_id": combo_id,
        "run_dir": str(run_dir or ""),
        "artifact_pack": str(artifact_pack or ""),
        "evidence_basis": evidence_basis,
        "agent_backend": agent_backend,
        "run_label": run_label,
        "notes": notes,
    }
    rows.append({field: row.get(field, "") for field in CONSTRUCTION_REGISTRY_FIELDS})
    write_csv(registry, CONSTRUCTION_REGISTRY_FIELDS, rows)
    return row


__all__ = [
    "add_registry_run",
    "collect_method_protocols",
    "collect_registry",
    "collect_run_evidence",
    "collect_task_suite",
]
