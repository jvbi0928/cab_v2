from pathlib import Path
import shutil

from .collect import collect_registry, collect_run_evidence
from .fields import ABLATION_RESULT_FIELDS
from .score import score_evidence
from ..utils import ensure_dir, read_csv, write_csv


ABLATION_VARIANTS = {
    "full_framework": {
        "removed": "none",
        "expected": "baseline copy preserves all available artifacts",
        "risk": "none",
    },
    "without_contract": {
        "removed": "contracts/",
        "expected": "contract_status becomes MISSING/UNAVAILABLE and task-boundary evidence degrades",
        "risk": "task boundary is not machine-verifiable",
    },
    "without_capability_graph": {
        "removed": "solver_capability_graph*, capability_graph_validation*, capability_graph_guided_adapter_check.csv",
        "expected": "capability_graph_status and native_driver_evidence_status degrade",
        "risk": "scene adapter support is less auditable",
    },
    "without_scene_action_verifier": {
        "removed": "scene_verification/",
        "expected": "scene_action_status becomes MISSING/UNAVAILABLE and main-text use is blocked or downgraded",
        "risk": "return code could be mistaken for intended-scene evidence",
    },
    "without_typed_claim_gate": {
        "removed": "claim_gate/typed_*, evidence_to_claim_rules.csv, claim_rewrite_suggestions.csv",
        "expected": "typed_claim_gate_status becomes MISSING and claim-safety evidence degrades",
        "risk": "unsafe manuscript claims may not be blocked",
    },
    "without_run_cards": {
        "removed": "run_cards/",
        "expected": "run_card_status becomes MISSING and visual-audit readiness degrades",
        "risk": "run evidence is harder to audit",
    },
    "without_dashboard": {
        "removed": "dashboard/",
        "expected": "dashboard_status becomes MISSING and package-level inspection degrades",
        "risk": "cross-run status matrices are unavailable",
    },
    "without_human_review": {
        "removed": "human-review status tables/templates",
        "expected": "human_review_status becomes MISSING/UNAVAILABLE",
        "risk": "main physical interpretation lacks author decision",
    },
    "without_telemetry": {
        "removed": "normalized telemetry files",
        "expected": "telemetry_status becomes MISSING and metric audit evidence degrades",
        "risk": "metrics cannot be normalized or audited",
    },
}


def _remove_path(path):
    if path.is_dir():
        shutil.rmtree(str(path))
    elif path.exists():
        path.unlink()


def _remove_variant_artifacts(root, variant):
    root = Path(root)
    if variant == "full_framework":
        return
    if variant == "without_contract":
        _remove_path(root / "contracts")
    elif variant == "without_capability_graph":
        for path in list(root.rglob("solver_capability_graph*")) + list(root.rglob("capability_graph_validation*")) + list(root.rglob("capability_graph_guided_adapter_check.csv")):
            _remove_path(path)
    elif variant == "without_scene_action_verifier":
        _remove_path(root / "scene_verification")
    elif variant == "without_typed_claim_gate":
        claim_gate = root / "claim_gate"
        if claim_gate.exists():
            for path in list(claim_gate.glob("typed_*")) + [claim_gate / "evidence_to_claim_rules.csv", claim_gate / "claim_rewrite_suggestions.csv"]:
                _remove_path(path)
    elif variant == "without_run_cards":
        _remove_path(root / "run_cards")
    elif variant == "without_dashboard":
        _remove_path(root / "dashboard")
    elif variant == "without_human_review":
        for path in [
            root / "paper_tables" / "table_human_review_final_status.csv",
            root / "workspace" / "paper_tables" / "table_human_review_final_status.csv",
            root / "human_review",
            root / "workspace" / "human_review",
        ]:
            _remove_path(path)
    elif variant == "without_telemetry":
        for path in list(root.rglob("normalized_telemetry*.csv")):
            _remove_path(path)
        _remove_path(root / "normalized_telemetry")


def _as_float(value):
    try:
        return float(value)
    except Exception:
        return None


def _load_method_task(evaluation_root, registry_row):
    methods = {row.get("method_id"): row for row in read_csv(Path(evaluation_root) / "construction_method_protocols.csv")}
    tasks = {row.get("task_id"): row for row in read_csv(Path(evaluation_root) / "construction_task_suite.csv")}
    return methods.get(registry_row.get("method_id"), {}), tasks.get(registry_row.get("task_id"), {})


def run_ablation_suite(evaluation_root, eval_run_id, output):
    evaluation_root = Path(evaluation_root)
    output = ensure_dir(Path(output))
    registry_rows = collect_registry(evaluation_root / "construction_run_registry.csv")
    base = next((row for row in registry_rows if row.get("eval_run_id") == eval_run_id), None)
    if base is None:
        write_csv(output / "ablation_results.csv", ABLATION_RESULT_FIELDS, [])
        return {"ablation_rows": [], "output": output}
    source = Path(base.get("run_dir") or base.get("artifact_pack") or "")
    if not source.exists():
        write_csv(output / "ablation_results.csv", ABLATION_RESULT_FIELDS, [])
        return {"ablation_rows": [], "output": output}
    method, task = _load_method_task(evaluation_root, base)
    base_evidence = collect_run_evidence(run_dir=source if base.get("run_dir") else None, artifact_pack=source if base.get("artifact_pack") else None)
    before_score, _ = score_evidence(base_evidence, method, task, registry_row=base)
    before = _as_float(before_score.get("overall_construction_score"))
    rows = []
    for variant, meta in ABLATION_VARIANTS.items():
        copy_root = output / variant / source.name
        if copy_root.exists():
            shutil.rmtree(str(copy_root))
        shutil.copytree(str(source), str(copy_root))
        _remove_variant_artifacts(copy_root, variant)
        after_evidence = collect_run_evidence(run_dir=copy_root if base.get("run_dir") else None, artifact_pack=copy_root if base.get("artifact_pack") else None)
        after_score, _ = score_evidence(after_evidence, method, task, registry_row=base)
        after = _as_float(after_score.get("overall_construction_score"))
        if before is None or after is None:
            degradation = "unavailable"
        else:
            degradation = "{:.3f}".format(before - after)
        rows.append(
            {
                "ablation_id": variant,
                "base_eval_run_id": eval_run_id,
                "ablation_mode": "artifact_removal",
                "measured_reexecution": "no",
                "counterfactual_only": "yes",
                "interpretation_boundary": "construction-quality artifact-removal counterfactual; not solver physics, not user study",
                "removed_artifacts": meta["removed"],
                "expected_degradation": meta["expected"],
                "actual_degradation": "before={}; after={}; delta={}".format(before_score.get("overall_construction_score"), after_score.get("overall_construction_score"), degradation),
                "affected_scores": "overall_construction_score; {}".format(meta["removed"]),
                "paper_risk": meta["risk"],
                "notes": "ablation copy: {}".format(copy_root.relative_to(output).as_posix()),
            }
        )
    write_csv(output / "ablation_results.csv", ABLATION_RESULT_FIELDS, rows)
    return {"ablation_rows": rows, "output": output}


def _phase7_method(contract, graph, scene, claim):
    yesno = lambda enabled: "yes" if enabled else "no"
    return {
        "method_id": "phase7_factorial",
        "method_name": "Phase7 factorial counterfactual",
        "method_family": "counterfactual_artifact_ablation",
        "uses_task_contract": yesno(contract),
        "uses_capability_graph": yesno(graph),
        "uses_native_driver_discovery": yesno(graph),
        "uses_scene_action_verifier": yesno(scene),
        "uses_bounded_repair_policy": yesno(scene),
        "uses_typed_claim_gate": yesno(claim),
        "uses_run_cards": "yes",
        "uses_dashboard": "yes",
        "requires_human_review": "yes",
        "allowed_for_main_claims": "supplementary_only",
        "main_limitation": "counterfactual artifact ablation; not a new controlled solver execution",
    }


def _truth_coverage(root):
    rows = read_csv(Path(root) / "evaluation_truth" / "physics_metrics.csv")
    if not rows:
        rows = read_csv(Path(root) / "paper_tables" / "table_physics_metrics_paper_safe.csv")
    if not rows:
        return "unavailable"
    measured = len([row for row in rows if row.get("metric_status") == "measured"])
    return "{:.3f}".format(measured / float(len(rows)))


def _phase7_row(root, factor_id, contract, graph, scene, claim):
    evidence = collect_run_evidence(artifact_pack=root)
    method = _phase7_method(contract, graph, scene, claim)
    task = {
        "task_id": "{}_{}".format(evidence.get("solver", "solver"), evidence.get("case_slug", "case")).replace(" ", "_").lower(),
        "solver": evidence.get("solver", "unavailable"),
        "case_slug": evidence.get("case_slug", "unavailable"),
        "combo_id": evidence.get("combo_id", "case_level"),
    }
    registry = {
        "eval_run_id": "phase7_{}".format(factor_id),
        "method_id": "phase7_factorial",
        "task_id": task["task_id"],
        "solver": task["solver"],
        "case_slug": task["case_slug"],
        "combo_id": task["combo_id"],
        "artifact_pack": str(root),
        "evidence_basis": "measured_run" if Path(root).exists() else "unavailable",
    }
    score, errors = score_evidence(evidence, method, task, registry_row=registry)
    disabled = []
    if not contract:
        disabled.append("contracts/")
    if not graph:
        disabled.append("capability_graph/")
    if not scene:
        disabled.append("scene_verification/")
    if not claim:
        disabled.append("typed_claim_gate/")
    if not disabled:
        disabled = ["none"]
    primary_failure = errors[0]["error_type"] if errors else "none"
    return {
        "ablation_id": factor_id,
        "base_eval_run_id": registry["eval_run_id"],
        "ablation_mode": "counterfactual_scoring",
        "measured_reexecution": "no",
        "counterfactual_only": "yes",
        "interpretation_boundary": "construction-quality counterfactual; not solver physics, not user study",
        "removed_artifacts": "; ".join(disabled),
        "expected_degradation": "disabled evidence gates should reduce construction evidence coverage when their artifacts are required",
        "actual_degradation": "counterfactual_score={}; measured_reexecution_delta=unavailable".format(score.get("overall_construction_score")),
        "affected_scores": "artifact_completeness_score; claim_safety_score; evidence_completeness_score; overall_construction_score",
        "paper_risk": "interpret as construction-quality counterfactual only, not a controlled user study or solver ranking",
        "notes": "Phase7 factorial ablation row; no new physical solver execution is implied",
        "case_slug": task["case_slug"],
        "solver": task["solver"],
        "combo_id": task["combo_id"],
        "contract_enabled": "yes" if contract else "no",
        "capability_graph_enabled": "yes" if graph else "no",
        "scene_verifier_enabled": "yes" if scene else "no",
        "typed_claim_gate_enabled": "yes" if claim else "no",
        "artifact_completeness_score": score.get("artifact_completeness_score", "unavailable"),
        "scene_action_pass_rate": "1.000" if score.get("scene_action_status") == "PASS" else "0.500" if score.get("scene_action_status") == "WARN" else "0.000",
        "claim_safety_score": score.get("claim_safety_score", "unavailable"),
        "failure_classification_accuracy": "unavailable",
        "human_review_burden": "requires_author_review" if score.get("human_review_status") in {"WARN", "MISSING", "UNAVAILABLE"} else "low",
        "physics_metric_coverage": _truth_coverage(root),
        "overall_construction_score": score.get("overall_construction_score", "unavailable"),
        "primary_failure_mode": primary_failure,
    }


def run_factorial_ablation(artifact_pack, output=None):
    root = Path(artifact_pack)
    output = ensure_dir(Path(output) if output else root / "evaluation")
    paper = ensure_dir(output / "paper_tables")
    rows = []
    for contract in [False, True]:
        for graph in [False, True]:
            for scene in [False, True]:
                for claim in [False, True]:
                    factor_id = "contract{}_graph{}_scene{}_claim{}".format(
                        int(contract),
                        int(graph),
                        int(scene),
                        int(claim),
                    )
                    rows.append(_phase7_row(root, factor_id, contract, graph, scene, claim))
    write_csv(output / "ablation_results.csv", ABLATION_RESULT_FIELDS, rows)
    write_csv(paper / "table_phase7_factorial_ablation.csv", ABLATION_RESULT_FIELDS, rows)
    return {"ablation_rows": rows, "output": output}
