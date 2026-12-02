"""Versioned time-aware and DOF-aware predicates (not frame-count heuristics)."""
from ..contracts.scene_package import convert, number
from ..contracts.strict_io import exact_fields
from .predicates import EvidenceUnavailable, PredicateUnsupported, _samples, _error
from .geometry_checks import selector_ids


def evaluate_finiteness(p, groups, observations, phase):
    from .predicates import _window_samples, _require_coverage
    results, used, statuses = [], [], []
    for oid in [oid for group in groups for oid in group]:
        rows = _window_samples(observations, "numerical_state", [oid], phase)
        failures = []
        for row in rows:
            value = row["value"]
            exact_fields(value, {"finite", "fields", "nonfinite"})
            if (row["unit"] != "1" or row.get("basis") != "source_audited_numeric_export"
                    or not isinstance(value["fields"], list) or value["fields"] != p["fields"]):
                raise EvidenceUnavailable("source-bound numeric field inventory mismatch")
            if type(value["finite"]) is not bool or not isinstance(value["nonfinite"], list):
                raise ValueError("invalid numerical-state encoding")
            for item in value["nonfinite"]:
                exact_fields(item, {"field", "native_token"})
                if item["field"] not in p["fields"] or item["native_token"] not in ("nan", "NaN", "NAN", "inf", "-inf", "+inf", "Infinity", "-Infinity", "+Infinity"):
                    raise ValueError("invalid native nonfinite witness")
            if value["finite"] == bool(value["nonfinite"]):
                raise ValueError("contradictory numeric finite flag")
            if not value["finite"]:
                failures.append({"time": row["time"], "values": value["nonfinite"]})
        used.extend(rows)
        if failures:
            status, reason = "FAIL", "observed_native_nonfinite_value"
        else:
            try:
                _require_coverage(rows, phase)
                status, reason = "PASS", "all_declared_fields_finite_in_sampled_window"
            except EvidenceUnavailable as exc:
                status, reason = "UNAVAILABLE", str(exc)
        results.append({"object_id": oid, "status": status, "reason": reason, "failures": failures})
        statuses.append(status)
    return _combine(statuses), results, used


def _combine(statuses):
    return "FAIL" if "FAIL" in statuses else "UNAVAILABLE" if "UNAVAILABLE" in statuses else "PASS"


def _pairs(p, groups, bindings):
    if "pairs" in p:
        pairs = [sorted([selector_ids(pair[0], bindings)[0], selector_ids(pair[1], bindings)[0]]) for pair in p["pairs"]]
    elif len(groups) == 2:
        pairs = [sorted([a, b]) for a in groups[0] for b in groups[1]]
    else:
        raise ValueError("explicit contact pairs required")
    if not pairs or any(a == b for a, b in pairs) or len({tuple(pair) for pair in pairs}) != len(pairs):
        raise ValueError("distinct nonduplicate contact pairs required")
    return pairs


def validate_dof_parameters(p, subjects):
    if number(p["target_tolerance"]) < 0:
        raise ValueError("nonnegative DOF target tolerance required")
    for key in ("expected", "allowed"):
        if not isinstance(p[key], list):
            raise ValueError("explicit DOF list required, including empty lists")
        identities = []
        for entry in p[key]:
            exact_fields(entry, {"role", "index", "vertex_id", "axis", "kind", "target"})
            if (entry["role"] not in subjects or type(entry["index"]) is not int or entry["index"] < 0 or
                    type(entry["vertex_id"]) is not int or entry["vertex_id"] < 0 or entry["axis"] not in ("x", "y", "z") or
                    entry["kind"] not in ("position", "velocity")):
                raise ValueError("invalid expected/allowed DOF identity")
            number(entry["target"])
            identities.append(tuple(entry[k] for k in ("role", "index", "vertex_id", "axis", "kind")))
        if len(set(identities)) != len(identities):
            raise ValueError("duplicate expected/allowed DOF")
    if any(e not in p["allowed"] for e in p["expected"]):
        raise ValueError("expected DOFs must be included in allowed DOFs")


def evaluate_temporal(predicate, p, groups, bindings, observations, phase):
    used, results, statuses = [], [], []
    if predicate == "boundary.effective_dofs":
        expected, allowed = {}, {}
        for source, dest in ((p["expected"], expected), (p["allowed"], allowed)):
            for entry in source:
                oid = selector_ids({"role": entry["role"], "index": entry["index"]}, bindings)[0]
                dest[(oid, entry["vertex_id"], entry["axis"], entry["kind"])] = entry["target"]
        for oid in [oid for group in groups for oid in group]:
            try:
                rows = _samples(observations, "constraint_dofs", [oid], phase)
                used.extend(rows)
                for row in rows:
                    value = row["value"]
                    if value.get("complete") is not True:
                        raise EvidenceUnavailable("complete effective-DOF inventory required")
                    actual = {}
                    for entry in value["dofs"]:
                        exact_fields(entry, {"vertex_id", "axis", "kind", "target"})
                        if type(entry["vertex_id"]) is not int or entry["vertex_id"] < 0 or entry["axis"] not in ("x", "y", "z") or entry["kind"] not in ("position", "velocity"):
                            raise ValueError("invalid runtime DOF identity")
                        key = (oid, entry["vertex_id"], entry["axis"], entry["kind"])
                        if key in actual:
                            raise ValueError("ambiguous duplicate runtime DOF")
                        actual[key] = convert(number(entry["target"]), row["unit"], p["unit"])
                    required_keys = {k for k in expected if k[0] == oid}
                    allowed_keys = {k for k in allowed if k[0] == oid}
                    missing, extra = sorted(required_keys-set(actual)), sorted(set(actual)-allowed_keys)
                    wrong = [list(k) for k in actual if k in allowed and abs(actual[k]-allowed[k]) > p["target_tolerance"]]
                    status = "FAIL" if missing or extra or wrong else "PASS"
                    statuses.append(status)
                    results.append({"object_id": oid, "time": row["time"], "missing": [list(k) for k in missing],
                                    "extra": [list(k) for k in extra], "wrong_target": wrong, "status": status})
            except EvidenceUnavailable as exc:
                statuses.append("UNAVAILABLE")
                results.append({"object_id": oid, "status": "UNAVAILABLE", "reason": str(exc)})
        return _combine(statuses), results, used
    for pair in _pairs(p, groups, bindings):
        try:
            rows = _samples(observations, "contact", pair, phase, p["metric"])
            used.extend(rows)
            if any(row["unit"] != "1" or row.get("basis") != "native_pair_metric" for row in rows):
                raise PredicateUnsupported("native exact-pair metric required")
            if predicate == "evidence.pair_coverage":
                status = "PASS"
                result = {"pair": pair, "sample_count": len(rows), "status": status}
            else:
                duration = phase["end"]-phase["start"]
                if duration <= 0:
                    raise ValueError("positive physical duration required")
                lower, upper, covered = 0., 0., 0.
                for left, right in zip(rows, rows[1:]):
                    weight = max(0., min(right["time"], phase["end"])-max(left["time"], phase["start"]))
                    value, error = number(left["value"]), _error(left, "1")
                    lower += weight if value-error > p["threshold"] else 0.
                    upper += weight if value+error > p["threshold"] else 0.
                    covered += weight
                # Time tolerances admit timestamps, but cannot invent duration.
                upper += max(0., duration-covered)
                lower, upper = lower/duration, min(1., upper/duration)
                status = "PASS" if lower >= p["minimum_fraction"] else "FAIL" if upper < p["minimum_fraction"] else "UNAVAILABLE"
                result = {"pair": pair, "status": status, "positive_duration_fraction_bounds": [lower, upper],
                          "duration_seconds": duration, "interpolation": "previous"}
            statuses.append(status)
            results.append(result)
        except EvidenceUnavailable as exc:
            statuses.append("UNAVAILABLE")
            results.append({"pair": pair, "status": "UNAVAILABLE", "reason": str(exc), "code": exc.code})
    return _combine(statuses), results, used
