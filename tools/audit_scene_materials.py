"""Read-only source recheck and old OBJ parsing; never executes/imports solver drivers."""
import argparse
import csv
from pathlib import Path

from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.scene_integrity import _obj_vertices, _bbox_from_vertices
from clothbenchagent.utils import write_json


def audit(manifest, meshes, output, extra_sources=None, historical_runs=None):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    with Path(manifest).open(encoding="utf-8", newline="") as stream:
        sources = list(csv.DictReader(stream))
    results = []
    for row in sources:
        path = Path(row["source"])
        present = path.is_file()
        current = file_digest(path) if present else None
        results.append({"evidence_id": row["evidence_id"], "source": str(path), "present": present,
                        "survey_sha256": row["source_sha256"], "current_sha256": current,
                        "unchanged_since_survey": current == row["source_sha256"],
                        "support_scope": row["support_scope"], "validation_level": "source_hash_recheck_not_runtime"})
    observations = []
    for name in meshes:
        path = Path(name)
        if not path.is_file():
            observations.append({"path": str(path), "status": "UNAVAILABLE"})
            continue
        vertices = _obj_vertices(path)
        observations.append({"path": str(path), "sha256": file_digest(path), "vertex_count": len(vertices),
                             "bbox": _bbox_from_vertices(vertices), "parse_status": "parsed" if vertices else "ERROR",
                             "acceptance_status": "UNAVAILABLE", "basis": "historical_mesh_parser_replay_only",
                             "missing": ["current frozen-instance binding", "complete execution/input provenance", "confirmed runtime role and time"]})
    report = {"sources": results, "historical_meshes": observations, "new_solver_executions": 0,
              "new_agent_model_calls": 0, "unchanged_sources": sum(r["unchanged_since_survey"] for r in results)}
    report["additional_source_reviews"] = [{"path": name, "sha256": file_digest(name) if Path(name).is_file() else None,
                                            "validation_level": "source_review_only_not_runtime"} for name in extra_sources or []]
    report["historical_run_access"] = [{"path": name, "accessible": Path(name).is_dir(), "is_symlink": Path(name).is_symlink(),
                                       "resolved_path": str(Path(name).resolve())} for name in historical_runs or []]
    write_json(output / "material_audit.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--mesh", action="append", default=[])
    parser.add_argument("--source", action="append", default=[])
    parser.add_argument("--historical-run", action="append", default=[])
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = audit(args.manifest, args.mesh, args.output, args.source, args.historical_run)
    print("Source hashes unchanged: {}/{}; historical meshes parsed: {}; new solver runs: 0".format(
        result["unchanged_sources"], len(result["sources"]), len(result["historical_meshes"])))
