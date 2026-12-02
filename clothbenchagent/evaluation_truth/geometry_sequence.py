"""Explicit-time point-cloud comparison; no row-index alignment or fitted delay."""
from ..contracts.scene_package import convert, number, digest
from ..contracts.strict_io import exact_fields
from ..scene_verifier.cloth_quality import point_cloud_distances
from ..scene_verifier.predicates import EvidenceUnavailable


def _frames(sequence):
    exact_fields(sequence, {"schema_version", "coordinate_frame", "length_unit", "time_unit", "frames"})
    if sequence["schema_version"] != "point-cloud-sequence-v1" or sequence["coordinate_frame"] != "world":
        raise ValueError("registered world-space sequence required; alignment must be frozen upstream")
    convert(1, sequence["length_unit"], "m")
    convert(1, sequence["time_unit"], "s")
    if not isinstance(sequence["frames"], list):
        raise ValueError("explicit frame list required")
    frames = []
    for frame in sequence["frames"]:
        exact_fields(frame, {"time", "points"})
        time = convert(frame["time"], sequence["time_unit"], "s")
        if time < 0 or frames and time <= frames[-1]["time"]:
            raise ValueError("nonnegative strictly increasing frame times required")
        if not isinstance(frame["points"], list):
            raise ValueError("point list required")
        points = []
        for point in frame["points"]:
            if not isinstance(point, list) or len(point) != 3:
                raise ValueError("three coordinates per point required")
            points.append([convert(number(v), sequence["length_unit"], "m") for v in point])
        frames.append({"time": time, "points": points})
    return frames


def _match(frames, time, tolerance, used):
    choices = [(abs(f["time"]-time), index) for index,f in enumerate(frames) if abs(f["time"]-time) <= tolerance]
    choices.sort()
    if not choices:
        raise EvidenceUnavailable("no frame within frozen time tolerance", "missing_frame")
    if len(choices) > 1 and choices[0][0] == choices[1][0]:
        raise EvidenceUnavailable("equidistant timestamps are ambiguous", "ambiguous_time")
    index = choices[0][1]
    if index in used:
        raise EvidenceUnavailable("one observed frame cannot satisfy multiple planned times", "reused_frame")
    used.add(index)
    return frames[index]


def compare_geometry_sequences(system, reference, plan):
    """Every planned time stays in the denominator, including missing/empty frames.

    The caller owns reference authorization and locks its bytes. This routine
    neither labels a reference as ground truth nor exposes it to an agent.
    """
    exact_fields(plan, {"schema_version", "times_seconds", "time_tolerance_seconds", "norm", "source_refs"})
    if plan["schema_version"] != "geometry-comparison-v1" or plan["norm"] not in ("l1", "l2", "squared_l2"):
        raise ValueError("registered comparison plan/norm required")
    times = plan["times_seconds"]
    if (not isinstance(times, list) or not times or any(number(t) < 0 for t in times)
            or any(b <= a for a,b in zip(times,times[1:])) or number(plan["time_tolerance_seconds"]) < 0):
        raise ValueError("ordered nonnegative planned times and tolerance required")
    if not isinstance(plan["source_refs"], list) or not plan["source_refs"] or any(not isinstance(s,str) or not s for s in plan["source_refs"]):
        raise ValueError("comparison plan source references required")
    actual, expected = _frames(system), _frames(reference)
    used_actual, used_expected, results = set(), set(), []
    for time in times:
        result = {"planned_time_seconds": time, "status": "UNAVAILABLE", "values": None}
        results.append(result)
        try:
            a = _match(actual,time,plan["time_tolerance_seconds"],used_actual)
            b = _match(expected,time,plan["time_tolerance_seconds"],used_expected)
            result.update(actual_time_seconds=a["time"], reference_time_seconds=b["time"],
                          time_offset_seconds=a["time"]-b["time"])
            # Both can be close to the plan but on opposite sides. The actual
            # pair must also meet the same explicit time mismatch tolerance.
            if abs(a["time"]-b["time"]) > plan["time_tolerance_seconds"]:
                raise EvidenceUnavailable("actual/reference time mismatch", "time_mismatch")
            result.update(status="MEASURED", values=point_cloud_distances(a["points"],b["points"],plan["norm"]))
        except EvidenceUnavailable as exc:
            result.update(reason=str(exc), evidence_gap=exc.code)
    count = sum(r["status"] == "MEASURED" for r in results)
    return {"schema_version": "geometry-comparison-result-v1", "status": "MEASURED" if count == len(times) else "UNAVAILABLE",
            "planned_samples": len(times), "measured_samples": count, "coverage": count/len(times), "samples": results,
            "system_digest": digest(system), "reference_digest": digest(reference), "plan_digest": digest(plan),
            "affects_acceptance": False, "interpretation": "diagnostic discrepancy at frozen matched times, not physical ground-truth certification; no fitted alignment or delay"}
