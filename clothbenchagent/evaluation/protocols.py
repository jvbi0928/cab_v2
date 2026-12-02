from pathlib import Path
import hashlib

from .fields import CONTROLLED_PROTOCOL_FIELDS, CONSTRUCTION_METHOD_FIELDS, CONSTRUCTION_REGISTRY_FIELDS, CONSTRUCTION_TASK_FIELDS
from ..utils import ensure_dir, write_csv


def default_task_suite():
    return [
        {
            "task_id": "cipc_creep_test",
            "solver": "C-IPC",
            "case_slug": "creep_test",
            "combo_id": "case_level",
            "task_family": "creep",
            "expected_difficulty": "medium",
            "requires_solver_execution": "yes",
            "requires_scene_action": "yes",
            "requires_telemetry": "yes",
            "requires_claim_gate": "yes",
            "recommended_protocol": "cab_full",
            "notes": "registered task only unless run directory is supplied",
        },
        {
            "task_id": "cipc_sharp_edge_drag",
            "solver": "C-IPC",
            "case_slug": "sharp_edge_drag",
            "combo_id": "case_level",
            "task_family": "sharp_edge_drag",
            "expected_difficulty": "high",
            "requires_solver_execution": "yes",
            "requires_scene_action": "yes",
            "requires_telemetry": "yes",
            "requires_claim_gate": "yes",
            "recommended_protocol": "cab_full",
            "notes": "registered task only unless run directory is supplied",
        },
        {
            "task_id": "cipc_multilayer_sphere_contact",
            "solver": "C-IPC",
            "case_slug": "multilayer_sphere_contact",
            "combo_id": "case_level",
            "task_family": "multilayer_sphere_contact",
            "expected_difficulty": "high",
            "requires_solver_execution": "yes",
            "requires_scene_action": "yes",
            "requires_telemetry": "yes",
            "requires_claim_gate": "yes",
            "recommended_protocol": "cab_full",
            "notes": "registered task only unless run directory is supplied",
        },
        {
            "task_id": "argus_creep_test",
            "solver": "Argus",
            "case_slug": "creep_test",
            "combo_id": "case_level",
            "task_family": "creep",
            "expected_difficulty": "medium",
            "requires_solver_execution": "yes",
            "requires_scene_action": "yes",
            "requires_telemetry": "yes",
            "requires_claim_gate": "yes",
            "recommended_protocol": "cab_full",
            "notes": "registered task only unless run directory is supplied",
        },
        {
            "task_id": "argus_sharp_edge_drag_high_resolution",
            "solver": "Argus",
            "case_slug": "sharp_edge_drag",
            "combo_id": "high_resolution",
            "task_family": "sharp_edge_drag",
            "expected_difficulty": "very_high",
            "requires_solver_execution": "yes",
            "requires_scene_action": "yes",
            "requires_telemetry": "yes",
            "requires_claim_gate": "yes",
            "recommended_protocol": "cab_full",
            "notes": "high-resolution rows may record execution limits without solver-quality ranking",
        },
        {
            "task_id": "argus_multilayer_sphere_contact",
            "solver": "Argus",
            "case_slug": "multilayer_sphere_contact",
            "combo_id": "case_level",
            "task_family": "multilayer_sphere_contact",
            "expected_difficulty": "very_high",
            "requires_solver_execution": "yes",
            "requires_scene_action": "yes",
            "requires_telemetry": "yes",
            "requires_claim_gate": "yes",
            "recommended_protocol": "cab_full",
            "notes": "registered task only unless run directory is supplied",
        },
        {
            "task_id": "stiffgipc_high_contact_scalability",
            "solver": "stiffGIPC",
            "case_slug": "gpu_contact_scalability",
            "combo_id": "track_level",
            "task_family": "gpu_high_contact_load",
            "expected_difficulty": "very_high",
            "requires_solver_execution": "yes",
            "requires_scene_action": "yes",
            "requires_telemetry": "yes",
            "requires_claim_gate": "yes",
            "recommended_protocol": "cab_full",
            "notes": "GPU contact-load construction task; not a solver-ranking claim",
        },
    ]


def _method(method_id, name, family, contract, graph, native, scene, repair, claim, cards, dashboard, human, main, limitation):
    return {
        "method_id": method_id,
        "method_name": name,
        "method_family": family,
        "uses_task_contract": contract,
        "uses_capability_graph": graph,
        "uses_native_driver_discovery": native,
        "uses_scene_action_verifier": scene,
        "uses_bounded_repair_policy": repair,
        "uses_typed_claim_gate": claim,
        "uses_run_cards": cards,
        "uses_dashboard": dashboard,
        "requires_human_review": human,
        "allowed_for_main_claims": main,
        "main_limitation": limitation,
    }


def default_method_protocols():
    return [
        _method("manual_script_only", "Manual script-only construction", "manual", "no", "no", "manual_optional", "no", "no", "no", "no", "no", "yes", "no", "manual scripts lack framework-level evidence gates unless separately supplied"),
        _method("ad_hoc_agent", "Ad-hoc chat-based Agent", "agent_baseline", "no", "no", "no", "no", "no", "no", "no", "no", "yes", "no", "no machine-verifiable contract, verifier, or claim gate by default"),
        _method("structured_prompt_agent", "Structured prompt Agent", "agent_baseline", "no", "no", "partial", "no", "no", "no", "no", "no", "yes", "no", "structured headings do not equal machine-verifiable evidence gates"),
        _method("cab_contract_only", "CAB contract only", "cab_ablation", "yes", "no", "no", "no", "no", "no", "no", "no", "yes", "supplementary_only", "contract boundary exists but capability/scene/claim gates are absent"),
        _method("cab_contract_capability_graph", "CAB contract plus capability graph", "cab_ablation", "yes", "yes", "yes", "no", "no", "no", "no", "no", "yes", "supplementary_only", "scene/action and claim gates are absent"),
        _method("cab_contract_graph_scene_verifier", "CAB contract graph scene verifier", "cab_ablation", "yes", "yes", "yes", "yes", "yes", "no", "no", "no", "yes", "supplementary_only", "typed claim gate and visual audit layers are absent"),
        _method("cab_full", "ClothBenchAgent full protocol", "cab_full", "yes", "yes", "yes", "yes", "yes", "yes", "yes", "yes", "yes", "yes_with_author_confirmation", "evaluates benchmark-construction quality only, not physical correctness"),
    ]


def collect_task_suite(output_dir: Path):
    output_dir = ensure_dir(Path(output_dir))
    rows = default_task_suite()
    write_csv(output_dir / "construction_task_suite.csv", CONSTRUCTION_TASK_FIELDS, rows)
    return rows


def collect_method_protocols(output_dir: Path):
    output_dir = ensure_dir(Path(output_dir))
    rows = default_method_protocols()
    write_csv(output_dir / "construction_method_protocols.csv", CONSTRUCTION_METHOD_FIELDS, rows)
    return rows


def init_evaluation_suite(output_dir: Path):
    output_dir = ensure_dir(Path(output_dir))
    tasks = collect_task_suite(output_dir)
    protocols = collect_method_protocols(output_dir)
    registry = output_dir / "construction_run_registry.csv"
    if not registry.exists():
        write_csv(registry, CONSTRUCTION_REGISTRY_FIELDS, [])
    return {"evaluation_root": output_dir, "tasks": tasks, "protocols": protocols, "registry": registry}


def _seed_for(solver, case_slug, combo_id, repetition_index):
    text = "{}|{}|{}|{}".format(solver, case_slug, combo_id, repetition_index)
    return str(int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16))


def _case_defaults(case_slug):
    defaults = {
        "creep_test": {"dt": "0.016", "frames": "300", "resolution_label": "low/mid/high", "friction": "0.36/0.38", "stiffness_label": "standard"},
        "sharp_edge_drag": {"dt": "0.016", "frames": "120", "resolution_label": "low/mid/high", "friction": "configured_by_scene_spec", "stiffness_label": "standard"},
        "multilayer_sphere_contact": {"dt": "0.016", "frames": "140", "resolution_label": "low/mid/high", "friction": "configured_by_scene_spec", "stiffness_label": "height_sweep"},
        "gpu_contact_scalability": {"dt": "solver_native", "frames": "solver_native", "resolution_label": "track_A/B/C", "friction": "solver_native", "stiffness_label": "high_contact_load"},
    }
    return defaults.get(case_slug, {"dt": "unavailable", "frames": "unavailable", "resolution_label": "unavailable", "friction": "unavailable", "stiffness_label": "unavailable"})


def write_controlled_protocol(output, solvers=None, cases=None, repetitions=10):
    output = ensure_dir(Path(output))
    solvers = solvers or ["Argus", "C-IPC", "stiffGIPC"]
    cases = cases or ["creep_test", "sharp_edge_drag", "multilayer_sphere_contact", "gpu_contact_scalability"]
    rows = []
    repetitions = int(repetitions)
    for solver in solvers:
        for case_slug in cases:
            defaults = _case_defaults(case_slug)
            combo_id = "track_level" if case_slug == "gpu_contact_scalability" else "case_level"
            for rep in range(repetitions):
                protocol_id = "{}_{}_{}_rep{:02d}".format(solver, case_slug, combo_id, rep).replace(" ", "_")
                rows.append(
                    {
                        "protocol_id": protocol_id,
                        "case_slug": case_slug,
                        "solver": solver,
                        "combo_id": combo_id,
                        "seed": _seed_for(solver, case_slug, combo_id, rep),
                        "dt": defaults["dt"],
                        "frames": defaults["frames"],
                        "resolution_label": defaults["resolution_label"],
                        "friction": defaults["friction"],
                        "stiffness_label": defaults["stiffness_label"],
                        "repetition_index": str(rep),
                        "contract_enabled": "yes",
                        "capability_graph_enabled": "yes",
                        "scene_verifier_enabled": "yes",
                        "typed_claim_gate_enabled": "yes",
                        "run_card_enabled": "yes",
                        "notes": "controlled protocol row only; it is not a measured solver result until a run artifact is supplied",
                    }
                )
    write_csv(output / "controlled_protocol.csv", CONTROLLED_PROTOCOL_FIELDS, rows)
    return rows
