from pathlib import Path
import re

from .classify_claim import classify_claim_text, validate_claim_type
from .fields import TYPED_CLAIM_FIELDS, TYPED_EVIDENCE_FIELDS
from ..capability_graph import find_agent_run_dir
from ..contracts import load_contract
from ..utils import read_csv, read_json, read_text


def _rel(path, root):
    try:
        return Path(path).relative_to(root).as_posix()
    except Exception:
        return Path(path).name


def _stable_id(prefix, parts):
    raw = "_".join(str(part or "unavailable") for part in parts)
    cleaned = []
    for ch in raw.lower():
        cleaned.append(ch if ch.isalnum() else "_")
    return prefix + "_" + "_".join("".join(cleaned).split("_"))[:120]


def _status_from_validation(path):
    if not path.exists():
        return "UNAVAILABLE"
    try:
        status = str(read_json(path).get("status", "")).upper()
    except Exception:
        return "WARN"
    if status == "FAIL":
        return "FAIL"
    if status == "WARN":
        return "WARN"
    return "PASS"


def _row(evidence_type, source, root, case_slug, solver, combo_id, status, scope, supports, limitations, human="unavailable", notes=""):
    return {
        "evidence_id": _stable_id("ev", [evidence_type, case_slug, solver, combo_id, _rel(source, root)]),
        "evidence_type": evidence_type,
        "source_artifact": _rel(source, root) if source else "unavailable",
        "case_slug": case_slug or "unavailable",
        "solver": solver or "unavailable",
        "combo_id": combo_id or "case_level",
        "status": status,
        "scope": scope,
        "supports": supports,
        "limitations": limitations,
        "human_review_status": human,
        "notes": notes,
    }


def _metadata(root, mode):
    root = Path(root)
    manifest_path = root / "run_case_manifest.json"
    manifest = read_json(manifest_path) if manifest_path.exists() else {}
    contract_path = root / "contracts" / "task_contract.yaml"
    contract = load_contract(contract_path) if contract_path.exists() else {}
    if mode == "artifact_pack" and not contract:
        contract_path = root / "contracts" / "task_contract.yaml"
        contract = load_contract(contract_path) if contract_path.exists() else {}
    return {
        "case_slug": contract.get("case", {}).get("case_slug") or manifest.get("case", "unavailable"),
        "solver": contract.get("solver", {}).get("name") or manifest.get("solver_name", "unavailable"),
        "manifest": manifest,
        "contract": contract,
    }


def _agent_dir(root, mode):
    root = Path(root)
    if mode == "run":
        return find_agent_run_dir(root)
    return None


def _contract_evidence(root, meta):
    contract_path = root / "contracts" / "task_contract.yaml"
    report_path = root / "contracts" / "contract_validation_report.json"
    if contract_path.exists():
        return [
            _row(
                "E_CONTRACT",
                contract_path,
                root,
                meta["case_slug"],
                meta["solver"],
                "case_level",
                _status_from_validation(report_path),
                "run" if (root / "run_case_manifest.json").exists() else "artifact_pack",
                "task boundary; allowed/forbidden action claim; human-review requirement claim",
                "does not support physical correctness or solver ranking",
                notes="machine-verifiable task contract evidence",
            )
        ]
    return [
        _row(
            "E_UNAVAILABLE",
            root / "contracts" / "task_contract.yaml",
            root,
            meta["case_slug"],
            meta["solver"],
            "case_level",
            "UNAVAILABLE",
            "run_or_pack",
            "contract evidence unavailable",
            "claim boundary cannot rely on missing contract",
            notes="missing contracts/task_contract.yaml",
        )
    ]


def _capability_evidence(root, mode, meta):
    paths = []
    if mode == "run":
        agent_dir = _agent_dir(root, mode)
        paths = [
            agent_dir / "solver_capability_graph.json",
            agent_dir / "capability_graph_validation_report.json",
            agent_dir / "capability_graph_guided_adapter_check.csv",
        ]
    else:
        paths = sorted((root / "capability_graph").rglob("solver_capability_graph.json")) if (root / "capability_graph").exists() else []
    existing = [path for path in paths if path.exists()]
    if existing:
        status = "PASS"
        notes = "capability graph evidence found"
        for path in existing:
            if path.name == "capability_graph_validation_report.json":
                status = _status_from_validation(path)
        if any("framework_synthesized_from_inventories" in read_text(path, "") for path in existing):
            status = "WARN" if status == "PASS" else status
            notes = "fallback synthesized capability graph evidence"
        return [
            _row(
                "E_CAPABILITY_GRAPH",
                existing[0],
                root,
                meta["case_slug"],
                meta["solver"],
                "case_level",
                status,
                mode,
                "repository capability; native-driver discovery; unsupported/author-decision boundary",
                "does not support physical correctness or performance superiority",
                notes=notes,
            )
        ]
    return [_row("E_UNAVAILABLE", root / "capability_graph", root, meta["case_slug"], meta["solver"], "case_level", "UNAVAILABLE", mode, "capability graph unavailable", "cannot support repository capability claims", notes="missing capability graph")]


def _scene_action_evidence(root, mode, meta):
    path = root / "scene_verification" / "scene_action_summary.csv"
    if mode == "artifact_pack" and not path.exists():
        path = root / "paper_tables" / "table_scene_action_verification.csv"
    rows = read_csv(path)
    if not rows:
        return [_row("E_UNAVAILABLE", path, root, meta["case_slug"], meta["solver"], "case_level", "UNAVAILABLE", mode, "scene/action evidence unavailable", "cannot support scene/action-evidenced claim", notes="missing scene_action_summary.csv")]
    out = []
    for item in rows:
        scene_status = item.get("scene_action_status", "")
        status = "PASS"
        if scene_status in ("FAIL_SCENE_ACTION", "FAIL_AFTER_REPAIR"):
            status = "FAIL"
        elif scene_status == "INSUFFICIENT_EVIDENCE":
            status = "WARN"
        elif scene_status == "WARN_REQUIRES_AUTHOR_REVIEW":
            status = "WARN"
        out.append(
            _row(
                "E_SCENE_ACTION",
                path,
                root,
                item.get("case_slug", meta["case_slug"]),
                item.get("solver", meta["solver"]),
                item.get("combo_id", "case_level"),
                status,
                mode,
                "intended benchmark action evidenced; scene/action failure boundary",
                "does not certify strict physical validity, non-penetration, or exact friction",
                human=item.get("recommended_final_status", "unavailable"),
                notes="scene_action_status={}".format(scene_status),
            )
        )
    return out


def _repair_evidence(root, mode, meta):
    path = root / "scene_verification" / "bounded_repair_policy_check.csv"
    if mode == "artifact_pack" and not path.exists():
        path = root / "paper_tables" / "table_bounded_repair_policy_check.csv"
    rows = read_csv(path)
    if not rows:
        return [_row("E_REPAIR_BOUNDARY", path, root, meta["case_slug"], meta["solver"], "case_level", "UNAVAILABLE", mode, "repair-boundary evidence unavailable", "cannot support bounded repair claim", notes="missing or empty bounded repair check")]
    if any(row.get("status") == "FAIL" for row in rows):
        status = "FAIL"
    elif any(row.get("status") == "WARN" for row in rows):
        status = "WARN"
    else:
        status = "PASS"
    return [_row("E_REPAIR_BOUNDARY", path, root, meta["case_slug"], meta["solver"], "case_level", status, mode, "repair stayed within non-physical boundary or forbidden repair detected", "does not support solver physics improvement", notes="bounded repair policy rows={}".format(len(rows)))]


def _execution_evidence(root, mode, meta):
    paths = []
    if mode == "run":
        agent_dir = _agent_dir(root, mode)
        paths = [agent_dir / "run_manifest.json", agent_dir / "execution_log.txt", agent_dir / "execution_provenance.json"]
    else:
        paths = [root / "execution_provenance" / "run_manifest.csv", root / "execution_provenance" / "execution_provenance.json"]
    existing = [path for path in paths if path.exists()]
    if existing:
        text = "\n".join(read_text(path, "") for path in existing)
        returncodes = [
            int(value)
            for value in re.findall(
                r'["\']?(?:agent_execution_)?returncode["\']?\s*[:=]\s*["\']?(-?\d+)',
                text,
                flags=re.IGNORECASE,
            )
        ]
        lowered = text.lower()
        if any(code != 0 for code in returncodes):
            status = "FAIL"
            notes = "nonzero returncode(s)={}; execution artifact count={}".format(",".join(str(code) for code in returncodes if code != 0), len(existing))
        elif returncodes:
            status = "PASS"
            notes = "returncode(s)=0; execution artifact count={}".format(len(existing))
        elif any(token in lowered for token in ["timeout", "status=failed", '"status": "failed"', "execution failed", "process failed"]):
            status = "FAIL"
            notes = "failure/timeout marker without a numeric returncode; execution artifact count={}".format(len(existing))
        else:
            status = "WARN"
            notes = "execution artifact exists but no numeric returncode confirms completion; artifact count={}".format(len(existing))
        return [_row("E_EXECUTION", existing[0], root, meta["case_slug"], meta["solver"], "case_level", status, mode, "command execution status recorded", "does not support physical correctness or strict scene validity", notes=notes)]
    return [_row("E_EXECUTION", paths[0], root, meta["case_slug"], meta["solver"], "case_level", "UNAVAILABLE", mode, "execution evidence unavailable", "cannot support execution completion claim", notes="missing run_manifest/execution log")]


def _execution_limited_evidence(root, mode, meta):
    paths = []
    if mode == "run":
        paths.append(_agent_dir(root, mode) / "execution_limited_summary.csv")
    paths.extend([root / "execution_limited" / "execution_limited_summary.csv", root / "paper_tables" / "table_execution_limited_summary.csv"])
    for path in paths:
        rows = read_csv(path)
        limited = [
            row for row in rows
            if str(row.get("execution_limited_status", "")).lower() not in ("", "not_limited", "completed", "success")
        ]
        if limited:
            return [_row("E_EXECUTION_LIMITED", path, root, meta["case_slug"], meta["solver"], "case_level", "PASS", mode, "timeout/manual setup/failure boundary", "does not support method failure or solver ranking", notes="limited rows={}".format(len(limited)))]
        if rows:
            return [_row("E_EXECUTION_LIMITED", path, root, meta["case_slug"], meta["solver"], "case_level", "UNAVAILABLE", mode, "no execution-limited event recorded", "does not support limitation claims", notes="summary exists but no limited rows")]
    return [_row("E_EXECUTION_LIMITED", paths[0], root, meta["case_slug"], meta["solver"], "case_level", "UNAVAILABLE", mode, "execution-limited evidence unavailable", "cannot support limitation claim", notes="missing execution_limited_summary.csv")]


def _telemetry_evidence(root, mode, meta):
    candidates = []
    if mode == "run":
        agent_dir = _agent_dir(root, mode)
        candidates.extend(sorted(agent_dir.glob("normalized_telemetry*.csv")))
    candidates.extend(sorted((root / "normalized_telemetry").glob("*.csv")) if (root / "normalized_telemetry").exists() else [])
    if not candidates:
        return [_row("E_TELEMETRY", root / "normalized_telemetry", root, meta["case_slug"], meta["solver"], "case_level", "UNAVAILABLE", mode, "telemetry unavailable", "cannot support telemetry coverage or proxy claims", notes="missing normalized telemetry")]
    rows = []
    for path in candidates:
        rows.extend(read_csv(path))
    text = " ".join(" ".join(str(value) for value in row.values()) for row in rows).lower()
    status = "WARN" if "unavailable" in text else "PASS"
    out = [_row("E_TELEMETRY", candidates[0], root, meta["case_slug"], meta["solver"], "case_level", status, mode, "telemetry coverage; timing/iteration/proxy reporting", "does not support physical correctness or general solver ranking", notes="telemetry files={}".format(len(candidates)))]
    if "contact_proxy" in text or "geometry_proxy" in text or "vertex-sampled" in text:
        out.append(_row("E_PROXY", candidates[0], root, meta["case_slug"], meta["solver"], "case_level", status, mode, "diagnostic proxy trend or proxy-level comparison", "does not support strict penetration or exact geometric validity", notes="proxy field detected"))
    return out


def _human_review_evidence(root, mode, meta):
    paths = [
        root / "workspace" / "paper_tables" / "table_human_review_final_status.csv",
        root / "paper_tables" / "table_human_review_final_status.csv",
        root / "human_review" / "agent_review_assist" / "author_decision_template.csv",
    ]
    rows = []
    source = None
    for path in paths:
        current = read_csv(path)
        if current:
            rows = current
            source = path
            break
    if not rows:
        return [_row("E_HUMAN_REVIEW", paths[0], root, meta["case_slug"], meta["solver"], "case_level", "UNAVAILABLE", mode, "human-review evidence unavailable", "main-text physical interpretation cannot be final", human="missing", notes="missing human review status rows")]
    statuses = [str(row.get("final_status") or row.get("author_decision") or row.get("recommended_final_status") or "").lower() for row in rows]
    if any(status in ("accepted", "accepted with wording revision") for status in statuses):
        status = "PASS"
        human = "accepted"
    elif any("requires final author confirmation" in status for status in statuses):
        status = "WARN"
        human = "requires final author confirmation"
    else:
        status = "WARN"
        human = statuses[0] if statuses else "unavailable"
    return [_row("E_HUMAN_REVIEW", source, root, meta["case_slug"], meta["solver"], "case_level", status, mode, "final paper-use decision", "required for final main-text physical interpretation", human=human, notes="human review rows={}".format(len(rows)))]


def _semantic_public_visual_evidence(root, mode, meta):
    rows = []
    sem = root / "audit_reports" / "semantic_audit_report.md"
    if sem.exists():
        rows.append(_row("E_SEMANTIC_AUDIT", sem, root, meta["case_slug"], meta["solver"], "case_level", "PASS", mode, "semantic claim-safety audit", "does not support physical correctness", notes="semantic audit report found"))
    public = root / "public_release" / "README_reproducibility.md"
    if public.exists():
        rows.append(_row("E_PUBLIC_RELEASE", public, root, meta["case_slug"], meta["solver"], "case_level", "PASS", mode, "public-release completeness and reproducibility notes", "does not support physical correctness", notes="public release report found"))
    visual = root / "paper_tables" / "table_visual_evidence_index.csv"
    if visual.exists():
        rows.append(_row("E_VISUAL", visual, root, meta["case_slug"], meta["solver"], "case_level", "PASS", mode, "qualitative visual evidence", "does not support numerical proof", notes="visual evidence index found"))
    return rows


def collect_typed_evidence(root, mode="run"):
    root = Path(root)
    meta = _metadata(root, mode)
    evidence = []
    evidence.extend(_contract_evidence(root, meta))
    evidence.extend(_capability_evidence(root, mode, meta))
    evidence.extend(_scene_action_evidence(root, mode, meta))
    evidence.extend(_repair_evidence(root, mode, meta))
    evidence.extend(_execution_evidence(root, mode, meta))
    evidence.extend(_execution_limited_evidence(root, mode, meta))
    evidence.extend(_telemetry_evidence(root, mode, meta))
    evidence.extend(_human_review_evidence(root, mode, meta))
    evidence.extend(_semantic_public_visual_evidence(root, mode, meta))
    return [{field: row.get(field, "") for field in TYPED_EVIDENCE_FIELDS} for row in evidence]


def _claim(claim_id, text, case_slug, solver, combo_id, paper_use, source, human="no", notes=""):
    claim_type = validate_claim_type(classify_claim_text(text))
    return {
        "claim_id": claim_id,
        "claim_text": text,
        "claim_type": claim_type,
        "case_slug": case_slug,
        "solver": solver,
        "combo_id": combo_id or "case_level",
        "paper_use_level": paper_use,
        "source": source,
        "human_review_required": human,
        "notes": notes,
    }


def collect_typed_claims(root, mode="run"):
    root = Path(root)
    meta = _metadata(root, mode)
    case_slug = meta["case_slug"]
    solver = meta["solver"]
    claims = []
    project = read_json(root / "workspace" / "project.json") if (root / "workspace" / "project.json").exists() else {}
    if not project and (root / "project.json").exists():
        project = read_json(root / "project.json")
    for idx, row in enumerate(project.get("claim_to_evidence_mapping", []) or []):
        text = row.get("paper_claim", "")
        if text:
            claims.append(_claim("project_claim_{:03d}".format(idx + 1), text, case_slug, solver, "case_level", "main_text_candidate", "project.claim_to_evidence_mapping", "yes", "project-level claim"))
    for path in [
        root / "claim_gate" / "claim_gate_summary.csv",
        root / "paper_tables" / "table_claim_gate_summary.csv",
    ]:
        for idx, row in enumerate(read_csv(path)):
            text = row.get("paper_claim", "")
            if text:
                claims.append(_claim("claim_gate_{:03d}".format(idx + 1), text, row.get("case_slug", case_slug), row.get("solver", solver), row.get("combo_id", "case_level"), row.get("paper_use_level", "main_text_candidate"), _rel(path, root), "yes", "existing claim gate claim"))
    for path in [
        root / "paper_tables" / "table_semantic_audit_findings.csv",
        root / "workspace" / "paper_tables" / "table_semantic_audit_findings.csv",
    ]:
        for idx, row in enumerate(read_csv(path)):
            text = row.get("unsafe_text_or_issue") or row.get("recommended_fix") or ""
            if text:
                claims.append(_claim("semantic_audit_{:03d}".format(idx + 1), text, case_slug, solver, "case_level", "not_used", _rel(path, root), "yes", "semantic audit issue candidate"))
    for path in [
        root / "paper_tables" / "table_human_review_final_status.csv",
        root / "workspace" / "paper_tables" / "table_human_review_final_status.csv",
    ]:
        for idx, row in enumerate(read_csv(path)):
            text = row.get("review_item") or row.get("agent_recommendation") or ""
            if text:
                claims.append(_claim("human_review_{:03d}".format(idx + 1), text, row.get("case_name", case_slug), solver, "case_level", "main_text_candidate", _rel(path, root), "yes", "human-review claim candidate"))
    defaults = [
        ("default_agent_orchestration", "Agent orchestrated repository-to-artifact execution under a human-defined protocol.", "main_text_candidate", "yes"),
        ("default_execution_completion", "The run completed under the prescribed execution protocol.", "execution_evidence_only", "no"),
        ("default_timeout_boundary", "Timeout was recorded as a capability-boundary artifact.", "limitation_or_capability_boundary", "no"),
        ("default_proxy_available", "Diagnostic proxy values are available for this case.", "supplementary_candidate", "no"),
        ("default_scene_action", "Scene/action evidence was recorded by the verifier.", "main_text_candidate", "yes"),
    ]
    for claim_id, text, paper_use, human in defaults:
        claims.append(_claim(claim_id, text, case_slug, solver, "case_level", paper_use, "default_generated_candidate", human, "safe default candidate; no physical correctness claim generated"))
    return [{field: row.get(field, "") for field in TYPED_CLAIM_FIELDS} for row in claims]
