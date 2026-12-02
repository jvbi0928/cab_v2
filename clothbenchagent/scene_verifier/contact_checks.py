"""Version 1.1 existential contact evidence; not continuous collision proof."""
from ..contracts.scene_package import number
from .geometry_checks import combine, selector_ids


def evaluate_occurrence(parameters, groups, bindings, observations, phase):
    from .predicates import EvidenceUnavailable, PredicateUnsupported, _window_samples, _require_coverage, _error
    p = parameters
    if "pairs" in p:
        pairs = [(selector_ids(pair[0], bindings)[0], selector_ids(pair[1], bindings)[0]) for pair in p["pairs"]]
    elif len(groups) == 2:
        pairs = [(a,b) for a in groups[0] for b in groups[1]]
    else:
        raise ValueError("contact needs two role groups or explicit pairs")
    if not pairs or any(a == b for a,b in pairs) or len({tuple(sorted(pair)) for pair in pairs}) != len(pairs):
        raise ValueError("distinct nonduplicate contact pairs required")
    results, used = [], []
    for a,b in pairs:
        rows = _window_samples(observations, "contact", sorted([a,b]), phase, p["metric"])
        used.extend(rows)
        # A witness never excuses corrupt/contradictory samples in the same
        # selected window. Extraction additionally validates raw provenance.
        if any(r["unit"] != "1" or r.get("basis") != "native_pair_metric" for r in rows):
            raise PredicateUnsupported("requires dimensionless native target-pair metric, not global/bbox proxy")
        values = [number(r["value"]) for r in rows]
        if any(v < 0 for v in values):
            raise ValueError("negative contact metric is not absence evidence")
        errors = [_error(r, "1") for r in rows]
        certain_positive = [v-e > p["threshold"] for v,e in zip(values,errors)]
        possible_positive = [v+e > p["threshold"] for v,e in zip(values,errors)]
        witnesses = [i for i,r in enumerate(rows) if certain_positive[i] and phase["start"] <= r["time"] <= phase["end"]]
        gap = None
        try:
            _require_coverage(rows, phase)
        except EvidenceUnavailable as exc:
            gap = {"code": "missing_observation" if not rows else exc.code, "reason": str(exc)}
        status = "PASS" if witnesses else "FAIL" if gap is None and not any(possible_positive) else "UNAVAILABLE"
        if status == "UNAVAILABLE" and gap is None:
            gap = {"code": "insufficient_precision", "reason": "contact threshold or window-boundary evidence is ambiguous"}
        witness_time, event_time = None, None
        if witnesses:
            index = witnesses[0]
            witness_time = rows[index]["time"]
            # This is only the FIRST POSITIVE ON THE DECLARED SAMPLING,
            # never the physical onset between samples. Missing later samples
            # do not matter; missing earlier samples or ambiguous earlier
            # positives prevent using a late witness as an event anchor.
            prefix = dict(phase, end=witness_time)
            try:
                _require_coverage(rows[:index+1], prefix)
                if not any(possible_positive[:index]):
                    event_time = witness_time
            except EvidenceUnavailable:
                pass
        results.append({"pair": [a,b], "pair_status": status, "sample_count": len(rows),
                        "coverage_complete": gap is None or gap.get("code") == "insufficient_precision",
                        "evidence_gap": gap, "witness_time": witness_time, "event_time": event_time,
                        "event_time_basis": "first_positive_on_declared_sampling" if event_time is not None else "unresolved",
                        "sampled_positive_fraction": sum(certain_positive)/float(len(rows))
                            if rows and gap is None and certain_positive == possible_positive else None})
    return combine([r["pair_status"] for r in results]), results, used
