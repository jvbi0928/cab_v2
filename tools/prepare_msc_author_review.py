"""Prepare the first MSC package review using static source/assets only.

No driver import, solver execution, model call, candidate construction, defaults
promotion or registration. Solver-specific material stays in author review.
"""
import argparse
import ast
import copy
from pathlib import Path

from clothbenchagent.contracts.package_review import review_scene_package, review_markdown
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.validate_contract import load_contract
from clothbenchagent.scene_integrity import _obj_vertices, _bbox_from_vertices


def inspect_config_reads(path):
    """Locate literal config.get defaults without running or importing the demo."""
    path = Path(path)
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    rows = []
    for node in ast.walk(tree):
        if (not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute) or
                node.func.attr != "get" or not isinstance(node.func.value, ast.Name) or
                node.func.value.id != "config" or not node.args):
            continue
        try:
            key = ast.literal_eval(node.args[0])
        except (ValueError, TypeError, SyntaxError):
            continue
        if not isinstance(key, str):
            continue
        row = {"key": key, "line": node.lineno, "meaning": "source default, not actual loaded value or approved task default"}
        if len(node.args) < 2:
            row["state"] = "no_default_argument"
        else:
            try:
                row.update(state="literal_default", value=ast.literal_eval(node.args[1]))
            except (ValueError, TypeError, SyntaxError):
                row.update(state="nonliteral_default_not_evaluated", expression_ast=ast.dump(node.args[1]))
        rows.append(row)
    return {"path": str(path.resolve()), "sha256": file_digest(path), "config_reads": sorted(rows, key=lambda r: r["line"]),
            "validation_level": "static_ast_only_not_effective_config"}


def inspect_asset(path, role):
    path = Path(path)
    row = {"role": role, "path": str(path.resolve()), "exists": path.is_file(),
           "state": "candidate_asset_not_bound_to_frozen_instance"}
    if not path.is_file():
        row["state"] = "missing_asset"
        return row
    row.update(sha256=file_digest(path), bytes=path.stat().st_size)
    if path.suffix.lower() == ".obj":
        vertices = _obj_vertices(path)
        row.update(vertex_count=len(vertices), local_bounds=_bbox_from_vertices(vertices),
                   geometry_basis="asset-local vertices only, not runtime world geometry")
    elif path.suffix.lower() == ".vtk":
        # Identity and declared header only; do not pretend to compute mass/COM.
        with path.open(encoding="utf-8") as stream:
            row["header"] = [next(stream).strip() for unused in range(5)]
        row["geometry_basis"] = "VTK header and file identity only; volume cells/masses not audited here"
    return row


def prepare(repository_root, output):
    repository = Path(repository_root).resolve()
    package_root = Path(__file__).resolve().parents[1] / "clothbenchagent"
    draft_path = package_root / "canonical_scenes/packages/multilayer_sphere_compression.draft.json"
    draft = load_contract(draft_path)
    if draft.get("package_id") != "multilayer_sphere_compression":
        raise ValueError("this preparation tool is scoped to the MSC author review")
    driver = repository / "Projects/FEMShell/multilayer_sphere_contact_benchmark.py"
    driver_review = inspect_config_reads(driver)
    canonical_path = package_root / "canonical_scenes/multilayer_sphere_contact.yaml"
    canonical = load_contract(canonical_path)
    ref = canonical["reference_settings"]["reference_scene_fields"]
    candidates = {key: copy.deepcopy(ref[key]) for key in (
        "layer_spacing", "base_translate", "base_fixed", "base_support_scale", "base_rotation_degrees",
        "canonical_free_layer_rotation_degrees", "sphere_initial_velocity", "sphere_density", "sphere_E", "sphere_nu")}
    candidates.update(copy.deepcopy(canonical["physical_parameters"]))
    candidates["sphere_scale"] = copy.deepcopy(canonical["reference_settings"]["canonical_asset_reference"]["sphere_scale"])
    canonical_assets, native_assets = [], []
    for role, name, relative in (
        ("base_support", "square21.obj", "Projects/FEMShell/input/square21.obj"),
        ("free_layers", "square29.obj", "Projects/FEMShell/input/square29.obj"),
        ("loading_body", "sphere1K.vtk", "Projects/FEM/input/sphere1K.vtk"),
    ):
        a = inspect_asset(package_root / "assets/canonical" / name, role)
        b = inspect_asset(repository / relative, role)
        b["matches_canonical_bytes"] = bool(a.get("sha256") and b.get("sha256") == a["sha256"])
        canonical_assets.append(a)
        native_assets.append(b)
    source_records = []
    for name in ("Python/Drivers/FEMDiscreteShellBase.py", "Python/Drivers/SimulationBase.py", "Library/FEM/Shell/DISCRETE_SHELL.h"):
        path = repository / name
        source_records.append({"relative_path": name, "exists": path.is_file(),
                               "sha256": file_digest(path) if path.is_file() else None,
                               "validation_level": "source_identity_not_runtime_proof"})
    report = review_scene_package(draft)
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    immutable_json(output / "package_review.json", report)
    immutable_json(output / "package_snapshot.json", draft)
    with (output / "集中审阅表.md").open("x", encoding="utf-8") as stream:
        stream.write(review_markdown(report))
    immutable_json(output / "native_driver_review.json", driver_review)
    materials = {"scope": "author-only MSC candidate preparation, not construction attachments or frozen defaults",
                 "repository_root": str(repository), "canonical_source": {"path": str(canonical_path), "sha256": file_digest(canonical_path)},
                 "source_records": source_records, "historical_reference_candidates": candidates,
                 "candidate_value_status": "existing-source values pending applicability/author confirmation; not added to draft defaults",
                 "canonical_assets": canonical_assets, "native_assets": native_assets,
                 "new_solver_executions": 0, "new_agent_model_calls": 0,
                 "execution_ready": False,
                 "remaining_native_gaps": ["actual seven-object/component inventory and per-stage identities", "whole-base actual constraint set and tracked vertices",
                                           "world geometry with declared center definition and valid time samples", "target-pair native contact records, not one global scalar",
                                           "effective material/friction/dynamics/step records and execution dependency binding"]}
    immutable_json(output / "candidate_materials.json", materials)
    return report, materials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository-root", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report, materials = prepare(args.repository_root, args.output)
    print("MSC {}: {} missing required values, {} unresolved requirements; no solver/model runs.".format(
        report["package_version"], len(report["summary"]["missing_required_values"]), len(report["summary"]["unresolved_requirements"])))


if __name__ == "__main__":
    main()
