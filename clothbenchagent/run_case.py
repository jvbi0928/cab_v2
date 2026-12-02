from datetime import datetime
from pathlib import Path
import csv
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time

from .agent_run import create_agent_run_bundle
from .contracts import build_task_contract, write_contract_bundle
from .asset_orientation import ASSET_ORIENTATION_REPORT_FIELDS
from .registered_adapters import install_argus_sharp_edge_adapter
from .scaffold import scaffold_case, scaffold_workspace
from .utils import ensure_dir, read_json, slugify, write_csv, write_json, write_text


CANONICAL_SCENE_DIR = Path(__file__).resolve().parent / "canonical_scenes"
ASSET_LIBRARY_DIR = Path(__file__).resolve().parent / "asset_library"
ASSET_LIBRARY_MANIFEST = ASSET_LIBRARY_DIR / "asset_manifest.yaml"
PACKAGE_ASSET_DIR = Path(__file__).resolve().parent / "assets"
PACKAGE_CANONICAL_ASSET_DIR = Path(__file__).resolve().parent / "assets" / "canonical"
PACKAGE_SOLVER_REFERENCE_ASSET_DIR = Path(__file__).resolve().parent / "assets" / "solver_reference"
SCENE_SPEC_VERSION = "scene-spec-v0.4"
ASSET_LIBRARY_VERSION = "asset-library-v0.3"


def _scene_spec_version_for_case(case_slug, case_cfg=None):
    cfg = case_cfg
    if cfg is None:
        cfg = BUILTIN_CASES.get(case_slug, {}) if "BUILTIN_CASES" in globals() else {}
    scene_file = cfg.get("scene_file")
    if not scene_file:
        return SCENE_SPEC_VERSION
    scene_path = CANONICAL_SCENE_DIR / scene_file
    try:
        for line in scene_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("scene_spec_version:"):
                value = stripped.split(":", 1)[1].strip().strip("'\"")
                return value or SCENE_SPEC_VERSION
    except OSError:
        pass
    return SCENE_SPEC_VERSION


def _scene_adapter_invariant_policy(case_slug=None):
    policy = {
        "applies_to_all_builtin_cases": "yes",
        "purpose": "prevent each experiment combination from becoming an independently guessed scene mapping",
        "baseline_mapping_required": "yes",
        "baseline_combo_selection": "use the declared primary combination when available; otherwise use the simplest required combo that can exercise the intended action",
        "baseline_acceptance_gate": [
            "native or case-similar driver inspected before adapter creation",
            "source-code-supported scene/config fields inventoried before adapter creation",
            "required objects and actions mapped into solver-effective fields",
            "support/obstacle orientation and semantic roles recorded",
            "initial normal gap recorded for contact-relevant object pairs",
            "projected center relation recorded for contact-relevant object pairs",
            "support or obstacle coverage recorded where applicable",
            "friction/contact field binding recorded where applicable",
            "generated or converted mesh face orientation checked against solver-native, project-wide convention, or functional contact-surface evidence",
            "short probe passes scene/action integrity before formal rows",
        ],
        "controlled_parameter_policy": {
            "experiment_plan_is_source_of_declared_variables": "yes",
            "only_declared_variables_may_change_between_combos": "yes",
            "invariant_fields_must_be_inherited_from_accepted_baseline": "yes",
            "diff_report_required": "controlled_parameter_diff_report.csv",
        },
        "placement_normalization_required": {
            "resolution_or_asset_change": "preserve accepted baseline semantic relations instead of reusing raw mesh coordinates",
            "preserve_relations": [
                "projected center against support/obstacle",
                "initial normal gap",
                "tangential alignment",
                "support or obstacle coverage",
                "stack layer spacing",
                "distinct layer identity when the scene specifies multiple layers",
                "sphere/wedge/support relation",
                "intended motion direction",
            ],
        },
        "contact_evidence_policy": {
            "applies_to": "creep_test, sharp_edge_drag, multilayer_sphere_contact",
            "policy": "initial separation is allowed when specified; contact-action thresholds may be solver-specific and proxy-level, but no contact evidence in the expected contact window is a blocking scene failure",
            "expected_contact_window": {
                "creep_test": "after the cloth settles from the small initial clearance onto the inclined plane",
                "sharp_edge_drag": "during the hold/settling phase or subsequent wedge-drag window",
                "multilayer_sphere_contact": "after the sphere descends to the stack and during the loading/contact window",
            },
            "accepted_contact_evidence": [
                "solver contact count or contact pair log",
                "normalized telemetry contact_proxy_count > 0",
                "solver-native collision/contact event log",
                "author-verifiable equivalent contact proxy",
            ],
        },
        "bounded_repair_allowed": [
            "asset path or supported format selection",
            "coordinate-axis mapping",
            "mesh face-winding correction for generated or converted adapter assets",
            "scale/translate/rotate in solver-specific scene adapter",
            "scene-adapter field name or runner argument binding",
            "fixed-handle or DBC scene mapping",
            "obstacle/sphere/wedge/plane binding",
            "logging/export/parser/postprocess",
        ],
        "forbidden_repair": [
            "contact formulation",
            "friction law",
            "material model",
            "time integration scheme",
            "collision response logic",
            "solver stopping criteria",
        ],
        "required_artifacts": [
            "baseline_scene_adapter.json",
            "baseline_placement_report.csv",
            "asset_orientation_report.csv",
            "asset_conversion_provenance.csv",
            "controlled_parameter_diff_report.csv",
            "placement_repair_report.csv",
        ],
        "failure_policy": {
            "after_two_failed_repairs": "record FAIL_AFTER_REPAIR and mapping-failure evidence; do not present as valid main physical result",
            "timeout_after_valid_mapping": "record timeout/runtime limitation for the declared variable; do not change unrelated physical parameters to force success",
        },
    }
    if case_slug == "multilayer_sphere_contact":
        policy["applies_to_all_builtin_cases"] = "no"
        policy["applies_to_case"] = "multilayer_sphere_contact"
        policy["baseline_combo_selection"] = (
            "use multilayer_primary_5layers as the baseline when possible; "
            "derive quick/enhanced rows by changing only the declared sphere_translate_y and other declared variables"
        )
        policy["baseline_acceptance_gate"].extend(
            [
                "support/up axis mapping recorded; for native C-IPC FEMShell this is Y with gravity (0,-9.81,0)",
                "fixed base/support height recorded as base_translate_y=0 or solver-mapped equivalent",
                "five free-layer heights recorded explicitly as free_layer_heights_y=[0.1,0.2,0.3,0.4,0.5] after axis mapping, with layer_spacing=0.1",
                "sphere translated center height recorded from the declared row, using 1.55 quick, 1.75 primary, and 1.95 enhanced; this value is separate from visible sphere-bottom clearance",
                "sphere scale/radius and sphere_bottom_to_top_layer_clearance recorded so center height, scaled geometry, and visible separation are not conflated",
            ]
        )
        policy["placement_normalization_required"]["preserve_relations"].extend(
            [
                "base height and five free-layer height sequence along mapped up axis",
                "sphere translated center height for each declared combo",
                "sphere scale/radius and bottom-to-top-layer clearance",
            ]
        )
    if case_slug == "gpu_contact_scalability":
        policy["applies_to_all_builtin_cases"] = "no"
        policy["applies_to_case"] = "gpu_contact_scalability"
        policy["baseline_combo_selection"] = (
            "use gpu_trackC_square57 as the Track C dense-contact baseline/primary adapter; "
            "derive gpu_trackC_square41 and gpu_trackC_square81 by changing only the declared resolution/mesh tier and output paths"
        )
        policy["baseline_acceptance_gate"] = [
            "native Track C dense cloth-cube pile driver inspected before adapter creation, or native-driver absence recorded before source-supported construction fallback",
            "source-code-supported scene/config fields inventoried before adapter creation",
            "requested square mesh tier and dense cube/body paths mapped into solver-effective fields",
            "dense cube/body count and stack dimensions recorded; synthesized fallback must use at least 8x8x15 dense bodies or record mapping failure",
            "dense cube/body scale, per-axis spacing, and effective visible vertical layer spacing recorded; synthesized fallback must preserve native-like dense spacing, with in-plane spacing about scale/2 and visible layer height difference about scale/2. If using a two-stack layout, record per-stack Y stride and the interleaved offset_y=scale/2; if using one stack, set Y spacing about scale/2",
            "cloth material, bend/stiffness, thickness, density, strain parameter, per-body/importer Young modulus if applicable, and timestep recorded from source/runtime metadata; synthesized fallback must preserve these source defaults rather than tuning cloth deformation",
            "dense cube/body bbox extends above the initial cloth plane; all-below-cloth support grids are invalid",
            "no Track A low-contact, Track B sharp/wedge-contact, ramp, plane, twisting-mat, or unrelated default GUI scene substituted for Track C",
            "noninteractive 140-frame execution path recorded, or mapping failure recorded if unavailable",
            "short probe passes dense-contact scene/action integrity before formal rows",
        ]
        policy["placement_normalization_required"] = {
            "resolution_or_asset_change": "preserve accepted Track C dense-contact semantic relations instead of reusing raw mesh coordinates",
            "preserve_relations": [
                "selected native Track C scene branch or synthesized source-supported Track C adapter identity",
                "dense contact body identity and transform",
                "dense contact body count and stack dimensions",
                "dense contact body scale and spacing density",
                "source/default cloth material, bend/thickness/density/strain, cloth importer/body Young modulus, and timestep values",
                "cloth/body relative placement",
                "dense body vertical relation above the cloth plane",
                "gravity/up-axis convention",
                "contact/friction field binding",
                "140-frame horizon policy",
            ],
        }
        policy["contact_evidence_policy"] = {
            "applies_to": "gpu_contact_scalability",
            "policy": (
            "contact-count telemetry may be solver-specific and proxy-level, but a valid Track C mapping must use "
            "a native or source-code-supported synthesized dense cloth-cube pile scene or record mapping/runtime unavailable"
            ),
            "accepted_contact_evidence": [
                "solver contact count or contact pair log",
                "normalized telemetry contact_proxy_count > 0",
                "solver-native collision/contact event log",
                "author-verifiable equivalent contact proxy",
            ],
        }
        policy["bounded_repair_allowed"] = [
            "asset path or supported format selection for framework-local Codim square41/square57/square81 OBJ assets and dense body assets",
            "coordinate-axis mapping",
            "mesh face-winding correction for generated or converted adapter assets",
            "scale/translate/rotate in solver-specific scene adapter",
            "scene-adapter field name or runner argument binding",
            "non-physical runner selector or wrapper for an existing native Track C dense-contact scene branch or source-supported synthesized Track C adapter",
            "logging/export/parser/postprocess",
        ]
        policy["runner_adapter_policy"] = {
            "may_add_nonphysical_runner_selector": "yes",
            "selector_scope": "select an existing solver-native Track C dense cloth-cube pile branch when available; otherwise synthesize a Track C dense cloth-cube adapter only from source-inventoried solver capabilities, bind framework-local Codim square41/square57/square81 OBJ mesh paths and dense body stack assets at native Track C density, set the 140-frame horizon, and route output/export paths",
            "if_only_unrelated_default_scene_is_executable": "record scene_mapping_unavailable instead of executing the unrelated scene as a valid result",
        }
        policy["failure_policy"]["timeout_after_valid_mapping"] = (
            "record timeout/runtime limitation for the declared resolution tier; do not change unrelated physical parameters to force success"
        )
    return policy


def _scene_adapter_invariant_policy_yaml(case_slug=None):
    if case_slug == "gpu_contact_scalability":
        return """
scene_adapter_invariant_policy:
  applies_to_all_builtin_cases: no
  applies_to_case: gpu_contact_scalability
  purpose: prevent the Track C square41/square57/square81 rows from becoming independently guessed scene mappings
  baseline_mapping_required: yes
  baseline_combo_selection: use gpu_trackC_square57 as the Track C dense-contact baseline/primary adapter; derive gpu_trackC_square41 and gpu_trackC_square81 by changing only the declared resolution/mesh tier and output paths
  baseline_acceptance_gate:
    - native Track C dense cloth-cube pile driver inspected before adapter creation, or native-driver absence recorded before source-supported construction fallback
    - source-code-supported scene/config fields inventoried before adapter creation
    - requested square mesh tier and dense cube/body paths mapped into solver-effective fields
    - dense cube/body count and stack dimensions recorded; synthesized fallback must use at least 8x8x15 dense bodies or record mapping failure
    - dense cube/body scale, per-axis spacing, and effective visible vertical layer spacing recorded; synthesized fallback must preserve native-like dense spacing, with in-plane spacing about scale/2 and visible layer height difference about scale/2. If using a two-stack layout, record per-stack Y stride and the interleaved offset_y=scale/2; if using one stack, set Y spacing about scale/2
    - cloth material, bend/stiffness, thickness, density, strain parameter, per-body/importer Young modulus if applicable, and timestep recorded from source/runtime metadata; synthesized fallback must preserve these source defaults rather than tuning cloth deformation
    - dense cube/body bbox extends above the initial cloth plane; all-below-cloth support grids are invalid
    - no Track A low-contact, Track B sharp/wedge-contact, ramp, plane, twisting-mat, or unrelated default GUI scene substituted for Track C
    - noninteractive 140-frame execution path recorded, or mapping failure recorded if unavailable
    - short probe passes dense-contact scene/action integrity before formal rows
  controlled_parameter_policy:
    experiment_plan_is_source_of_declared_variables: yes
    only_declared_variables_may_change_between_combos: yes
    invariant_fields_must_be_inherited_from_accepted_baseline: yes
    diff_report_required: controlled_parameter_diff_report.csv
  placement_normalization_required:
    resolution_or_asset_change: preserve accepted Track C dense-contact semantic relations instead of reusing raw mesh coordinates
    preserve_relations:
      - selected native Track C scene branch or synthesized source-supported Track C adapter identity
      - dense contact body identity and transform
      - dense contact body count and stack dimensions
      - dense contact body scale and spacing density
      - source/default cloth material, bend/thickness/density/strain, cloth importer/body Young modulus, and timestep values
      - cloth/body relative placement
      - dense body vertical relation above the cloth plane
      - gravity/up-axis convention
      - contact/friction field binding
      - 140-frame horizon policy
  contact_evidence_policy:
    applies_to: gpu_contact_scalability
    policy: contact-count telemetry may be solver-specific and proxy-level, but a valid Track C mapping must use a native or source-code-supported synthesized dense cloth-cube pile scene or record mapping/runtime unavailable
    accepted_contact_evidence:
      - solver contact count or contact pair log
      - normalized telemetry contact_proxy_count > 0
      - solver-native collision/contact event log
      - author-verifiable equivalent contact proxy
  bounded_repair_allowed:
    - asset path or supported format selection for framework-local Codim square41/square57/square81 OBJ assets and dense body assets
    - coordinate-axis mapping
    - mesh face-winding correction for generated or converted adapter assets
    - scale/translate/rotate in solver-specific scene adapter
    - scene-adapter field name or runner argument binding
    - non-physical runner selector or wrapper for an existing native Track C dense-contact scene branch or source-supported synthesized Track C adapter
    - logging/export/parser/postprocess
  runner_adapter_policy:
    may_add_nonphysical_runner_selector: yes
    selector_scope: select an existing solver-native Track C dense cloth-cube pile branch when available; otherwise synthesize a Track C dense cloth-cube adapter only from source-inventoried solver capabilities, bind framework-local Codim square41/square57/square81 OBJ mesh paths and dense body stack assets at native Track C density, set the 140-frame horizon, and route output/export paths
    if_only_unrelated_default_scene_is_executable: record scene_mapping_unavailable instead of executing the unrelated scene as a valid result
  forbidden_repair:
    - contact formulation
    - friction law
    - material model
    - time integration scheme
    - collision response logic
    - solver stopping criteria
    - dense-contact scene semantics
  required_artifacts:
    - baseline_scene_adapter.json
    - baseline_placement_report.csv
    - asset_orientation_report.csv
    - asset_conversion_provenance.csv
    - controlled_parameter_diff_report.csv
    - placement_repair_report.csv
  failure_policy:
    after_two_failed_repairs: record FAIL_AFTER_REPAIR and mapping-failure evidence; do not present as valid main physical result
    timeout_after_valid_mapping: record timeout/runtime limitation for the declared resolution tier; do not change unrelated physical parameters to force success
"""
    return """
scene_adapter_invariant_policy:
  applies_to_all_builtin_cases: yes
  purpose: prevent each experiment combination from becoming an independently guessed scene mapping
  baseline_mapping_required: yes
  baseline_combo_selection: use declared primary combination when available; otherwise use the simplest required combo that exercises the intended action
  baseline_acceptance_gate:
    - native or case-similar driver inspected before adapter creation
    - source-code-supported scene/config fields inventoried before adapter creation
    - required objects and actions mapped into solver-effective fields
    - support/obstacle orientation and semantic roles recorded
    - initial normal gap recorded for contact-relevant object pairs
    - projected center relation recorded for contact-relevant object pairs
    - support or obstacle coverage recorded where applicable
    - friction/contact field binding recorded where applicable
    - generated or converted mesh face orientation checked against solver-native, project-wide convention, or functional contact-surface evidence
    - short probe passes scene/action integrity before formal rows
  controlled_parameter_policy:
    experiment_plan_is_source_of_declared_variables: yes
    only_declared_variables_may_change_between_combos: yes
    invariant_fields_must_be_inherited_from_accepted_baseline: yes
    diff_report_required: controlled_parameter_diff_report.csv
  placement_normalization_required:
    resolution_or_asset_change: preserve accepted baseline semantic relations instead of reusing raw mesh coordinates
    preserve_relations:
      - projected center against support/obstacle
      - initial normal gap
      - tangential alignment
      - support or obstacle coverage
      - stack layer spacing
      - distinct layer identity when the scene specifies multiple layers
      - sphere/wedge/support relation
      - intended motion direction
  contact_evidence_policy:
    applies_to: creep_test, sharp_edge_drag, multilayer_sphere_contact
    policy: initial separation is allowed when specified; contact-action thresholds may be solver-specific and proxy-level, but no contact evidence in the expected contact window is a blocking scene failure
    expected_contact_window:
      creep_test: after the cloth settles from the small initial clearance onto the inclined plane
      sharp_edge_drag: during the hold/settling phase or subsequent wedge-drag window
      multilayer_sphere_contact: after the sphere descends to the stack and during the loading/contact window
    accepted_contact_evidence:
      - solver contact count or contact pair log
      - normalized telemetry contact_proxy_count > 0
      - solver-native collision/contact event log
      - author-verifiable equivalent contact proxy
  bounded_repair_allowed:
    - asset path or supported format selection
    - coordinate-axis mapping
    - mesh face-winding correction for generated or converted adapter assets
    - scale/translate/rotate in solver-specific scene adapter
    - scene-adapter field name or runner argument binding
    - fixed-handle or DBC scene mapping
    - obstacle/sphere/wedge/plane binding
    - logging/export/parser/postprocess
  forbidden_repair:
    - contact formulation
    - friction law
    - material model
    - time integration scheme
    - collision response logic
    - solver stopping criteria
  required_artifacts:
    - baseline_scene_adapter.json
    - baseline_placement_report.csv
    - asset_orientation_report.csv
    - asset_conversion_provenance.csv
    - controlled_parameter_diff_report.csv
    - placement_repair_report.csv
  failure_policy:
    after_two_failed_repairs: record FAIL_AFTER_REPAIR and mapping-failure evidence; do not present as valid main physical result
    timeout_after_valid_mapping: record timeout/runtime limitation for the declared variable; do not change unrelated physical parameters to force success
"""


def _position_relation_contract(case_slug):
    common = {
        "contract_type": "solver_mapped_position_anchor_contract",
        "coordinate_system_note": "Agent must infer solver coordinate axes from native examples/source code and report any axis conversion.",
        "bbox_measurement_required": "yes",
        "position_report_required": "position_relation_report.csv",
        "position_diff_report_required": "position_invariant_diff_report.csv",
        "pass_fail_basis": "object existence is insufficient; mapped relative placement and intended action must be plausible before formal execution",
    }
    if case_slug == "creep_test":
        common.update(
            {
                "anchor_pairs": [
                    {
                        "pair_id": "cloth_on_inclined_support",
                        "source_object": "cloth_patch",
                        "target_object": "inclined_plane_or_solver_equivalent_support",
                        "required_relation": "cloth must start with a small positive clearance above the inclined support, with its projected center inside the support footprint; it should settle onto the plane under gravity rather than start far away or miss the support",
                        "invariant_across_combos": [
                            "support inclination",
                            "cloth-support projected center relation",
                            "small positive initial cloth-support normal gap policy",
                            "support coverage of cloth footprint",
                            "gravity direction relative to support downslope direction",
                        ],
                        "declared_variables_allowed_to_change": [
                            "cloth resolution",
                            "dt_seconds",
                            "friction",
                            "frame_count",
                        ],
                    }
                ],
                "probe_action_check": "cloth may drop a small distance onto the inclined plane, then must remain supported; sliding or sticking is acceptable, but unsupported vertical freefall or missing the plane is not",
            }
        )
        return common
    if case_slug == "sharp_edge_drag":
        common.update(
            {
                "anchor_pairs": [
                    {
                        "pair_id": "cloth_settles_on_moving_clean_wedge",
                        "source_object": "cloth_patch",
                        "target_object": "clean_wedge_or_solver_equivalent_sharp_edge_obstacle",
                        "required_relation": "cloth must start above clean_wedge, settle onto it during the hold phase, and remain in a plausible contact window when the wedge moves along the drag path",
                        "invariant_across_combos": [
                            "wedge/edge orientation",
                            "cloth-wedge projected center/contact-window relation",
                            "small initial cloth-wedge clearance policy",
                            "hold-before-drag phase",
                            "wedge drag direction and distance",
                            "no floor collider unless author confirms equivalence",
                            "contact evidence during wedge-drag frames",
                        ],
                        "declared_variables_allowed_to_change": [
                            "cloth resolution",
                            "friction",
                            "frame_count",
                        ],
                    }
                ],
                "probe_action_check": "clean_wedge must be present; cloth may settle onto it during hold frames; wedge must then move/drag while contact evidence is recorded in the hold/drag contact window; missing contact in that window is a blocking scene failure",
            }
        )
        return common
    if case_slug == "multilayer_sphere_contact":
        common.update(
            {
                "anchor_pairs": [
                    {
                        "pair_id": "cloth_stack_on_fixed_base",
                        "source_object": "five_layer_cloth_stack",
                        "target_object": "fixed_base_or_solver_equivalent_support",
                        "required_relation": "five physically distinguishable free layers must be stacked above a fixed base/support with the same projected center axis as the base and sphere, preserved layer spacing, and distinct rotations around the shared stack center; after support/up-axis mapping, the C-IPC/CAB reference has fixed base translate height 0 and five free-layer heights [0.1, 0.2, 0.3, 0.4, 0.5] with layer_spacing=0.1; the fixed base/support must remain close to the unrotated cloth-patch physical size, not a tiny pedestal, and its orientation must be distinct from the five free-layer orientations; for C-IPC A1, the base/support must be constrained as the complete bottom cloth component using component/range DBC evidence, e.g. the native-style broad set_DBC_with_range over the base component, not a thin near-y=0 slab; a single merged/remeshed cloth representation is acceptable only if layer identity, layer spacing, center alignment, fixed-base component range, and per-layer rotation evidence are preserved in solver-effective fields or exported diagnostics",
                        "invariant_across_combos": [
                            "base fixed support status",
                            "stack projected center alignment",
                            "base/free-layer/sphere projected center axis alignment",
                            "free layer count and identity evidence",
                            "layer spacing policy",
                            "mapped base height and five free-layer height sequence [0.1, 0.2, 0.3, 0.4, 0.5]",
                            "base support footprint comparable to the unrotated cloth patch, not an arbitrarily small pedestal",
                            "base support orientation distinct from free-layer rotations",
                            "per-layer rotation schedule",
                            "fixed base supports central region but does not cover the full rotated-layer bounding footprint",
                            "C-IPC base component DBC covers the complete fixed_base component rather than a thin spatial slab",
                            "fixed_base bbox, projected center, and support-axis height remain invariant between shell0 and probe/formal output frames",
                            "rotated free-layer overhang beyond support footprint due to layer rotation around the shared center",
                            "vertical/support axis mapping",
                            "contact evidence among base/free layers or equivalent stack contact proxy",
                        ],
                        "declared_variables_allowed_to_change": [
                            "sphere_translate_y",
                            "dt_seconds",
                            "friction",
                            "frame_count",
                        ],
                    },
                    {
                        "pair_id": "sphere_above_cloth_stack",
                        "source_object": "sphere_loading_body",
                        "target_object": "five_layer_cloth_stack",
                        "required_relation": "elastic sphere/loading body must start above the same projected center axis as the base/support and five free layers, with a recorded initial separation, and visibly fall/load downward toward the stack until sphere-stack contact occurs; sphere translated center height may change only through declared sphere_translate_y rows, using 1.55 quick/mild, 1.75 primary, and 1.95 enhanced/hard. For native C-IPC's 5-layer mapping, the primary formula is 1 + 0.15 + 0.1*(5+1) = 1.75. Record this translated center height separately from sphere scale/radius and sphere-bottom-to-top-layer clearance. For C-IPC A1, the accepted primary sphere mapping is the native-style volumetric elastic sphere loaded from Projects/FEM/input/sphere1K.vtk through add_object_3D or a solver-equivalent 3D elastic object API; using Projects/FEMShell/input/sphere1K_0.3.obj through add_shell_3D as the main loading body is a scene-mapping failure when the VTK/add_object_3D path is available",
                        "invariant_across_combos": [
                            "sphere-stack projected center alignment",
                            "initial sphere-stack separation",
                            "dynamic/elastic sphere mapping when supported",
                            "downward loading direction",
                            "per-frame sphere pose or motion-applied sphere frame evidence",
                            "sphere radius/scale policy",
                            "sphere translated center height and bottom-to-top-layer clearance are both recorded",
                            "sphere target stack relation",
                            "sphere-stack contact evidence",
                            "C-IPC native volumetric sphere asset/API evidence when the solver supports sphere1K.vtk with add_object_3D",
                        ],
                        "declared_variables_allowed_to_change": [
                            "sphere_translate_y",
                            "frame_count",
                        ],
                    },
                ],
                "probe_action_check": "stack, fixed support, and sphere/loading body must all be present and share one projected center axis; five free layer identities, five mapped free-layer heights [0.1,0.2,0.3,0.4,0.5], and five non-identical free-layer rotations must be detectable from config or diagnostics; the fixed base/support must be close to the unrotated cloth-patch size, not a small off-center pedestal, and its orientation must be distinct from the free-layer rotations; for C-IPC A1, generated-scene evidence must show the fixed_base is constrained as a complete base component using component/range DBC, and exported layer_diagnostics.csv or equivalent ranges must allow comparing the fixed_base segment in shell0.obj with the last probe/formal shell frame; fixed_base bbox size, projected center, and support-axis height must remain invariant within a small tolerance; sphere may start separated, but its translated center height must match the declared sphere_translate_y row and its scale/radius plus bottom-to-top-layer clearance must be recorded, then it must visibly approach/contact the stack in the loading/contact window rather than staying static, missing it, or falling through unsupported cloth; for C-IPC A1, the probe must show native volumetric sphere evidence from sphere1K.vtk with add_object_3D or a solver-equivalent 3D elastic object API, and add_shell_3D with sphere1K_0.3.obj alone must be treated as a failed primary mapping; missing center alignment, wrong layer-height schedule, wrong sphere height, tiny support, fixed_base drift/deformation, missing contact, or missing sphere pose evidence in that window is a blocking scene failure",
            }
        )
        return common
    if case_slug == "gpu_contact_scalability":
        common.update(
            {
                "anchor_pairs": [
                    {
                        "pair_id": "gpu_trackC_dense_contact_scene",
                        "source_object": "gpu_square_cloth_patch",
                        "target_object": "solver_native_dense_cube_or_dense_contact_body",
                        "required_relation": "selected scene must be a solver-native or source-code-supported synthesized Track C dense cloth-cube pile setup; the transformed cloth projected footprint must cover, or be no smaller than, the dense contact/support footprint; synthesized fallback must record dense cube/body count and use at least 8x8x15 dense bodies unless a source-supported equivalent body is documented; dense body scale and spacing must preserve native-like density, with in-plane center spacing about scale/2, effective visible vertical layer spacing about scale/2, and no sparse visible gaps; if using a two-stack layout, record per-stack Y stride and interleaved offset_y=scale/2; if using a single stack, use Y spacing about scale/2; cloth material, bend/thickness/density/strain, cloth importer/body Young modulus, and timestep values must be recorded from source/runtime metadata and preserved; dense body bbox must extend above the initial cloth plane, so a small fixed support grid entirely below the cloth is invalid; Track A low-contact, Track B sharp/wedge-contact, twisting-mat, ramp, plane, or unrelated default GUI scenes are not valid substitutes",
                        "invariant_across_combos": [
                            "Track C dense-contact scene branch or synthesized adapter identity",
                            "dense contact body identity and transform",
                            "dense contact body count and stack dimensions",
                            "dense contact body scale and spacing density",
                            "source/default cloth material, bend/thickness/density/strain, cloth importer/body Young modulus, and timestep values",
                            "cloth/body relative placement",
                            "dense body vertical relation above the cloth plane",
                            "cloth/contact projected footprint coverage relation",
                            "contact and friction field binding",
                            "GPU-ready output/export path",
                            "140-frame horizon policy",
                        ],
                        "declared_variables_allowed_to_change": [
                            "resolution",
                            "cloth_asset_id",
                            "vertex_count",
                            "mesh_frame_path",
                        ],
                    }
                ],
                "probe_action_check": "Track C dense cloth-cube pile scene, either native or source-code-supported synthesized, must execute enough frames to show the requested cloth tier interacting with the dense contact body stack, with transformed cloth projected footprint covering or not smaller than the dense contact/support footprint; a cloth patch shrunk below the contact body array/support, fewer than 8x8x15 dense bodies without source-supported equivalence, sparse cube spacing with visible in-plane gaps, effective visible vertical layer spacing not near scale/2, missing or modified cloth material/timestep evidence, a dense body bbox entirely below the cloth plane, zero-clearance coplanar initialization without source justification, or an unrelated default scene is a blocking scene mapping failure; if execution is not possible, explicitly record timeout/runtime-unavailable only after a correct static mapping",
            }
        )
        return common
    return common


def _position_relation_contract_yaml(case_slug):
    contract = _position_relation_contract(case_slug)
    lines = [
        "position_relation_contract:",
        "  contract_type: {}".format(contract["contract_type"]),
        "  coordinate_system_note: {}".format(contract["coordinate_system_note"]),
        "  bbox_measurement_required: {}".format(contract["bbox_measurement_required"]),
        "  position_report_required: {}".format(contract["position_report_required"]),
        "  position_diff_report_required: {}".format(contract["position_diff_report_required"]),
        "  pass_fail_basis: {}".format(contract["pass_fail_basis"]),
        "  anchor_pairs:",
    ]
    for pair in contract.get("anchor_pairs", []):
        lines.extend(
            [
                "    - pair_id: {}".format(pair["pair_id"]),
                "      source_object: {}".format(pair["source_object"]),
                "      target_object: {}".format(pair["target_object"]),
                "      required_relation: {}".format(pair["required_relation"]),
                "      invariant_across_combos:",
            ]
        )
        for value in pair.get("invariant_across_combos", []):
            lines.append("        - {}".format(value))
        lines.append("      declared_variables_allowed_to_change:")
        for value in pair.get("declared_variables_allowed_to_change", []):
            lines.append("        - {}".format(value))
    lines.extend(
        [
            "  probe_action_check: {}".format(contract.get("probe_action_check", "requires author decision")),
        ]
    )
    return "\n".join(lines) + "\n"


BUILTIN_CASES = {
    "creep_test": {
        "display": "Creep Test",
        "scene_file": "creep_test.yaml",
        "default_frame_count": 300,
        "primary_combination": "resolution=medium, dt=0.016, mu=0.36/0.38",
        "experiment_plan": [
            {
                "combo_id": "creep_quick_low",
                "role": "quick",
                "resolution": "low",
                "dt_seconds": "0.016",
                "friction": "0.36",
                "required": "yes for workflow smoke test",
                "notes": "short or default frame budget may be used",
            },
            {
                "combo_id": "creep_primary_medium",
                "role": "primary",
                "resolution": "medium",
                "dt_seconds": "0.016",
                "friction": "0.36|0.38",
                "required": "yes",
                "notes": "main creep-test evidence combination",
            },
            {
                "combo_id": "creep_boundary_dt",
                "role": "boundary",
                "resolution": "medium",
                "dt_seconds": "0.032",
                "friction": "0.36|0.38",
                "required": "yes for formal run",
                "notes": "time-step boundary check only",
            },
            {
                "combo_id": "creep_enhanced_high",
                "role": "enhanced",
                "resolution": "high",
                "dt_seconds": "0.016",
                "friction": "0.36|0.38",
                "required": "yes for formal run; record timeout or unavailable asset explicitly",
                "notes": "resolution sensitivity or stress check; high-resolution runs may timeout on some solvers",
            },
        ],
        "required_telemetry": [
            "frame",
            "time",
            "step_time_ms",
            "status_flag",
            "centroid_displacement",
            "contact_proxy_count",
            "nonlinear_iters",
        ],
        "scene": "20 degree inclined-plane creep protocol",
        "notes": "Built-in canonical creep-test scene. Agent may map it to a solver config but may not change physical parameters.",
    },
    "sharp_edge_drag": {
        "display": "Sharp-Edge Drag",
        "scene_file": "sharp_edge_drag.yaml",
        "default_frame_count": 300,
        "primary_combination": "resolution=medium(square29), friction=0.4, canonical drag path",
        "experiment_plan": [
            {
                "combo_id": "sharp_quick_low",
                "role": "quick",
                "resolution": "low",
                "dt_seconds": "solver_supported_or_author_confirmed",
                "friction": "0.4",
                "required": "yes for workflow smoke test",
                "notes": "uses square21-equivalent cloth and clean wedge where available",
            },
            {
                "combo_id": "sharp_primary_medium",
                "role": "primary",
                "resolution": "medium",
                "dt_seconds": "solver_supported_or_author_confirmed",
                "friction": "0.4",
                "required": "yes",
                "notes": "main sharp-edge drag combination; square29-equivalent cloth",
            },
            {
                "combo_id": "sharp_enhanced_high",
                "role": "enhanced",
                "resolution": "high",
                "dt_seconds": "solver_supported_or_author_confirmed",
                "friction": "0.4",
                "required": "yes for formal run; record timeout or unavailable asset explicitly",
                "notes": "square41-equivalent cloth where supported; high-resolution runs may timeout on some solvers",
            },
        ],
        "required_telemetry": [
            "frame",
            "time",
            "step_time_ms",
            "status_flag",
            "drag_displacement",
            "normal_lift_proxy",
            "contact_proxy_count",
            "geometry_proxy",
        ],
        "scene": "sharp-edge drag protocol",
        "notes": "Built-in canonical sharp-edge drag scene. Geometry and penetration-like quantities must be treated as diagnostic proxies unless author-confirmed.",
    },
    "multilayer_sphere_contact": {
        "display": "Multilayer Sphere Contact",
        "scene_file": "multilayer_sphere_contact.yaml",
        "default_frame_count": 140,
        "primary_combination": "5 layers, sphere_translate_y=1.75, base=low, layer=medium",
        "experiment_plan": [
            {
                "combo_id": "multilayer_quick_mild",
                "role": "quick",
                "resolution": "base_low_layer_medium",
                "layer_count": "5",
                "sphere_translate_y": "1.55",
                "dt_seconds": "0.02",
                "friction": "0.1",
                "required": "yes for workflow smoke test if supported",
                "notes": "5 layers, sphere_translate_y=1.55 mild loading",
            },
            {
                "combo_id": "multilayer_primary_5layers",
                "role": "primary",
                "resolution": "base_low_layer_medium",
                "layer_count": "5",
                "sphere_translate_y": "1.75",
                "dt_seconds": "0.02",
                "friction": "0.1",
                "required": "yes",
                "notes": "5 layers, sphere_translate_y=1.75 baseline reference combination",
            },
            {
                "combo_id": "multilayer_enhanced_hard",
                "role": "enhanced",
                "resolution": "base_low_layer_medium",
                "layer_count": "5",
                "sphere_translate_y": "1.95",
                "dt_seconds": "0.02",
                "friction": "0.1",
                "required": "yes for formal run; record timeout explicitly",
                "notes": "5 layers, sphere_translate_y=1.95 hard loading",
            },
        ],
        "required_telemetry": [
            "frame",
            "time",
            "step_time_ms",
            "status_flag",
            "sphere_centroid",
            "kinetic_energy",
            "contact_proxy_count",
            "nonlinear_iters",
            "mesh_frame_path",
        ],
        "scene": "five-layer gravity-loaded sphere-on-cloth-stack protocol",
        "notes": "Built-in canonical multilayer contact scene. It is a gravity-drop contact-loading proxy, not prescribed-displacement compression.",
    },
    "gpu_contact_scalability": {
        "display": "GPU Contact Scalability",
        "scene_file": "gpu_contact_scalability.yaml",
        "default_frame_count": 140,
        "primary_combination": "Track C dense-contact cloth-cube pile, square57_v3249 primary, 140 frames; square41/square57/square81 three-resolution sweep",
        "experiment_plan": [
            {
                "combo_id": "gpu_trackC_square41",
                "role": "boundary",
                "resolution": "gpu_square41",
                "track_id": "trackC_dense_contact",
                "contact_regime": "cloth cube pile dense contact",
                "cloth_asset_id": "gpu_square41_canonical",
                "solver_reference_scene": "cloth_cube_pile_dense_contact",
                "target_steps": "140",
                "vertex_count": "1681",
                "required": "yes for dense-contact GPU group if hardware/runtime is available",
        "notes": "Track C dense cloth-cube pile square41 tier; use framework-local Codim square41 OBJ, native or source-supported dense-contact body stack above the cloth plane, and 140 valid frames",
            },
            {
                "combo_id": "gpu_trackC_square57",
                "role": "primary",
                "resolution": "gpu_square57",
                "track_id": "trackC_dense_contact",
                "contact_regime": "cloth cube pile dense contact",
                "cloth_asset_id": "gpu_square57_canonical",
                "solver_reference_scene": "cloth_cube_pile_dense_contact",
                "target_steps": "140",
                "vertex_count": "3249",
                "required": "yes for dense-contact GPU group; record GPU timeout explicitly",
                "notes": "Track C dense cloth-cube pile square57 primary tier; mimic the solver-native dense-contact driver when available, otherwise construct a source-supported adapter with at least 8x8x15 dense bodies above the cloth plane, native-like spacing including effective visible vertical layer spacing near scale/2, and preserved source/default cloth material and timestep parameters, bind the framework-local Codim square57 OBJ, then sweep other resolutions",
            },
            {
                "combo_id": "gpu_trackC_square81",
                "role": "enhanced",
                "resolution": "gpu_square81",
                "track_id": "trackC_dense_contact",
                "contact_regime": "cloth cube pile dense contact",
                "cloth_asset_id": "gpu_square81_canonical",
                "solver_reference_scene": "cloth_cube_pile_dense_contact",
                "target_steps": "140",
                "vertex_count": "6561",
                "required": "yes for dense-contact GPU group; record GPU timeout explicitly",
                "notes": "Track C dense cloth-cube pile square81 enhanced tier; bind the framework-local Codim square81 OBJ with the accepted native or source-supported baseline adapter; high runtime cost is expected and should be reported rather than changing scene semantics",
            },
        ],
        "required_telemetry": [
            "frame",
            "time",
            "step_time_ms",
            "status_flag",
            "contact_proxy_count",
            "nonlinear_iters",
            "linear_iters",
            "line_search_iters",
            "mesh_frame_path",
            "summary_avg_step_time_ms",
            "summary_p95_step_time_ms",
            "summary_total_runtime_ms",
        ],
        "scene": "Track C dense-contact GPU scalability protocol using the cloth-cube pile scene at square41/square57/square81 resolutions",
        "notes": "Built-in GPU dense-contact group. The intended mapping is native-first: use the solver-native branch whose source code combines a square cloth/FEM patch with a dense repeated cube, box, tetrahedral, or rigid-body contact stack when available; otherwise construct a source-supported synthesized Track C adapter from inventoried solver capabilities. The synthesized dense body must preserve Track C load semantics: at least 8x8x15 dense bodies unless source-supported equivalence is documented, native-like dense spacing without sparse in-plane gaps, effective visible vertical layer spacing near scale/2, and the dense body bbox must extend above the initial cloth plane. Cloth material, thickness, density, strain, importer/body Young modulus, and timestep values must be recorded from source/runtime metadata and preserved rather than tuned. Track A low-contact and Track B sharp/wedge scenes are not part of this run.",
    },
}

ASSET_BINDINGS = [
    {
        "asset_id": "square_cloth_low",
        "role": "cloth_patch",
        "resolution": "low",
        "solver": "canonical_shared_asset_library",
        "file_format": "obj",
        "relative_path": "Projects/FEMShell/input/square21.obj",
        "vertex_count": "441",
        "face_count": "800",
        "mapping_status": "canonical low-resolution square tier",
        "notes": "registered low-resolution cloth candidate for base scenes",
    },
    {
        "asset_id": "square_cloth_medium",
        "role": "cloth_patch",
        "resolution": "medium",
        "solver": "canonical_shared_asset_library",
        "file_format": "obj",
        "relative_path": "Projects/FEMShell/input/square29.obj",
        "vertex_count": "841",
        "face_count": "1568",
        "mapping_status": "canonical medium-resolution square tier",
        "notes": "primary sharp-edge cloth tier and multilayer upper-layer tier",
    },
    {
        "asset_id": "square_cloth_high",
        "role": "cloth_patch",
        "resolution": "high",
        "solver": "canonical_shared_asset_library",
        "file_format": "obj",
        "relative_path": "Projects/FEMShell/input/square41.obj",
        "vertex_count": "1681",
        "face_count": "3200",
        "mapping_status": "canonical high-resolution square tier",
        "notes": "high-resolution sharp-edge tier",
    },
    {
        "asset_id": "gpu_square41_canonical",
        "role": "gpu_cloth_patch",
        "resolution": "square41_v1681",
        "solver": "canonical_shared_asset_library",
        "file_format": "obj",
        "relative_path": "canonical_assets/square41.obj",
        "vertex_count": "1681",
        "face_count": "3200",
        "mapping_status": "canonical Track C low-resolution Codim square tier",
        "notes": "formal Track C dense cloth-cube pile square41 cloth input; use this framework-local OBJ when the solver accepts OBJ or exposes an equivalent cloth mesh path",
    },
    {
        "asset_id": "gpu_square57_canonical",
        "role": "gpu_cloth_patch",
        "resolution": "square57_v3249",
        "solver": "canonical_shared_asset_library",
        "file_format": "obj",
        "relative_path": "canonical_assets/square57.obj",
        "vertex_count": "3249",
        "face_count": "6272",
        "mapping_status": "canonical Track C primary Codim square tier",
        "notes": "formal Track C dense cloth-cube pile square57 cloth input; use this framework-local OBJ when the solver accepts OBJ or exposes an equivalent cloth mesh path",
    },
    {
        "asset_id": "gpu_square81_canonical",
        "role": "gpu_cloth_patch",
        "resolution": "square81_v6561",
        "solver": "canonical_shared_asset_library",
        "file_format": "obj",
        "relative_path": "canonical_assets/square81.obj",
        "vertex_count": "6561",
        "face_count": "12800",
        "mapping_status": "canonical Track C high-resolution Codim square tier",
        "notes": "formal Track C dense cloth-cube pile square81 cloth input; use this framework-local OBJ when the solver accepts OBJ or exposes an equivalent cloth mesh path",
    },
    {
        "asset_id": "square_cloth_low",
        "role": "cloth_patch",
        "resolution": "low",
        "solver": "Argus",
        "file_format": "obj",
        "relative_path": "meshes/square.obj",
        "vertex_count": "88",
        "face_count": "150",
        "mapping_status": "approximate",
        "notes": "matches the Argus creep reference configuration tier; lower than the canonical square21 tier",
    },
    {
        "asset_id": "square_cloth_medium",
        "role": "cloth_patch",
        "resolution": "medium",
        "solver": "Argus",
        "file_format": "obj",
        "relative_path": "meshes/squarerefined.obj",
        "vertex_count": "227",
        "face_count": "388",
        "mapping_status": "approximate",
        "notes": "matches the Argus sharp-edge 227-vertex reference scene",
    },
    {
        "asset_id": "square_cloth_high",
        "role": "cloth_patch",
        "resolution": "high",
        "solver": "Argus",
        "file_format": "obj",
        "relative_path": "unavailable",
        "vertex_count": "unavailable",
        "face_count": "unavailable",
        "mapping_status": "requires author decision",
        "notes": "Argus high tier requires author-selected or generated mesh",
    },
    {
        "asset_id": "gpu_square41_fallback_sorted",
        "role": "gpu_cloth_patch",
        "resolution": "square41_v1681",
        "solver": "stiffGIPC",
        "file_format": "sorted obj",
        "relative_path": "Assets/sorted_mesh/square41_sorted.16.obj",
        "vertex_count": "1681",
        "face_count": "unavailable",
        "mapping_status": "fallback solver-reference",
        "notes": "fallback compatibility reference only; Track C should prefer framework-local canonical_assets/square41.obj when the source exposes a compatible cloth mesh path",
    },
    {
        "asset_id": "gpu_square57_fallback_sorted",
        "role": "gpu_cloth_patch",
        "resolution": "square57_v3249",
        "solver": "stiffGIPC",
        "file_format": "sorted obj",
        "relative_path": "Assets/sorted_mesh/square57_sorted.16.obj",
        "vertex_count": "3249",
        "face_count": "unavailable",
        "mapping_status": "fallback solver-reference",
        "notes": "fallback compatibility reference only; Track C should prefer framework-local canonical_assets/square57.obj when the source exposes a compatible cloth mesh path",
    },
    {
        "asset_id": "gpu_square81_fallback_sorted",
        "role": "gpu_cloth_patch",
        "resolution": "square81_v6561",
        "solver": "stiffGIPC",
        "file_format": "sorted obj",
        "relative_path": "Assets/sorted_mesh/square81_sorted.16.obj",
        "vertex_count": "6561",
        "face_count": "unavailable",
        "mapping_status": "fallback solver-reference",
        "notes": "fallback compatibility reference only; Track C should prefer framework-local canonical_assets/square81.obj when the source exposes a compatible cloth mesh path",
    },
    {
        "asset_id": "clean_wedge",
        "role": "sharp_edge_obstacle",
        "resolution": "canonical",
        "solver": "canonical_shared_asset_library",
        "file_format": "obj",
        "relative_path": "Projects/FEMShell/input/clean_wedge.obj",
        "vertex_count": "6",
        "face_count": "8",
        "mapping_status": "exact",
        "notes": "registered clean wedge for sharp-edge cases",
    },
    {
        "asset_id": "clean_wedge",
        "role": "sharp_edge_obstacle",
        "resolution": "canonical",
        "solver": "Argus",
        "file_format": "obj",
        "relative_path": "canonical_assets/clean_wedge.obj",
        "vertex_count": "6",
        "face_count": "8",
        "mapping_status": "exact if canonical asset is available and solver format support is confirmed",
        "notes": "Argus sharp-edge reference scene uses the shared wedge asset path",
    },
    {
        "asset_id": "sphere_proxy",
        "role": "sphere_obstacle",
        "resolution": "canonical",
        "solver": "canonical_shared_asset_library",
        "file_format": "vtk",
        "relative_path": "Projects/FEM/input/sphere1K.vtk",
        "vertex_count": "1760",
        "face_count": "unavailable",
        "mapping_status": "canonical C-IPC multilayer primary sphere candidate",
        "notes": "registered native-style VTK volumetric elastic sphere for C-IPC A1; prefer this with add_object_3D or a solver-equivalent 3D elastic object API when available",
    },
    {
        "asset_id": "sphere_proxy",
        "role": "sphere_obstacle",
        "resolution": "canonical",
        "solver": "canonical_shared_asset_library",
        "file_format": "obj",
        "relative_path": "Projects/FEMShell/input/sphere1K_0.3.obj",
        "vertex_count": "unavailable",
        "face_count": "unavailable",
        "mapping_status": "OBJ-compatible fallback only; invalid as C-IPC A1 primary when VTK/add_object_3D is available",
        "notes": "registered OBJ-compatible sphere proxy for solvers that cannot load VTK; for C-IPC A1, do not use with add_shell_3D as the main loading body when sphere1K.vtk plus add_object_3D is available",
    },
    {
        "asset_id": "sphere_proxy",
        "role": "sphere_obstacle",
        "resolution": "canonical",
        "solver": "Argus",
        "file_format": "obj",
        "relative_path": "../arcsim-0.3.1/meshes/sphere.obj",
        "vertex_count": "642",
        "face_count": "1280",
        "mapping_status": "exact if solver-native or canonical OBJ sphere asset is available and author confirms mapping",
        "notes": "Argus multilayer reference scene uses the shared ArcSim sphere asset",
    },
]

ASSET_CANDIDATE_FIELDS = [
    "asset_id",
    "role",
    "resolution",
    "candidate_format",
    "candidate_path",
    "reference_solver_or_source",
    "candidate_status",
    "priority_rule",
    "vertex_count",
    "face_count",
    "notes",
]

ASSET_CONVERSION_PROVENANCE_FIELDS = [
    "source_asset",
    "derived_asset",
    "conversion_type",
    "reference_asset",
    "orientation_reference_mode",
    "project_up_axis",
    "source_vertices",
    "derived_vertices",
    "derived_faces",
    "source_sha256",
    "derived_sha256",
    "source_normal_or_orientation",
    "derived_normal_before",
    "derived_normal_after",
    "functional_orientation_status",
    "wedge_tip_status",
    "face_winding_flipped",
    "physical_logic_modified",
    "notes",
]

ASSET_SELECTION_POLICY = """# Asset Selection Policy

The canonical scene defines semantic asset roles. The Agent must inspect the solver repository before selecting an asset format.

Priority order:

1. For formal base experiments, prefer available canonical shared assets from `canonical_asset_inventory.csv` for `square21/square29/square41` when the solver can load OBJ.
2. For the GPU contact scalability group, prefer the framework-local Codim square OBJ assets from `canonical_asset_inventory.csv` (`square41.obj`, `square57.obj`, `square81.obj`) for the cloth tier, and use a native or source-code-supported dense-contact body stack for the requested Track C dense cloth-cube pile regime. Preserve the canonical square OBJ coordinates and topology; do not edit, scale, normalize, or rewrite the Track C square mesh to match an unrelated native cloth asset footprint. If a native Track C branch exists, inherit its verified scale, translation, rotation, cloth/contact relative placement, support/contact coverage, dense body count, vertical stack relation, cube spacing density, cloth material parameters, and timestep unless source evidence proves a solver-unit conversion is required. If no native Track C branch exists, record that absence and construct a source-code-supported synthesized Track C adapter only from inventoried solver capabilities such as OBJ cloth loading, dense cube/body loading, fixed-boundary setup, transforms, frame horizon, and exports. The synthesized fallback must record dense cube/body count, stack dimensions, cube scale, per-axis spacing, and effective visible vertical layer spacing; use at least 8x8x15 dense bodies unless a source-supported equivalent body is documented; preserve native-like dense spacing with in-plane center spacing about scale/2 and effective visible vertical layer spacing about scale/2; and place the dense body stack so its bbox extends above the initial cloth plane. A two-stack layout may use per-stack Y stride about scale only if it records interleaved offset_y=scale/2; a single-stack fallback should set Y spacing about scale/2. A 5x5 fixed support grid entirely below the cloth is invalid, a small cube lattice with XZ spacing greater than or equal to cube scale is too sparse, and effective vertical layer spacing far from scale/2 is invalid. The synthesized fallback must also record and preserve source/default cloth material, bend/thickness/density/strain, cloth importer/body Young modulus, and timestep values rather than tuning cloth deformation. The transformed cloth projected footprint must cover, or be no smaller than, the dense contact/support footprint; do not shrink the cloth below the contact body array or support in order to keep raw asset coordinates in solver units. Fixed/support boundary vertices must remain nonzero when the scene uses fixed cloth edges. The initial normal gap must be positive or otherwise source-justified rather than coplanar penetration. A solver-reference sorted cloth mesh may be used only as a fallback after source inspection shows the canonical OBJ path is not supported or cannot reproduce the accepted Track C adapter. Do not substitute Track A low-contact, Track B sharp/wedge-contact, ramp, plane, twisting-mat, low-contact support grid, sparse cube lattice, or unrelated default GUI scenes.
3. If the solver repository includes an official asset with the required semantic role, resolution, and supported format, record that choice and its equivalence boundary in the scene mapping report.
4. If the solver supports multiple formats, prefer the registered candidate whose format matches the official project convention.
5. If no official matching asset exists, use a registered same-format candidate from `asset_format_candidates.csv` and record the provenance.
6. If only a different format is available, do not silently convert. Record `requires author decision` unless a non-physical conversion step is explicitly allowed and fully logged.
7. If no compatible asset is available, record `requires author decision`; do not invent or substitute geometry.
8. Solver-reference assets under `solver_reference_asset_inventory.csv` are reproducibility copies for known solver mappings. They are not generic canonical assets and must be reported as solver-reference material if selected.

Orientation and face-winding rule:

- If a canonical asset is converted, remapped, rescaled, or otherwise generated for a solver-specific adapter, compare its average face normal against a solver-native or selected reference asset with the same semantic role whenever such a reference exists.
- If no same-role native/reference asset exists, infer the project-wide up-axis and face-winding convention from solver-native cloth/support/obstacle assets, then check the generated asset against that convention.
- For closed, symmetric, wedge-like, or obstacle meshes whose average normal is zero or degenerate, also check functional contact-surface orientation. A wedge asset must have its narrow ridge/tip on the positive project up-axis after solver-specific remapping and placement.
- If the candidate face orientation or functional contact surface is opposite to the native/reference/project convention, repair the adapter asset by flipping OBJ face winding, not by modifying solver source or contact/friction logic. If a wedge tip points downward, repair the adapter axis mapping or transform and rerun the check; face winding alone is not sufficient.
- Record every check and repair in `asset_orientation_report.csv` and `asset_conversion_provenance.csv`, including reference mode, project up-axis, reference asset or project-convention evidence, candidate asset, normals before/after, contact-surface status, wedge tip status, whether face winding was flipped, and `physical_logic_modified=no`.
- Only after the project-wide convention and functional contact-surface checks are attempted may unresolved cases be marked `requires author decision` or `requires author verification`.

The reference solver bindings are reference-case records, not hard-coded solver restrictions.
"""

CANONICAL_SHARED_ASSET_FIELDS = [
    "asset_id",
    "role",
    "resolution",
    "file_format",
    "relative_path",
    "status",
    "source_label",
    "notes",
]

CANONICAL_SHARED_ASSETS = [
    {
        "asset_id": "square_cloth_low",
        "role": "cloth_patch",
        "resolution": "low",
        "file_format": "obj",
        "filename": "square21.obj",
        "source_relatives": ["Projects/FEMShell/input/square21.obj", "square21.obj"],
        "notes": "formal canonical low-resolution cloth asset",
    },
    {
        "asset_id": "square_cloth_medium",
        "role": "cloth_patch",
        "resolution": "medium",
        "file_format": "obj",
        "filename": "square29.obj",
        "source_relatives": ["Projects/FEMShell/input/square29.obj", "square29.obj"],
        "notes": "formal canonical medium-resolution cloth asset",
    },
    {
        "asset_id": "square_cloth_high",
        "role": "cloth_patch",
        "resolution": "high",
        "file_format": "obj",
        "filename": "square41.obj",
        "source_relatives": ["Projects/FEMShell/input/square41.obj", "square41.obj"],
        "notes": "formal canonical high-resolution cloth asset; may timeout on some solvers",
    },
    {
        "asset_id": "gpu_square41_canonical",
        "role": "gpu_cloth_patch",
        "resolution": "square41_v1681",
        "file_format": "obj",
        "filename": "square41.obj",
        "source_relatives": ["Projects/FEMShell/input/square41.obj", "square41.obj"],
        "notes": "formal Track C low-tier Codim square asset copied into each run; preferred cloth input for GPU dense contact when the solver accepts OBJ or exposes an equivalent mesh path",
    },
    {
        "asset_id": "gpu_square57_canonical",
        "role": "gpu_cloth_patch",
        "resolution": "square57_v3249",
        "file_format": "obj",
        "filename": "square57.obj",
        "source_relatives": ["Projects/FEMShell/input/square57.obj", "square57.obj"],
        "notes": "formal Track C primary Codim square asset copied into each run; preferred cloth input for GPU dense contact when the solver accepts OBJ or exposes an equivalent mesh path",
    },
    {
        "asset_id": "gpu_square81_canonical",
        "role": "gpu_cloth_patch",
        "resolution": "square81_v6561",
        "file_format": "obj",
        "filename": "square81.obj",
        "source_relatives": ["Projects/FEMShell/input/square81.obj", "square81.obj"],
        "notes": "formal Track C high-tier Codim square asset copied into each run; preferred cloth input for GPU dense contact when the solver accepts OBJ or exposes an equivalent mesh path",
    },
    {
        "asset_id": "clean_wedge",
        "role": "sharp_edge_obstacle",
        "resolution": "canonical",
        "file_format": "obj",
        "filename": "clean_wedge.obj",
        "source_relatives": ["Projects/FEMShell/input/clean_wedge.obj", "clean_wedge.obj"],
        "notes": "formal sharp-edge obstacle asset",
    },
    {
        "asset_id": "sphere_proxy",
        "role": "sphere_obstacle",
        "resolution": "canonical_vtk",
        "file_format": "vtk",
        "filename": "sphere1K.vtk",
        "source_relatives": ["Projects/FEM/input/sphere1K.vtk", "sphere1K.vtk"],
        "notes": "formal multilayer sphere asset from the canonical shared asset bundle; for C-IPC A1 this is the required native-style volumetric sphere and should be loaded through add_object_3D or a solver-equivalent 3D elastic object API",
    },
    {
        "asset_id": "sphere_proxy",
        "role": "sphere_obstacle",
        "resolution": "canonical_obj_compat",
        "file_format": "obj",
        "filename": "sphere1K_0.3.obj",
        "source_relatives": ["Projects/FEMShell/input/sphere1K_0.3.obj", "sphere1K_0.3.obj"],
        "notes": "OBJ-compatible sphere proxy for solvers that support OBJ but not VTK; for C-IPC A1 this is fallback/visualization only and is not a valid primary loading body when sphere1K.vtk plus add_object_3D is available",
    },
]

SOLVER_REFERENCE_ASSET_FIELDS = [
    "solver",
    "asset_id",
    "role",
    "file_format",
    "relative_path",
    "status",
    "source_label",
    "sha256",
    "notes",
]

SOLVER_REFERENCE_ASSETS = [
    {
        "solver": "stiffGIPC",
        "asset_id": "gpu_square41",
        "role": "gpu_cloth_patch",
        "file_format": "sorted obj",
        "package_relative_path": "stiffgipc/Assets/sorted_mesh/square41_sorted.16.obj",
        "run_relative_path": "solver_reference_assets/stiffgipc/Assets/sorted_mesh/square41_sorted.16.obj",
        "source_relatives": ["Assets/sorted_mesh/square41_sorted.16.obj"],
        "sha256": "01a2f997e1c6ccf68fb6823b9c8f1f617b9b63c255a70ab5d26d9699804fb93e",
        "notes": "stiffGIPC sorted square41 compatibility reference; fallback only if framework-local canonical_assets/square41.obj cannot be bound through source-supported fields",
    },
    {
        "solver": "stiffGIPC",
        "asset_id": "gpu_square41_part",
        "role": "gpu_partition_metadata",
        "file_format": "part",
        "package_relative_path": "stiffgipc/Assets/sorted_mesh/square41_sorted.16.part",
        "run_relative_path": "solver_reference_assets/stiffgipc/Assets/sorted_mesh/square41_sorted.16.part",
        "source_relatives": ["Assets/sorted_mesh/square41_sorted.16.part"],
        "sha256": "9a22a0152b9500bb346d526b481c6b8f9a38edfcfaa883fc48a2aa6a95c46b2b",
        "notes": "partition companion for square41_sorted.16.obj",
    },
    {
        "solver": "stiffGIPC",
        "asset_id": "gpu_square57",
        "role": "gpu_cloth_patch",
        "file_format": "sorted obj",
        "package_relative_path": "stiffgipc/Assets/sorted_mesh/square57_sorted.16.obj",
        "run_relative_path": "solver_reference_assets/stiffgipc/Assets/sorted_mesh/square57_sorted.16.obj",
        "source_relatives": ["Assets/sorted_mesh/square57_sorted.16.obj"],
        "sha256": "983fd487a431d106e25849bdacc7072132edd4ed04b60c95f56b6e2c0f60a67f",
        "notes": "stiffGIPC sorted square57 compatibility reference; fallback only if framework-local canonical_assets/square57.obj cannot be bound through source-supported fields",
    },
    {
        "solver": "stiffGIPC",
        "asset_id": "gpu_square57_part",
        "role": "gpu_partition_metadata",
        "file_format": "part",
        "package_relative_path": "stiffgipc/Assets/sorted_mesh/square57_sorted.16.part",
        "run_relative_path": "solver_reference_assets/stiffgipc/Assets/sorted_mesh/square57_sorted.16.part",
        "source_relatives": ["Assets/sorted_mesh/square57_sorted.16.part"],
        "sha256": "925418f4f29d7ff8910ffeb6f5dfeac90a8cdfe48bbda6497cb00386d6ffaab7",
        "notes": "partition companion for square57_sorted.16.obj",
    },
    {
        "solver": "stiffGIPC",
        "asset_id": "gpu_square81",
        "role": "gpu_cloth_patch",
        "file_format": "sorted obj",
        "package_relative_path": "stiffgipc/Assets/sorted_mesh/square81_sorted.16.obj",
        "run_relative_path": "solver_reference_assets/stiffgipc/Assets/sorted_mesh/square81_sorted.16.obj",
        "source_relatives": ["Assets/sorted_mesh/square81_sorted.16.obj"],
        "sha256": "9b3af380aee025753f330e6897cdd2186a3672b408c1f0fe6e400c4e06f6d93e",
        "notes": "stiffGIPC sorted square81 compatibility reference; fallback only if framework-local canonical_assets/square81.obj cannot be bound through source-supported fields",
    },
    {
        "solver": "stiffGIPC",
        "asset_id": "gpu_square81_part",
        "role": "gpu_partition_metadata",
        "file_format": "part",
        "package_relative_path": "stiffgipc/Assets/sorted_mesh/square81_sorted.16.part",
        "run_relative_path": "solver_reference_assets/stiffgipc/Assets/sorted_mesh/square81_sorted.16.part",
        "source_relatives": ["Assets/sorted_mesh/square81_sorted.16.part"],
        "sha256": "679dbb51e15dc2c08302f372a2b7422117e4d57681a3c1fb6c93b21aae69daf8",
        "notes": "partition companion for square81_sorted.16.obj",
    },
    {
        "solver": "stiffGIPC",
        "asset_id": "gpu_dense_cube",
        "role": "gpu_dense_contact_body",
        "file_format": "sorted msh",
        "package_relative_path": "stiffgipc/Assets/sorted_mesh/cube_sorted.16.msh",
        "run_relative_path": "solver_reference_assets/stiffgipc/Assets/sorted_mesh/cube_sorted.16.msh",
        "source_relatives": ["Assets/sorted_mesh/cube_sorted.16.msh"],
        "sha256": "be610c96c51a47e382ee00baea1685775b3a898aa2ccc44f770ab360dcbe2280",
        "notes": "Track C dense-contact solver-reference body",
    },
    {
        "solver": "stiffGIPC",
        "asset_id": "gpu_dense_cube_part",
        "role": "gpu_partition_metadata",
        "file_format": "part",
        "package_relative_path": "stiffgipc/Assets/sorted_mesh/cube_sorted.16.part",
        "run_relative_path": "solver_reference_assets/stiffgipc/Assets/sorted_mesh/cube_sorted.16.part",
        "source_relatives": ["Assets/sorted_mesh/cube_sorted.16.part"],
        "sha256": "2de84622a56b51c09e96feabbe375cb7b1fdb1502810076b130475a40a7dc5a1",
        "notes": "partition companion for cube_sorted.16.msh",
    },
]


def list_builtin_case_slugs():
    return sorted(BUILTIN_CASES.keys())


def _timestamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _run_label(solver_name, case_slug, requested):
    if requested:
        return slugify(requested)
    return slugify("{}_{}_{}".format(_timestamp(), solver_name, case_slug))


def _normalize_solver_name(name):
    value = slugify(str(name or ""))
    if value in ("cipc", "c_ipc", "codim", "codim_ipc", "codim_ipc_main"):
        return "C-IPC"
    if value in ("argus", "argus_distribution", "argus_distribution_master"):
        return "Argus"
    if value in ("stiffgipc", "stiff_gipc", "stiff_gipc_clean", "stiff_gipc_main"):
        return "stiffGIPC"
    return str(name or "unavailable")


def _default_solver_timeout_seconds(solver_name, case_slug):
    solver = _normalize_solver_name(solver_name)
    if solver == "C-IPC":
        if case_slug == "multilayer_sphere_contact":
            return 7200
        return 3600
    if solver == "stiffGIPC" or case_slug == "gpu_contact_scalability":
        return 7200
    if solver == "Argus":
        return 900
    if case_slug == "multilayer_sphere_contact":
        return 3600
    return 1800


def _solver_timeout_policy(solver_name, case_slug, solver_timeout=None):
    if solver_timeout is not None and solver_timeout <= 0:
        raise ValueError("solver_timeout must be a positive integer")
    default_seconds = _default_solver_timeout_seconds(solver_name, case_slug)
    effective_seconds = int(solver_timeout) if solver_timeout is not None else default_seconds
    source = "human_cli_parameter" if solver_timeout is not None else "solver_case_default_policy"
    solver = _normalize_solver_name(solver_name)
    if solver == "C-IPC" and case_slug == "multilayer_sphere_contact":
        rationale = "C-IPC multilayer sphere contact is an offline implicit contact scene; successful runs may be slow, so the formal combo timeout is relaxed."
    elif solver == "C-IPC":
        rationale = "C-IPC is an offline implicit contact solver; allow longer formal combo execution than lightweight smoke tests."
    elif solver == "stiffGIPC" or case_slug == "gpu_contact_scalability":
        rationale = "GPU/high-contact-load runs may require long hardware-dependent execution windows."
    elif solver == "Argus":
        rationale = "Argus base-scene runs are expected to be lighter; timeout still records execution limitation rather than physical failure."
    else:
        rationale = "Generic conservative formal solver timeout policy."
    return {
        "formal_combo_timeout_seconds": effective_seconds,
        "timeout_source": source,
        "default_formal_combo_timeout_seconds": default_seconds,
        "applies_to": "each formal experiment-plan row after probe passes",
        "agent_timeout_interaction": "Agent process timeout must exceed the total expected time for all formal combinations; this value does not replace --agent-timeout.",
        "timeout_interpretation": "timeout means execution-limited/runtime evidence, not physical incorrectness; write frames_completed and partial outputs when available.",
        "rationale": rationale,
    }


def _solver_timeout_policy_yaml(policy):
    return """formal_solver_timeout_policy:
  formal_combo_timeout_seconds: {formal}
  timeout_source: {source}
  default_formal_combo_timeout_seconds: {default}
  applies_to: {applies_to}
  agent_timeout_interaction: {interaction}
  timeout_interpretation: {interpretation}
  rationale: {rationale}
""".format(
        formal=policy["formal_combo_timeout_seconds"],
        source=policy["timeout_source"],
        default=policy["default_formal_combo_timeout_seconds"],
        applies_to=policy["applies_to"],
        interaction=policy["agent_timeout_interaction"],
        interpretation=policy["timeout_interpretation"],
        rationale=policy["rationale"],
    )


def _asset_rows_for_solver(solver_name):
    solver = _normalize_solver_name(solver_name)
    rows = [
        dict(row)
        for row in ASSET_BINDINGS
        if row["solver"] in (solver, "canonical_shared_asset_library")
    ]
    return rows


def _asset_candidate_rows():
    rows = []
    for row in ASSET_BINDINGS:
        status = row.get("mapping_status", "")
        if str(row.get("relative_path", "")).lower() == "unavailable":
            candidate_status = "unavailable_reference"
            priority = "requires author decision"
        elif row.get("solver") == "canonical_shared_asset_library":
            candidate_status = "registered_canonical_candidate"
            priority = "prefer if solver inspection confirms compatible format and scene role"
        elif str(status).startswith("fallback"):
            candidate_status = "registered_fallback_candidate"
            priority = "use only after repository inspection shows the canonical asset cannot be bound through source-supported fields"
        elif str(status).startswith("exact"):
            candidate_status = "registered_reference_candidate"
            priority = "prefer if solver inspection shows this is the official or native matching format"
        else:
            candidate_status = "registered_approximate_candidate"
            priority = "use only after repository inspection confirms format compatibility and scene-equivalence limits"
        rows.append(
            {
                "asset_id": row["asset_id"],
                "role": row["role"],
                "resolution": row["resolution"],
                "candidate_format": row["file_format"],
                "candidate_path": row["relative_path"],
                "reference_solver_or_source": row["solver"],
                "candidate_status": candidate_status,
                "priority_rule": priority,
                "vertex_count": row["vertex_count"],
                "face_count": row["face_count"],
                "notes": row["notes"],
            }
        )
    return rows


def _canonical_asset_roots(solver_repo_path):
    roots = [PACKAGE_CANONICAL_ASSET_DIR]
    env_roots = os.environ.get("CLOTHBENCHAGENT_ASSET_ROOTS", "")
    for raw in env_roots.split(os.pathsep):
        raw = raw.strip()
        if raw:
            root = Path(raw).expanduser()
            roots.extend(
                [
                    root,
                    root / "Projects" / "FEMShell" / "input",
                    root / "Projects" / "FEM" / "input",
                ]
            )
    if solver_repo_path:
        solver_repo_path = Path(solver_repo_path)
        roots.extend(
            [
                solver_repo_path,
                solver_repo_path / "Projects" / "FEMShell" / "input",
                solver_repo_path / "Projects" / "FEM" / "input",
                solver_repo_path / "meshes",
            ]
        )
    unique = []
    seen = set()
    for root in roots:
        key = str(root)
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def _copy_canonical_shared_assets(run_dir, workspace, solver_repo_path):
    asset_dir = ensure_dir(run_dir / "canonical_assets")
    rows = []
    roots = _canonical_asset_roots(solver_repo_path)
    for asset in CANONICAL_SHARED_ASSETS:
        source = None
        for root in roots:
            for rel in asset["source_relatives"]:
                candidate = root / rel
                if candidate.exists():
                    source = candidate
                    break
            if source is not None:
                break
        dst = asset_dir / asset["filename"]
        if source is not None:
            shutil.copy2(str(source), str(dst))
            status = "available"
            source_label = "canonical shared asset source"
            relative_path = "canonical_assets/{}".format(asset["filename"])
        else:
            status = "unavailable"
            source_label = "requires author-provided asset root"
            relative_path = "unavailable"
        rows.append(
            {
                "asset_id": asset["asset_id"],
                "role": asset["role"],
                "resolution": asset["resolution"],
                "file_format": asset["file_format"],
                "relative_path": relative_path,
                "status": status,
                "source_label": source_label,
                "notes": asset["notes"],
            }
        )
    write_csv(run_dir / "canonical_asset_inventory.csv", CANONICAL_SHARED_ASSET_FIELDS, rows)
    write_csv(workspace / "canonical_asset_inventory.csv", CANONICAL_SHARED_ASSET_FIELDS, rows)
    return rows


def _copy_solver_reference_assets(run_dir, workspace, solver_name, solver_repo_path):
    solver = _normalize_solver_name(solver_name)
    rows = []
    assets = [asset for asset in SOLVER_REFERENCE_ASSETS if asset["solver"] == solver]
    package_root = PACKAGE_SOLVER_REFERENCE_ASSET_DIR
    solver_repo = Path(solver_repo_path) if solver_repo_path else None
    for asset in assets:
        source = None
        package_candidate = package_root / asset["package_relative_path"]
        if package_candidate.exists():
            source = package_candidate
            source_label = "bundled solver-reference asset"
        elif solver_repo is not None:
            for rel in asset["source_relatives"]:
                candidate = solver_repo / rel
                if candidate.exists():
                    source = candidate
                    source_label = "solver repository official asset"
                    break
        if source is not None:
            dst = run_dir / asset["run_relative_path"]
            ensure_dir(dst.parent)
            shutil.copy2(str(source), str(dst))
            status = "available"
            relative_path = asset["run_relative_path"]
        else:
            status = "unavailable"
            source_label = "requires solver asset root or author-provided reference asset"
            relative_path = "unavailable"
        rows.append(
            {
                "solver": solver,
                "asset_id": asset["asset_id"],
                "role": asset["role"],
                "file_format": asset["file_format"],
                "relative_path": relative_path,
                "status": status,
                "source_label": source_label,
                "sha256": asset["sha256"],
                "notes": asset["notes"],
            }
        )
    if not rows:
        rows.append(
            {
                "solver": solver,
                "asset_id": "unavailable",
                "role": "unavailable",
                "file_format": "unavailable",
                "relative_path": "unavailable",
                "status": "not_applicable",
                "source_label": "no bundled solver-reference assets registered for this solver",
                "sha256": "unavailable",
                "notes": "Use canonical assets and repository inspection; do not infer missing solver-reference assets.",
            }
        )
    write_csv(run_dir / "solver_reference_asset_inventory.csv", SOLVER_REFERENCE_ASSET_FIELDS, rows)
    write_csv(workspace / "solver_reference_asset_inventory.csv", SOLVER_REFERENCE_ASSET_FIELDS, rows)
    return rows


def _write_asset_orientation_files(run_dir, workspace):
    policy = """# Asset Orientation And Face-Winding Policy

This run may require solver-specific mesh assets derived from canonical assets.
For every generated, remapped, or format-converted mesh, the Agent must check
face orientation before using it in a solver scene adapter.

Required procedure:

1. Select a solver-native or selected reference asset with the same semantic role when available.
2. If no same-role reference exists, infer the project-wide up-axis and face-winding convention from solver-native cloth, support, or obstacle assets. Do not skip the check.
3. Compute average face normals for the reference asset and the generated/converted candidate after solver-specific axis mapping.
4. For closed, symmetric, wedge-like, or obstacle meshes whose average normal is zero or degenerate, check functional contact-surface orientation in addition to average normals.
5. A wedge asset must have its narrow ridge or tip on the positive project up-axis after solver-specific remapping and placement. If the wedge tip points downward, repair the adapter axis mapping or transform and rerun the check; face winding alone is not sufficient.
6. If the candidate normal or contact-surface normal is opposite the reference/project convention, flip OBJ face winding in the adapter asset.
7. Do not modify solver source, contact formulation, friction law, material model, time integration, collision response, or stopping criteria.
8. Record the check in `asset_orientation_report.csv`.
9. Record the conversion and any face-winding, axis-mapping, or transform repair in `asset_conversion_provenance.csv`.
10. Only after project-wide convention and functional contact-surface checks are attempted may unresolved cases be recorded as `requires author decision` or `requires author verification`.

For OBJ files, repair face orientation by changing face winding, for example `f a b c`
to `f a c b`; do not rely on `vn` normals alone because many solvers recompute
geometric normals from vertex order.
"""
    for root in (run_dir, workspace):
        write_text(root / "asset_orientation_policy.md", policy)
        write_csv(root / "asset_orientation_report_template.csv", ASSET_ORIENTATION_REPORT_FIELDS, [])
        write_csv(root / "asset_conversion_provenance_template.csv", ASSET_CONVERSION_PROVENANCE_FIELDS, [])
        script_src = Path(__file__).resolve().parent / "asset_orientation.py"
        script_dst = root / "scripts" / "asset_orientation_tools.py"
        ensure_dir(script_dst.parent)
        shutil.copy2(str(script_src), str(script_dst))


def _paper_use_level_for_role(role):
    role = str(role or "").strip().lower()
    if role == "primary":
        return "main text candidate"
    if role == "quick":
        return "execution evidence only"
    if role == "enhanced":
        return "supplementary"
    if role == "boundary":
        return "supplementary"
    return "requires final author confirmation"


def _metric_interpretation_for_case(case_slug):
    if case_slug == "creep_test":
        return "creep displacement and sliding-trend diagnostic; not strict friction-threshold validation"
    if case_slug == "sharp_edge_drag":
        return "drag displacement, normal lift, contact count, and geometry quantities are diagnostic proxies"
    if case_slug == "multilayer_sphere_contact":
        return "sphere centroid, fall displacement, post-contact displacement, and stack indentation are gravity-load contact diagnostics"
    if case_slug == "gpu_contact_scalability":
        return "GPU runtime, iteration, and contact-count quantities are execution telemetry for contact-load scalability analysis"
    return "metric interpretation requires author confirmation"


def _wording_limit_for_case(case_slug):
    if case_slug == "creep_test":
        return "do not claim exact Coulomb threshold validation or autonomous physical correctness"
    if case_slug == "sharp_edge_drag":
        return "do not call penetration-like or geometry-proxy values strict geometric validity"
    if case_slug == "multilayer_sphere_contact":
        return "do not describe the gravity-load setup as prescribed-displacement compression"
    if case_slug == "gpu_contact_scalability":
        return "use high-contact-load scalability wording; do not claim production-scale proof or physical correctness"
    return "do not treat execution status or proxy values as physical correctness"


def _human_review_matrix(case_slug, solver_name, case_cfg):
    rows = []
    for item in case_cfg.get("experiment_plan", []):
        rows.append(
            {
                "solver": solver_name,
                "combo_id": item.get("combo_id", "case_level"),
                "review_scope": "experiment_combo",
                "native_driver_discovery_status": "pending agent execution",
                "source_code_understanding_status": "pending agent execution",
                "baseline_placement_status": "pending agent execution",
                "position_relation_status": "pending agent execution",
                "controlled_parameter_diff_status": "pending agent execution",
                "scene_mapping_status": "requires final author confirmation",
                "probe_scene_action_status": "pending agent execution",
                "scene_repair_status": "not attempted before agent execution",
                "execution_limited_status": "pending agent execution",
                "execution_status": "pending agent execution",
                "telemetry_status": "pending agent execution",
                "metric_interpretation": _metric_interpretation_for_case(case_slug),
                "paper_use_level": _paper_use_level_for_role(item.get("role")),
                "author_decision": "requires final author confirmation",
                "final_status": "requires final author confirmation",
                "required_wording_limit": _wording_limit_for_case(case_slug),
                "evidence_artifact": "reference_driver_discovery_report.md; solver_scene_capability_report.md; scene_adapter_design_rationale.md; baseline_scene_adapter.json; baseline_placement_report.csv; asset_orientation_report.csv; asset_conversion_provenance.csv; position_relation_report.csv; position_invariant_diff_report.csv; controlled_parameter_diff_report.csv; scene_mapping_report.csv; scene_repair_summary.csv; execution_limited_summary.csv; execution_log.txt; normalized_telemetry_{}.csv; claim_gate_report.md".format(case_slug),
                "notes": "Agent recommendation only; author must verify native-driver discovery, code-supported mapping, accepted baseline placement, position relation contract, controlled-variable diffs, scene-action probe, repair boundary, timeout/execution-limited status, telemetry, and wording before manuscript use.",
            }
        )
    if not rows:
        rows.append(
            {
                "solver": solver_name,
                "combo_id": "case_level",
                "review_scope": "case_level",
                "native_driver_discovery_status": "pending agent execution",
                "source_code_understanding_status": "pending agent execution",
                "baseline_placement_status": "pending agent execution",
                "position_relation_status": "pending agent execution",
                "controlled_parameter_diff_status": "pending agent execution",
                "scene_mapping_status": "requires final author confirmation",
                "probe_scene_action_status": "pending agent execution",
                "scene_repair_status": "not attempted before agent execution",
                "execution_limited_status": "pending agent execution",
                "execution_status": "pending agent execution",
                "telemetry_status": "pending agent execution",
                "metric_interpretation": _metric_interpretation_for_case(case_slug),
                "paper_use_level": "requires final author confirmation",
                "author_decision": "requires final author confirmation",
                "final_status": "requires final author confirmation",
                "required_wording_limit": _wording_limit_for_case(case_slug),
                "evidence_artifact": "reference_driver_discovery_report.md; solver_scene_capability_report.md; scene_adapter_design_rationale.md; baseline_scene_adapter.json; baseline_placement_report.csv; asset_orientation_report.csv; asset_conversion_provenance.csv; position_relation_report.csv; position_invariant_diff_report.csv; controlled_parameter_diff_report.csv; scene_mapping_report.csv; scene_repair_summary.csv; execution_limited_summary.csv; execution_log.txt; normalized_telemetry_{}.csv; claim_gate_report.md".format(case_slug),
                "notes": "Agent recommendation only; author must verify native-driver discovery, code-supported mapping, accepted baseline placement, position relation contract, controlled-variable diffs, probe, repair boundary, timeout/execution-limited status, telemetry, and wording before manuscript use.",
            }
        )
    return rows


def _write_asset_and_plan_files(run_dir, workspace, case_slug, case_cfg, solver_name, solver_repo_path):
    asset_dir = ensure_dir(workspace / "asset_library")
    if ASSET_LIBRARY_MANIFEST.exists():
        text = ASSET_LIBRARY_MANIFEST.read_text(encoding="utf-8")
    else:
        text = "asset_library_version: {}\nnotes: asset manifest source file unavailable\n".format(ASSET_LIBRARY_VERSION)
    write_text(asset_dir / "asset_manifest.yaml", text)
    write_text(run_dir / "asset_manifest.yaml", text)
    write_text(workspace / "asset_selection_policy.md", ASSET_SELECTION_POLICY)
    write_text(run_dir / "asset_selection_policy.md", ASSET_SELECTION_POLICY)
    _write_asset_orientation_files(run_dir, workspace)
    _copy_canonical_shared_assets(run_dir, workspace, solver_repo_path)
    _copy_solver_reference_assets(run_dir, workspace, solver_name, solver_repo_path)

    candidate_rows = _asset_candidate_rows()
    write_csv(workspace / "asset_format_candidates.csv", ASSET_CANDIDATE_FIELDS, candidate_rows)
    write_csv(run_dir / "asset_format_candidates.csv", ASSET_CANDIDATE_FIELDS, candidate_rows)

    asset_rows = _asset_rows_for_solver(solver_name)
    if not asset_rows:
        asset_rows = [
            {
                "asset_id": "unavailable",
                "role": "unavailable",
                "resolution": "unavailable",
                "solver": solver_name,
                "file_format": "unavailable",
                "relative_path": "unavailable",
                "vertex_count": "unavailable",
                "face_count": "unavailable",
                "mapping_status": "requires author decision",
                "binding_table_role": "reference_only",
                "agent_selection_rule": "Inspect repository-supported formats, then use asset_format_candidates.csv; do not fail solely because the solver name has no known reference binding.",
                "notes": "No solver-specific reference binding is registered for this solver name.",
            }
        ]
    else:
        for row in asset_rows:
            row["binding_table_role"] = "reference_only_after_repository_inspection"
            row["agent_selection_rule"] = "Use only if repository inspection confirms compatible format and scene role; official same-format project assets have priority."
    fieldnames = [
        "asset_id",
        "role",
        "resolution",
        "solver",
        "file_format",
        "relative_path",
        "vertex_count",
        "face_count",
        "mapping_status",
        "binding_table_role",
        "agent_selection_rule",
        "notes",
    ]
    write_csv(workspace / "asset_binding_summary.csv", fieldnames, asset_rows)
    write_csv(run_dir / "asset_binding_summary.csv", fieldnames, asset_rows)

    scene_spec_version = _scene_spec_version_for_case(case_slug, case_cfg)
    plan_rows = []
    for row in case_cfg.get("experiment_plan", []):
        plan = dict(row)
        plan["case_slug"] = case_slug
        plan["case_name"] = case_cfg["display"]
        plan["scene_spec_version"] = scene_spec_version
        plan["asset_library_version"] = ASSET_LIBRARY_VERSION
        plan_rows.append(plan)
    plan_fields = [
        "case_slug",
        "case_name",
        "combo_id",
        "role",
        "resolution",
        "track_id",
        "contact_regime",
        "cloth_asset_id",
        "solver_reference_scene",
        "target_steps",
        "vertex_count",
        "layer_count",
        "sphere_translate_y",
        "dt_seconds",
        "friction",
        "required",
        "notes",
        "scene_spec_version",
        "asset_library_version",
    ]
    write_csv(workspace / "experiment_plan_summary.csv", plan_fields, plan_rows)
    write_csv(run_dir / "experiment_plan_summary.csv", plan_fields, plan_rows)


def _progress(run_dir, case_slug, solver_name, stage, status, message):
    timestamp = datetime.now().isoformat(timespec="seconds")
    line = "[{}] [{}:{}] {} - {}: {}".format(timestamp, solver_name, case_slug, stage, status, message)
    print(line, flush=True)
    path = run_dir / "run_progress.csv"
    exists = path.exists()
    row = {
        "timestamp": timestamp,
        "solver": solver_name,
        "case_slug": case_slug,
        "stage": stage,
        "status": status,
        "message": message,
    }
    if exists:
        rows = []
        try:
            import csv

            with path.open("a", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(row.keys()))
                writer.writerow(row)
            return
        except Exception:
            pass
    write_csv(path, list(row.keys()), [row])


def _copy_scene(src, dst, frame_count, frame_count_source, case_slug, solver_timeout_policy):
    text = src.read_text(encoding="utf-8")
    text = text.rstrip() + """

run_case_execution:
  effective_frame_count: {frame_count}
  frame_count_source: {frame_count_source}
  notes: Agent may map this frame count into the solver-specific scene adapter but may not change physical scene parameters.
""".format(frame_count=frame_count, frame_count_source=frame_count_source)
    text = text.rstrip() + "\n\n" + _solver_timeout_policy_yaml(solver_timeout_policy).rstrip() + "\n"
    if "\nscene_adapter_invariant_policy:" not in "\n" + text:
        text = text.rstrip() + "\n" + _scene_adapter_invariant_policy_yaml(case_slug).rstrip() + "\n"
    if "\nposition_relation_contract:" not in "\n" + text:
        text = text.rstrip() + "\n\n" + _position_relation_contract_yaml(case_slug).rstrip() + "\n"
    if frame_count_source == "human_cli_parameter":
        text = text.rstrip() + """

run_case_overrides:
  frame_count: {frame_count}
  override_authority: human_cli_parameter
  notes: Agent may map this frame count into the solver-specific scene adapter but may not change other physical scene parameters.
""".format(frame_count=frame_count)
    write_text(dst, text.rstrip() + "\n")


def _update_case_json(
    case_dir,
    case_slug,
    solver_name,
    case_cfg,
    scene_spec_version,
    canonical_scene_path,
    run_dir,
    artifact_pack,
    effective_frame_count,
    frame_count_source,
    solver_timeout_policy,
):
    case_path = case_dir / "case.json"
    case_meta = read_json(case_path)
    case_meta.update(
        {
            "case_name": case_cfg["display"],
            "task_id": "case_" + case_slug,
            "task_type": "repository_to_artifact_execution",
            "mode": "execution mode",
            "solver": solver_name,
            "scene": case_cfg["scene"],
            "scene_spec_version": scene_spec_version,
            "asset_library_version": ASSET_LIBRARY_VERSION,
            "primary_combination": case_cfg.get("primary_combination", "unavailable"),
            "experiment_plan": case_cfg.get("experiment_plan", []),
            "required_telemetry": case_cfg["required_telemetry"],
            "input_labels": [
                "solver repository",
                "built-in canonical scene spec",
                "asset library manifest",
                "asset format candidate inventory",
                "asset selection policy",
                "asset orientation policy and tool",
                "experiment plan summary",
                "agent-run execution artifacts",
            ],
            "required_outputs": [
                "source inspection log",
                "native reference driver discovery report",
                "source-code scene capability report",
                "solver config field inventory",
                "runner parameter inventory",
                "scene loader capability matrix",
                "scene adapter design rationale",
                "baseline scene adapter",
                "baseline placement report",
                "asset orientation report",
                "asset conversion provenance",
                "position relation report",
                "position invariant diff report",
                "controlled parameter diff report",
                "placement repair report when needed",
                "environment/build report",
                "scene mapping report",
                "preflight report",
                "probe execution log",
                "scene/action integrity attempt table",
                "bounded scene repair summary",
                "execution-limited summary with timeout/repair-failure rows",
                "execution log or failure report",
                "run manifest",
                "execution provenance",
                "generated file inventory",
                "normalized telemetry",
                "claim gate",
                "human review package",
                "benchmark artifact package",
            ],
            "human_review_checkpoints": [
                "confirm Agent discovered or ruled out native similar scene drivers before mapping",
                "confirm source-code capability extraction supports every scene-adapter field used",
                "confirm accepted baseline scene adapter preserves the intended scene/action before parameter sweeps",
                "confirm generated or converted mesh face orientation matches solver-native, project-wide convention, or functional contact-surface evidence; wedge assets must have the narrow ridge/tip facing up",
                "confirm per-case position relations are plausible before formal execution",
                "confirm later experiment combinations only change declared variables and preserve baseline placement relations",
                "confirm canonical scene mapping and asset equivalence",
                "confirm probe scene/action integrity before formal execution",
                "confirm any repair changed only non-physical scene-adapter or output infrastructure",
                "confirm execution status, timeout status, or failure reason",
                "confirm telemetry completeness and unavailable fields",
                "confirm diagnostic proxy wording and metric interpretation",
                "confirm paper use level for each experiment combo",
                "confirm physical solver logic was not modified",
            ],
            "human_review_matrix": _human_review_matrix(case_slug, solver_name, case_cfg),
            "canonical_scene_spec": {
                "scene_id": case_slug,
                "scene_spec_version": scene_spec_version,
                "scene_file": "canonical_scene_spec.yaml",
                "human_defined": "yes",
                "agent_may_change_physical_parameters": "no",
                "physical_parameter_change_requires_human_review": "yes",
                "asset_library_version": ASSET_LIBRARY_VERSION,
                "asset_manifest": "asset_manifest.yaml",
                "canonical_asset_inventory": "canonical_asset_inventory.csv",
                "solver_reference_asset_inventory": "solver_reference_asset_inventory.csv",
                "asset_format_candidates": "asset_format_candidates.csv",
                "asset_selection_policy": "asset_selection_policy.md",
                "asset_orientation_policy": "asset_orientation_policy.md",
                "asset_orientation_tool": "scripts/asset_orientation_tools.py",
                "asset_orientation_report_template": "asset_orientation_report_template.csv",
                "asset_conversion_provenance_template": "asset_conversion_provenance_template.csv",
                "asset_binding_summary": "asset_binding_summary.csv",
                "experiment_plan_summary": "experiment_plan_summary.csv",
                "native_driver_discovery_required": "yes",
                "source_code_capability_extraction_required": "yes",
                "mapping_strategy": "mimic native driver plus transfer canonical parameters into code-supported fields",
                "scene_adapter_invariant_policy": _scene_adapter_invariant_policy(case_slug),
                "position_relation_contract": _position_relation_contract(case_slug),
                "probe_before_formal_execution_required": "yes",
                "max_scene_repair_attempts": 2,
                "repair_boundary": "non-physical scene adapter, asset binding, runner binding, logging/export/parser/postprocess only",
                "default_frame_count": case_cfg["default_frame_count"],
                "run_case_execution": {
                    "effective_frame_count": effective_frame_count,
                    "frame_count_source": frame_count_source,
                },
                "formal_solver_timeout_policy": solver_timeout_policy,
                "run_case_overrides": {
                    "frame_count": effective_frame_count if frame_count_source == "human_cli_parameter" else "none",
                    "override_authority": frame_count_source,
                },
            },
            "execution_provenance": {
                "command": "pending environment Agent execution",
                "cwd": "pending environment Agent execution",
                "environment_summary": "pending environment Agent execution",
                "output_directory": "workspace/agent_runs",
                "returncode": "not started",
                "status": "agent task bundle created",
                "physical_logic_modified": "no or requires author verification after Agent execution",
                "notes": "run-case prepared the repository-to-artifact Agent task bundle; execution artifacts must be filled by the environment Agent.",
            },
            "agent_output_label": "artifact_pack",
            "notes": case_cfg["notes"],
        }
    )
    write_json(case_path, case_meta)


def _write_finalize_commands(
    run_dir,
    workspace,
    artifact_pack,
    case_slug,
    run_synthesis_with_agent=False,
    synthesis_agent_backend="codex",
    codex_sandbox="workspace-write",
    codex_approval="never",
    codex_model=None,
):
    package_root = Path(__file__).resolve().parents[1]
    python = shlex.quote(sys.executable)
    pythonpath = shlex.quote(str(package_root))
    synthesis_args = [
        "--run-dir",
        shlex.quote(str(run_dir)),
        "--output",
        shlex.quote(str(run_dir / "run_synthesis_package")),
    ]
    if run_synthesis_with_agent:
        synthesis_args.extend(["--execute-agent", "--agent-backend", shlex.quote(synthesis_agent_backend)])
        synthesis_args.extend(["--codex-sandbox", shlex.quote(codex_sandbox)])
        synthesis_args.extend(["--codex-approval", shlex.quote(codex_approval)])
        if codex_model:
            synthesis_args.extend(["--codex-model", shlex.quote(codex_model)])
    synthesis_command = "{python} -m clothbenchagent synthesize-run {args}".format(
        python=python,
        args=" ".join(synthesis_args),
    )
    script = """#!/usr/bin/env bash
set -euo pipefail

export PYTHONPATH={pythonpath}:${{PYTHONPATH:-}}

{python} -m clothbenchagent capability-graph build --run-dir "{run_dir}"
{python} -m clothbenchagent capability-graph validate --run-dir "{run_dir}"
{python} -m clothbenchagent capability-graph render --run-dir "{run_dir}"
{python} -m clothbenchagent capability-graph check-adapter --run-dir "{run_dir}"
{python} -m clothbenchagent scene-action-verify --run-dir "{run_dir}" --strict
{python} -m clothbenchagent.scene_verifier.repair_guard gate --run-dir "{run_dir}"
{python} -m clothbenchagent scene-integrity "{workspace}"
{python} -m clothbenchagent supervise-execution "{workspace}" --case "{case_slug}"
{python} -m clothbenchagent review-assist "{workspace}" --overwrite
{python} -m clothbenchagent review-status "{workspace}"
{python} -m clothbenchagent validate "{workspace}" --schema
{python} -m clothbenchagent instrument "{workspace}" --case "{case_slug}"
{python} -m clothbenchagent audit "{workspace}"
{python} -m clothbenchagent review-status "{workspace}"
{python} -m clothbenchagent figure-index "{workspace}"
{python} -m clothbenchagent typed-claim-gate build --run-dir "{run_dir}"
{python} -m clothbenchagent typed-claim-gate validate --run-dir "{run_dir}"
{python} -m clothbenchagent typed-claim-gate report --run-dir "{run_dir}"
{python} -m clothbenchagent run-card build --run-dir "{run_dir}"
{python} -m clothbenchagent build "{workspace}" "{artifact_pack}"
{python} -m clothbenchagent evaluation-truth build --run-dir "{run_dir}"
{python} -m clothbenchagent evaluation report --run-dir "{run_dir}"
{python} -m clothbenchagent evaluation-truth build --artifact-pack "{artifact_pack}"
{python} -m clothbenchagent evaluation report --artifact-pack "{artifact_pack}"
{python} -m clothbenchagent dashboard build --artifact-pack "{artifact_pack}"
{python} -m clothbenchagent quality-check "{artifact_pack}" || true
{synthesis_command}
""".format(
        python=python,
        pythonpath=pythonpath,
        run_dir=run_dir,
        workspace=workspace,
        case_slug=case_slug,
        artifact_pack=artifact_pack,
        synthesis_command=synthesis_command,
    )
    path = run_dir / "finalize_after_agent.sh"
    # These are reporting/archiving steps, not permission to launch a solver.
    # Run every step and retain the first nonzero exit code instead of letting
    # an early strict checker suppress the failed candidate's artifact package.
    script = script.replace("set -euo pipefail", """set -uo pipefail
cba_finalize_status=0
cba_step() {
  "$@"
  cba_step_status=$?
  if [ "$cba_step_status" -ne 0 ] && [ "$cba_finalize_status" -eq 0 ]; then
    cba_finalize_status=$cba_step_status
  fi
  return 0
}""")
    script = "\n".join(
        # quality-check was explicitly diagnostic in the existing workflow;
        # preserve that role, while strict verifier/gate errors remain fatal.
        "cba_step " + line if line.startswith(python + " -m ") and not line.endswith(" || true") else line
        for line in script.splitlines())
    script += '\n{} -m clothbenchagent scene-package archive --run-dir {} --exit-code "$cba_finalize_status"\nexit "$cba_finalize_status"\n'.format(
        python, shlex.quote(str(run_dir)))
    write_text(path, script)
    path.chmod(0o755)
    return path


def _run_subprocess(command, cwd, stdin_text=None, timeout=None, shell=False):
    return subprocess.run(
        command,
        cwd=str(cwd),
        input=stdin_text,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        shell=shell,
    )


def _progress_bar(current, total, width=32):
    if not total or total <= 0:
        return "[{}] {}".format("?" * min(width, 8), current)
    current = max(0, min(current, total))
    filled = int(width * float(current) / float(total))
    return "[{}{}] {}/{}".format("#" * filled, "." * (width - filled), current, total)


def _extract_progress_value(message):
    text = str(message or "")
    value = None
    total = None
    for pattern in [r"\bframe=(\d+)\b", r"\bsaved_obj_files=(\d+)\b", r"\bframes_done=(\d+)\b"]:
        match = re.search(pattern, text)
        if match:
            value = int(match.group(1))
            break
    for pattern in [r"\btotal_frames=(\d+)\b", r"\btotal=(\d+)\b"]:
        match = re.search(pattern, text)
        if match:
            total = int(match.group(1))
            break
    return value, total


def _terminal_width(default=120):
    try:
        return shutil.get_terminal_size((default, 20)).columns
    except Exception:
        return default


def _compact_progress_message(message):
    text = str(message or "")
    if " command=" in text:
        text = text.split(" command=", 1)[0] + " command=<recorded>"
    elif text.startswith("command="):
        text = "command=<recorded>"
    return text


def _truncate_terminal_line(line):
    width = max(60, _terminal_width() - 1)
    if len(line) <= width:
        return line
    return line[: max(0, width - 3)] + "..."


def _clear_terminal_line():
    sys.stdout.write("\r\033[2K")


def _progress_inline_enabled():
    value = os.environ.get("CAB_PROGRESS_INLINE", "1").strip().lower()
    return value not in {"0", "false", "no", "off"}


def _progress_section_key(row):
    solver = row.get("solver", "")
    case = row.get("case", row.get("case_slug", ""))
    combo = row.get("combo") or row.get("combo_id") or row.get("case_variant", "") or "case_level"
    return (solver or "solver", case or "case", combo)


def _progress_section_title(row):
    timestamp = row.get("timestamp", "")
    solver, case, combo = _progress_section_key(row)
    return "[{}] Experiment combo: {}:{}:{}".format(timestamp, solver, case, combo)


def _progress_milestone_bucket(current, total):
    if current is None:
        return None
    if total and total > 0:
        if current <= 0:
            return 0
        if current >= total:
            return 100
        return int((100.0 * float(current) / float(total)) // 10) * 10
    return int(current // 25) * 25


def _monitor_agent_progress(progress_path, default_total_frames, stop_event):
    last_count = 0
    current_section = None
    inline_active = False
    inline_key = None
    inline_width = 0
    milestone_buckets = {}
    use_inline = _progress_inline_enabled()

    def finish_inline():
        nonlocal inline_active, inline_key, inline_width
        if inline_active:
            sys.stdout.write("\n")
            sys.stdout.flush()
            inline_active = False
            inline_key = None
            inline_width = 0

    def write_inline_progress(line):
        nonlocal inline_active, inline_width
        text = _truncate_terminal_line(line)
        padding = " " * max(0, inline_width - len(text))
        sys.stdout.write("\r{}{}".format(text, padding))
        sys.stdout.flush()
        inline_active = True
        inline_width = len(text)

    def print_progress_line(line):
        finish_inline()
        print(_truncate_terminal_line(line), flush=True)

    def ensure_section(row):
        nonlocal current_section
        section = _progress_section_key(row)
        if section != current_section:
            finish_inline()
            if current_section is not None:
                print("", flush=True)
            print(_progress_section_title(row), flush=True)
            current_section = section

    while not stop_event.is_set() or progress_path.exists():
        rows = []
        if progress_path.exists():
            try:
                with progress_path.open("r", encoding="utf-8", newline="") as f:
                    rows = list(csv.DictReader(f))
            except Exception:
                rows = []
        if len(rows) > last_count:
            for row in rows[last_count:]:
                ensure_section(row)
                timestamp = row.get("timestamp", "")
                solver = row.get("solver", "")
                case = row.get("case", row.get("case_slug", ""))
                combo = row.get("combo") or row.get("combo_id") or row.get("case_variant", "")
                stage = row.get("stage", "")
                status = row.get("status", "")
                message = _compact_progress_message(row.get("message", ""))
                current, total = _extract_progress_value(message)
                total = total or default_total_frames
                combo_label = combo or "case_level"
                prefix = "[{}] [{}:{}:{}] {} - {}".format(timestamp, solver, case, combo_label, stage, status)
                if current is not None:
                    inline_line = "  progress {} - {} {} {}".format(stage, status, _progress_bar(current, total), message)
                    line = "{} {} {}".format(prefix, _progress_bar(current, total), message)
                else:
                    line = "{}: {}".format(prefix, message)
                    inline_line = line
                status_lower = str(status).lower()
                terminal_status = status_lower in {"completed", "failed", "timeout", "error", "skipped"}
                row_inline_key = (solver, case, combo_label, stage)
                starts_command = "command=<recorded>" in message or message.startswith("starting command")
                inline_progress = current is not None and status_lower in {"running", "status"} and not terminal_status and not starts_command
                if inline_progress:
                    if use_inline:
                        if inline_active and inline_key != row_inline_key:
                            finish_inline()
                        write_inline_progress(inline_line)
                        inline_key = row_inline_key
                    else:
                        bucket = _progress_milestone_bucket(current, total)
                        if milestone_buckets.get(row_inline_key) != bucket:
                            milestone_buckets[row_inline_key] = bucket
                            print_progress_line(line)
                else:
                    print_progress_line(line)
            last_count = len(rows)
        if stop_event.is_set() and len(rows) == last_count:
            break
        time.sleep(1.0)
    finish_inline()


def _run_subprocess_live(
    command,
    cwd,
    stdin_text=None,
    timeout=None,
    shell=False,
    progress_path=None,
    default_total_frames=None,
    show_output=False,
):
    stdout_chunks = []
    stderr_chunks = []
    stop_event = threading.Event()
    progress_thread = None
    if progress_path is not None:
        progress_thread = threading.Thread(
            target=_monitor_agent_progress,
            args=(Path(progress_path), default_total_frames, stop_event),
            daemon=True,
        )
        progress_thread.start()

    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=shell,
        bufsize=1,
    )

    def reader(stream, chunks, target):
        try:
            for line in iter(stream.readline, ""):
                chunks.append(line)
                if show_output:
                    target.write(line)
                    target.flush()
        finally:
            try:
                stream.close()
            except Exception:
                pass

    stdout_thread = threading.Thread(target=reader, args=(process.stdout, stdout_chunks, sys.stdout), daemon=True)
    stderr_thread = threading.Thread(target=reader, args=(process.stderr, stderr_chunks, sys.stderr), daemon=True)
    stdout_thread.start()
    stderr_thread.start()

    if stdin_text is not None:
        try:
            process.stdin.write(stdin_text)
            process.stdin.flush()
        except Exception:
            pass
    try:
        process.stdin.close()
    except Exception:
        pass

    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        returncode = process.wait()
        stderr_chunks.append("\nprocess timed out after {} seconds\n".format(timeout))
    stdout_thread.join(timeout=2)
    stderr_thread.join(timeout=2)
    stop_event.set()
    if progress_thread is not None:
        progress_thread.join(timeout=3)
    return subprocess.CompletedProcess(
        command,
        returncode,
        stdout="".join(stdout_chunks),
        stderr="".join(stderr_chunks),
    )


def _write_process_logs(prefix, command_label, result):
    write_text(prefix.with_name(prefix.name + "_command.txt"), command_label + "\n")
    write_text(prefix.with_name(prefix.name + "_stdout.txt"), result.stdout or "")
    write_text(prefix.with_name(prefix.name + "_stderr.txt"), result.stderr or "")
    summary = {
        "command": command_label,
        "returncode": result.returncode,
        "stdout_file": str(prefix.with_name(prefix.name + "_stdout.txt")),
        "stderr_file": str(prefix.with_name(prefix.name + "_stderr.txt")),
    }
    write_json(prefix.with_name(prefix.name + "_summary.json"), summary)
    return summary


def _default_codex_command(run_dir, solver_repo_path, codex_sandbox, codex_approval, codex_model=None):
    codex_bin = shutil.which("codex")
    if not codex_bin:
        raise FileNotFoundError("codex executable not found; pass --agent-command or install Codex CLI")
    help_result = subprocess.run(
        [codex_bin, "exec", "--help"],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    supports_approval = "--ask-for-approval" in ((help_result.stdout or "") + (help_result.stderr or ""))
    command = [
        codex_bin,
        "exec",
        "--ephemeral",
        "--skip-git-repo-check",
        "--cd",
        str(run_dir),
        "--add-dir",
        str(run_dir),
        "--add-dir",
        str(solver_repo_path),
        "--sandbox",
        codex_sandbox,
        "-",
    ]
    if supports_approval:
        command[-1:-1] = ["--ask-for-approval", codex_approval]
    if codex_model:
        command[2:2] = [
            "--model",
            codex_model,
            "--config",
            'model_reasoning_effort="xhigh"',
        ]
    return command


def _render_agent_command(command_template, prompt_file, run_dir, workspace, solver_repo_path):
    replacements = {
        "{prompt_file}": str(prompt_file),
        "{run_dir}": str(run_dir),
        "{workspace}": str(workspace),
        "{solver_repo}": str(solver_repo_path),
    }
    rendered = command_template
    for key, value in replacements.items():
        rendered = rendered.replace(key, value)
    return rendered


def _execute_agent(
    manifest,
    solver_repo_path,
    agent_command=None,
    codex_sandbox="workspace-write",
    codex_approval="never",
    codex_model=None,
    timeout=None,
    show_agent_output=False,
):
    run_dir = Path(manifest["run_dir"])
    workspace = Path(manifest["workspace"])
    prompt_file = Path(manifest["agent_prompt"])
    prompt_text = prompt_file.read_text(encoding="utf-8")
    default_agent_run_dir = workspace / "agent_runs" / ("agent_" + manifest["case"])
    progress_path = Path(manifest.get("agent_run_dir", default_agent_run_dir)) / "agent_progress.csv"
    default_total_frames = manifest.get("effective_frame_count")

    if agent_command:
        command = _render_agent_command(agent_command, prompt_file, run_dir, workspace, solver_repo_path)
        result = _run_subprocess_live(
            command,
            cwd=run_dir,
            stdin_text=prompt_text,
            timeout=timeout,
            shell=True,
            progress_path=progress_path,
            default_total_frames=default_total_frames,
            show_output=show_agent_output,
        )
        command_label = command
    else:
        command = _default_codex_command(run_dir, solver_repo_path, codex_sandbox, codex_approval, codex_model=codex_model)
        result = _run_subprocess_live(
            command,
            cwd=run_dir,
            stdin_text=prompt_text,
            timeout=timeout,
            shell=False,
            progress_path=progress_path,
            default_total_frames=default_total_frames,
            show_output=show_agent_output,
        )
        command_label = " ".join(shlex.quote(part) for part in command)

    summary = _write_process_logs(run_dir / "agent_execution", command_label, result)
    manifest["agent_has_executed"] = "yes"
    manifest["agent_execution_returncode"] = result.returncode
    manifest["agent_execution_summary"] = summary
    manifest["solver_execution_status"] = "agent completed; inspect agent artifacts" if result.returncode == 0 else "agent command failed"
    write_json(run_dir / "run_case_manifest.json", manifest)
    write_json(run_dir / "run_case_status.json", manifest)
    return result


def _auto_finalize(manifest, timeout=None):
    run_dir = Path(manifest["run_dir"])
    finalize_script = Path(manifest["finalize_after_agent"])
    from .run_cards.failure_archive import archive_finalization
    finalization_error = None
    try:
        result = _run_subprocess([str(finalize_script)], cwd=run_dir, timeout=timeout, shell=False)
    except subprocess.TimeoutExpired as exc:
        finalization_error = "finalization timeout: {}".format(exc)
        result = subprocess.CompletedProcess([str(finalize_script)], 124, stdout="", stderr=str(exc))
    except OSError as exc:
        finalization_error = str(exc)
        result = subprocess.CompletedProcess([str(finalize_script)], 1, stdout="", stderr=str(exc))
    summary = _write_process_logs(run_dir / "finalize", str(finalize_script), result)
    manifest["auto_finalize_has_run"] = "yes"
    manifest["auto_finalize_returncode"] = result.returncode
    manifest["auto_finalize_summary"] = summary
    if result.returncode == 0:
        manifest["artifact_pack_status"] = "built"
    else:
        manifest["artifact_pack_status"] = "finalize failed"
    write_json(run_dir / "run_case_manifest.json", manifest)
    write_json(run_dir / "run_case_status.json", manifest)
    archive_finalization(run_dir, result.returncode, finalization_error)
    return result


def run_scene_package(record, parameters, asset_root, input_inventory, mapping, capabilities,
                      execution_plan, repository_root, output, execute=False, proposal_command=None, skill_mode="on"):
    """Primary package entry. Legacy case slugs remain an explicitly separate workflow."""
    from .contracts.scene_package import digest, immutable_json, instantiate_task
    from .contracts.validate_contract import load_contract
    from .scene_verifier.session import SceneSession
    from .agent_run import SceneProposalCommand, build_scene_agent_context
    from .skill_runtime import skill_treatment
    treatment = skill_treatment(skill_mode)
    previous = Path(str(output) + ".prepared.json")
    if previous.exists() and load_contract(str(previous)).get("skill_treatment") != treatment:
        raise ValueError("prepared run has a different Skill treatment; use a new output prefix")
    if skill_mode == "off" and Path(str(output) + ".skill").exists():
        raise ValueError("Skill-off output contains old Skill resources; use a new output prefix")
    instance = instantiate_task(record, load_contract(parameters) if parameters else {}, asset_root)
    files, mapping_data = load_contract(input_inventory), load_contract(mapping)
    capability_data, plan = load_contract(capabilities), load_contract(execution_plan)
    if not execute:
        from .skill_runtime import export_skill
        context = build_scene_agent_context(instance, mapping_data, skill_mode=skill_mode, repair_policy=plan.get("repair_policy", {}))
        skill_export = (export_skill(str(output) + ".skill/scene-mapping", expected_digest=context["skill"]["bundle_digest"])
                        if skill_mode == "on" else None)
        result = {"status": "PREPARED", "instance_digest": instance["instance_digest"],
                  "execution_plan_digest": digest(plan), "solver_executions": 0,
                  "scene_mapping_skill": skill_export,
                  "skill_mode": skill_mode, "skill_treatment": treatment, "treatment_digest": digest(treatment),
                  "next_step": "review bindings, budgets and process isolation before --execute"}
        immutable_json(str(output) + ".prepared.json", result)
        immutable_json(str(output) + ".agent-context.json", context)
        return result
    session = SceneSession(output, instance, files, mapping_data, capability_data, plan, repository_root, skill_mode=skill_mode)
    provider = None
    if proposal_command:
        if not plan.get("agent_isolation_reviewed"):
            return session.finish("UNAVAILABLE", "agent sandbox/write-access isolation has not been reviewed", "loaded")
        try:
            provider = SceneProposalCommand(proposal_command, Path(output) / "agent_calls", repository_root,
                                            instance["budgets"]["max_agent_seconds"])
        except (ValueError, TypeError, KeyError, OSError) as exc:
            return session.finish("ERROR", "proposal provider setup failed: {}".format(exc), "loaded")
    return session.run(provider)


def create_run_case(
    solver_repo: str,
    solver_name: str,
    case_slug: str,
    mode: str = "execute",
    agent_backend: str = "codex",
    run_root: str = "cab_runs",
    run_label: str = None,
    frame_count: int = None,
    solver_timeout: int = None,
    execute_agent: bool = False,
    auto_finalize: bool = False,
    agent_command: str = None,
    codex_sandbox: str = "workspace-write",
    codex_approval: str = "never",
    codex_model: str = None,
    agent_timeout: int = None,
    finalize_timeout: int = None,
    show_agent_output: bool = False,
    skill_mode: str = "on",
):
    from .skill_runtime import validate_skill_mode
    validate_skill_mode(skill_mode)
    if case_slug not in BUILTIN_CASES:
        raise ValueError("unsupported built-in case '{}'; choices: {}".format(case_slug, ", ".join(list_builtin_case_slugs())))
    if mode not in ("plan", "dry-run", "execute"):
        raise ValueError("mode must be one of: plan, dry-run, execute")
    if frame_count is not None and frame_count <= 0:
        raise ValueError("frame_count must be a positive integer")
    if auto_finalize and not execute_agent:
        raise ValueError("--auto-finalize requires --execute-agent")
    if execute_agent and not agent_command and agent_backend != "codex":
        raise ValueError("--execute-agent with non-codex backend requires --agent-command")

    solver_repo_path = Path(solver_repo).resolve()
    if not solver_repo_path.exists():
        raise FileNotFoundError("solver repo not found: {}".format(solver_repo_path))

    case_cfg = BUILTIN_CASES[case_slug]
    scene_spec_version = _scene_spec_version_for_case(case_slug, case_cfg)
    effective_frame_count = frame_count if frame_count is not None else case_cfg["default_frame_count"]
    frame_count_source = "human_cli_parameter" if frame_count is not None else "built_in_scene_default"
    solver_timeout_policy = _solver_timeout_policy(solver_name, case_slug, solver_timeout=solver_timeout)
    root = ensure_dir(Path(run_root).resolve())
    run_dir = ensure_dir(root / _run_label(solver_name, case_slug, run_label))
    previous_manifest = run_dir / "run_case_manifest.json"
    if previous_manifest.exists() and read_json(previous_manifest).get("skill_mode", "on") != skill_mode:
        raise ValueError("cannot change Skill mode in an existing run-case; use a new run label")
    _progress(
        run_dir,
        case_slug,
        solver_name,
        "prepare",
        "started",
        "creating run-case workspace; primary combination: {}".format(case_cfg.get("primary_combination", "unavailable")),
    )
    workspace = run_dir / "workspace"
    artifact_pack = run_dir / "artifact_pack"
    canonical_scene_path = run_dir / "canonical_scene_spec.yaml"

    scaffold_workspace(workspace, "{} {}".format(solver_name, case_cfg["display"]))
    scaffold_case(workspace, case_slug, case_cfg["display"], solver_name, "execution mode")
    _progress(run_dir, case_slug, solver_name, "workspace", "ready", "workspace and case scaffold created")
    _write_asset_and_plan_files(run_dir, workspace, case_slug, case_cfg, solver_name, solver_repo_path)
    _progress(
        run_dir,
        case_slug,
        solver_name,
        "assets",
        "ready",
        "canonical assets, asset candidates, reference bindings, and experiment plan written for {}".format(
            _normalize_solver_name(solver_name)
        ),
    )

    scene_src = CANONICAL_SCENE_DIR / case_cfg["scene_file"]
    _copy_scene(
        scene_src,
        canonical_scene_path,
        frame_count=effective_frame_count,
        frame_count_source=frame_count_source,
        case_slug=case_slug,
        solver_timeout_policy=solver_timeout_policy,
    )
    _copy_scene(
        scene_src,
        workspace / "canonical_scene_spec.yaml",
        frame_count=effective_frame_count,
        frame_count_source=frame_count_source,
        case_slug=case_slug,
        solver_timeout_policy=solver_timeout_policy,
    )
    ensure_dir(workspace / "canonical_scenes")
    _copy_scene(
        scene_src,
        workspace / "canonical_scenes" / case_cfg["scene_file"],
        frame_count=effective_frame_count,
        frame_count_source=frame_count_source,
        case_slug=case_slug,
        solver_timeout_policy=solver_timeout_policy,
    )
    _progress(
        run_dir,
        case_slug,
        solver_name,
        "scene",
        "ready",
        "scene spec version {}; effective frames={} ({})".format(
            scene_spec_version, effective_frame_count, frame_count_source
        ),
    )

    case_dir = workspace / "cases" / case_slug
    _update_case_json(
        case_dir,
        case_slug,
        solver_name,
        case_cfg,
        scene_spec_version,
        canonical_scene_path,
        run_dir,
        artifact_pack,
        effective_frame_count=effective_frame_count,
        frame_count_source=frame_count_source,
        solver_timeout_policy=solver_timeout_policy,
    )
    case_meta = read_json(case_dir / "case.json")
    task_contract = build_task_contract(
        run_dir=run_dir,
        workspace=workspace,
        solver_repo=str(solver_repo_path),
        solver_name=solver_name,
        case_slug=case_slug,
        canonical_scene=str(canonical_scene_path),
        mode=mode,
        case_cfg=case_cfg,
        case_meta=case_meta,
        frame_count=effective_frame_count,
        solver_timeout_policy=solver_timeout_policy,
    )
    contract_bundle = write_contract_bundle(run_dir, task_contract)
    _progress(
        run_dir,
        case_slug,
        solver_name,
        "contract",
        contract_bundle["status"].lower(),
        "task contract validation status {}".format(contract_bundle["status"]),
    )
    if contract_bundle["status"] == "FAIL":
        blocked_manifest = {
            "run_case_status": "blocked_by_contract_validation",
            "skill_mode": skill_mode,
            "solver_name": solver_name,
            "solver_repo": str(solver_repo_path),
            "case": case_slug,
            "mode": mode,
            "run_dir": str(run_dir),
            "workspace": str(workspace),
            "canonical_scene_spec": str(canonical_scene_path),
            "task_contract": str(contract_bundle["task_contract"]),
            "contract_validation_report": str(contract_bundle["contract_validation_report"]),
            "contract_validation_status": contract_bundle["status"],
            "notes": "Contract validation failed; Agent execution is blocked before solver interaction.",
        }
        write_json(run_dir / "run_case_manifest.json", blocked_manifest)
        write_json(run_dir / "run_case_status.json", blocked_manifest)
        raise ValueError(
            "task contract validation failed; see {}".format(contract_bundle["contract_validation_report"])
        )
    case_meta["task_contract"] = str(contract_bundle["task_contract"])
    case_meta["contract_validation_report"] = str(contract_bundle["contract_validation_report"])
    case_meta["contract_validation_report_md"] = str(contract_bundle["contract_validation_report_md"])
    case_meta["contract_validation_status"] = contract_bundle["status"]
    write_json(case_dir / "case.json", case_meta)

    agent_run_dir = create_agent_run_bundle(
        workspace=workspace,
        case_slug=case_slug,
        solver_repo=str(solver_repo_path),
        canonical_scene=str(canonical_scene_path),
        mode=mode,
        agent_backend=agent_backend,
        run_label="agent_" + case_slug,
        output_root=str(workspace / "agent_runs"),
        task_contract=str(contract_bundle["task_contract"]),
        contract_validation_report=str(contract_bundle["contract_validation_report"]),
        contract_validation_report_md=str(contract_bundle["contract_validation_report_md"]),
        contract_validation_status=contract_bundle["status"],
        skill_mode=skill_mode,
    )
    registered_adapter = None
    if _normalize_solver_name(solver_name) == "Argus" and case_slug == "sharp_edge_drag":
        registered_adapter = install_argus_sharp_edge_adapter(
            agent_run_dir=agent_run_dir,
            solver_repo=solver_repo_path,
            target_frames=effective_frame_count,
            probe_frames=80,
        )
        prompt_path = agent_run_dir / "agent_prompt.md"
        prompt_text = prompt_path.read_text(encoding="utf-8")
        prompt_text += """

## Binding Registered Solver Adapter

This framework bundle includes the frozen registered adapter `{adapter_id}`.

- Manifest: `{manifest}`
- Adapter root: `{root}`
- Binding primary probe config: `{baseline_probe_config}`
- Binding primary formal config: `{baseline_config}`

This adapter was registered from the successful pre-existing Experiment-A
Argus mapping before the current campaign. Its converted assets, coordinate
mapping, transforms, remeshing values, motion times, friction, timestep, and
material binding are solver-effective task specifications, not suggestions.

You MUST use these registered configs and assets unchanged for probe and formal
execution. You may create fresh output directories and evidence files. Do not
synthesize an alternative adapter, rotate the raw canonical OBJ at runtime, or
change any registered solver-effective field. Repository inspection and
capability evidence are still required, but adapter selection is already
resolved by the framework. If a registered file fails its manifest hash or
cannot be used, stop and record a protocol deviation instead of substituting a
new mapping.
""".format(**registered_adapter)
        write_text(prompt_path, prompt_text)
        command_manifest_path = agent_run_dir / "command_manifest.json"
        command_manifest = read_json(command_manifest_path)
        command_manifest["registered_adapter"] = registered_adapter
        write_json(command_manifest_path, command_manifest)
    _progress(run_dir, case_slug, solver_name, "agent_bundle", "ready", "agent prompt and task bundle created")

    finalize_script = _write_finalize_commands(
        run_dir,
        workspace,
        artifact_pack,
        case_slug,
        run_synthesis_with_agent=execute_agent and agent_backend == "codex",
        synthesis_agent_backend=agent_backend,
        codex_sandbox=codex_sandbox,
        codex_approval=codex_approval,
        codex_model=codex_model,
    )
    manifest = {
        "run_case_status": "prepared",
        "skill_mode": skill_mode,
        "skill_scope": "additional_scene_mapping_skill_in_legacy_preparation",
        "solver_name": solver_name,
        "solver_repo": str(solver_repo_path),
        "case": case_slug,
        "mode": mode,
        "agent_backend": agent_backend,
        "run_dir": str(run_dir),
        "workspace": str(workspace),
        "canonical_scene_spec": str(canonical_scene_path),
        "task_contract": str(contract_bundle["task_contract"]),
        "task_contract_schema": str(contract_bundle["task_contract_schema"]),
        "contract_validation_report": str(contract_bundle["contract_validation_report"]),
        "contract_validation_report_md": str(contract_bundle["contract_validation_report_md"]),
        "contract_validation_status": contract_bundle["status"],
        "agent_run_dir": str(agent_run_dir),
        "agent_prompt": str(agent_run_dir / "agent_prompt.md"),
        "registered_adapter": registered_adapter or "not_applicable",
        "capability_graph_expected": "yes",
        "capability_graph_status": "pending_agent_execution",
        "capability_graph_dir": str(agent_run_dir),
        "artifact_pack": str(artifact_pack),
        "finalize_after_agent": str(finalize_script),
        "scene_spec_version": scene_spec_version,
        "asset_library_version": ASSET_LIBRARY_VERSION,
        "default_frame_count": case_cfg["default_frame_count"],
        "effective_frame_count": effective_frame_count,
        "frame_count_source": frame_count_source,
        "frame_count_override": frame_count if frame_count is not None else "none",
        "formal_solver_timeout_policy": solver_timeout_policy,
        "formal_combo_timeout_seconds": solver_timeout_policy["formal_combo_timeout_seconds"],
        "solver_timeout_source": solver_timeout_policy["timeout_source"],
        "primary_combination": case_cfg.get("primary_combination", "unavailable"),
        "asset_manifest": str(run_dir / "asset_manifest.yaml"),
        "canonical_asset_inventory": str(run_dir / "canonical_asset_inventory.csv"),
        "solver_reference_asset_inventory": str(run_dir / "solver_reference_asset_inventory.csv"),
        "asset_format_candidates": str(run_dir / "asset_format_candidates.csv"),
        "asset_selection_policy": str(run_dir / "asset_selection_policy.md"),
        "asset_orientation_policy": str(run_dir / "asset_orientation_policy.md"),
        "asset_orientation_tool": str(run_dir / "scripts" / "asset_orientation_tools.py"),
        "asset_orientation_report_template": str(run_dir / "asset_orientation_report_template.csv"),
        "asset_conversion_provenance_template": str(run_dir / "asset_conversion_provenance_template.csv"),
        "asset_binding_summary": str(run_dir / "asset_binding_summary.csv"),
        "experiment_plan_summary": str(run_dir / "experiment_plan_summary.csv"),
        "agent_has_executed": "no",
        "solver_execution_status": "not started by run-case CLI",
        "auto_finalize_requested": "yes" if auto_finalize else "no",
        "auto_finalize_has_run": "no",
        "agent_command_mode": "custom command" if agent_command else agent_backend,
        "notes": "run-case creates the built-in canonical scene workspace and constrained Agent task bundle. The environment Agent must consume agent_prompt.md to perform repository inspection, native-driver discovery, source-code capability extraction, mimic-and-transfer scene mapping, probe execution, scene/action integrity checking, bounded non-physical repair when needed, solver execution, and artifact collection.",
    }
    write_json(run_dir / "run_case_manifest.json", manifest)
    write_json(run_dir / "run_case_status.json", manifest)
    write_text(
        run_dir / "README_run_case.md",
        """# ClothBenchAgent run-case

Status: prepared.

This directory was created by `clothbenchagent run-case`.

## What is ready

- Workspace: `{workspace}`
- Built-in canonical scene: `{canonical_scene}`
- Machine-verifiable task contract: `{task_contract}`
- Contract validation report: `{contract_validation_report}`
- Contract validation status: `{contract_validation_status}`
- Scene spec version: `{scene_spec_version}`
- Asset manifest: `{asset_manifest}`
- Canonical asset inventory: `{canonical_asset_inventory}`
- Solver-reference asset inventory: `{solver_reference_asset_inventory}`
- Asset format candidates: `{asset_format_candidates}`
- Asset selection policy: `{asset_selection_policy}`
- Asset orientation policy: `{asset_orientation_policy}`
- Asset orientation tool: `{asset_orientation_tool}`
- Asset binding summary: `{asset_binding_summary}`
- Experiment plan summary: `{experiment_plan_summary}`
- Primary combination: `{primary_combination}`
- Default frame count: `{default_frame_count}`
- Effective frame count: `{effective_frame_count}`
- Frame count source: `{frame_count_source}`
- Agent task bundle: `{agent_run_dir}`
- Agent prompt: `{agent_prompt}`
- Final artifact pack target: `{artifact_pack}`

## Next action

Give the generated `agent_prompt.md` to the selected environment Agent. The Agent must inspect the repository, discover native scene drivers, read the source-code scene loader/runner capability, generate a mimic-and-transfer scene adapter, run a short probe, perform scene/action integrity checking, repair only non-physical mapping issues if needed, and then run formal execution as allowed. After the Agent has collected artifacts, run:

```bash
{finalize_script}
```

Boundary: this command prepares the auditable SAI workflow. It does not by itself validate physical correctness and does not authorize physical solver logic changes. Probe repair may change only scene adapter, asset binding, runner binding, logging/export, parser, or post-processing infrastructure.
""".format(
            workspace=workspace,
            canonical_scene=canonical_scene_path,
            task_contract=contract_bundle["task_contract"],
            contract_validation_report=contract_bundle["contract_validation_report"],
            contract_validation_status=contract_bundle["status"],
            scene_spec_version=scene_spec_version,
            asset_manifest=run_dir / "asset_manifest.yaml",
            canonical_asset_inventory=run_dir / "canonical_asset_inventory.csv",
            solver_reference_asset_inventory=run_dir / "solver_reference_asset_inventory.csv",
            asset_format_candidates=run_dir / "asset_format_candidates.csv",
            asset_selection_policy=run_dir / "asset_selection_policy.md",
            asset_binding_summary=run_dir / "asset_binding_summary.csv",
            asset_orientation_policy=run_dir / "asset_orientation_policy.md",
            asset_orientation_tool=run_dir / "scripts" / "asset_orientation_tools.py",
            experiment_plan_summary=run_dir / "experiment_plan_summary.csv",
            primary_combination=case_cfg.get("primary_combination", "unavailable"),
            default_frame_count=case_cfg["default_frame_count"],
            effective_frame_count=effective_frame_count,
            frame_count_source=frame_count_source,
            agent_run_dir=agent_run_dir,
            agent_prompt=agent_run_dir / "agent_prompt.md",
            artifact_pack=artifact_pack,
            finalize_script=finalize_script,
        ),
    )

    if execute_agent:
        _progress(run_dir, case_slug, solver_name, "agent_execution", "started", "invoking environment Agent")
        agent_result = _execute_agent(
            manifest,
            solver_repo_path,
            agent_command=agent_command,
            codex_sandbox=codex_sandbox,
            codex_approval=codex_approval,
            codex_model=codex_model,
            timeout=agent_timeout,
            show_agent_output=show_agent_output,
        )
        _progress(
            run_dir,
            case_slug,
            solver_name,
            "agent_execution",
            "finished",
            "Agent return code {}".format(agent_result.returncode),
        )
        if auto_finalize:
            if agent_result.returncode == 0:
                _progress(run_dir, case_slug, solver_name, "finalize", "started", "building artifact pack")
                _auto_finalize(manifest, timeout=finalize_timeout)
                _progress(
                    run_dir,
                    case_slug,
                    solver_name,
                    "finalize",
                    "finished",
                    "finalize return code {}".format(manifest.get("auto_finalize_returncode", "unavailable")),
                )
            else:
                manifest["auto_finalize_has_run"] = "no"
                manifest["artifact_pack_status"] = "skipped because agent command failed"
                write_json(run_dir / "run_case_manifest.json", manifest)
                write_json(run_dir / "run_case_status.json", manifest)
                _progress(run_dir, case_slug, solver_name, "finalize", "skipped", "Agent command failed")
    else:
        _progress(run_dir, case_slug, solver_name, "agent_execution", "pending", "run prepared; Agent not invoked")

    return manifest
