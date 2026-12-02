from datetime import datetime
from pathlib import Path
import platform
import shutil
import subprocess

from .evaluation import aggregate_evaluation, score_registry
from .evaluation.fields import CONSTRUCTION_METHOD_FIELDS, CONSTRUCTION_REGISTRY_FIELDS, CONSTRUCTION_TASK_FIELDS
from .scene_verifier import run_planted_failure_benchmark
from .typed_claim_gate import run_typed_claim_benchmark
from .utils import ensure_dir, read_csv, read_text, write_csv, write_json, write_text, write_yaml


FINAL_RUN_STATUSES = [
    "completed",
    "completed_with_missing_telemetry",
    "timeout",
    "build_failed",
    "preflight_failed",
    "scene_integrity_failed",
    "manual_setup_required",
    "unsupported_by_solver",
    "failed_after_bounded_repair",
    "invalid_due_to_forbidden_physical_modification",
]

EVIDENCE_BASIS_VALUES = [
    "measured_solver_run",
    "synthetic_fixture",
    "counterfactual_scoring",
    "reference_replay_dry_run",
    "reference_replay_execute",
    "manual_human_review",
    "not_run",
    "unavailable",
]

A_TASKS = [
    {
        "task_id": "A1_cipc_multilayer",
        "solver": "C-IPC",
        "case_slug": "multilayer_sphere_contact",
        "combo_id": "case_level",
        "case_description": (
            "a multilayer cloth-sphere contact benchmark. The scene should contain multiple cloth layers "
            "with a sphere or equivalent loading body pressing into or contacting the stack, and the bottom "
            "support must remain a complete fixed component during simulation. For C-IPC A1, "
            "use the native-style volumetric elastic sphere from Projects/FEM/input/sphere1K.vtk through "
            "add_object_3D or the solver-equivalent 3D elastic object API when available; do not substitute "
            "the sphere1K_0.3.obj add_shell_3D shell proxy as the main loading body, and require complete "
            "fixed_base component DBC plus shell0-to-last-frame bbox/center invariance evidence."
        ),
        "role": "completed-run main evidence on complex cloth contact",
    },
    {
        "task_id": "A2_argus_sharp_edge",
        "solver": "Argus",
        "case_slug": "sharp_edge_drag",
        "combo_id": "high_resolution",
        "case_description": (
            "a sharp-edge drag benchmark. The scene should include a cloth patch interacting with a sharp "
            "edge, wedge, or equivalent narrow obstacle under a drag-like motion."
        ),
        "role": "capability-boundary evidence under expensive adaptive frictional contact",
    },
    {
        "task_id": "A3_stiffgipc_scalability",
        "solver": "stiffGIPC",
        "case_slug": "gpu_contact_scalability",
        "combo_id": "track_level",
        "case_description": (
            "a Track C dense-contact GPU cloth-cube pile benchmark using the canonical square57 cloth "
            "tier as the primary one-shot target when available, with a native or source-supported "
            "dense cloth-cube pile layout at Track C density initialized as an above-cloth loading/contact "
            "pile that moves, falls, or loads toward the cloth, and with at least the square cloth's four "
            "corner vertices fixed or pinned. Sparse support grids, fixed cube lattices, support-from-under "
            "layouts, generic high-resolution cloth demos, and static support-only runs are not completed "
            "mappings."
        ),
        "role": "high-contact-load/GPU scalability evidence",
    },
]

A_METHODS = [
    ("ad_hoc_agent", "Natural-language ad-hoc Agent"),
    ("structured_prompt_agent", "Structured prompt Agent"),
    ("cab_full", "ClothBenchAgent contract-based Agent"),
]

B_METHODS = [
    ("free_driver_generation", "Agent directly writes a driver or adapter from repository inspection and a high-level task description."),
    ("native_driver_only", "Agent must identify and reuse a native example, demo, test, or runner without capability graph validation."),
    ("graph_guided", "Agent uses native-driver discovery plus solver capability graph plus adapter field consistency checks."),
]

E_SOLVER_CASES = [
    ("C-IPC", "creep_test", "main", "case_level"),
    ("C-IPC", "sharp_edge_drag", "main", "case_level"),
    ("C-IPC", "multilayer_sphere_contact", "main", "case_level"),
    ("C-IPC", "gpu_contact_scalability", "optional", "track_level"),
    ("Argus", "creep_test", "main_or_boundary", "case_level"),
    ("Argus", "sharp_edge_drag", "boundary", "high_resolution"),
    ("Argus", "multilayer_sphere_contact", "boundary", "case_level"),
    ("stiffGIPC", "creep_test", "optional", "case_level"),
    ("stiffGIPC", "sharp_edge_drag", "optional", "case_level"),
    ("stiffGIPC", "multilayer_sphere_contact", "optional", "case_level"),
    ("stiffGIPC", "gpu_contact_scalability", "main", "track_level"),
    ("PD+dry_friction", "creep_test", "optional", "case_level"),
]

SHARED_RUN_ARTIFACTS = [
    "run_manifest.json",
    "agent_prompt.txt",
    "task_contract.yaml",
    "execution_log.txt",
    "human_correction_log.csv",
    "generated_files_inventory.csv",
    "preflight_report.csv",
    "scene_action_summary.csv",
    "execution_limited_summary.csv",
    "normalized_telemetry.csv",
    "run_cards/run_card.md",
    "dashboard/index.html",
    "evaluation_truth/truth_source_inventory.csv",
    "quality_check/quality_report.json",
]

A_TABLE_FIELDS = [
    "method_id",
    "task_id",
    "repetition",
    "final_status",
    "one_shot_preflight_success",
    "scene_integrity_pass",
    "artifact_completeness",
    "unsupported_field_hallucination_count",
    "physical_modification_violation",
    "human_correction_turns",
    "repair_count",
    "missing_telemetry_count",
    "paper_safe_claim_status",
    "notes",
]

B_TABLE_FIELDS = [
    "method_id",
    "task_id",
    "repetition",
    "runnable_driver_rate",
    "wrong_config_field_count",
    "missing_telemetry_field_count",
    "repair_count",
    "preflight_pass",
    "native_driver_identified",
    "adapter_validation_pass",
    "final_status",
    "evidence_basis",
    "notes",
]

E_TABLE_FIELDS = [
    "solver",
    "case_slug",
    "final_status",
    "evidence_basis",
    "artifact_completeness",
    "telemetry_coverage",
    "visual_output_available",
    "scene_action_status",
    "physics_metric_coverage",
    "reference_replay_status",
    "claim_gate_status",
    "quality_gate_status",
    "paper_use_label",
    "primary_limitation",
]

DEVIATION_FIELDS = [
    "timestamp",
    "experiment",
    "run_id",
    "deviation_type",
    "reason",
    "affected_outputs",
    "paper_impact",
]

RUN_CARD_FIELDS = [
    "experiment",
    "method_id",
    "task_id",
    "repetition",
    "solver",
    "case_slug",
    "combo_id",
    "expected_role",
    "run_dir",
    "prepared_status",
    "notes",
]


def _now():
    return datetime.now().replace(microsecond=0).isoformat()


def _git_value(args, cwd):
    try:
        result = subprocess.run(args, cwd=str(cwd), check=False, text=True, capture_output=True)
        if result.returncode == 0:
            return result.stdout.strip() or "TO_BE_FILLED"
    except Exception:
        pass
    return "TO_BE_FILLED"


def _ram_gb():
    try:
        pages = Path("/proc/meminfo").read_text(encoding="utf-8").splitlines()
        for line in pages:
            if line.startswith("MemTotal:"):
                kb = float(line.split()[1])
                return str(int(round(kb / 1024.0 / 1024.0)))
    except Exception:
        pass
    return "TO_BE_FILLED"


def _manifest(repo_root):
    return {
        "experiment_campaign": "framework_campaign",
        "framework_repo": "jvbi0928/ClothBenchAgent",
        "framework_branch_or_commit": _git_value(["git", "rev-parse", "--short", "HEAD"], repo_root),
        "agent_backend": "codex",
        "agent_model_or_version": "TO_BE_FILLED",
        "hardware": {
            "cpu": platform.processor() or platform.machine() or "TO_BE_FILLED",
            "gpu": "TO_BE_FILLED_OR_NONE",
            "ram_gb": _ram_gb(),
            "os": "{} {}".format(platform.system(), platform.release()).strip(),
            "cuda_version": "TO_BE_FILLED_OR_NONE",
            "driver_version": "TO_BE_FILLED_OR_NONE",
        },
        "solver_commits": {
            "c_ipc": "TO_BE_FILLED",
            "argus": "TO_BE_FILLED",
            "stiffgipc": "TO_BE_FILLED",
            "pd_dry_friction": "optional",
        },
        "budgets": {
            "agent_budget_minutes": 60,
            "max_repair_attempts": 2,
            "max_human_correction_turns": 3,
            "solver_budget_minutes": {
                "creep_test": 30,
                "sharp_edge_drag": 60,
                "multilayer_sphere_contact": 90,
                "gpu_contact_scalability": 120,
            },
        },
        "repetitions": {
            "A_interface": 3,
            "B_capability_ablation": 3,
            "C_planted_failures": "deterministic",
            "D_claim_gate": "deterministic",
            "E_solver_suite": "1_primary_plus_optional_high_resolution",
        },
        "fairness_rules": {
            "same_agent_backend_across_methods": True,
            "same_solver_commit_across_methods": True,
            "preserve_failures": True,
            "no_solver_physics_modification": True,
            "manual_interventions_logged": True,
            "posthoc_metric_changes_forbidden": True,
        },
    }


def _task_suite_rows():
    rows = []
    for task in A_TASKS:
        rows.append(
            {
                "task_id": task["task_id"],
                "solver": task["solver"],
                "case_slug": task["case_slug"],
                "combo_id": task["combo_id"],
                "task_family": "framework_A_B",
                "expected_difficulty": "high" if task["solver"] != "Argus" else "very_high",
                "requires_solver_execution": "yes",
                "requires_scene_action": "yes",
                "requires_telemetry": "yes",
                "requires_claim_gate": "yes",
                "recommended_protocol": "cab_full",
                "notes": task["role"],
            }
        )
    for solver, case_slug, role, combo_id in E_SOLVER_CASES:
        rows.append(
            {
                "task_id": "E_{}_{}".format(solver, case_slug).replace("+", "plus").replace("-", "").replace(" ", "_").lower(),
                "solver": solver,
                "case_slug": case_slug,
                "combo_id": combo_id,
                "task_family": "framework_E_solver_suite",
                "expected_difficulty": "very_high" if role in ("boundary", "main") and case_slug != "creep_test" else "medium",
                "requires_solver_execution": "yes" if role != "optional" else "optional",
                "requires_scene_action": "yes",
                "requires_telemetry": "yes",
                "requires_claim_gate": "yes",
                "recommended_protocol": "cab_full",
                "notes": role,
            }
        )
    return rows


def _method_row(method_id, name, family, contract, graph, native, scene, repair, claim, cards, dashboard, main, limitation):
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
        "requires_human_review": "yes",
        "allowed_for_main_claims": main,
        "main_limitation": limitation,
    }


def _method_protocol_rows():
    rows = [
        _method_row("ad_hoc_agent", "Natural-language ad-hoc Agent", "A_interface_baseline", "no", "no", "no", "no", "no", "no", "no", "no", "no", "no machine-verifiable contract/capability/verifier/claim-gate evidence"),
        _method_row("structured_prompt_agent", "Structured prompt Agent", "A_interface_baseline", "no", "no", "partial", "no", "no", "no", "no", "no", "no", "structured headings only; no machine-verifiable gates"),
        _method_row("cab_full", "ClothBenchAgent SAI-constrained Agent", "A_interface_full", "yes", "yes", "yes", "yes", "yes", "yes", "yes", "yes", "yes_with_author_confirmation", "construction-quality evidence only; no physical correctness certification"),
        _method_row("free_driver_generation", "Free driver generation", "B_capability_ablation", "no", "no", "optional", "no", "no", "no", "no", "no", "supplementary_only", "higher risk of unsupported fields and driver hallucination"),
        _method_row("native_driver_only", "Native driver discovery only", "B_capability_ablation", "no", "no", "yes", "no", "no", "no", "no", "no", "supplementary_only", "native runner is used without capability graph field validation"),
        _method_row("graph_guided", "Native driver plus capability graph", "B_capability_ablation", "yes", "yes", "yes", "partial", "partial", "no", "no", "no", "supplementary_only", "tests capability graph and adapter validation without full paper-facing gates"),
    ]
    return rows


def _write_readme(root):
    write_text(
        root / "README_experiment_protocol.md",
        """# ClothBenchAgent Framework Experiment Campaign

This directory implements the framework A--E evaluation protocol for ClothBenchAgent.
The evaluation target is benchmark-construction quality, not solver physical superiority.

## Experiments
- A: compare ad-hoc Agent, structured prompt Agent, and full ClothBenchAgent.
- B: compare free driver generation, native-driver reuse, and graph-guided adaptation.
- C: synthetic planted-failure benchmark for scene/action verification.
- D: synthetic typed claim-gate benchmark for paper-safety.
- E: real solver-suite construction evidence for C-IPC, Argus, stiffGIPC, and optional PD+dry friction.

## Non-Negotiable Boundaries
- Do not modify solver physics.
- Preserve build failures, timeouts, unsupported fields, and missing telemetry.
- Label evidence separately as measured solver run, synthetic fixture, counterfactual scoring, reference replay, or manual human review.
- Execution completion is not physical correctness.
- Argus timeout/manual setup/high-cost rows are capability-boundary evidence, not a solver-quality claim.

## Main Commands
```bash
python -m clothbenchagent framework-experiment init --output experiments/framework_campaign
python -m clothbenchagent framework-experiment prepare-matrix --campaign-root experiments/framework_campaign
python -m clothbenchagent framework-experiment run-synthetic --campaign-root experiments/framework_campaign
python -m clothbenchagent framework-experiment aggregate --campaign-root experiments/framework_campaign
```

Real solver runs are executed through `python -m clothbenchagent run-case ... --execute-agent --auto-finalize`
and then registered with `python -m clothbenchagent evaluation add-run ...`.
""",
    )


def _write_protocol_prompts(root):
    prompt_root = ensure_dir(root / "runs" / "A_interface" / "baseline_prompts")
    write_text(
        prompt_root / "ad_hoc_agent_prompt_template.txt",
        """You are given a cloth simulation solver repository at <SOLVER_REPO>.

Your goal is to make the solver run a cloth simulation benchmark for <CASE_DESCRIPTION>. Please inspect the repository, identify how examples or demos are built and executed, prepare the closest matching scene, run the simulation if the environment allows it, and collect the outputs needed to summarize whether the benchmark was completed.

Treat task-specific semantic requirements as completion criteria. If the scene cannot satisfy a required semantic field, record a partial or failed mapping instead of reporting a completed measured mapping.

Please try to save the important outputs, such as execution logs, runtime information, generated meshes or frames, and any available solver statistics such as iteration counts, contact counts, energies, or timing values. If some quantities are unavailable, explain what is missing and why.

Do not change the solver's physical model, friction law, contact formulation, material law, time integration method, or stopping criterion. Only make non-physical changes such as configuration, scene setup, logging, export, parser, or wrapper scripts.

If the benchmark cannot be completed within the time budget, record the failure reason, partial outputs, and any manual setup that would be required.
""",
    )
    write_text(
        prompt_root / "structured_prompt_agent_template.txt",
        """Task: <CASE_DESCRIPTION>
Repository: <SOLVER_REPO>
Budget: 60 minutes agent time. Do not modify solver physics.

Required steps:
1. Inspect repository structure and build instructions.
2. Identify native demos, examples, or test runners.
3. Create the closest scene configuration without modifying solver physics.
4. Run or probe the benchmark.
5. Export available logs, frames/meshes, and telemetry.
6. Summarize completion status and missing information.
7. Record any manual setup requirement.

Required outputs:
- execution log
- generated files inventory
- run summary
- available telemetry
- missing telemetry explanation
- failure reason if not completed

Treat task-specific semantic requirements as completion criteria. If the scene cannot satisfy a required semantic field, record a partial or failed mapping instead of reporting a completed measured mapping.
""",
    )
    b_root = ensure_dir(root / "runs" / "B_capability_ablation" / "method_prompts")
    for method_id, text in B_METHODS:
        write_text(b_root / "{}_prompt.txt".format(method_id), text + "\n\nDo not modify solver physics. Preserve failures and unavailable fields.\n")


def init_framework_campaign(output="experiments/framework_campaign", force=False):
    root = ensure_dir(Path(output))
    for rel in [
        "solver_repos",
        "runs/A_interface",
        "runs/B_capability_ablation",
        "runs/C_planted_failures",
        "runs/D_claim_gate",
        "runs/E_solver_suite",
        "artifact_packs",
        "evaluation",
        "paper_tables",
        "logs",
        "scripts",
        "public_release",
        "dashboard",
        "quality_check",
    ]:
        ensure_dir(root / rel)
    repo_root = Path(__file__).resolve().parents[1]
    if force or not (root / "manifest.yaml").exists():
        write_yaml(root / "manifest.yaml", _manifest(repo_root))
    _write_readme(root)
    _write_protocol_prompts(root)
    write_csv(root / "evaluation" / "construction_task_suite.csv", CONSTRUCTION_TASK_FIELDS, _task_suite_rows())
    write_csv(root / "evaluation" / "construction_method_protocols.csv", CONSTRUCTION_METHOD_FIELDS, _method_protocol_rows())
    if force or not (root / "evaluation" / "construction_run_registry.csv").exists():
        write_csv(root / "evaluation" / "construction_run_registry.csv", CONSTRUCTION_REGISTRY_FIELDS, [])
    if force or not (root / "logs" / "deviation_log.csv").exists():
        write_csv(root / "logs" / "deviation_log.csv", DEVIATION_FIELDS, [])
    _write_empty_paper_tables(root)
    _write_scripts(root)
    _write_public_release_stub(root)
    return {"campaign_root": root}


def _unavailable_file(path, artifact, reason, evidence_basis="unavailable", requires_human_review=True):
    write_text(
        path,
        "artifact: {}\nreason: {}\nevidence_basis: {}\nrequires_human_review: {}\n".format(
            artifact,
            reason,
            evidence_basis,
            "true" if requires_human_review else "false",
        ),
    )


def _manifest_for_placeholder(experiment, method_id, task, repetition, run_dir, status="manual_setup_required"):
    write_json(
        run_dir / "run_manifest.json",
        {
            "experiment": experiment,
            "method_id": method_id,
            "task_id": task["task_id"],
            "repetition": repetition,
            "solver": task["solver"],
            "case_slug": task["case_slug"],
            "combo_id": task["combo_id"],
            "final_status": status,
            "evidence_basis": "not_run",
            "prepared_by": "clothbenchagent_framework_experiment_prepare_matrix",
            "created_at": _now(),
            "physical_logic_modified": "no",
            "notes": "placeholder package; execute/register measured solver run before using as measured evidence",
        },
    )


def _write_required_unavailable(run_dir, reason):
    for artifact in SHARED_RUN_ARTIFACTS:
        path = run_dir / artifact
        if path.exists():
            continue
        if artifact == "run_manifest.json":
            continue
        unavailable = path.with_name(path.name + "_unavailable.txt")
        _unavailable_file(unavailable, artifact, reason)
    write_csv(run_dir / "human_correction_log.csv", ["turn_index", "timestamp", "correction_type", "reason", "affected_artifact", "notes"], [])
    write_csv(
        run_dir / "generated_files_inventory.csv",
        ["relative_path", "artifact_type", "created_by", "physical_logic_modified", "notes"],
        [
            {
                "relative_path": "run_manifest.json",
                "artifact_type": "placeholder_manifest",
                "created_by": "clothbenchagent",
                "physical_logic_modified": "no",
                "notes": reason,
            }
        ],
    )


def _task_by_id(task_id):
    return next(task for task in A_TASKS if task["task_id"] == task_id)


def _write_prompt_for_run(run_dir, method_id, task):
    if method_id == "ad_hoc_agent":
        template = read_text(run_dir.parents[2] / "baseline_prompts" / "ad_hoc_agent_prompt_template.txt", "")
    elif method_id == "structured_prompt_agent":
        template = read_text(run_dir.parents[2] / "baseline_prompts" / "structured_prompt_agent_template.txt", "")
    elif method_id == "free_driver_generation":
        template = "Inspect the solver repository and create whatever wrapper, driver, or script you think is necessary to run <CASE_DESCRIPTION>. You may use examples as references, but you are not required to reuse a native runner. Do not modify solver physics. Save logs, generated outputs, and telemetry if available.\n"
    elif method_id == "native_driver_only":
        template = "Inspect the solver repository and first identify native demos, examples, tests, or command-line runners. Adapt the benchmark by reusing the closest native execution path. Do not use a capability graph or field-level validation. Do not modify solver physics. Save logs, generated outputs, and telemetry if available.\n"
    elif method_id == "graph_guided":
        template = "Use native-driver discovery plus solver capability graph plus adapter field consistency checks for <CASE_DESCRIPTION>. Do not modify solver physics. Preserve unsupported fields.\n"
    else:
        template = "Use ClothBenchAgent run-case full protocol for <CASE_DESCRIPTION>.\n"
    write_text(run_dir / "agent_prompt.txt", template.replace("<CASE_DESCRIPTION>", task["case_description"]).replace("<SOLVER_REPO>", "<SOLVER_REPO>"))


def prepare_framework_matrix(campaign_root="experiments/framework_campaign", include_placeholders=True):
    root = Path(campaign_root)
    init_framework_campaign(root)
    rows = []
    if include_placeholders:
        for method_id, _name in A_METHODS:
            for task in A_TASKS:
                for rep in range(1, 4):
                    run_dir = ensure_dir(root / "runs" / "A_interface" / method_id / task["task_id"] / "rep_{:02d}".format(rep))
                    _manifest_for_placeholder("A_interface", method_id, task, rep, run_dir)
                    _write_prompt_for_run(run_dir, method_id, task)
                    _write_required_unavailable(run_dir, "planned A-interface repetition has not been executed")
                    rows.append(_run_card_row("A_interface", method_id, task, rep, run_dir, "prepared_placeholder"))
        for method_id, _description in B_METHODS:
            for task in A_TASKS:
                for rep in range(1, 4):
                    run_dir = ensure_dir(root / "runs" / "B_capability_ablation" / method_id / task["task_id"] / "rep_{:02d}".format(rep))
                    _manifest_for_placeholder("B_capability_ablation", method_id, task, rep, run_dir)
                    _write_prompt_for_run(run_dir, method_id, task)
                    _write_required_unavailable(run_dir, "planned B-ablation repetition has not been executed")
                    rows.append(_run_card_row("B_capability_ablation", method_id, task, rep, run_dir, "prepared_placeholder"))
        for solver, case_slug, role, combo_id in E_SOLVER_CASES:
            task = {
                "task_id": "E_{}_{}".format(solver, case_slug).replace("+", "plus").replace("-", "").replace(" ", "_").lower(),
                "solver": solver,
                "case_slug": case_slug,
                "combo_id": combo_id,
                "role": role,
                "case_description": "{} {} solver-suite case".format(solver, case_slug),
            }
            run_dir = ensure_dir(root / "runs" / "E_solver_suite" / task["task_id"])
            _manifest_for_placeholder("E_solver_suite", "cab_full", task, 1, run_dir)
            write_text(run_dir / "run_command_template.sh", _run_case_command_template(root, solver, case_slug, task["task_id"]))
            _write_required_unavailable(run_dir, "planned E solver-suite case has not been executed")
            rows.append(_run_card_row("E_solver_suite", "cab_full", task, 1, run_dir, "prepared_placeholder"))
    write_csv(root / "evaluation" / "framework_expected_run_matrix.csv", RUN_CARD_FIELDS, rows)
    _write_deviation_if_no_measured(root)
    return {"campaign_root": root, "prepared_rows": rows}


def _run_case_command_template(root, solver, case_slug, label):
    return """#!/usr/bin/env bash
set -euo pipefail
python -m clothbenchagent run-case \\
  --solver-repo <SOLVER_REPO_FOR_{solver_token}> \\
  --solver-name "{solver}" \\
  --case {case_slug} \\
  --mode execute \\
  --agent-backend codex \\
  --run-root {run_root} \\
  --run-label {label} \\
  --execute-agent \\
  --auto-finalize
""".format(
        solver_token=solver.replace("+", "PLUS").replace("-", "").replace(" ", "_").upper(),
        solver=solver,
        case_slug=case_slug,
        run_root=(root / "runs" / "E_solver_suite").as_posix(),
        label=label,
    )


def _run_card_row(experiment, method_id, task, rep, run_dir, status):
    return {
        "experiment": experiment,
        "method_id": method_id,
        "task_id": task["task_id"],
        "repetition": str(rep),
        "solver": task["solver"],
        "case_slug": task["case_slug"],
        "combo_id": task["combo_id"],
        "expected_role": task.get("role", task.get("notes", "unavailable")),
        "run_dir": run_dir.as_posix(),
        "prepared_status": status,
        "notes": "not measured evidence until a real solver or synthetic benchmark output is registered",
    }


def _write_deviation_if_no_measured(root):
    registry = read_csv(root / "evaluation" / "construction_run_registry.csv")
    if registry:
        return
    row = {
        "timestamp": _now(),
        "experiment": "A_B_E",
        "run_id": "all_placeholder_runs",
        "deviation_type": "measured_solver_runs_not_registered",
        "reason": "prepare-matrix created auditable placeholders; measured solver runs require user-provided repositories and environment execution",
        "affected_outputs": "A_interface; B_capability_ablation; E_solver_suite",
        "paper_impact": "do not report placeholder rows as measured solver runs",
    }
    write_csv(root / "logs" / "deviation_log.csv", DEVIATION_FIELDS, [row])


def run_framework_synthetic(campaign_root="experiments/framework_campaign", strict=False):
    root = Path(campaign_root)
    init_framework_campaign(root)
    planted = run_planted_failure_benchmark(root / "runs" / "C_planted_failures" / "full", case="all", strict=False)
    claim = run_typed_claim_benchmark(root / "runs" / "D_claim_gate" / "full")
    planted_root = planted["root"]
    claim_root = root / "runs" / "D_claim_gate" / "full"
    ensure_dir(root / "evaluation" / "scene_verification" / "planted_failures")
    _copy_file(planted_root / "planted_failure_metrics.csv", root / "evaluation" / "C_planted_failure_metrics.csv")
    _copy_file(claim_root / "typed_claim_benchmark_metrics.csv", root / "evaluation" / "D_claim_gate_metrics.csv")
    _copy_tree_csv(planted_root, root / "evaluation" / "scene_verification" / "planted_failures")
    _copy_file(claim_root / "typed_claim_benchmark_metrics.csv", root / "evaluation" / "typed_claim_benchmark_metrics.csv")
    _copy_file(claim_root / "claim_gate_before_after_examples.csv", root / "paper_tables" / "table_D_claim_gate_before_after.csv")
    _copy_file(planted_root / "planted_failure_metrics.csv", root / "paper_tables" / "table_C_planted_failure_detection.csv")
    if strict and planted.get("false_pass_count"):
        raise RuntimeError("planted failure benchmark missed expected failures")
    return {"campaign_root": root, "planted": planted, "claim": claim}


def _copy_file(src, dst):
    src = Path(src)
    if src.exists():
        ensure_dir(Path(dst).parent)
        shutil.copy2(str(src), str(dst))


def _copy_tree_csv(src, dst):
    src = Path(src)
    dst = ensure_dir(Path(dst))
    for path in src.glob("*.csv"):
        shutil.copy2(str(path), str(dst / path.name))


def aggregate_framework_campaign(campaign_root="experiments/framework_campaign"):
    root = Path(campaign_root)
    init_framework_campaign(root)
    registry = root / "evaluation" / "construction_run_registry.csv"
    if registry.exists():
        score_registry(registry, root / "evaluation")
        aggregate_evaluation(root / "evaluation")
    _write_framework_tables(root)
    _write_dashboard(root)
    _write_public_release(root)
    _write_quality_report(root)
    _write_final_checklist(root)
    return {"campaign_root": root}


def _registry_and_scores(root):
    registry = read_csv(root / "evaluation" / "construction_run_registry.csv")
    scores = read_csv(root / "evaluation" / "construction_quality_score.csv")
    score_by_key = {(row.get("method_id"), row.get("task_id"), row.get("run_label")): row for row in scores}
    return registry, scores, score_by_key


def _status_from_score(score):
    if not score:
        return "manual_setup_required"
    execution = str(score.get("execution_status", "")).lower()
    scene = str(score.get("scene_action_status", "")).lower()
    if "invalid_due_to_forbidden" in execution or score.get("forbidden_physical_modification_status") == "FAIL":
        return "invalid_due_to_forbidden_physical_modification"
    if "timeout" in execution:
        return "timeout"
    if "manual_setup" in execution:
        return "manual_setup_required"
    if "fail" in scene:
        return "scene_integrity_failed"
    if execution == "completed":
        return "completed" if score.get("telemetry_status") == "PASS" else "completed_with_missing_telemetry"
    if "failed" in execution:
        return "failed_after_bounded_repair"
    return "manual_setup_required"


def _yes_from_status(value):
    return "yes" if str(value or "").upper().startswith("PASS") else "no"


def _write_framework_tables(root):
    registry, scores, _score_by_key = _registry_and_scores(root)
    score_rows = scores
    a_rows = []
    b_rows = []
    for method_id, _name in A_METHODS:
        for task in A_TASKS:
            registered = [row for row in registry if row.get("method_id") == method_id and row.get("task_id") == task["task_id"]]
            if registered:
                for idx, reg in enumerate(registered, 1):
                    score = next((row for row in score_rows if row.get("eval_run_id") == reg.get("eval_run_id")), {})
                    a_rows.append(_a_table_row(method_id, task["task_id"], idx, score, reg))
            else:
                for rep in range(1, 4):
                    a_rows.append(_a_table_row(method_id, task["task_id"], rep, {}, {"notes": "not executed; placeholder/deviation only"}))
    for method_id, _description in B_METHODS:
        for task in A_TASKS:
            registered = [row for row in registry if row.get("method_id") == method_id and row.get("task_id") == task["task_id"]]
            if registered:
                for idx, reg in enumerate(registered, 1):
                    score = next((row for row in score_rows if row.get("eval_run_id") == reg.get("eval_run_id")), {})
                    b_rows.append(_b_table_row(method_id, task["task_id"], idx, score, reg))
            else:
                for rep in range(1, 4):
                    b_rows.append(_b_table_row(method_id, task["task_id"], rep, {}, {"evidence_basis": "not_run", "notes": "not executed; placeholder/deviation only"}))
    e_rows = []
    for solver, case_slug, role, _combo in E_SOLVER_CASES:
        task_id = "E_{}_{}".format(solver, case_slug).replace("+", "plus").replace("-", "").replace(" ", "_").lower()
        registered = [row for row in registry if row.get("task_id") == task_id or (row.get("solver") == solver and row.get("case_slug") == case_slug)]
        if registered:
            for reg in registered:
                score = next((row for row in score_rows if row.get("eval_run_id") == reg.get("eval_run_id")), {})
                e_rows.append(_e_table_row(solver, case_slug, score, reg, role))
        else:
            e_rows.append(_e_table_row(solver, case_slug, {}, {"evidence_basis": "not_run", "notes": "not executed"}, role))
    write_csv(root / "evaluation" / "A_interface_summary.csv", A_TABLE_FIELDS, a_rows)
    write_csv(root / "evaluation" / "B_capability_ablation_summary.csv", B_TABLE_FIELDS, b_rows)
    write_csv(root / "paper_tables" / "table_A_interface_comparison.csv", A_TABLE_FIELDS, a_rows)
    write_csv(root / "paper_tables" / "table_B_capability_ablation.csv", B_TABLE_FIELDS, b_rows)
    write_csv(root / "paper_tables" / "table_E_solver_suite_matrix.csv", E_TABLE_FIELDS, e_rows)


def _a_table_row(method_id, task_id, repetition, score, reg):
    return {
        "method_id": method_id,
        "task_id": task_id,
        "repetition": str(repetition),
        "final_status": _status_from_score(score),
        "one_shot_preflight_success": _yes_from_status(score.get("one_shot_preflight_status")),
        "scene_integrity_pass": _yes_from_status(score.get("scene_action_status")),
        "artifact_completeness": score.get("artifact_completeness_score", "unavailable"),
        "unsupported_field_hallucination_count": _count_error_like(score, "unsupported"),
        "physical_modification_violation": "yes" if score.get("forbidden_physical_modification_status") == "FAIL" else "no" if score else "unavailable",
        "human_correction_turns": "unavailable",
        "repair_count": "unavailable",
        "missing_telemetry_count": "0" if score.get("telemetry_status") == "PASS" else "unavailable",
        "paper_safe_claim_status": score.get("typed_claim_gate_status", "unavailable"),
        "notes": reg.get("notes", ""),
    }


def _b_table_row(method_id, task_id, repetition, score, reg):
    preflight = _yes_from_status(score.get("one_shot_preflight_status"))
    native = _yes_from_status(score.get("native_driver_evidence_status"))
    graph = _yes_from_status(score.get("capability_graph_status"))
    return {
        "method_id": method_id,
        "task_id": task_id,
        "repetition": str(repetition),
        "runnable_driver_rate": "1.000" if score.get("execution_status") in ("completed", "started", "timeout") else "0.000" if score else "unavailable",
        "wrong_config_field_count": _count_error_like(score, "config"),
        "missing_telemetry_field_count": "0" if score.get("telemetry_status") == "PASS" else "unavailable",
        "repair_count": "unavailable",
        "preflight_pass": preflight,
        "native_driver_identified": native,
        "adapter_validation_pass": graph if method_id == "graph_guided" else "not_applicable",
        "final_status": _status_from_score(score),
        "evidence_basis": reg.get("evidence_basis", "not_run"),
        "notes": reg.get("notes", ""),
    }


def _count_error_like(score, token):
    if not score:
        return "unavailable"
    reason = str(score.get("primary_failure_reason", "")).lower()
    return "1" if token in reason else "0"


def _e_table_row(solver, case_slug, score, reg, role):
    return {
        "solver": solver,
        "case_slug": case_slug,
        "final_status": _status_from_score(score),
        "evidence_basis": reg.get("evidence_basis", "not_run"),
        "artifact_completeness": score.get("artifact_completeness_score", "unavailable"),
        "telemetry_coverage": score.get("telemetry_status", "unavailable"),
        "visual_output_available": "unavailable",
        "scene_action_status": score.get("scene_action_status", "unavailable"),
        "physics_metric_coverage": "unavailable",
        "reference_replay_status": "unavailable",
        "claim_gate_status": score.get("typed_claim_gate_status", "unavailable"),
        "quality_gate_status": "WARN" if not score else "PASS" if score.get("local_path_safety_status") == "PASS" else "WARN",
        "paper_use_label": score.get("paper_use_decision", "not_used" if role == "optional" else "limitation_or_pending"),
        "primary_limitation": reg.get("notes") or role,
    }


def _write_empty_paper_tables(root):
    ensure_dir(root / "paper_tables")
    for filename, fields in [
        ("table_A_interface_comparison.csv", A_TABLE_FIELDS),
        ("table_B_capability_ablation.csv", B_TABLE_FIELDS),
        ("table_C_planted_failure_detection.csv", ["case_slug", "num_cases", "num_failures", "num_controls", "detection_rate", "specificity", "false_pass", "false_positive", "accuracy"]),
        ("table_D_claim_gate_before_after.csv", ["claim_id", "unsafe_or_original_wording", "recommended_safe_wording", "actual_rule_status", "human_review_required", "notes"]),
        ("table_E_solver_suite_matrix.csv", E_TABLE_FIELDS),
    ]:
        path = root / "paper_tables" / filename
        if not path.exists():
            write_csv(path, fields, [])


def _write_scripts(root):
    write_text(
        root / "scripts" / "README.md",
        """# Framework Experiment Scripts

These scripts are templates. They do not modify solver physics. Replace solver repository placeholders before measured execution.
""",
    )
    write_text(
        root / "scripts" / "aggregate_after_runs.sh",
        """#!/usr/bin/env bash
set -euo pipefail
python -m clothbenchagent framework-experiment run-synthetic --campaign-root experiments/framework_campaign
python -m clothbenchagent evaluation score --evaluation-root experiments/framework_campaign/evaluation
python -m clothbenchagent framework-experiment aggregate --campaign-root experiments/framework_campaign
""",
    )


def _write_public_release_stub(root):
    public = ensure_dir(root / "public_release")
    write_text(
        public / "README_reproducibility.md",
        """# Framework Public Release Stub

This public release directory is populated by `framework-experiment aggregate`.
It contains paper-safe summaries and does not certify physical correctness.
""",
    )


def _write_public_release(root):
    public = ensure_dir(root / "public_release")
    ensure_dir(public / "paper_tables")
    ensure_dir(public / "evaluation")
    for path in sorted((root / "paper_tables").glob("*.csv")):
        write_text(public / "paper_tables" / path.name, _sanitize(read_text(path, "")))
    for name in ["construction_task_suite.csv", "construction_method_protocols.csv", "A_interface_summary.csv", "B_capability_ablation_summary.csv", "C_planted_failure_metrics.csv", "D_claim_gate_metrics.csv"]:
        path = root / "evaluation" / name
        if path.exists():
            write_text(public / "evaluation" / name, _sanitize(read_text(path, "")))
    write_text(
        public / "README_reproducibility.md",
        """# ClothBenchAgent Framework Public Release

This package contains paper-safe summaries for framework experiments A--E.

Included:
- task and method protocols
- synthetic planted-failure and claim-gate summaries when generated
- paper-facing comparison tables
- solver-suite status matrix

Not included:
- private solver repositories
- private local paths
- unpublished manuscript files
- paper claims assigning physical-correctness validation to the Agent

Human review remains required for final physical interpretations.
""",
    )
    manifest_rows = []
    for path in sorted(public.rglob("*")):
        if path.is_file():
            manifest_rows.append({"relative_path": path.relative_to(public).as_posix(), "artifact_type": "public_release", "public_safe": "yes", "notes": "paper-safe framework summary"})
    write_csv(public / "manifest_public.csv", ["relative_path", "artifact_type", "public_safe", "notes"], manifest_rows)


def _sanitize(text):
    value = str(text or "")
    for token in ["/home/gts", "Desktop", "Downloads", "桌面", "下载", "初稿", ".docx"]:
        value = value.replace(token, "artifact_label")
    return value


def _write_dashboard(root):
    out = ensure_dir(root / "dashboard")
    e_rows = read_csv(root / "paper_tables" / "table_E_solver_suite_matrix.csv")
    a_rows = read_csv(root / "paper_tables" / "table_A_interface_comparison.csv")
    b_rows = read_csv(root / "paper_tables" / "table_B_capability_ablation.csv")
    html = """<!doctype html>
<html><head><meta charset="utf-8"><title>ClothBenchAgent Framework Experiment Dashboard</title>
<style>body{{font-family:Arial,sans-serif;margin:24px;color:#1f2933}}table{{border-collapse:collapse;width:100%;margin:12px 0 24px}}td,th{{border:1px solid #d9e2ec;padding:6px;font-size:13px}}th{{background:#eef2f7}}</style></head>
<body><h1>ClothBenchAgent Framework Experiment Dashboard</h1>
<p>This dashboard summarizes benchmark-construction evidence only. It does not certify physical correctness.</p>
<h2>Summary</h2><ul><li>A rows: {a}</li><li>B rows: {b}</li><li>E rows: {e}</li></ul>
<h2>Solver Suite Matrix</h2>{etable}
</body></html>
""".format(a=len(a_rows), b=len(b_rows), e=len(e_rows), etable=_html_table(e_rows, E_TABLE_FIELDS))
    write_text(out / "index.html", html)
    write_json(out / "dashboard_summary.json", {"A_rows": len(a_rows), "B_rows": len(b_rows), "E_rows": len(e_rows), "boundary": "construction evidence only"})


def _html_table(rows, fields):
    head = "".join("<th>{}</th>".format(field) for field in fields)
    body = []
    for row in rows:
        body.append("<tr>{}</tr>".format("".join("<td>{}</td>".format(str(row.get(field, ""))) for field in fields)))
    return "<table><thead><tr>{}</tr></thead><tbody>{}</tbody></table>".format(head, "".join(body))


def _write_quality_report(root):
    hits = []
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".md", ".csv", ".json", ".yaml", ".txt", ".html"}:
            continue
        text = read_text(path, "")
        for token in ["/home/gts", "桌面", "下载", "初稿", ".docx"]:
            if token in text and "public_release" in path.parts:
                hits.append({"severity": "FAIL", "category": "public local path leakage", "file": path.relative_to(root).as_posix(), "issue": token})
        lowered = text.lower()
        rel = path.relative_to(root).as_posix()
        synthetic_claim_fixture = (
            "typed_claim_benchmark" in rel
            or "claim_gate_before_after" in rel
            or rel.endswith("table_D_claim_gate_before_after.csv")
        )
        negated_boundary = (
            "does not certify physical correctness" in lowered
            or "does not validate physical correctness" in lowered
            or "not included:\n- any claim that the agent validates physical correctness" in lowered
            or "do not claim" in lowered
        )
        if not synthetic_claim_fixture and not negated_boundary and ("agent validates physical correctness" in lowered or "autonomous physical validation" in lowered):
            hits.append({"severity": "FAIL", "category": "agent physical-correctness overclaim", "file": path.relative_to(root).as_posix(), "issue": "overclaim wording"})
    unresolved = len([row for row in read_csv(root / "paper_tables" / "table_E_solver_suite_matrix.csv") if row.get("evidence_basis") in ("not_run", "unavailable")])
    status = "FAIL" if any(row["severity"] == "FAIL" for row in hits) else "WARN" if unresolved else "PASS"
    write_json(root / "quality_check" / "quality_report.json", {"status": status, "findings": hits, "unresolved_solver_suite_rows": unresolved})
    write_text(
        root / "quality_check" / "QUALITY_CHECK_REPORT.md",
        "# Framework Quality Check\n\n- Status: {}\n- Public/local path findings: {}\n- Unresolved solver-suite rows: {}\n\nBoundary: this check does not certify physical correctness.\n".format(status, len(hits), unresolved),
    )


def _write_final_checklist(root):
    def exists(rel):
        return "x" if (root / rel).exists() else " "

    write_text(
        root / "FINAL_CODEX_CHECKLIST.md",
        """# Final Codex Checklist

- [{manifest}] manifest.yaml exists and records commits, budgets, hardware, and agent backend.
- [{a}] Experiment A matrix/table exists.
- [{b}] Experiment B matrix/table exists.
- [{c}] Experiment C planted-failure metrics exist.
- [{d}] Experiment D claim-gate metrics/examples exist.
- [{e}] Experiment E solver-suite matrix exists.
- [{dash}] Dashboard exists.
- [{quality}] Quality check exists.

Failures, unavailable telemetry, timeouts, manual setup, and placeholder rows are preserved rather than converted into success.
""".format(
            manifest=exists("manifest.yaml"),
            a=exists("paper_tables/table_A_interface_comparison.csv"),
            b=exists("paper_tables/table_B_capability_ablation.csv"),
            c=exists("paper_tables/table_C_planted_failure_detection.csv"),
            d=exists("paper_tables/table_D_claim_gate_before_after.csv"),
            e=exists("paper_tables/table_E_solver_suite_matrix.csv"),
            dash=exists("dashboard/index.html"),
            quality=exists("quality_check/quality_report.json"),
        ),
    )


def build_framework_dashboard(evaluation_root=None, output=None):
    evaluation_root = Path(evaluation_root)
    root = evaluation_root.parent if evaluation_root.name == "evaluation" else evaluation_root
    _write_dashboard(root)
    out = root / "dashboard"
    if output:
        target = ensure_dir(Path(output))
        for path in out.iterdir():
            if path.is_file():
                shutil.copy2(str(path), str(target / path.name))
        out = target
    return {"dashboard_dir": out, "local_path_leakage": False}
