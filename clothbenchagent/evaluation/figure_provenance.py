"""Build coverage, figure-panel provenance, and failure-taxonomy artifacts."""

import hashlib
from pathlib import Path

from ..utils import ensure_dir, read_csv, write_csv, write_json


COVERAGE_FIELDS = [
    "artifact_id",
    "solver",
    "task_id",
    "native_scene_affinity",
    "scene_complexity",
    "adaptation_burden",
    "telemetry_observability",
    "resolution",
    "status",
    "source_path",
    "source_hash",
    "evidence_basis",
    "notes",
]

FIGURE_PANEL_FIELDS = [
    "panel_id",
    "figure_id",
    "designated_run_uid",
    "source_run_uid",
    "companion_evidence_uid",
    "source_image",
    "source_hash",
    "solver",
    "task_id",
    "method_id",
    "source_method_id",
    "status",
    "common_audit_decision",
    "primary_failure_code",
    "frame_mesh_source",
    "frame_mesh_hash",
    "caption_term",
    "provenance_note",
]

FAILURE_TAXONOMY_FIELDS = [
    "failure_category",
    "primary_failure_code",
    "artifact_count",
    "source_table",
    "representative_artifact_ids",
    "secondary_failure_codes",
    "paper_safe_interpretation",
]


def _sha256_file(path):
    path = Path(path)
    if not path.exists() or not path.is_file():
        return "unavailable"
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


SCENARIOS = [
    {
        "solver": "C-IPC",
        "task_id": "creep_test",
        "resolutions": [21, 29, 41],
        "affinity": "partial",
        "complexity": "rigid_contact",
        "telemetry": "partial",
        "status": "boundary",
        "source": "/home/gts/benchmark/projects/Codim-IPC-main/results/creep_test",
        "notes": "coverage evidence exists, but no usable final C-IPC creep OBJ was selected for Fig. 4",
    },
    {
        "solver": "C-IPC",
        "task_id": "sharp_edge_drag",
        "resolutions": [21, 29, 41],
        "affinity": "partial",
        "complexity": "rigid_contact",
        "telemetry": "partial",
        "status": "verified",
        "source": "/home/gts/benchmark/runs/sharp_edge_drag_resolution/20260513-143228",
        "notes": "three resolution directories and a successful square41 figure source are retained",
    },
    {
        "solver": "C-IPC",
        "task_id": "multilayer_sphere_contact",
        "resolutions": [21, 29, 41],
        "affinity": "close",
        "complexity": "multilayer",
        "telemetry": "partial",
        "status": "verified",
        "source": "/home/gts/benchmark/runs/multilayer_sphere_contact_5layers_hard/20260522-151019",
        "notes": "accepted multilayer package and retained contact-frame source",
    },
    {
        "solver": "Argus",
        "task_id": "creep_test",
        "resolutions": [21, 29, 41],
        "affinity": "close",
        "complexity": "rigid_contact",
        "telemetry": "limited",
        "status": "boundary",
        "source": "/home/gts/cab_runs/formal_argus/argus_creep_test_rerun_20260617",
        "notes": "inspectable coverage with limited native telemetry",
    },
    {
        "solver": "Argus",
        "task_id": "sharp_edge_drag",
        "resolutions": [21, 29, 41],
        "affinity": "close",
        "complexity": "rigid_contact",
        "telemetry": "limited",
        "status": "verified",
        "source": "/home/gts/cab_runs/formal_argus/argus_sharp_edge_drag_20260617_2",
        "notes": "accepted low/medium/high resolution package",
    },
    {
        "solver": "Argus",
        "task_id": "multilayer_sphere_contact",
        "resolutions": [21, 29, 41],
        "affinity": "partial",
        "complexity": "multilayer",
        "telemetry": "limited",
        "status": "boundary",
        "source": "/home/gts/cab_runs/formal_argus/argus_multilayer_sphere_contact_20260618_2",
        "notes": "attempted capability-boundary package; primary formal outcome reached 21/140 frames",
    },
    {
        "solver": "stiffGIPC",
        "task_id": "creep_test",
        "resolutions": [41, 57, 81],
        "affinity": "close",
        "complexity": "rigid_contact",
        "telemetry": "full",
        "status": "verified",
        "source": "/home/gts/benchmark/runs/chapter6_stiffgipc_trackA_500",
        "notes": "Track A retained at all three resolutions",
    },
    {
        "solver": "stiffGIPC",
        "task_id": "sharp_edge_drag",
        "resolutions": [41, 57, 81],
        "affinity": "close",
        "complexity": "rigid_contact",
        "telemetry": "full",
        "status": "verified",
        "source": "/home/gts/benchmark/runs/chapter6_stiffgipc_trackB_sharp_500",
        "notes": "Track B retained at all three resolutions",
    },
    {
        "solver": "stiffGIPC",
        "task_id": "dense_block_compression",
        "resolutions": [41, 57, 81],
        "affinity": "close",
        "complexity": "dense_contact",
        "telemetry": "full",
        "status": "verified",
        "source": "/home/gts/benchmark/runs/chapter6_stiffgipc_trackC_140",
        "notes": "Dense-Block Compression retained at all three resolutions",
    },
]


def build_coverage_table(output):
    rows = []
    for scenario in SCENARIOS:
        for resolution in scenario["resolutions"]:
            source = Path(scenario["source"])
            candidates = []
            if source.exists():
                candidates.extend(sorted(source.rglob("summary.csv")))
                candidates.extend(sorted(source.rglob("manifest_public.csv")))
                candidates.extend(sorted(source.rglob("counter.txt")))
            resolution_matches = [
                path
                for path in candidates
                if "square{}".format(resolution) in path.as_posix().lower()
            ]
            source_file = (
                resolution_matches[0]
                if resolution_matches
                else (candidates[0] if candidates else source)
            )
            rows.append(
                {
                    "artifact_id": "coverage_{}_{}_{}".format(
                        scenario["solver"].lower().replace("-", "_"),
                        scenario["task_id"],
                        resolution,
                    ),
                    "solver": scenario["solver"],
                    "task_id": scenario["task_id"],
                    "native_scene_affinity": scenario["affinity"],
                    "scene_complexity": scenario["complexity"],
                    "adaptation_burden": "config_only"
                    if scenario["affinity"] == "close"
                    else "driver_adaptation",
                    "telemetry_observability": scenario["telemetry"],
                    "resolution": resolution,
                    "status": scenario["status"],
                    "source_path": str(source_file),
                    "source_hash": _sha256_file(source_file),
                    "evidence_basis": "measured artifact plus results-source coverage inventory",
                    "notes": scenario["notes"],
                }
            )
    if len(rows) != 27:
        raise AssertionError("coverage table must contain 27 artifacts")
    write_csv(Path(output), COVERAGE_FIELDS, rows)
    return rows


def _multiscene_panels(root):
    root = Path(root) / "blender_renders_orientation_fixed"
    definitions = [
        ("cipc_creep", "C-IPC", "creep_test", "CIPC/creep_test/creep_test.png", "boundary", "C-IPC Creep (boundary visual source)"),
        ("cipc_sharp", "C-IPC", "sharp_edge_drag", "CIPC/sharp_edge_drag/sharp_edge_drag.png", "verified", "C-IPC Sharp-Edge Drag"),
        ("cipc_msc", "C-IPC", "multilayer_sphere_contact", "CIPC/multilayer_sphere_contact/multilayer_sphere_contact.png", "verified", "C-IPC Multilayer-Sphere Compression"),
        ("argus_creep", "Argus", "creep_test", "Argus/creep_test/creep_test.png", "boundary", "Argus Creep (limited telemetry)"),
        ("argus_sharp", "Argus", "sharp_edge_drag", "Argus/sharp_edge_drag/sharp_edge_drag.png", "verified", "Argus Sharp-Edge Drag"),
        ("argus_msc", "Argus", "multilayer_sphere_contact", "Argus/multilayer_sphere_contact/multilayer_sphere_contact.png", "boundary", "Argus Multilayer (capability boundary)"),
        ("stiff_creep", "stiffGIPC", "creep_test", "stiffGIPC/trackA_low_contact/trackA_low_contact.png", "verified", "stiffGIPC Creep"),
        ("stiff_sharp", "stiffGIPC", "sharp_edge_drag", "stiffGIPC/trackB_sharp_contact/trackB_sharp_contact.png", "verified", "stiffGIPC Sharp Contact"),
        ("stiff_dbc", "stiffGIPC", "dense_block_compression", "stiffGIPC/trackC_dense_contact/trackC_dense_contact.png", "verified", "stiffGIPC Dense-Block Compression"),
    ]
    rows = []
    for panel_id, solver, task, relative, status, caption in definitions:
        path = root / relative
        rows.append(
            {
                "panel_id": panel_id,
                "figure_id": "Fig4",
                "designated_run_uid": "",
                "source_run_uid": "coverage_{}_{}".format(solver.lower().replace("-", "_"), task),
                "companion_evidence_uid": "",
                "source_image": str(path),
                "source_hash": _sha256_file(path),
                "solver": solver,
                "task_id": task,
                "method_id": "coverage",
                "source_method_id": "coverage",
                "status": status,
                "common_audit_decision": "not_applicable_coverage_case",
                "primary_failure_code": "CAPABILITY_BOUNDARY" if status == "boundary" else "NONE",
                "frame_mesh_source": str(path),
                "frame_mesh_hash": _sha256_file(path),
                "caption_term": caption,
                "provenance_note": "coverage-only panel; source image hash is publication provenance",
            }
        )
    return rows


COMPARISON_PANEL_SOURCES = {
    "argus_sharp_ad_hoc": {
        "run_uid": "run_33c13654b1d52753",
        "mesh": "runs/measured_native/000011_00.obj",
    },
    "argus_sharp_clothbenchagent": {
        "run_uid": "run_b419c6240af46858",
        "mesh": "workspace/agent_runs/agent_sharp_edge_drag/outputs/sharp_primary_medium_formal/000050_00.obj",
    },
    "argus_sharp_structured_prompt": {
        "run_uid": "run_3abfe0dd444d101d",
        "mesh": "measured_run_native_edge/000300_00.obj",
    },
    "cipc_msc_ad_hoc": {
        "run_uid": "run_1a3f317cd0d2b77c",
        "mesh": "measured_run/frames/shell40.obj",
    },
    "cipc_msc_clothbenchagent": {
        "run_uid": "run_6c0727479f4f36c3",
        "companion_evidence_uid": "run_2de0422c6fad67b9",
        "mesh": "workspace/agent_runs/agent_multilayer_sphere_contact/output/cab_agent_run/formal_multilayer_enhanced_hard/shell36.obj",
        "note": (
            "rendered mesh is from the exposed rep01 run; the accepted masked rep05 "
            "package is companion evidence and must not be described as the image source"
        ),
    },
    "cipc_msc_structured_prompt": {
        "run_uid": "run_8986a6ab3a01285a",
        "mesh": "solver_output/A1_multilayer_sphere_contact/shell26.obj",
    },
    "stiffgipc_dbc_ad_hoc": {
        "run_uid": "run_661175713aff709b",
        "mesh": "exported_surface_meshes/surface_00140.obj",
        "note": (
            "blocking provenance mismatch: the panel labelled ad_hoc was rendered "
            "from a structured_prompt run and must be replaced or relabelled"
        ),
    },
    "stiffgipc_dbc_clothbenchagent": {
        "run_uid": "run_6c1ffb013c04f77d",
        "mesh": "workspace/agent_runs/agent_gpu_contact_scalability/outputs/gpu_trackC_square81/saveSurface/surface_00140.obj",
    },
    "stiffgipc_dbc_structured_prompt": {
        "run_uid": "run_4a9f591745e4597e",
        "mesh": "measured_output/saveSurface/surface_00116.obj",
    },
}


def _comparison_panels(evaluation_root, comparison_root):
    evaluation_root = Path(evaluation_root)
    root = Path(comparison_root) / "blender_renders_orientation_fixed"
    designated = read_csv(evaluation_root / "inventory" / "designated_figure_cases.csv")
    designated_by_panel = {row["panel_id"]: row for row in designated}
    inventory = {
        row["run_uid"]: row
        for row in read_csv(evaluation_root / "inventory" / "eligible_run_inventory.csv")
    }
    audit = {
        row["run_uid"]: row
        for row in read_csv(evaluation_root / "common_audit" / "audit_rows.csv")
    }
    task_dirs = {
        "argus_sharp": "Argus-Sharp",
        "cipc_msc": "CIPC-MSC",
        "stiffgipc_dbc": "stiffGIPC-DBC",
    }
    method_dirs = {
        "ad_hoc": "ad_hoc_agent",
        "structured_prompt": "structured_prompt_agent",
        "clothbenchagent": "cab_full",
    }
    rows = []
    for panel_id in sorted(designated_by_panel):
        item = designated_by_panel[panel_id]
        method = next(
            (
                name
                for name in ("structured_prompt", "clothbenchagent", "ad_hoc")
                if panel_id.endswith(name)
            ),
            "unavailable",
        )
        task = panel_id[: -(len(method) + 1)] if method != "unavailable" else panel_id
        relative = "{}/{}/{}.png".format(
            task_dirs.get(task, task),
            method_dirs.get(method, method),
            method_dirs.get(method, method),
        )
        image = root / relative
        source = COMPARISON_PANEL_SOURCES.get(
            panel_id,
            {"run_uid": item["run_uid"], "mesh": ""},
        )
        source_uid = source["run_uid"]
        source_inventory = inventory.get(source_uid, {})
        source_method = source_inventory.get("method_id", "unavailable")
        audit_row = audit.get(source_uid, {})
        mesh = (
            Path(source_inventory.get("source_root", "")) / source.get("mesh", "")
            if source_inventory and source.get("mesh")
            else image
        )
        method_mismatch = source_method not in (method, "unavailable")
        companion_uid = source.get("companion_evidence_uid", "")
        companion_audit = audit.get(companion_uid, {})
        source_accepted = audit_row.get("accepted") == "1"
        if method_mismatch:
            status = "provenance_mismatch"
            failure = "PROVENANCE_METHOD_MISMATCH"
        elif source_accepted:
            status = "accepted"
            failure = audit_row.get("primary_failure_code", "NONE")
        elif companion_audit.get("accepted") == "1":
            status = "boundary_with_companion_evidence"
            failure = audit_row.get("primary_failure_code", "NONE")
        else:
            status = "boundary"
            failure = audit_row.get("primary_failure_code", "NONE")
        notes = []
        if item["run_uid"] != source_uid:
            notes.append(
                "designated candidate {} differs from exact rendered-mesh source {}".format(
                    item["run_uid"], source_uid
                )
            )
        if source.get("note"):
            notes.append(source["note"])
        rows.append(
            {
                "panel_id": panel_id,
                "figure_id": "Fig5",
                "designated_run_uid": item["run_uid"],
                "source_run_uid": source_uid,
                "companion_evidence_uid": companion_uid,
                "source_image": str(image),
                "source_hash": _sha256_file(image),
                "solver": source_inventory.get("solver", "unavailable"),
                "task_id": task,
                "method_id": method,
                "source_method_id": source_method,
                "status": status,
                "common_audit_decision": "accepted"
                if source_accepted
                else "rejected",
                "primary_failure_code": failure,
                "frame_mesh_source": str(mesh),
                "frame_mesh_hash": _sha256_file(mesh),
                "caption_term": "{} / {}".format(task, method),
                "provenance_note": "; ".join(notes),
            }
        )
    return rows


FAILURE_MAP = {
    "V1": ("wrong scene/object", "WRONG_SCENE_OBJECT"),
    "V2": ("wrong scene/object", "WRONG_RESOLUTION_OR_OBJECT"),
    "V3": ("invalid boundary/placement", "INVALID_BOUNDARY"),
    "V4": ("invalid boundary/placement", "INVALID_PLACEMENT"),
    "V5": ("missing/weak action", "MISSING_WEAK_ACTION"),
    "V6": ("missing/weak action", "MISSING_CONTACT_WINDOW"),
    "V7": ("invalid boundary/placement", "SCENE_INTEGRITY_FAILURE"),
    "V8": ("incomplete execution", "INCOMPLETE_EXECUTION"),
    "V9": ("missing evidence", "MISSING_EVIDENCE"),
}


def build_failure_taxonomy(evaluation_root, output):
    root = Path(evaluation_root)
    audit = read_csv(root / "common_audit" / "audit_rows.csv")
    buckets = {}
    for row in audit:
        code = row.get("primary_failure_code", "NONE")
        if code == "NONE":
            continue
        axis = code.split("_", 1)[0]
        category, primary = FAILURE_MAP.get(axis, ("missing evidence", code))
        buckets.setdefault((category, primary), []).append(row["run_uid"])

    repair_failures = [
        row
        for row in read_csv(root / "repair_guard" / "predictions.csv")
        if row.get("expected_decision") == "BLOCK"
    ]
    buckets[("forbidden repair", "FORBIDDEN_REPAIR")] = [
        row["case_id"] for row in repair_failures
    ]
    unsupported = [
        row
        for row in read_csv(root / "claim_corpus" / "claims_gold_private.csv")
        if row.get("gold_decision") in ("BLOCK", "REVIEW")
    ]
    buckets[("unsupported claim", "UNSUPPORTED_CLAIM")] = [
        row["claim_id"] for row in unsupported
    ]
    boundary = [
        row["run_uid"]
        for row in audit
        if row.get("task_id") == "argus_multilayer_sphere_contact"
    ]
    buckets[("capability boundary", "CAPABILITY_BOUNDARY")] = boundary
    rows = []
    for (category, primary), identifiers in sorted(buckets.items()):
        rows.append(
            {
                "failure_category": category,
                "primary_failure_code": primary,
                "artifact_count": len(identifiers),
                "source_table": "common_audit/audit_rows.csv"
                if category not in ("forbidden repair", "unsupported claim")
                else (
                    "repair_guard/predictions.csv"
                    if category == "forbidden repair"
                    else "claim_corpus/claims_gold_private.csv"
                ),
                "representative_artifact_ids": ";".join(identifiers[:5]),
                "secondary_failure_codes": "see per-artifact audit findings",
                "paper_safe_interpretation": "auditable failure/boundary evidence; not a solver ranking",
            }
        )
    present = {row["failure_category"] for row in rows}
    required = {
        "wrong scene/object",
        "missing/weak action",
        "invalid boundary/placement",
        "incomplete execution",
        "missing evidence",
        "forbidden repair",
        "unsupported claim",
        "capability boundary",
    }
    for category in sorted(required - present):
        rows.append(
            {
                "failure_category": category,
                "primary_failure_code": "NO_OBSERVED_PRIMARY_CASE",
                "artifact_count": 0,
                "source_table": "common_audit/audit_rows.csv",
                "representative_artifact_ids": "",
                "secondary_failure_codes": "",
                "paper_safe_interpretation": "taxonomy category retained; no primary case observed in this denominator",
            }
        )
    rows.sort(key=lambda row: row["failure_category"])
    write_csv(Path(output), FAILURE_TAXONOMY_FIELDS, rows)
    return rows


def build_figure_provenance(
    evaluation_root,
    multiscene_root="/home/gts/桌面/clothagentbench_multiscene_keyframes",
    comparison_root="/home/gts/桌面/clothagentbench_baseline_comparison_by_agent",
):
    root = Path(evaluation_root)
    figures = ensure_dir(root / "paper_figures")
    coverage = build_coverage_table(root / "coverage_artifacts.csv")
    panels = _multiscene_panels(multiscene_root) + _comparison_panels(
        root,
        comparison_root,
    )
    write_csv(figures / "figure_panel_manifest.csv", FIGURE_PANEL_FIELDS, panels)
    failures = build_failure_taxonomy(root, root / "failure_taxonomy.csv")
    missing_images = [
        row["panel_id"] for row in panels if row["source_hash"] == "unavailable"
    ]
    missing_meshes = [
        row["panel_id"] for row in panels if row["frame_mesh_hash"] == "unavailable"
    ]
    provenance_mismatches = [
        row["panel_id"] for row in panels if row["status"] == "provenance_mismatch"
    ]
    write_json(
        figures / "provenance_summary.json",
        {
            "coverage_artifacts": len(coverage),
            "figure_panels": len(panels),
            "missing_image_hashes": missing_images,
            "missing_frame_mesh_hashes": missing_meshes,
            "provenance_mismatches": provenance_mismatches,
            "failure_taxonomy_rows": len(failures),
            "fig4_claim_boundary": "cross-scene coverage only; no solver accuracy or ranking claim",
        },
    )
    return {
        "coverage": coverage,
        "panels": panels,
        "failures": failures,
        "missing_images": missing_images,
        "missing_meshes": missing_meshes,
        "provenance_mismatches": provenance_mismatches,
    }
