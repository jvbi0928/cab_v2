from datetime import datetime
import os
from pathlib import Path
import shutil

from .templates import FORBIDDEN_PHYSICAL_MODIFICATIONS
from .utils import ensure_dir, read_json, write_csv, write_json, write_text, write_yaml


EXPECTED_ARTIFACT_FIELDS = [
    "phase",
    "artifact",
    "required",
    "expected_location",
    "notes",
]


def _case_dir(workspace, case_slug):
    case_dir = workspace / "cases" / case_slug
    if not case_dir.exists():
        raise FileNotFoundError("case not found: {}".format(case_slug))
    return case_dir


def _read_canonical_scene(path):
    if not path:
        return "unavailable"
    scene_path = Path(path).resolve()
    if not scene_path.exists():
        raise FileNotFoundError("canonical scene spec not found: {}".format(scene_path))
    return str(scene_path)


def _run_label(case_slug, requested):
    if requested:
        return requested
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return "{}_{}".format(stamp, case_slug)


def _execution_policy(mode, evidence_protocol=None):
    if mode == "plan":
        return {
            "allow_build": "no",
            "allow_solver_execution": "no",
            "agent_instruction": "inspect repository and create a plan only; do not build or run solver",
        }
    if mode == "dry-run":
        return {
            "allow_build": "yes if README/build files require it",
            "allow_solver_execution": "dry-run or command construction only",
            "agent_instruction": "inspect, prepare, and run dry-run/preflight commands only",
        }
    if evidence_protocol == "frozen-scene-v1":
        return {
            "allow_build": "only owner-approved build preparation outside the execution-authority directory",
            "allow_solver_execution": "no agent-owned execution; requires the scene-package execution owner",
            "agent_instruction": "prepare mapping and evidence-backed proposals only; legacy probe/formal execution steps below are inapplicable; hand off to SceneSession",
        }
    return {
        "allow_build": "yes if build artifact is absent and README gives clear instructions",
        "allow_solver_execution": "yes after preflight passes",
        "agent_instruction": "inspect, preflight, execute solver, collect artifacts, and build ClothBenchAgent outputs",
    }


def _recommended_probe_timeout_seconds(solver_name, case_slug, formal_combo_timeout):
    try:
        formal_seconds = int(formal_combo_timeout)
    except (TypeError, ValueError):
        return "unavailable"
    if formal_seconds <= 0:
        return "unavailable"
    solver = str(solver_name or "").strip().lower()
    if solver in ("c-ipc", "cipc", "c_ipc") or case_slug in (
        "multilayer_sphere_contact",
        "gpu_contact_scalability",
    ):
        return formal_seconds
    return max(1800, min(formal_seconds, 7200))


def _recommended_solver_threads():
    raw = os.environ.get("A_SOLVER_THREADS") or os.environ.get("CAB_SOLVER_THREADS") or "16"
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 16
    value = max(1, min(value, 64))
    return str(value)


def _expected_artifacts(run_dir, case_slug):
    base = "agent_runs/{}/".format(run_dir.name)
    return [
        {
            "phase": "source inspection",
            "artifact": "source_inspection_log.md",
            "required": "yes",
            "expected_location": base + "source_inspection_log.md",
            "notes": "README, build files, runner, scene/config entry points",
        },
        {
            "phase": "native driver discovery",
            "artifact": "reference_driver_discovery_report.md",
            "required": "yes before scene mapping",
            "expected_location": base + "reference_driver_discovery_report.md",
            "notes": "search native examples/runners/configs for case-similar drivers before generating an adapter",
        },
        {
            "phase": "native driver discovery",
            "artifact": "reference_scene_candidates.csv",
            "required": "yes before scene mapping",
            "expected_location": base + "reference_scene_candidates.csv",
            "notes": "candidate native drivers/configs with similarity, evidence file, and selection status",
        },
        {
            "phase": "native driver discovery",
            "artifact": "selected_reference_driver.md",
            "required": "yes before scene mapping",
            "expected_location": base + "selected_reference_driver.md",
            "notes": "selected native driver/config, source-supported synthesized adapter, or explicit unavailable reason; include source files inspected",
        },
        {
            "phase": "code capability extraction",
            "artifact": "solver_scene_capability_report.md",
            "required": "yes before scene mapping",
            "expected_location": base + "solver_scene_capability_report.md",
            "notes": "source-code understanding of geometry, constraints, obstacles, motion, collision/friction fields, and outputs",
        },
        {
            "phase": "code capability extraction",
            "artifact": "solver_capability_graph.json",
            "required": "yes before scene adapter design",
            "expected_location": base + "solver_capability_graph.json",
            "notes": "machine-readable graph of runner, loader, config, geometry, motion, contact/friction fields, outputs, telemetry, missing fields, and author-decision boundaries",
        },
        {
            "phase": "code capability extraction",
            "artifact": "solver_capability_graph.graphml",
            "required": "yes",
            "expected_location": base + "solver_capability_graph.graphml",
            "notes": "deterministic GraphML rendering generated by Agent or framework",
        },
        {
            "phase": "code capability extraction",
            "artifact": "solver_capability_graph.dot",
            "required": "yes",
            "expected_location": base + "solver_capability_graph.dot",
            "notes": "DOT rendering generated by Agent or framework",
        },
        {
            "phase": "code capability extraction",
            "artifact": "solver_capability_graph.svg",
            "required": "yes",
            "expected_location": base + "solver_capability_graph.svg",
            "notes": "readable SVG summary rendering generated by Agent or framework",
        },
        {
            "phase": "code capability extraction",
            "artifact": "capability_graph_report.md",
            "required": "yes",
            "expected_location": base + "capability_graph_report.md",
            "notes": "Markdown summary of graph status, native driver evidence, requirement coverage, telemetry, adapter-field consistency, and physical boundary",
        },
        {
            "phase": "code capability extraction",
            "artifact": "capability_graph_validation_report.json",
            "required": "yes",
            "expected_location": base + "capability_graph_validation_report.json",
            "notes": "machine-readable validation report for graph structure, evidence, contract coverage, telemetry, and adapter support",
        },
        {
            "phase": "code capability extraction",
            "artifact": "capability_graph_validation_report.md",
            "required": "yes",
            "expected_location": base + "capability_graph_validation_report.md",
            "notes": "paper-readable graph validation report",
        },
        {
            "phase": "code capability extraction",
            "artifact": "capability_graph_guided_adapter_check.csv",
            "required": "yes",
            "expected_location": base + "capability_graph_guided_adapter_check.csv",
            "notes": "adapter fields checked against graph support or author-review boundary",
        },
        {
            "phase": "code capability extraction",
            "artifact": "solver_config_field_inventory.csv",
            "required": "yes before scene mapping",
            "expected_location": base + "solver_config_field_inventory.csv",
            "notes": "field name, semantic role, source location, source basis: native_example_field / code_supported_field / canonical_required_field",
        },
        {
            "phase": "code capability extraction",
            "artifact": "runner_parameter_inventory.csv",
            "required": "yes before scene mapping",
            "expected_location": base + "runner_parameter_inventory.csv",
            "notes": "CLI/env/config parameters accepted by native runner and whether each is required for the case",
        },
        {
            "phase": "code capability extraction",
            "artifact": "scene_loader_capability_matrix.csv",
            "required": "yes before scene mapping",
            "expected_location": base + "scene_loader_capability_matrix.csv",
            "notes": "mesh formats, primitive/body types, fixed constraints, motion, collision/friction, and export capabilities",
        },
        {
            "phase": "scene adapter design",
            "artifact": "scene_adapter_design_rationale.md",
            "required": "yes before scene adapter execution",
            "expected_location": base + "scene_adapter_design_rationale.md",
            "notes": "explain mimic-and-transfer mapping from native driver plus code-supported fields; no physical logic changes",
        },
        {
            "phase": "scene adapter design",
            "artifact": "asset_orientation_report.csv",
            "required": "yes for generated, converted, or remapped mesh assets",
            "expected_location": base + "asset_orientation_report.csv",
            "notes": "reference mode, project up-axis, candidate asset, normals before/after, functional contact-surface or wedge-tip status, face-winding repair status, and physical_logic_modified=no",
        },
        {
            "phase": "scene adapter design",
            "artifact": "asset_conversion_provenance.csv",
            "required": "yes for generated, converted, or remapped mesh assets",
            "expected_location": base + "asset_conversion_provenance.csv",
            "notes": "conversion type, source/derived assets, normal orientation evidence, hashes when available, and repair boundary",
        },
        {
            "phase": "scene adapter design",
            "artifact": "baseline_scene_adapter.json",
            "required": "yes before parameter sweep execution",
            "expected_location": base + "baseline_scene_adapter.json",
            "notes": "accepted baseline adapter after native-driver mimic, source-code field binding, placement normalization, and probe pass",
        },
        {
            "phase": "scene adapter design",
            "artifact": "baseline_placement_report.csv",
            "required": "yes before parameter sweep execution",
            "expected_location": base + "baseline_placement_report.csv",
            "notes": "initial normal gap, projected center relation, support/obstacle coverage, orientation, and contact-action preconditions",
        },
        {
            "phase": "scene adapter design",
            "artifact": "position_relation_report.csv",
            "required": "yes before formal execution",
            "expected_location": base + "position_relation_report.csv",
            "notes": "per-case anchor-pair placement checks: object bboxes, projected centers, gaps, coverage, action path, and pass/fail status",
        },
        {
            "phase": "scene adapter design",
            "artifact": "position_invariant_diff_report.csv",
            "required": "yes for every parameter/resolution sweep",
            "expected_location": base + "position_invariant_diff_report.csv",
            "notes": "compares every non-baseline combo against the accepted baseline position relation contract",
        },
        {
            "phase": "scene adapter design",
            "artifact": "controlled_parameter_diff_report.csv",
            "required": "yes for every parameter/resolution sweep",
            "expected_location": base + "controlled_parameter_diff_report.csv",
            "notes": "records declared variables changed per combo and confirms other scene relations were inherited from the accepted baseline adapter",
        },
        {
            "phase": "bounded scene repair",
            "artifact": "placement_repair_report.csv",
            "required": "yes if placement/action probe fails",
            "expected_location": base + "placement_repair_report.csv",
            "notes": "bounded non-physical placement repair attempts and whether initial normal gap/projected center/contact-action checks improved",
        },
        {
            "phase": "progress",
            "artifact": "agent_progress.csv",
            "required": "yes",
            "expected_location": base + "agent_progress.csv",
            "notes": "timestamped solver/case/combo progress rows for inspection, preflight, execution, collection, and normalization",
        },
        {
            "phase": "environment/build",
            "artifact": "environment_report.md",
            "required": "yes",
            "expected_location": base + "environment_report.md",
            "notes": "include human_setup_required if dependencies are missing or preconfigured",
        },
        {
            "phase": "environment/build",
            "artifact": "build_artifact_inventory.csv",
            "required": "yes",
            "expected_location": base + "build_artifact_inventory.csv",
            "notes": "record whether compile was skipped because artifacts already existed",
        },
        {
            "phase": "scene mapping",
            "artifact": "canonical_scene_spec.yaml",
            "required": "yes",
            "expected_location": base + "canonical_scene_spec.yaml",
            "notes": "human-defined physical scene parameters",
        },
        {
            "phase": "scene mapping",
            "artifact": "scene_mapping_report.csv",
            "required": "yes",
            "expected_location": base + "scene_mapping_report.csv",
            "notes": "exact / approximate / unavailable / requires author decision",
        },
        {
            "phase": "preflight",
            "artifact": "preflight_check_report.md",
            "required": "yes",
            "expected_location": base + "preflight_check_report.md",
            "notes": "block execution if runner or required environment is unavailable",
        },
        {
            "phase": "probe execution",
            "artifact": "probe_execution_log_attempt_0.txt",
            "required": "yes before formal execution in execute mode",
            "expected_location": base + "probe_execution_log_attempt_0.txt",
            "notes": "short 10-30 frame scene-action probe before full experiment; record command/stdout/stderr or failure",
        },
        {
            "phase": "probe execution",
            "artifact": "scene_integrity_attempt_0.csv",
            "required": "yes before formal execution in execute mode",
            "expected_location": base + "scene_integrity_attempt_0.csv",
            "notes": "scene/action integrity result for the initial probe; full run starts only after pass or documented failure handling",
        },
        {
            "phase": "bounded scene repair",
            "artifact": "scene_repair_summary.csv",
            "required": "yes in execute mode",
            "expected_location": base + "scene_repair_summary.csv",
            "notes": "attempt index, failure diagnosis, non-physical adapter change, reference evidence, rerun status, and final outcome; max three shared repair attempts (rejected/no-op attempts count)",
        },
        {
            "phase": "bounded scene repair",
            "artifact": "repair_guard_summary.csv",
            "required": "yes for every repair attempt under contract v1.1+",
            "expected_location": base + "repair_guard_summary.csv",
            "notes": "pre/post hash and diff guard, contract allowlist, transform bounds, budget, same-rule verifier, and formal-execution decision",
        },
        {
            "phase": "bounded scene repair",
            "artifact": "formal_execution_gate.json",
            "required": "yes after every repair attempt under contract v1.1+",
            "expected_location": base + "formal_execution_gate.json",
            "notes": "formal execution is allowed only when the latest repair guard result is PASS_AFTER_REPAIR",
        },
        {
            "phase": "execution-limited status",
            "artifact": "execution_limited_summary.csv",
            "required": "yes in execute mode",
            "expected_location": base + "execution_limited_summary.csv",
            "notes": "one row per combo; records not_limited, timeout, FAIL_AFTER_REPAIR, manual_setup_required, or other execution-limited status with paper-use boundary",
        },
        {
            "phase": "scene integrity",
            "artifact": "scene_integrity_check_report.csv",
            "required": "yes",
            "expected_location": base + "scene_integrity_check_report.csv or workspace/scene_integrity/scene_integrity_check_report.csv",
            "notes": "verify required scene objects, obstacle outputs, contact proxy evidence, and coarse freefall failure before paper use",
        },
        {
            "phase": "execution",
            "artifact": "execution_log.txt",
            "required": "yes if mode is execute",
            "expected_location": base + "execution_log.txt",
            "notes": "record command stdout/stderr or failure reason; do not fabricate success",
        },
        {
            "phase": "execution",
            "artifact": "run_manifest.json",
            "required": "yes",
            "expected_location": base + "run_manifest.json",
            "notes": "command, cwd, environment summary, returncode, output directory",
        },
        {
            "phase": "provenance",
            "artifact": "execution_provenance.json",
            "required": "yes",
            "expected_location": base + "execution_provenance.json",
            "notes": "source/config hashes where available",
        },
        {
            "phase": "outputs",
            "artifact": "generated_files_inventory.csv",
            "required": "yes",
            "expected_location": base + "generated_files_inventory.csv",
            "notes": "solver output inventory or failure report inventory",
        },
        {
            "phase": "telemetry",
            "artifact": "normalized_telemetry_{}.csv".format(case_slug),
            "required": "yes in execute mode, including timeout or FAIL_AFTER_REPAIR placeholder rows",
            "expected_location": base + "normalized_telemetry_{}.csv".format(case_slug),
            "notes": "missing fields must be unavailable/not_applicable, not omitted or invented",
        },
        {
            "phase": "claim gate",
            "artifact": "claim_gate_report.md",
            "required": "yes",
            "expected_location": base + "claim_gate_report.md",
            "notes": "check proxy/runtime/success/scalability/theory overclaims",
        },
        {
            "phase": "human review",
            "artifact": "execution_human_review.md",
            "required": "yes",
            "expected_location": base + "execution_human_review.md",
            "notes": "author decisions remain pending unless explicitly confirmed",
        },
        {
            "phase": "contract",
            "artifact": "contract_conflict_report.md",
            "required": "yes",
            "expected_location": base + "contract_conflict_report.md",
            "notes": "write 'No conflicts detected.' if the task contract and prompt are consistent",
        },
    ]


def _prompt_text(task):
    forbidden = "\n".join(["- {}".format(x) for x in task["forbidden_physical_modifications"]])
    allowed = "\n".join(["- {}".format(x) for x in task["allowed_agent_actions"]])
    expected = "\n".join(
        ["- {}: {}".format(row["phase"], row["artifact"]) for row in task["expected_artifacts"]]
    )
    return """# ClothBenchAgent Agent-Run Prompt

Execution protocol notice: newly created task contracts use frozen-scene-v1.
This legacy case prompt may help inventory/mapping, but its old CSV/report gates
do not authorize new formal solver execution. Use the registered scene-package
run entry and its execution-owner stage permits. Missing a confirmed scene
package is a preparation gap; do not fabricate one or use historical PASS text.

You are the environment Agent for a ClothBenchAgent repository-to-artifact Simulation-Agent Interface run.

## Task

- Workspace: {workspace}
- Case slug: {case_slug}
- Solver repository: {solver_repo}
- Canonical scene spec: {canonical_scene_spec}
- Asset manifest: {asset_manifest}
- Canonical asset inventory: {canonical_asset_inventory}
- Solver-reference asset inventory: {solver_reference_asset_inventory}
- Asset format candidates: {asset_format_candidates}
- Asset selection policy: {asset_selection_policy}
- Asset orientation policy: {asset_orientation_policy}
- Asset orientation tool: {asset_orientation_tool}
- Asset orientation report template: {asset_orientation_report_template}
- Asset conversion provenance template: {asset_conversion_provenance_template}
- Asset binding summary: {asset_binding_summary}
- Experiment plan summary: {experiment_plan_summary}
- Scene adapter invariant policy: {scene_adapter_invariant_policy}
- Position relation contract: {position_relation_contract}
- Formal solver timeout policy: {formal_solver_timeout_policy}
- Run mode: {mode}
- Agent backend label: {agent_backend}
- Agent run directory: {run_dir}

## Machine-Verifiable Task Contract

This run is governed by:

`{task_contract}`

Contract validation status: `{contract_validation_status}`

Contract validation report:

`{contract_validation_report}`

You must treat this contract as binding. The contract defines canonical scene semantics, allowed actions, forbidden physical modifications, required artifacts, telemetry requirements, repair boundaries, claim boundaries, and paper-use policy.

If a request in this prompt appears to conflict with the contract, follow the contract and record the conflict in `contract_conflict_report.md`.

If no conflicts are detected, still write:

```markdown
# Contract Conflict Report

No conflicts detected.
```

## Execution Policy

- allow_build: {allow_build}
- allow_solver_execution: {allow_solver_execution}
- instruction: {agent_instruction}
- formal_combo_timeout_seconds: {formal_combo_timeout_seconds}
- recommended_probe_timeout_seconds: {recommended_probe_timeout_seconds}
- recommended_solver_threads: {recommended_solver_threads}
- timeout policy note: {timeout_policy_note}

## Isolation Policy

- Use only the solver repository, the generated ClothBenchAgent workspace, the generated canonical scene spec, the generated asset/experiment-plan files, and files created during this run.
- Do not read prior benchmark run directories, prior artifact packages, historical result folders, or previous experiment outputs unless they are inside this run directory or explicitly supplied in this task bundle.
- If required information is missing, record `unavailable`, `manual_setup_required`, or `requires author decision`.

## Required Workflow

1. Inspect the solver repository, README, build files, runner scripts, scene/config files, source loaders/parsers, and existing build artifacts.
2. If a build artifact already exists, record it and skip compilation.
3. If a build artifact is absent, follow README/build instructions exactly. Every compilation command must remain memory bounded: honor `CAB_BUILD_JOBS` and `CMAKE_BUILD_PARALLEL_LEVEL`, pass at most `--parallel 8` or `-j8`, and never use an unbounded `-j` or a job count derived from all host CPUs. This build-only resource cap does not change solver runtime threads or physics. If dependencies are missing or setup cannot be completed, record `manual_setup_required` and stop before fabricating execution success.
4. Read the human canonical scene specification.
5. Before generating any scene adapter, perform native driver discovery. Search examples, runner scripts, config files, tests, and demos for case-similar scenes:
   - `creep_test`: inclined plane, ramp, sliding/sticking cloth, frictional support.
   - `sharp_edge_drag`: wedge, edge, drag/prescribed motion, obstacle contact.
   - `multilayer_sphere_contact`: cloth stack, fixed base, sphere on cloth, compression/contact loading.
   - `gpu_contact_scalability`: Track C dense cloth-cube pile contact scene only; search for source branches that combine a square/FEM cloth patch with a dense repeated cube, box, tetrahedral, or rigid-body contact stack under high contact load. Discover the solver-specific scene selector, case number, or function name from source evidence when such a branch exists; do not use Track A low-contact, Track B sharp/wedge, twisting-mat, ramp, plane, or unrelated default scenes.
   Write `reference_driver_discovery_report.md`, `reference_scene_candidates.csv`, and `selected_reference_driver.md` before scene mapping. If no native driver exists, record `unavailable` with files searched, then continue to source-code capability extraction and construct a source-supported synthesized adapter if the solver exposes the needed loaders, body setup, boundary setup, transforms, frame horizon, and exporter capabilities.
6. Perform source-code capability extraction. Do not rely only on example configs. Read the runner, scene loader, config parser, object/mesh loader, constraint/handle setup, obstacle/body setup, motion setup, collision/friction field binding, and exporter/logging code. Write `solver_scene_capability_report.md`, `solver_config_field_inventory.csv`, `runner_parameter_inventory.csv`, and `scene_loader_capability_matrix.csv`. Each required field must be labeled as `native_example_field`, `code_supported_field`, `canonical_required_field`, `unavailable`, or `requires author decision`.
7. Before generating or accepting any solver-specific scene adapter, write `solver_capability_graph.json`. This graph must represent the solver repository capabilities discovered from native drivers, scene loaders, config parsers, mesh loaders, motion mechanisms, contact/friction fields, exporters, and telemetry outputs. Every supported capability must include evidence. If a canonical requirement is unavailable or requires author decision, represent it explicitly as an `UnavailableField` or `AuthorDecisionField` node. Do not mark unsupported fields as supported. Then use this graph to guide scene adapter generation. Every field used in `baseline_scene_adapter.json` must be supported by a graph node or be marked as requiring author review. If graph construction is impossible, still write `solver_capability_graph.json` with `graph_status=unavailable`, write the reason, and do not proceed to formal scene adapter execution unless the run is explicitly recorded as mapping-failure evidence only.
8. Use native-first mimic-and-transfer mapping. First mimic the selected native driver structure when one exists, then transfer canonical scene parameters into solver-supported fields. If no native Track C driver exists, construct a source-code-supported synthesized adapter from inventoried solver capabilities instead of stopping solely because the held-out demo is absent. If an example omits a needed field but source code supports it, add that field through the scene adapter and record it as `code_supported_field`. Do not invent unsupported fields.
9. Read the asset manifest, canonical asset inventory, solver-reference asset inventory, asset format candidates, asset selection policy, asset orientation policy/tool, reference asset binding summary, and experiment plan.
10. Select assets by semantic role and supported format. For formal base experiments, prefer available canonical shared assets from `canonical_asset_inventory.csv` for `square21/square29/square41` when the solver can load OBJ. For the GPU contact scalability group, prefer the framework-local Codim square OBJ assets from `canonical_asset_inventory.csv` (`canonical_assets/square41.obj`, `canonical_assets/square57.obj`, `canonical_assets/square81.obj`) for the cloth tier and a native or source-code-supported dense-contact body stack for the requested Track C dense cloth-cube pile regime. Preserve the canonical square OBJ coordinates and topology; do not edit, scale, normalize, or rewrite the Track C square mesh to match an unrelated native cloth asset footprint. If a native Track C branch exists, inherit its verified scale, translation, rotation, cloth/contact relative placement, support/contact coverage, dense body count, vertical stack relation, cube spacing density, cloth material parameters, and timestep unless source evidence proves a solver-unit conversion is required. If no native Track C branch exists, record that absence and construct a source-code-supported synthesized Track C adapter only from inventoried solver capabilities such as OBJ cloth loading, dense cube/body loading, fixed-boundary setup, transforms, frame horizon, and exports. The synthesized fallback must record dense cube/body count, stack dimensions, cube scale, per-axis spacing, and effective visible vertical layer spacing; use at least 8x8x15 dense bodies unless a source-supported equivalent body is documented; preserve native-like dense spacing with in-plane center spacing about scale/2 and effective visible vertical layer spacing about scale/2; and place the dense body stack so its bbox extends above the initial cloth plane. A two-stack layout may use per-stack Y stride about scale only if it records interleaved offset_y=scale/2; a single-stack fallback should set Y spacing about scale/2. A 5x5 fixed support grid entirely below the cloth is invalid, a small cube lattice with XZ spacing greater than or equal to cube scale is too sparse, and effective vertical layer spacing far from scale/2 is invalid. The synthesized fallback must record and preserve source/default cloth material, bend/thickness/density/strain, cloth importer/body Young modulus, and timestep values rather than tuning cloth deformation. For Track C and analogous cloth-over-contact tasks, the transformed cloth projected footprint must cover, or be no smaller than, the dense contact/support footprint; do not shrink the cloth below the contact body array or support in order to keep raw asset coordinates in solver units. Fixed/support boundary vertices must remain nonzero when the scene uses fixed cloth edges. The initial normal gap must be positive or otherwise source-justified rather than coplanar penetration. A non-physical runner selector or wrapper may be added to select the discovered native Track C dense-contact branch or launch the synthesized Track C adapter, bind the framework-local square41/square57/square81 mesh paths through source-supported fields, set the 140-frame horizon, and route exports; do not change contact formulation, friction law, material model, time integration, collision response, stopping criteria, or dense-contact scene semantics. A solver-reference sorted cloth mesh may be used only as a fallback after repository inspection shows the canonical OBJ path cannot be bound. If only an unrelated default executable scene is available and source inspection cannot support a synthesized Track C adapter, record scene mapping unavailable instead of executing it as a valid Track C result. If a bundled entry in `solver_reference_asset_inventory.csv` is used, report it as solver-reference material rather than a generic canonical asset. If the solver repository contains an official same-format asset for the required semantic role/resolution, record that choice and its equivalence boundary. Otherwise use a registered same-format candidate and record provenance. Treat reference solver bindings as guidance, not hard-coded restrictions.
11. If a required asset is unavailable or only a different format is available, record `requires author decision` unless an explicitly allowed non-physical conversion step can be fully logged. Do not invent or silently substitute geometry.
11. For every generated, remapped, or format-converted mesh asset, perform an asset-orientation check before the scene adapter is accepted. Compare the candidate average face normal against a solver-native or selected reference asset with the same semantic role when available. If no same-role reference exists, infer the solver project's up-axis and face-winding convention from native cloth, support, or obstacle assets; do not skip the check. For closed, symmetric, wedge-like, or obstacle meshes whose average normal is zero or degenerate, also check functional contact-surface orientation. A wedge asset must have its narrow ridge/tip on the positive project up-axis after solver-specific remapping and placement. If the candidate is opposite to the native/reference/project convention, repair the adapter asset by flipping OBJ face winding, not by editing `vn` normals alone and not by changing solver physics. If a wedge tip points downward, repair the adapter axis mapping or transform and rerun the orientation check; face winding alone is not sufficient. Write `asset_orientation_report.csv` and `asset_conversion_provenance.csv`; include reference mode, project up-axis, candidate asset, normals before/after, normal dot product, contact-surface status, wedge-tip status, whether face winding was flipped, and `physical_logic_modified=no`.
12. Generate or verify a solver-specific scene adapter, `scene_adapter_design_rationale.md`, and `scene_mapping_report.csv`. The rationale must explain which native driver was mimicked, or why native-driver absence triggered a source-code-supported synthesized adapter, which source-code-supported fields were added, how converted mesh orientation/face winding was checked or repaired, and why no solver physical logic was changed.
13. Before running parameter sweeps, build one accepted baseline adapter for the declared primary or most stable combo. Write `baseline_scene_adapter.json`, `baseline_placement_report.csv`, and `position_relation_report.csv`. The baseline must record support/obstacle orientation, object roles, dense cube/body count, dense stack dimensions, dense cube scale, dense cube spacing on each axis, effective visible vertical layer spacing, two-stack interleaved offset if used, mapped support/up axis, base/support height along that axis, free-layer heights, layer spacing, sphere translated center height, sphere scale/radius, sphere-bottom-to-top-layer clearance, object bounding boxes after solver transforms, initial normal gap, projected center relation, dense body vertical relation to the cloth plane, support/obstacle or cloth/contact projected footprint coverage, friction/contact field binding, cloth material, bend/thickness/density/strain, cloth importer/body Young modulus, timestep values, required action mapping, converted mesh orientation status, and the pass/fail result for every anchor pair in the position relation contract. For multilayer sphere contact, record `support_axis`, `base_translate_y` or solver-mapped equivalent, `free_layer_heights_y=[0.1,0.2,0.3,0.4,0.5]`, `layer_spacing=0.1`, the declared-row `sphere_translate_y`, `sphere_scale` or scaled radius, and `sphere_bottom_to_top_layer_clearance`; do not conflate sphere translated center height with visible clearance. For Track C, fewer than 8x8x15 dense bodies without source-supported equivalence, sparse in-plane cube spacing greater than or equal to cube scale, effective visible vertical layer spacing far from scale/2, missing or modified cloth material/timestep evidence, or a dense body bbox entirely below the cloth plane, is a scene-action mapping failure. For cloth-over-contact mappings, a cloth footprint that is smaller than the selected contact/support footprint is a scene-action mapping failure unless the native driver itself has that relation and it is recorded as intentional source evidence.
13a. For C-IPC A1 multilayer sphere contact, the accepted primary sphere/loading-body mapping is the native-style volumetric elastic sphere from `Projects/FEM/input/sphere1K.vtk` loaded through `add_object_3D` or the solver-equivalent 3D elastic object API, with scale vector, transformed bbox/radius, component/range identity, and per-frame sphere output or pose evidence recorded. Do not use `Projects/FEMShell/input/sphere1K_0.3.obj` through `add_shell_3D` as the main loading body when the VTK/add_object_3D path is available; record that as `FAIL_SCENE_INTEGRITY` or failed/partial equivalence rather than a completed primary mapping.
13b. For C-IPC A1 multilayer sphere contact, the fixed base/support must be fixed as the complete bottom cloth component, not merely selected by a thin near-y=0 slab. The generated adapter should use the solver's component/range identity for the base cloth and a component-wide DBC equivalent to the successful native-style pattern, e.g. `set_DBC_with_range(Vector3d(-1.0,-1.0,-1.0), Vector3d(1.0,1.0,1.0), ..., base_counter)` or the solver-supported equivalent that covers the full centered base component. Record the DBC call, component counter/range, constrained vertex or DOF count, and why it covers the full base component. A thin slab such as y in [-0.001,0.001] that leaves the base free to drift, shrink, or collapse is not a valid fixed-base mapping.
14. Treat the experiment plan as the only source of declared variables. For any later combo, only modify declared variables such as resolution, dt, friction, layer count, sphere loading height, track id, or frame count. Keep all other scene-adapter fields inherited from the accepted baseline adapter. Write `controlled_parameter_diff_report.csv` and `position_invariant_diff_report.csv` before executing formal rows.
15. For resolution or asset-format changes, do not reuse raw mesh coordinates blindly. Recompute scale/rotation/translation so that semantic relations from the accepted baseline are preserved: cloth/support or cloth/obstacle projected center, initial normal gap, tangential alignment, support coverage, stack spacing, wedge/sphere relation, wedge tip-up orientation, intended motion direction, and mesh face orientation relative to native/reference assets or project-wide convention. If these cannot be preserved, write `requires author decision`.
16. Apply the canonical position relation contract for the selected case. For creep, the cloth must start with a small positive clearance above the inclined support, the cloth projected center must lie inside the support footprint, and the short probe should show the cloth settling onto the plane before sliding or sticking. For sharp-edge drag, the cloth starts above `clean_wedge` or a solver-equivalent sharp body, settles during a hold phase, then the sharp body moves along the drag path and drags the contacting cloth. For multilayer sphere contact, a fixed central support plus five physically distinguishable free layers are stacked with preserved spacing and distinct rotations around one shared projected stack-center axis, and an elastic sphere/loading body starts above the same center axis and falls/loads downward into it. After support/up-axis mapping, the C-IPC/CAB reference has fixed base translate height 0 and five free-layer heights [0.1, 0.2, 0.3, 0.4, 0.5] with `layer_spacing=0.1`; for the primary 5-layer row, the native C-IPC translated sphere-center formula is `1 + 0.15 + 0.1*(5+1) = 1.75`, with quick/mild at 1.55 and enhanced/hard at 1.95. Record the sphere translated center height separately from sphere scale/radius and bottom-to-top-layer clearance. The fixed base/support must be centered under the free layers, must remain close to the unrotated cloth-patch physical size, and must not be turned into a tiny off-center pedestal. Its orientation must be recorded and distinct from the five free-layer orientations; the canonical relation is base/support at the reference or 0-degree orientation and free layers at nonzero rotations such as 15, 30, 45, 60, and 75 degrees. Do not enlarge the fixed support to cover the full rotated-layer bounding footprint, but also do not shrink it below the canonical base-cloth footprint. The rotated free-layer corners should protrude beyond the support because the upper layers are rotated around the same center, so gravity can produce visible cloth sag/overhang. Prefer a dynamic elastic sphere when supported; if only a kinematic/obstacle-equivalent sphere is available, write the equivalence boundary and export `sphere_motion_trace.csv`, `sphere_pose_per_frame.csv`, or motion-applied sphere keyframes. A single merged/remeshed cloth object without per-layer identity and per-layer rotation evidence is not a valid multilayer mapping. A static exported sphere mesh without per-frame pose evidence is not valid sphere-action evidence. Object existence alone is not a pass.
16a. For C-IPC A1 specifically, use the same native-style successful C-IPC sphere representation: `sphere1K.vtk` as a free dynamic volumetric elastic object added through `add_object_3D`. The OBJ shell sphere `sphere1K_0.3.obj` added through `add_shell_3D` is not equivalent to that primary C-IPC loading body and must not be accepted as the main result when the VTK path exists.
16aa. For ClothBenchAgent/C-IPC A1 only, reference the prior successful `cab_full` configuration rather than either baseline method: use square21.obj for the fixed low-tier base and square29.obj for the five free medium-tier layers; base y=0; free-layer heights [0.1,0.2,0.3,0.4,0.5] and rotations [15,30,45,60,75] degrees; volumetric sphere scale [0.3,0.3,0.3]; `mu=0.1`; `dt=frame_dt=0.02`; `withCollision=True`; cloth membrane multiplier 0.01; `bendingStiffMult=1/0.01=100`; `kappa_s=Vector2d(1e3,0)`; `s=Vector2d(cloth_SL_iso[0],0)`; added-object density 1000, Young modulus 1e4, Poisson ratio 0.4; and OIPC thickness 1e-3 with offset 0. Preserve the cab_full quick/primary/enhanced sphere translated centers 1.55/1.75/1.95, respectively. A declared row may change only its declared field. Do not replace these values with a denser stack, full-scale sphere, smaller timestep, altered bending multiplier, or stiffer object merely to create contact, and do not consult or copy ad_hoc_agent or structured_prompt_agent outputs.
16ab. The C-IPC Python bindings expose several opaque JGSL return/storage objects that are not ordinary Python sequences. Do not index the `Vector4i` returned by `add_shell_3D`/`add_object_3D`, and do not query `.size` on `sim.DBC` or related storage merely to serialize diagnostics. Pass the opaque component counter unchanged to native solver APIs. For non-physical diagnostics, record source-known loader-order vertex ranges and counts: square21 fixed base `[0,441)` with 441 vertices, each square29 free layer with 841 vertices, and the selected volumetric sphere's measured/exported range. A diagnostic serializer must be smoke-tested before the attempt-0 probe and must never consume a bounded physical repair attempt.
16b. For C-IPC A1 specifically, preserve the bottom support as a fixed, centered full base cloth component during simulation. The fixed base component's bbox, projected center, side length, and support-axis height at `shell0.obj` must remain invariant within a small numerical tolerance through the probe and formal frames. If exported components are concatenated, write `layer_diagnostics.csv` or equivalent ranges so the checker can isolate the fixed_base vertices from the five free layers.
17. Run static preflight checks before any solver execution. Preflight must check not only file existence, but whether required scene objects, mesh face orientation/face winding, relative placement, contact/friction fields, and actions are mapped into solver-effective config fields. For CUDA/OpenGL or GLUT runners, verify GPU access in the same runtime context that will launch the solver. A headless wrapper such as `xvfb-run` is only a fallback for environments without a usable interactive display; do not fail preflight solely because `xvfb-run` is missing when `DISPLAY` is set and the solver is intended to run with an interactive window.
18. Before any full formal experiment combination, run a short probe, normally 10-30 frames or the closest solver-supported short horizon. Use `recommended_probe_timeout_seconds` as the timeout for a frame-based probe when it is available; do not hard-code a shorter 1800-second smoke-test timeout for offline, implicit, high-contact, or GPU/high-load solvers when the task bundle provides a larger recommendation. For generated solver runner subprocesses, set runtime thread environment variables such as `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `VECLIB_MAXIMUM_THREADS`, and `NUMEXPR_NUM_THREADS` to `recommended_solver_threads` unless the solver repository documents a stricter requirement. `recommended_solver_threads` is only a CPU/runtime parallelism setting; do not copy it into solver scene or timestep fields such as `frame_steps`, `save_frames`, substeps, or internal time-step counts. Record the actual thread setting in `environment_report.md` or `command_manifest.json`. Thread binding is a runtime resource setting, not a solver-physics modification. Write `probe_execution_log_attempt_0.txt` and `scene_integrity_attempt_0.csv`.
18a. For C-IPC A1, follow the successful cab_full execution structure: first run and accept the 30-frame primary baseline probe, then, before each 140-frame formal row, run a distinct 30-frame probe for that exact row (`multilayer_quick_mild`, `multilayer_primary_5layers`, and `multilayer_enhanced_hard`). Give every row-specific probe a combo-scoped output directory, log, sphere pose/motion trace, support trace, and contact trace. Never copy, relabel, or reuse numeric frames, contact counts, pose values, or status rows from one combo as another combo's measured evidence. A later combo may inherit only unchanged configuration/mapping fields from the accepted baseline; its numeric contact and motion evidence must come from its own probe. Run its formal 140 frames only after that row-specific probe passes scene/action integrity.
19. Immediately run a scene-integrity and scene-action check on the probe outputs. For creep, verify a fixed inclined support or solver-equivalent plane, nonzero friction configuration, small initial cloth-plane clearance, cloth-plane contact evidence after settling, plausible relative placement, and no unsupported freefall or missed support; sliding or sticking is acceptable. For sharp-edge drag, verify `clean_wedge` or solver-equivalent sharp body, hold-then-wedge-drag motion, nonzero friction configuration, plausible cloth-wedge contact window, and contact evidence during the hold/settling or wedge-drag contact window. For GPU contact scalability, verify the selected native dense cloth-contact driver or source-code-supported synthesized Track C adapter, transformed cloth/contact projected-center alignment, transformed cloth footprint not smaller than the dense contact/support footprint, dense cube/body count and stack dimensions, dense cube scale and spacing density with in-plane spacing about scale/2 and effective visible vertical layer spacing about scale/2, source/default cloth material, bend/thickness/density/strain, cloth importer/body Young modulus and timestep values, dense body bbox extending above the initial cloth plane rather than entirely below it, nonzero fixed/support boundary vertices when the scene uses fixed cloth edges, positive initial clearance or source-justified contact initialization, and evidence that the cloth can interact with the dense contact body rather than being shrunk away from the intended contact area. For multilayer sphere contact, verify fixed central support plus five free layer evidence, mapped base height and free-layer heights [0.1,0.2,0.3,0.4,0.5], shared projected center-axis alignment for base/free layers/sphere, non-identical free-layer rotations, base/support orientation distinct from the free-layer rotations, support footprint comparable to the unrotated cloth patch rather than a tiny pedestal, rotated-layer overhang beyond the support footprint, sphere body output, declared-row sphere translated center height, sphere scale/radius and bottom-to-top-layer clearance evidence, downward sphere loading motion with per-frame pose evidence, plausible stack/base/sphere placement, sphere-stack or cloth-cloth contact evidence in the loading/contact window, and no unsupported freefall of the stack. Initial separation is allowed when the scene specifies a drop/settle/load phase; missing center alignment, wrong layer-height schedule, wrong sphere height, tiny or off-center support, missing contact, missing layer-rotation evidence, missing visible sphere-motion evidence, a cloth footprint smaller than the intended contact/support footprint, or a fully supported rigid-plate-like stack in the expected contact window is a blocking scene failure. Solver returncode 0 is not enough.
19a. For C-IPC A1 probe/final integrity, verify `sphere1K.vtk` plus `add_object_3D` or a solver-equivalent 3D elastic object API in generated scene files, mapping reports, and outputs. If the primary adapter uses `sphere1K_0.3.obj` plus `add_shell_3D` for the sphere/loading body while the VTK/add_object_3D path is available, mark the row `FAIL_SCENE_INTEGRITY` and do not use it as main physical evidence.
19b. For C-IPC A1 probe/final fixed-base integrity, parse `layer_diagnostics.csv` or equivalent component-range metadata, then compare the fixed_base vertex segment in `shell0.obj` against the last probe frame and each completed formal combo's last shell frame. Mark `FAIL_SCENE_INTEGRITY` and block formal use if the fixed_base projected center drifts, its support-axis height changes, its bbox side lengths shrink or expand materially, or its vertices collapse with the free stack. Also inspect the generated scene for complete base-component DBC evidence; if only a thin y-slab DBC was applied and the base is not demonstrably fixed as a full component, treat the probe as failed even when solver returncode is 0 or contact counts are nonzero.
19c. For C-IPC A1, generate the normalized fixed-base/support motion evidence (for example `stack_support_motion_trace.csv`) directly from the attempt-0 probe's component ranges and `shell0.obj` through the last probe frame before invoking the initial deterministic scene verifier. This is required attempt-0 postprocessing evidence for `MULTI-NO-FREEFALL`, not a scene repair. Do not defer this evidence export until a repair attempt or regenerate scene adapters, canonical specifications, run manifests, provenance, or status files merely to add the trace.
19d. For C-IPC A1, make the attempt-0 evidence directly consumable by the framework's independent deterministic verifier before opening or closing the formal gate. `baseline_scene_adapter.json` must identify the accepted baseline with top-level `combo_id=multilayer_primary_5layers` and expose verifier-readable affirmative aliases for `fixed central support`, `support centered`, `base_translate_y=0`, `free_layer_count=5`, `free_layer_heights_y=[0.1,0.2,0.3,0.4,0.5]`, `layer_rotation_schedule=[15,30,45,60,75]`, `sphere_translate_y=1.75`, `sphere_scale=[0.3,0.3,0.3]`, `sphere_bottom_to_top_layer_clearance`, and the measured positive probe `contact_proxy_count`. After successful postprocessing, atomically replace every adapter placeholder (`contact_proxy_count=0`, `probe_frames_completed=-1`, and zero displacement placeholders) with values measured from the accepted probe before invoking the verifier; verify the rewritten file by reading it back. Write the positive numeric contact values to a standard root-level `contact_proxy_trace.csv` with the exact row `combo_id`, and write measured sphere poses to combo-scoped motion/pose traces. Because the verifier scopes evidence by `combo_id` and loads only `baseline_scene_adapter.json`, also put affirmative, verifier-readable mapping evidence for quick, primary, and enhanced into standard combo-scoped rows of `baseline_placement_report.csv`, `position_relation_report.csv`, `position_invariant_diff_report.csv`, `generated_files_inventory.csv`, and any root-level motion/contact-trace inventory used by the run. Each declared-variable derivative row must explicitly record its own `combo_id`, `base_translate_y=0`, `free_layer_heights_y=[0.1,0.2,0.3,0.4,0.5]`, `layer_rotation_schedule=[15,30,45,60,75]`, its own `sphere_translate_y`, `sphere_scale=[0.3,0.3,0.3]`, positive initial clearance, centered support/shared-center relation, downward dynamic-sphere protocol, and unchanged contact binding. Mapping rows that satisfy these inherited relations must use `check_status=PASS` or `position_relation_status=PASS`; do not label a valid mapping row `FAIL` merely because its row-specific probe/formal telemetry has not run yet. Keep execution state in `execution_limited_summary.csv`, not in affirmative placement reports. Do not claim measured contact for a derivative combo until its own probe supplies it. Do not depend on `scene_adapter_<combo>.json` or self-reported `scene_integrity_attempt_N.csv` as the independent verifier's only evidence. In affirmative evidence, avoid reserved negative sentinel substrings such as `offcenter`, `off-center`, `full coverage`, `not_rotated`, `same rotation`, `missing`, `static sphere`, and `no sphere`; state only the positive measured relation. Before any repair snapshot, run the same independent strict scene-action verifier used by the Repair Guard and confirm the exact canonical 11-rule set. Evidence serialization completed before this first independent verification is attempt-0 postprocessing, not a repair.
20. If the probe fails scene/action integrity, diagnose the likely mapping error against the native driver, source-code capability inventory, asset orientation report, position relation report, baseline placement report, and controlled-variable diff. You may repair only non-physical infrastructure: asset path/format selection, coordinate-axis mapping, mesh face-winding correction, scale/translate/rotate, scene-adapter field names, runner argument binding, fixed-handle/DBC scene mapping, obstacle/sphere/wedge/plane binding, logging/export/parser/postprocess. Do not modify contact formulation, friction law, material model, time integration, collision response logic, solver tolerance/convergence threshold, or solver stopping criteria. Before changing any repair target for attempt N, run `python3 -m clothbenchagent.scene_verifier.repair_guard snapshot --run-dir "{run_dir}" --attempt N`, then write `repair_attempt_N.json` before applying the change. Its operation must use the exact task-contract name and its `changed_files` list must name every intended target with an `agent_run:` or `solver_repo:` prefix; the Guard requires this declaration to equal the real diff and to match the operation-specific path boundary. Include structured before/after transforms when the operation changes translation, rotation, scale, or axis mapping.
21. The initial candidate is outside the repair budget. At most three repair attempts are shared across loaded/probe/formal stages; rejected, failed and no-op proposals count. First stage pass advances immediately. Keep the same frozen requirements, target checks and regression checks; changed simulation inputs require newly executed outputs. The legacy repair-guard diff report is not a new probe and does not authorize execution. In frozen-scene-v1, submit evidence-backed proposals to the execution owner, which checks the diff, applies allowed changes and owns the stage permit. Preserve every failure and budget outcome; never edit final status files to obtain permission.
21a. If attempt 1 fails only for evidence sufficiency or serialization and the contract permits two attempts, use a fresh attempt-2 snapshot and manifest before declaring `FAIL_AFTER_REPAIR`; do not stop after one allowed repair. Run each Repair Guard attempt exactly once after its declared change and required attempt artifacts are complete. Do not rerun a completed attempt after writing or regenerating `run_status.json`, `run_manifest.json`, `execution_provenance.json`, capability-graph validation outputs, final telemetry, or final claim artifacts, because those later files are outside that attempt's declared diff. Finalize run status and provenance only after the last guard decision.
22. If the primary/baseline combo passes and a later combo differs only by a declared variable, derive it from the accepted baseline adapter rather than regenerating a new scene from scratch. If a later combo times out, record it as a solver/runtime limitation for that declared variable instead of changing unrelated physical scene parameters.
23. Execute every row in the experiment plan for a formal execute-mode run only after the corresponding probe passes, or record that row as `failed`, `timeout`, `manual_setup_required`, `requires author decision`, or `FAIL_AFTER_REPAIR` with evidence. Do not skip `quick`, `primary`, `enhanced`, or `boundary` rows merely because they are expensive. Use the formal solver timeout policy from this task bundle for each formal experiment-plan row. The timeout is per combo, not the total Agent timeout. If the solver is known to be an offline/implicit method such as C-IPC, do not use a short smoke-test timeout for formal rows; use `formal_combo_timeout_seconds` unless a solver-native run script provides a longer documented timeout. The outer Agent process timeout must be long enough for all formal rows.
24. For every experiment-plan row, including successful, timeout, failed, manual-setup, and `FAIL_AFTER_REPAIR` rows, write a row to `execution_limited_summary.csv`. For successful rows use `execution_limited_status=not_limited`. For timeout use `execution_limited_status=timeout`; include `timeout_seconds_or_unavailable`, `frames_completed`, `target_frames`, and partial output locations when available. Timeout is runtime/execution-limited evidence, not proof that the scene is physically invalid. For failed probe repair use `execution_limited_status=FAIL_AFTER_REPAIR`. Include `formal_execution_allowed`, `normalized_telemetry_row_written`, `paper_use_level`, and `recommended_final_status`.
25. For timeout, failed, manual-setup, and `FAIL_AFTER_REPAIR` rows, still write `normalized_telemetry_{case_slug}.csv` with the same columns used by successful runs. Fill unavailable quantities with `unavailable` and non-applicable paths with `not_applicable`; set `status_flag` to `timeout`, `failed`, `manual_setup_required`, or `FAIL_AFTER_REPAIR`. Do not omit the telemetry file or required columns merely because the run is execution-limited.
26. Print timestamped progress before each major stage and before each experiment combination, using the form `[timestamp] [solver:case:combo] stage - status: message`; also append the same information to `agent_progress.csv`. Keep each experiment combination as a separate progress section.
27. During solver execution, update terminal and `agent_progress.csv` frequently enough for live monitoring. The progress message must include `frame=<current_frame> total_frames=<target_frames>` when frame count is known, or `saved_obj_files=<count> total_frames=<target_frames>` when frame count must be inferred from mesh output files. For a frame-based run, progress should visibly advance from 0 to the target frame count inside that combination section before the next combination starts.
28. Collect stdout/stderr, execution log, generated file inventory, telemetry, mesh/keyframe outputs, obstacle/support outputs, probe/failure reports, repair reports, timeout reports, and final run reports if any.
29. Normalize telemetry. Use `unavailable` for missing fields and `not_applicable` for outputs that correctly do not exist in timeout or repair-failure rows.
30. Run final scene-integrity and scene-action checks before claim gating. Any `FAIL_SCENE_INTEGRITY`, `timeout`, or `FAIL_AFTER_REPAIR` row must block main-text physical-scene claims and recommend `not used in main text`.
31. Run metric/claim gate checks. Any scene/action failure or execution-limited status must block physical-scene claims even if solver returncode is 0.
32. Build or update the ClothBenchAgent benchmark-level artifact package.
33. Create human review checkpoints. `execution_human_review.md` must include case/solver/combo rows for native driver discovery, source-code capability understanding, baseline placement status, asset orientation status, position relation status, controlled-parameter diff status, scene mapping status, probe status, repair status, scene-integrity status, execution-limited status, execution status, telemetry status, metric interpretation, paper use level, author decision, required wording limits, and evidence artifacts.

## Allowed Agent Actions

{allowed_actions}

## Forbidden Physical Modifications

Do not modify:

{forbidden_modifications}

If you cannot verify whether a change touches physical logic, write `requires author verification`.

## Expected Artifacts

{expected_artifacts}

## Required Discovery And Repair Table Columns

`reference_scene_candidates.csv` must include:

`candidate_id,case_slug,candidate_type,file_or_entrypoint,scene_similarity,matched_scene_features,missing_scene_features,source_basis,selection_status,notes`

`solver_config_field_inventory.csv` must include:

`field_name,semantic_role,required_for_case,source_basis,source_file_or_function,example_value_or_code_path,available_for_mapping,human_review_required,notes`

`runner_parameter_inventory.csv` must include:

`parameter_name,parameter_type,accepted_by,required_for_case,source_basis,default_or_example_value,mapping_status,notes`

`scene_loader_capability_matrix.csv` must include:

`capability,required_for_case,available,source_basis,source_file_or_function,example_or_code_evidence,mapping_status,notes`

`asset_orientation_report.csv` must include:

`asset_id,role,orientation_reference_mode,project_up_axis,reference_asset,candidate_asset,reference_normal,candidate_normal_before,normal_dot_before,orientation_status_before,candidate_dominant_axis_before,contact_surface_status_before,upper_positive_up_area_before,upper_negative_up_area_before,face_winding_flipped,fixed_asset,candidate_normal_after,normal_dot_after,orientation_status_after,candidate_dominant_axis_after,contact_surface_status_after,upper_positive_up_area_after,upper_negative_up_area_after,physical_logic_modified,requires_author_verification,notes`

`asset_conversion_provenance.csv` must include:

`source_asset,derived_asset,conversion_type,reference_asset,orientation_reference_mode,project_up_axis,source_vertices,derived_vertices,derived_faces,source_sha256,derived_sha256,source_normal_or_orientation,derived_normal_before,derived_normal_after,functional_orientation_status,wedge_tip_status,face_winding_flipped,physical_logic_modified,notes`

`scene_adapter_patch_summary_attempt_N.csv` must include:

`attempt,failed_check,diagnosis,evidence_artifact,adapter_or_script_changed,change_type,physical_logic_modified,rerun_command,rerun_status,notes`

`baseline_placement_report.csv` must include:

`combo_id,object_pair,relation_type,baseline_value_or_description,solver_config_field_or_transform,evidence_artifact,check_status,notes`

`position_relation_report.csv` must include:

`combo_id,anchor_pair,source_object,target_object,source_bbox,target_bbox,projected_center_relation,normal_gap_or_clearance,coverage_or_contact_window,action_path_relation,position_relation_status,evidence_artifact,notes`

`position_invariant_diff_report.csv` must include:

`combo_id,baseline_combo_id,anchor_pair,declared_variables_changed,position_fields_compared,projected_center_delta,normal_gap_delta,coverage_or_contact_window_delta,unexpected_position_change_detected,position_invariant_status,evidence_artifact,notes`

`controlled_parameter_diff_report.csv` must include:

`combo_id,declared_variables_changed,invariant_fields_checked,unexpected_changes_detected,baseline_adapter_reference,formal_execution_allowed,human_review_required,notes`

`placement_repair_report.csv` must include:

`combo_id,attempt,failed_relation,diagnosis,repair_action,allowed_non_physical_repair,physical_logic_modified,post_repair_check_status,evidence_artifact,notes`

`scene_repair_summary.csv` must include:

`combo_id,attempt_count,initial_scene_action_status,final_scene_action_status,repair_performed,physical_logic_modified,formal_execution_allowed,paper_use_level,human_review_required,notes`

`execution_limited_summary.csv` must include:

`combo_id,execution_limited_status,reason,probe_status,repair_attempt_count,formal_execution_allowed,formal_execution_status,timeout_seconds_or_unavailable,frames_completed,target_frames,normalized_telemetry_row_written,paper_use_level,recommended_final_status,human_review_required,notes`

For timeout, failed, manual-setup, and `FAIL_AFTER_REPAIR` rows, `normalized_telemetry_{case_slug}.csv` must keep the same case telemetry columns as successful rows. Use `unavailable` for missing numeric quantities and `not_applicable` for non-existent mesh paths or outputs.

## Claim Boundary

The Agent orchestrates solver execution and benchmark artifact construction. The Agent does not validate physical correctness. Solver completion flags, contact proxies, geometric proxies, and runtime values must not be written as autonomous physical validation.
""".format(
        workspace=task["workspace"],
        case_slug=task["case_slug"],
        solver_repo=task["solver_repo"],
        canonical_scene_spec=task["canonical_scene_spec"],
        asset_manifest=task.get("asset_manifest", "unavailable"),
        canonical_asset_inventory=task.get("canonical_asset_inventory", "unavailable"),
        solver_reference_asset_inventory=task.get("solver_reference_asset_inventory", "unavailable"),
        asset_format_candidates=task.get("asset_format_candidates", "unavailable"),
        asset_selection_policy=task.get("asset_selection_policy", "unavailable"),
        asset_orientation_policy=task.get("asset_orientation_policy", "unavailable"),
        asset_orientation_tool=task.get("asset_orientation_tool", "unavailable"),
        asset_orientation_report_template=task.get("asset_orientation_report_template", "unavailable"),
        asset_conversion_provenance_template=task.get("asset_conversion_provenance_template", "unavailable"),
        asset_binding_summary=task.get("asset_binding_summary", "unavailable"),
        experiment_plan_summary=task.get("experiment_plan_summary", "unavailable"),
        scene_adapter_invariant_policy=task.get("scene_adapter_invariant_policy", "unavailable"),
        position_relation_contract=task.get("position_relation_contract", "unavailable"),
        formal_solver_timeout_policy=task.get("formal_solver_timeout_policy", "unavailable"),
        mode=task["mode"],
        agent_backend=task["agent_backend"],
        run_dir=task["run_dir"],
        task_contract=task.get("task_contract", "unavailable"),
        contract_validation_status=task.get("contract_validation_status", "unavailable"),
        contract_validation_report=task.get("contract_validation_report", "unavailable"),
        allow_build=task["execution_policy"]["allow_build"],
        allow_solver_execution=task["execution_policy"]["allow_solver_execution"],
        agent_instruction=task["execution_policy"]["agent_instruction"],
        formal_combo_timeout_seconds=task.get("formal_combo_timeout_seconds", "unavailable"),
        recommended_probe_timeout_seconds=task.get("recommended_probe_timeout_seconds", "unavailable"),
        recommended_solver_threads=task.get("recommended_solver_threads", "unavailable"),
        timeout_policy_note=task.get("timeout_policy_note", "unavailable"),
        allowed_actions=allowed,
        forbidden_modifications=forbidden,
        expected_artifacts=expected,
    )


def build_scene_agent_context(instance, mapping=None, feedback=None, procedures=None, skill_mode="on", repair_policy=None):
    """Same frozen semantics for initial mapping and evidence-driven repair.

    This is a construction view, not a second definition or a source of PASS.
    Private reference/label payloads are never included in the prompt view.
    """
    import copy
    from .contracts.scene_package import validate_instance
    validate_instance(instance)
    view = copy.deepcopy(instance)
    permitted = set(instance["access"]["construction_asset_ids"])
    for kind in ("assets", "references"):
        view[kind] = [a for a in view[kind] if a["visibility"] == "construction" and a["asset_id"] in permitted]
    view["sources"] = {key: value if value.get("visibility") == "construction" else {"withheld": True}
                       for key, value in view["sources"].items()}
    from .skill_runtime import build_skill_context, validate_skill_mode
    validate_skill_mode(skill_mode)
    if skill_mode == "off" and procedures:
        raise ValueError("Skill-off context cannot include procedure selections")
    task_type = "initial_scene_mapping" if feedback is None else "diagnostic_scene_repair"
    return {"task_type": task_type, "skill_mode": skill_mode,
            "skill": build_skill_context(task_type, procedures) if skill_mode == "on" else None,
            "frozen_instance_digest": instance["instance_digest"], "construction_view": view,
            "mapping": copy.deepcopy(mapping), "feedback": copy.deepcopy(feedback),
            "procedures": copy.deepcopy(procedures) if skill_mode == "on" else [],
            "repair_policy": copy.deepcopy(repair_policy or {}),
            "proposal_contract": {
                "version": "evidence-backed-json-patch-v1",
                "required_fields": ["type", "candidate_digest", "check_report_digest", "selection_reason", "alternatives",
                                    "check_ids", "cause", "cause_evidence", "causal_argument", "expected_effect", "recheck_ids", "operations"],
                "type": "patch (or investigation for a bounded evidence-gap report)",
                "diagnosis_refs": "Copy current candidate_digest and check_report_digest from feedback.",
                "check_ids": "Only current evidence-backed mandatory investigate_mapping issues may be repaired.",
                "cause_evidence_fields": ["path (repository-relative)", "sha256", "locator"],
                "operation_fields": ["operation=json_field_replace", "file_id", "pointer", "before", "after"],
                "operation_boundary": "Only exact allowlisted config fields; protected physics/solver fields remain forbidden.",
                "recheck_ids": "Include every target; harness reruns the required regression.",
                "procedure_fields": "on: eligible procedure_id/version required; off: omit both or use null.",
                "attempts": "Rejected and no-op patches consume the same shared three-attempt budget in both modes."},
            "instructions": ["Use only registered requirements; do not generate new acceptance rules.",
                             "Preserve frozen physics, permitted materials and repair boundaries.",
                             "Return evidence-backed proposals or evidence gaps, never final PASS or direct edits."]}


class SceneProposalCommand:
    """Bounded subprocess bridge to an externally sandboxed proposal-only agent."""
    def __new__(cls, command_file, output_root, cwd, total_seconds):
        from .contracts.strict_io import load
        spec = load(command_file)
        if isinstance(spec, dict) and spec.get('schema_version') == 'shared-proposal-command-v1':
            from .shared_proposal_budget import SharedProposalCommand
            return SharedProposalCommand(command_file, output_root, cwd, total_seconds)
        if isinstance(spec, dict):
            from .proposal_provider import IsolatedProposalCommand
            return IsolatedProposalCommand(command_file, output_root, cwd, total_seconds)
        return super().__new__(cls)

    def __init__(self, command_file, output_root, cwd, total_seconds):
        import json
        self.argv = json.loads(Path(command_file).read_text(encoding="utf-8"))
        if not isinstance(self.argv, list) or not self.argv or not all(isinstance(v, str) for v in self.argv):
            raise ValueError("proposal command file must contain an argv array")
        self.output_root, self.cwd = Path(output_root).resolve(), Path(cwd).resolve()
        self.remaining, self.calls = total_seconds, 0

    def __call__(self, context):
        import json
        import os
        from .scene_verifier.session import _run_process, BudgetExhausted
        from .contracts.scene_package import immutable_json
        if self.remaining <= 0:
            raise BudgetExhausted("proposal subprocess time budget exhausted")
        self.calls += 1
        output = self.output_root / ("call_{}".format(self.calls))
        output.mkdir(parents=True, exist_ok=False)
        from .skill_runtime import export_skill, validate_skill_mode
        mode = validate_skill_mode(context["skill_mode"])
        skill_dir = output / "skill" / "scene-mapping"
        if mode == "on":
            exported = export_skill(skill_dir, expected_digest=context["skill"]["bundle_digest"])
            immutable_json(output / "skill_bundle.json", exported)
        elif context.get("skill") is not None or context.get("procedures"):
            raise ValueError("Skill-off subprocess context contains Skill material")
        immutable_json(output / "context.json", context)
        env = dict(os.environ, CBA_CONTEXT_PATH=str(output / "context.json"), CBA_PROPOSAL_PATH=str(output / "proposal.json"),
                   CBA_SKILL_MODE=mode)
        env.pop("CBA_SKILL_DIR", None)  # inherited on-arm path must not leak into off
        if mode == "on":
            env["CBA_SKILL_DIR"] = str(skill_dir)
        result = _run_process(self.argv, self.cwd, env,
                              min(self.remaining, context["agent_call_timeout_seconds"]), output)
        self.remaining -= result["wall_seconds"]
        immutable_json(output / "agent_execution.json", result)
        from .skill_runtime import load_skill_bundle
        if ((mode == "on" and load_skill_bundle(skill_dir)["bundle_digest"] != context["skill"]["bundle_digest"]) or
                (mode == "off" and (output / "skill").exists()) or
                json.loads((output / "context.json").read_text(encoding="utf-8")) != context):
            raise ValueError("agent modified its supplied Skill or context snapshot")
        if result["timed_out"]:
            raise BudgetExhausted("proposal subprocess timed out")
        if result["returncode"] != 0:
            raise RuntimeError("proposal subprocess failed; stderr preserved")
        proposal_path = output / "proposal.json"
        if proposal_path.is_symlink():
            raise ValueError("agent proposal may not redirect to another file")
        return json.loads(proposal_path.read_text(encoding="utf-8"))


def create_agent_run_bundle(
    workspace: Path,
    case_slug: str,
    solver_repo: str,
    canonical_scene: str = None,
    mode: str = "execute",
    agent_backend: str = "codex",
    run_label: str = None,
    output_root: str = None,
    task_contract: str = None,
    contract_validation_report: str = None,
    contract_validation_report_md: str = None,
    contract_validation_status: str = None,
    skill_mode: str = "on",
):
    from .skill_runtime import validate_skill_mode
    validate_skill_mode(skill_mode)
    workspace = Path(workspace).resolve()
    case_dir = _case_dir(workspace, case_slug)
    solver_repo_path = Path(solver_repo).resolve()
    canonical_scene_path = _read_canonical_scene(canonical_scene)
    if mode not in ("plan", "dry-run", "execute"):
        raise ValueError("mode must be one of: plan, dry-run, execute")

    case_meta = read_json(case_dir / "case.json")
    scene_meta = case_meta.get("canonical_scene_spec", {})
    if not isinstance(scene_meta, dict):
        scene_meta = {}
    timeout_policy = scene_meta.get("formal_solver_timeout_policy", {})
    if not isinstance(timeout_policy, dict):
        timeout_policy = {}
    formal_combo_timeout = timeout_policy.get("formal_combo_timeout_seconds", "unavailable")
    timeout_policy_note = timeout_policy.get("rationale", "unavailable")
    recommended_probe_timeout = _recommended_probe_timeout_seconds(
        case_meta.get("solver", "unavailable"),
        case_slug,
        formal_combo_timeout,
    )
    recommended_threads = _recommended_solver_threads()
    root = Path(output_root).resolve() if output_root else workspace / "agent_runs"
    run_dir = ensure_dir(root / _run_label(case_slug, run_label))
    existing_manifest = run_dir / "command_manifest.json"
    if existing_manifest.exists() and read_json(existing_manifest).get("skill_mode", "on") != skill_mode:
        raise ValueError("cannot change Skill mode in an existing task bundle; use a new run label")
    if skill_mode == "off" and any((run_dir / name).exists() for name in ("skills", "scene_mapping_skill_context.json")):
        raise ValueError("Skill-off output contains old Skill resources; use a new run label")
    copied_contract = "unavailable"
    copied_report = "unavailable"
    copied_report_md = "unavailable"
    if task_contract:
        src = Path(task_contract)
        if src.exists():
            copied_contract = str(run_dir / "task_contract.yaml")
            shutil.copy2(str(src), copied_contract)
    if contract_validation_report:
        src = Path(contract_validation_report)
        if src.exists():
            copied_report = str(run_dir / "contract_validation_report.json")
            shutil.copy2(str(src), copied_report)
    if contract_validation_report_md:
        src = Path(contract_validation_report_md)
        if src.exists():
            copied_report_md = str(run_dir / "contract_validation_report.md")
            shutil.copy2(str(src), copied_report_md)

    expected_rows = _expected_artifacts(run_dir, case_slug)
    evidence_protocol = None
    if copied_contract != "unavailable":
        from .contracts.validate_contract import load_contract
        evidence_protocol = load_contract(copied_contract).get("execution_policy", {}).get("evidence_protocol")
    task = {
        "task_type": "clothbenchagent_agent_run_bundle",
        "workspace": str(workspace),
        "case_slug": case_slug,
        "case_name": case_meta.get("case_name", case_slug),
        "solver": case_meta.get("solver", "unavailable"),
        "solver_repo": str(solver_repo_path),
        "solver_repo_exists": solver_repo_path.exists(),
        "canonical_scene_spec": canonical_scene_path,
        "asset_manifest": scene_meta.get("asset_manifest", "unavailable"),
        "canonical_asset_inventory": scene_meta.get("canonical_asset_inventory", "unavailable"),
        "solver_reference_asset_inventory": scene_meta.get("solver_reference_asset_inventory", "unavailable"),
        "asset_format_candidates": scene_meta.get("asset_format_candidates", "unavailable"),
        "asset_selection_policy": scene_meta.get("asset_selection_policy", "unavailable"),
        "asset_orientation_policy": scene_meta.get("asset_orientation_policy", "unavailable"),
        "asset_orientation_tool": scene_meta.get("asset_orientation_tool", "unavailable"),
        "asset_orientation_report_template": scene_meta.get("asset_orientation_report_template", "unavailable"),
        "asset_conversion_provenance_template": scene_meta.get("asset_conversion_provenance_template", "unavailable"),
        "asset_binding_summary": scene_meta.get("asset_binding_summary", "unavailable"),
        "experiment_plan_summary": scene_meta.get("experiment_plan_summary", "unavailable"),
        "scene_adapter_invariant_policy": scene_meta.get("scene_adapter_invariant_policy", "unavailable"),
        "position_relation_contract": scene_meta.get("position_relation_contract", "unavailable"),
        "formal_solver_timeout_policy": timeout_policy or "unavailable",
        "formal_combo_timeout_seconds": formal_combo_timeout,
        "recommended_probe_timeout_seconds": recommended_probe_timeout,
        "recommended_solver_threads": recommended_threads,
        "timeout_policy_note": timeout_policy_note,
        "scene_spec_version": case_meta.get("scene_spec_version", "unavailable"),
        "asset_library_version": case_meta.get("asset_library_version", "unavailable"),
        "primary_combination": case_meta.get("primary_combination", "unavailable"),
        "experiment_plan": case_meta.get("experiment_plan", []),
        "mode": mode,
        "agent_backend": agent_backend,
        "run_dir": str(run_dir),
        "task_contract": copied_contract,
        "contract_validation_report": copied_report,
        "contract_validation_report_md": copied_report_md,
        "contract_validation_status": contract_validation_status or "unavailable",
        "execution_policy": _execution_policy(mode, evidence_protocol),
        "allowed_agent_actions": [
            "repository inspection",
            "README/build instruction parsing",
            "build artifact detection",
            "README-constrained build/configuration attempt",
            "native driver discovery before scene mapping",
            "source-code capability extraction before scene mapping",
            "mimic-and-transfer solver-specific scene adapter generation",
            "baseline scene adapter construction before parameter sweeps",
            "per-case position relation contract checking before formal execution",
            "controlled-variable scene adapter derivation",
            "non-physical placement normalization that preserves canonical scene relations",
            "mesh orientation and OBJ face-winding check or correction for generated adapter assets",
            "bounded non-physical scene-adapter repair after failed probe",
            "scene mapping report generation",
            "preflight checking",
            "short probe execution before formal execution",
            "scene/action integrity checking before formal execution",
            "solver execution orchestration when allowed",
            "execution artifact collection",
            "telemetry normalization",
            "metric and claim audit",
            "benchmark-level artifact package generation",
            "human review checkpoint generation",
        ],
        "forbidden_physical_modifications": list(FORBIDDEN_PHYSICAL_MODIFICATIONS),
        "expected_artifacts": expected_rows,
        "status": {
            "agent_task_bundle_created": "yes",
            "agent_has_executed": "no",
            "solver_execution_status": "not started by this CLI command",
            "notes": "This command creates the constrained Agent task bundle. External Agent runtime or the current Codex session must execute it.",
        },
    }

    task["skill_mode"] = skill_mode
    task["scene_mapping_skill"] = None
    task["external_skill_access"] = "not_isolated_by_this_switch"
    skill_prompt = ""
    if skill_mode == "on":
        from .skill_runtime import build_skill_context, export_skill
        skill = build_skill_context("legacy_scene_preparation")
        exported = export_skill(run_dir / "skills" / "scene-mapping", expected_digest=skill["bundle_digest"])
        task["scene_mapping_skill"] = {key: skill[key] for key in ("name", "version", "bundle_digest")}
        task["scene_mapping_skill"]["resource_root"] = exported["output"]
        write_json(run_dir / "scene_mapping_skill_context.json", skill)
        skill_prompt = ("\n\n## Scene Mapping Skill (preparation only; not execution permission)\n\n"
                        "Use $scene-mapping for mapping and source investigation. "
                        "This legacy bundle is not the frozen-instance repair interface. "
                        "Full versioned resources: " + exported["output"] + "\n\n" +
                        "\n\n".join("### " + name + "\n\n" + skill["resources"][name]
                                     for name in skill["loaded_resource_paths"]))
    write_yaml(run_dir / "agent_task_spec.yaml", task)
    write_text(run_dir / "agent_prompt.md", _prompt_text(task) + skill_prompt)
    write_json(run_dir / "command_manifest.json", task)
    write_csv(run_dir / "expected_artifacts.csv", EXPECTED_ARTIFACT_FIELDS, expected_rows)
    write_json(run_dir / "run_status.json", task["status"])

    write_json(
        case_dir / "agent_run_request.json",
        {
            "latest_agent_run_dir": str(run_dir),
            "mode": mode,
            "agent_backend": agent_backend,
            "skill_mode": skill_mode,
            "solver_repo": str(solver_repo_path),
            "canonical_scene_spec": canonical_scene_path,
            "agent_task_bundle_created": "yes",
            "agent_has_executed": "no",
            "task_contract": copied_contract,
            "contract_validation_report": copied_report,
            "contract_validation_status": contract_validation_status or "unavailable",
        },
    )

    return run_dir
