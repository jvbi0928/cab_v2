"""Scene-selected diagnostic profiles, intentionally outside acceptance gates."""
from ..contracts.scene_package import STAGES, digest
from ..contracts.strict_io import exact_fields
from .cloth_quality import edge_deformation, temporal_motion
from .volume_quality import tetrahedral_deformation
from .predicates import EvidenceUnavailable, _window_samples, _require_coverage


EVALUATOR = "cloth-quality-v1"
QUANTITIES = {"temporal_motion", "edge_deformation", "tetrahedral_deformation"}


def validate_profiles(container):
    """Legacy descriptive metrics remain descriptive; opted-in profiles are strict."""
    seen = set()
    for spec in container["metrics"]:
        if "evaluator" not in spec:
            continue
        exact_fields(spec, {"evaluator", "metric_id", "quantity", "subjects", "stage", "phase_ref", "mandatory", "source_refs"},
                     {"note"})
        if spec["evaluator"] != EVALUATOR or spec["quantity"] not in QUANTITIES:
            raise ValueError("unregistered diagnostic evaluator/quantity")
        if not isinstance(spec["metric_id"], str) or not spec["metric_id"] or spec["metric_id"] in seen:
            raise ValueError("distinct diagnostic metric IDs required")
        seen.add(spec["metric_id"])
        if spec["mandatory"] is not False:
            raise ValueError("diagnostic profile cannot become an acceptance gate")
        if (not isinstance(spec["subjects"], list) or not spec["subjects"] or
                any(r not in container["roles"] for r in spec["subjects"]) or len(set(spec["subjects"])) != len(spec["subjects"])):
            raise ValueError("distinct declared diagnostic roles required")
        phase = container["phases"].get(spec["phase_ref"], {})
        if spec["stage"] not in STAGES or phase.get("stage") != spec["stage"]:
            raise ValueError("diagnostic stage/phase mismatch")
        if any(isinstance(phase.get(k), dict) and "event_ref" in phase[k] for k in ("start", "end")):
            raise ValueError("v1 diagnostic profiles require absolute physical-time bounds")
        if (not isinstance(spec["source_refs"], list) or not spec["source_refs"] or
                any(s not in container["sources"] for s in spec["source_refs"])):
            raise ValueError("resolvable diagnostic source references required")


def evaluate_quality_profiles(instance, bundle, mapping, stage):
    """Return every requested metric, including missing/bad/unsupported evidence.

    No averaged 'success' value and no automatic permission to change physics.
    Results are scoped to this instance/candidate/role/stage and carry raw refs.
    """
    validate_profiles(instance)
    output = []
    identity_valid = (bundle.get("instance_digest") == instance["instance_digest"]
                      and bundle.get("candidate_digest") == mapping.get("candidate_digest")
                      and bundle.get("combo_id") == mapping.get("combo_id")
                      and bundle.get("mapping_digest") == digest(mapping))
    for spec in instance["metrics"]:
        if "evaluator" not in spec:
            continue
        result = {"metric_id": spec["metric_id"], "evaluator": EVALUATOR, "quantity": spec["quantity"],
                  "source_refs": spec["source_refs"], "stage": spec["stage"], "status": "UNAVAILABLE", "objects": [],
                  "affects_acceptance": False, "allows_physics_repair": False,
                  "instance_digest": instance["instance_digest"], "candidate_digest": mapping.get("candidate_digest"),
                  "mapping_digest": digest(mapping), "profile_digest": digest(spec)}
        output.append(result)
        if STAGES.index(spec["stage"]) > STAGES.index(stage):
            result.update(status="NOT_DUE", reason="not_due_until_"+spec["stage"])
            continue
        if not identity_valid:
            result["reason"] = "stale_or_cross_candidate_evidence"
            continue
        if bundle.get("errors"):
            result.update(status="ERROR", reason="raw_evidence_or_parser_error", errors=bundle["errors"])
            continue
        phase = instance["phases"][spec["phase_ref"]]
        relevant = [o for o in bundle.get("observations", []) if o.get("source_stage") == spec["stage"]]
        for role in spec["subjects"]:
            ids = mapping.get("roles", {}).get(role, {}).get("object_ids", [])
            if not ids or len(ids) != len(set(ids)) or len(ids) != instance["roles"][role]["count"]:
                result["objects"].append({"role": role, "status": "UNAVAILABLE", "reason": "complete_role_binding_required"})
                continue
            for oid in ids:
                item = {"role": role, "object_id": oid, "status": "UNAVAILABLE", "values": None, "evidence_refs": []}
                result["objects"].append(item)
                used = []
                try:
                    rows = _window_samples(relevant, "vertex_positions", [oid], phase)
                    used.extend(rows)
                    _require_coverage(rows, phase)
                    if spec["quantity"] == "temporal_motion":
                        values = temporal_motion(rows)
                    else:
                        topologies = _window_samples(relevant, "mesh_topology", [oid], phase)
                        used.extend(topologies)
                        _require_coverage(topologies, phase)
                        evaluator = edge_deformation if spec["quantity"] == "edge_deformation" else tetrahedral_deformation
                        values = evaluator(rows, topologies)
                    item.update(status="MEASURED", values=values,
                                uncertainty_policy="diagnostic on stored coordinates; not an error-bounded physical verdict")
                except EvidenceUnavailable as exc:
                    item.update(reason=str(exc), evidence_gap=exc.code)
                except (ValueError, KeyError, TypeError, IndexError, OverflowError) as exc:
                    item.update(status="ERROR", reason=type(exc).__name__+": "+str(exc))
                item["evidence_refs"] = [ref for row in used for ref in row.get("raw_refs", [])]
                item["observed_times_seconds"] = sorted({row["time"] for row in used})
        states = [item["status"] for item in result["objects"]]
        result["status"] = "ERROR" if "ERROR" in states else "MEASURED" if states and all(s == "MEASURED" for s in states) else "UNAVAILABLE"
        result["reason"] = "all_requested_objects_measured" if result["status"] == "MEASURED" else "incomplete_or_invalid_diagnostic_evidence"
    return output
