from pathlib import Path

from .fields import RUN_CARD_FIELDS, RUN_CARD_LINK_FIELDS
from ..capability_graph import find_agent_run_dir
from ..utils import LOCAL_PATH_TOKENS, read_csv, read_json


def _rel(path, root):
    try:
        return Path(path).relative_to(root).as_posix()
    except Exception:
        return Path(path).name


def _safe_id(text):
    cleaned = []
    for ch in str(text or "unavailable").lower():
        cleaned.append(ch if ch.isalnum() else "_")
    return "_".join("".join(cleaned).split("_")) or "unavailable"


def _status_from_json(path, key="status"):
    if not path.exists():
        return "missing"
    try:
        return read_json(path).get(key, "unavailable")
    except Exception:
        return "unavailable"


def _manifest(run_dir):
    path = Path(run_dir) / "run_case_manifest.json"
    return read_json(path) if path.exists() else {}


def _contract(run_dir):
    return _status_from_json(Path(run_dir) / "contracts" / "contract_validation_report.json")


def _agent_dir(run_dir):
    return find_agent_run_dir(run_dir)


def _capability(run_dir):
    agent_dir = _agent_dir(run_dir)
    validation = agent_dir / "capability_graph_validation_report.json"
    graph_path = agent_dir / "solver_capability_graph.json"
    created_by = "missing"
    if graph_path.exists():
        try:
            created_by = read_json(graph_path).get("created_by", "unavailable")
        except Exception:
            created_by = "unavailable"
    return _status_from_json(validation), created_by


def _scene_rows(run_dir):
    return read_csv(Path(run_dir) / "scene_verification" / "scene_action_summary.csv")


def _row_for_combo(rows, combo_id):
    if not rows:
        return {}
    if combo_id:
        for row in rows:
            if row.get("combo_id") == combo_id:
                return row
    for row in rows:
        if row.get("combo_id") in ("case_level", "all", "", "unavailable"):
            return row
    return rows[0]


def _execution_limited(run_dir, combo_id):
    rows = read_csv(_agent_dir(run_dir) / "execution_limited_summary.csv")
    if not rows:
        return "unavailable"
    row = _row_for_combo(rows, combo_id)
    return row.get("execution_limited_status", "unavailable")


def _execution_status(manifest, limited_status):
    status = str(limited_status or "").lower()
    if "timeout" in status:
        return "timeout"
    if "manual_setup" in status:
        return "manual_setup_required"
    if status in ("fail_after_repair", "failed", "crash"):
        return "failed"
    if status in ("not_limited", "completed", "success"):
        return "completed"
    if manifest.get("agent_execution_returncode") in (0, "0"):
        return "completed"
    if manifest.get("agent_execution_returncode") in ("unavailable", None, ""):
        return "not_started" if manifest.get("agent_execution_has_run") == "no" else "unavailable"
    return "failed"


def _telemetry_status(run_dir):
    agent_dir = _agent_dir(run_dir)
    files = list(agent_dir.glob("normalized_telemetry*.csv"))
    if not files:
        return "missing"
    text = "\n".join(path.read_text(encoding="utf-8", errors="replace") for path in files)
    return "WARN" if "unavailable" in text.lower() else "PASS"


def _is_main_paper_use(value):
    return str(value or "").strip().lower() in {"main_text", "main_text_candidate"}


def _is_main_claim(claim_row):
    return _is_main_paper_use((claim_row or {}).get("paper_use_level"))


def _typed_claim_gate(run_dir):
    root = Path(run_dir)
    validation = root / "claim_gate" / "typed_claim_gate_validation_report.json"
    report = root / "claim_gate" / "typed_claim_gate_report.csv"
    inventory = root / "claim_gate" / "typed_claim_inventory.csv"
    if validation.exists():
        try:
            raw_status = str(read_json(validation).get("status", "unavailable")).upper()
        except Exception:
            raw_status = "WARN"
        if raw_status == "PASS":
            status = "PASS"
        elif raw_status == "FAIL":
            status = "FAIL"
        else:
            status = "WARN"
    elif report.exists():
        status = "WARN"
    else:
        status = "missing"
    rows = read_csv(report)
    claims = {row.get("claim_id"): row for row in read_csv(inventory)}

    def main(row):
        return _is_main_claim(claims.get(row.get("claim_id"), {}))

    blocked = len([row for row in rows if row.get("rule_status") == "BLOCK" and main(row)])
    blocked_non_main = len([row for row in rows if row.get("rule_status") == "BLOCK" and not main(row)])
    pending_statuses = {"REQUIRES_AUTHOR_DECISION", "REVIEW"}
    pending = len([row for row in rows if row.get("rule_status") in pending_statuses and main(row)])
    pending_non_main = len([row for row in rows if row.get("rule_status") in pending_statuses and not main(row)])
    insufficient = len([row for row in rows if row.get("rule_status") == "INSUFFICIENT_EVIDENCE" and main(row)])
    insufficient_non_main = len([row for row in rows if row.get("rule_status") == "INSUFFICIENT_EVIDENCE" and not main(row)])
    return status, blocked, blocked_non_main, pending, pending_non_main, insufficient, insufficient_non_main


def _human_review(run_dir):
    candidates = [
        Path(run_dir) / "workspace" / "paper_tables" / "table_human_review_final_status.csv",
        Path(run_dir) / "paper_tables" / "table_human_review_final_status.csv",
    ]
    rows = []
    for path in candidates:
        rows = read_csv(path)
        if rows:
            break
    if not rows:
        return "missing"
    statuses = [str(row.get("final_status") or row.get("author_decision") or "").strip().lower() for row in rows]
    for value in ["accepted", "accepted with wording revision", "rejected", "not used in main text", "requires final author confirmation"]:
        if value in statuses:
            return value
    return statuses[0] if statuses else "missing"


def _paper_use_decision(scene_status, execution_status, typed_status, blocked_main, human_review):
    if scene_status in ("FAIL_SCENE_ACTION", "FAIL_AFTER_REPAIR"):
        return "not_used_or_mapping_failure_evidence"
    if execution_status in ("timeout", "manual_setup_required"):
        return "limitation_or_capability_boundary"
    if blocked_main:
        return "blocked_until_rewritten"
    if human_review in ("missing", "requires final author confirmation"):
        return "requires_author_decision"
    if execution_status == "completed" and scene_status == "PASS_SCENE_ACTION" and typed_status == "PASS" and human_review in ("accepted", "accepted with wording revision"):
        return "main_text_candidate"
    return "supplementary_or_execution_evidence_only"


def _public_safe_text(*values):
    text = " ".join(str(value or "") for value in values)
    return "no" if any(token in text for token in LOCAL_PATH_TOKENS) else "yes"


def _completeness(card, links):
    components = [
        card["task_contract_status"] not in ("missing", "FAIL"),
        card["capability_graph_status"] != "missing",
        card["scene_action_status"] != "INSUFFICIENT_EVIDENCE",
        card["execution_status"] != "unavailable",
        card["telemetry_status"] != "missing",
        card["typed_claim_gate_status"] != "missing",
        card["human_review_status"] != "missing",
        any(row.get("public_safe") == "yes" and row.get("status") == "available" for row in links),
    ]
    return "{:.3f}".format(sum(1 for item in components if item) / 8.0)


def _limitation(card):
    if card["scene_action_status"] in ("FAIL_SCENE_ACTION", "FAIL_AFTER_REPAIR"):
        return "scene/action verification failure"
    if card["execution_status"] in ("timeout", "manual_setup_required", "failed"):
        return card["execution_status"]
    if card["typed_claim_gate_status"] in ("FAIL", "missing"):
        return "typed claim gate issue"
    if card["human_review_status"] in ("missing", "requires final author confirmation"):
        return "human review pending"
    return "none"


def _action(card):
    if card["paper_use_decision"] == "blocked_until_rewritten":
        return "rewrite blocked main-text claims using typed safe wording"
    if card["paper_use_decision"] == "requires_author_decision":
        return "complete author review before main-text use"
    if card["paper_use_decision"] == "not_used_or_mapping_failure_evidence":
        return "use as mapping-failure evidence only"
    if card["paper_use_decision"] == "limitation_or_capability_boundary":
        return "report as limitation or capability-boundary evidence"
    return "keep evidence chain synchronized"


def _combo_ids(run_dir, explicit=None):
    if explicit:
        return [explicit]
    rows = _scene_rows(run_dir)
    combos = [row.get("combo_id") for row in rows if row.get("combo_id")]
    if combos:
        return combos
    manifest = _manifest(run_dir)
    return [manifest.get("case", "case_level")]


def collect_run_card(run_dir, combo_id=None):
    run_dir = Path(run_dir)
    manifest = _manifest(run_dir)
    scene = _row_for_combo(_scene_rows(run_dir), combo_id)
    solver = scene.get("solver") or manifest.get("solver_name", "unavailable")
    case_slug = scene.get("case_slug") or manifest.get("case", "unavailable")
    combo = scene.get("combo_id") or combo_id or "case_level"
    capability_status, created_by = _capability(run_dir)
    limited = _execution_limited(run_dir, combo)
    execution = _execution_status(manifest, limited)
    typed_status, blocked, blocked_non_main, pending, pending_non_main, insufficient, insufficient_non_main = _typed_claim_gate(run_dir)
    human = _human_review(run_dir)
    card_id = "run_card_{}_{}_{}".format(_safe_id(solver), _safe_id(case_slug), _safe_id(combo))
    card = {
        "run_card_id": card_id,
        "solver": solver,
        "case_slug": case_slug,
        "combo_id": combo,
        "run_dir_label": run_dir.name,
        "task_contract_status": _contract(run_dir),
        "capability_graph_status": capability_status,
        "capability_graph_created_by": created_by,
        "scene_action_status": scene.get("scene_action_status", "INSUFFICIENT_EVIDENCE"),
        "formal_execution_allowed": scene.get("formal_execution_allowed", "requires_author_decision"),
        "execution_status": execution,
        "execution_limited_status": limited,
        "telemetry_status": _telemetry_status(run_dir),
        "typed_claim_gate_status": typed_status,
        "blocked_main_claim_count": str(blocked),
        "blocked_non_main_claim_count": str(blocked_non_main),
        "pending_main_claim_count": str(pending),
        "pending_non_main_claim_count": str(pending_non_main),
        "insufficient_main_claim_count": str(insufficient),
        "insufficient_non_main_claim_count": str(insufficient_non_main),
        "human_review_status": human,
        "paper_use_decision": "unavailable",
        "evidence_completeness_score": "0.000",
        "primary_limitation": "unavailable",
        "recommended_action": "unavailable",
        "public_safe": "yes",
    }
    card["paper_use_decision"] = _paper_use_decision(card["scene_action_status"], execution, typed_status, blocked, human)
    links = collect_run_card_links(run_dir, card)
    card["evidence_completeness_score"] = _completeness(card, links)
    card["primary_limitation"] = _limitation(card)
    card["recommended_action"] = _action(card)
    card["public_safe"] = _public_safe_text(*card.values())
    return {field: card.get(field, "") for field in RUN_CARD_FIELDS}


def collect_run_card_links(run_dir, run_card):
    run_dir = Path(run_dir)
    agent_dir = _agent_dir(run_dir)
    candidates = [
        ("contract", "Task contract validation", run_dir / "contracts" / "contract_validation_report.md"),
        ("capability_graph", "Solver Capability Graph", agent_dir / "capability_graph_report.md"),
        ("scene_action", "Scene/action verifier", run_dir / "scene_verification" / "scene_action_verification_report.md"),
        ("execution", "Execution limited summary", agent_dir / "execution_limited_summary.csv"),
        ("telemetry", "Normalized telemetry", next(iter(agent_dir.glob("normalized_telemetry*.csv")), agent_dir / "normalized_telemetry.csv")),
        ("typed_claim_gate", "Typed claim gate", run_dir / "claim_gate" / "typed_claim_gate_report.md"),
        ("typed_claim_validation", "Typed claim validation", run_dir / "claim_gate" / "typed_claim_gate_validation_report.md"),
        ("human_review", "Human review summary", run_dir / "workspace" / "human_review" / "HUMAN_REVIEW_SUMMARY.md"),
        ("quality", "Artifact pack quality report", run_dir / "artifact_pack" / "QUALITY_CHECK_REPORT.md"),
    ]
    rows = []
    for artifact_type, label, path in candidates:
        rel = _rel(path, run_dir)
        status = "available" if Path(path).exists() else "missing"
        rows.append(
            {
                "run_card_id": run_card["run_card_id"],
                "artifact_type": artifact_type,
                "artifact_label": label,
                "relative_path": rel,
                "status": status,
                "public_safe": _public_safe_text(rel),
                "notes": "relative artifact link" if status == "available" else "artifact missing",
            }
        )
    return [{field: row.get(field, "") for field in RUN_CARD_LINK_FIELDS} for row in rows]


def collect_run_cards(run_dir, combo_id=None):
    return [collect_run_card(run_dir, combo) for combo in _combo_ids(run_dir, explicit=combo_id)]
