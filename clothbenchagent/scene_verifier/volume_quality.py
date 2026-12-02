"""Exact orientation of stored tetrahedra, relative to observed reference geometry.

Near-zero floating determinants can have incorrect signs (Shewchuk 1997,
https://www.cs.cmu.edu/~quake/robust.html). This independent implementation
uses a common binary-rational integer grid, not copied adaptive-predicate code.
Signs are exact for normalized binary64 coordinates; volume magnitudes/ratios
are rounded floats. Neither certifies continuous motion or input uncertainty.
"""
import copy

from ..contracts.scene_package import number
from .cloth_quality import vertex_frame
from .predicates import EvidenceUnavailable


def integer_grid(points):
    """Every finite binary64 coordinate is exactly an integer / power of two."""
    ratios = {key: [float(number(v)).as_integer_ratio() for v in vector] for key, vector in points.items()}
    denominator = max(d for vector in ratios.values() for n,d in vector)
    return {key: tuple(n*(denominator//d) for n,d in vector) for key, vector in ratios.items()}, denominator


def determinant6(points, tet):
    p, q, r, s = (points[str(i)] for i in tet)
    a, b, c = ([x-y for x,y in zip(v,p)] for v in (q,r,s))
    return a[0]*(b[1]*c[2]-b[2]*c[1]) - a[1]*(b[0]*c[2]-b[2]*c[0]) + a[2]*(b[0]*c[1]-b[1]*c[0])


def _reported_ratio(numerator, denominator):
    try:
        result = number(numerator/denominator)
    except (OverflowError, ValueError):
        raise EvidenceUnavailable("magnitude outside finite binary64 reporting range", "unrepresentable_magnitude")
    if result == 0 and numerator != 0:
        raise EvidenceUnavailable("nonzero magnitude would underflow to zero", "unrepresentable_magnitude")
    return result


def _tetrahedra(topology, points):
    if topology.get("complete") is not True:
        raise EvidenceUnavailable("complete tetrahedral topology required", "partial_topology")
    cells = topology.get("tets")
    if topology.get("faces") or not isinstance(cells, list) or not cells:
        raise EvidenceUnavailable("volume tetrahedra, not shell faces, required", "unsupported_representation")
    seen = set()
    for tet in cells:
        if (not isinstance(tet, list) or len(tet) != 4 or any(type(i) is not int or str(i) not in points for i in tet)
                or len(set(tet)) != 4):
            raise ValueError("invalid tetrahedral connectivity")
        identity = tuple(sorted(tet))
        if identity in seen:
            raise ValueError("duplicate tetrahedron")
        seen.add(identity)
    return cells


class TetrahedralQuality:
    def __init__(self):
        self.reference = None
        self.samples = []

    def append(self, row, topology):
        if row["subjects"] != topology["subjects"] or row["time"] != topology["time"]:
            raise EvidenceUnavailable("synchronized object geometry/topology required", "unsynchronized_topology")
        if len(row["subjects"]) != 1:
            raise ValueError("one volume component required")
        clock = number(row["time"])
        if self.samples and clock <= self.samples[-1]["time_seconds"]:
            raise ValueError("strictly increasing actual times required")
        points = vertex_frame(row)
        cells = _tetrahedra(topology["value"], points)
        grid, denominator = integer_grid(points)
        determinants = [determinant6(grid, tet) for tet in cells]
        reference = self.reference
        if reference is None:
            if any(v == 0 for v in determinants):
                raise EvidenceUnavailable("degenerate observed reference tetrahedron", "degenerate_reference")
            reference = {"denominator_cubed": denominator**3, "determinants": determinants,
                         "cells": copy.deepcopy(cells), "vertices": set(points), "subject": row["subjects"][0],
                         "identity_source_ref": row["identity_source_ref"], "time": clock}
        if (reference["subject"] != row["subjects"][0] or reference["identity_source_ref"] != row["identity_source_ref"] or
                reference["vertices"] != set(points)):
            raise EvidenceUnavailable("volume material identity changed", "vertex_identity_unverified")
        if cells != reference["cells"]:
            raise EvidenceUnavailable("tetrahedral connectivity/order changed; mapping required", "topology_changed")
        denominator_cubed = denominator**3
        ratios = [_reported_ratio(d*reference["denominator_cubed"], ref*denominator_cubed)
                  for d, ref in zip(determinants, reference["determinants"])]
        inverted = [i for i,(d,ref) in enumerate(zip(determinants, reference["determinants"])) if d*ref < 0]
        collapsed = [i for i,d in enumerate(determinants) if d == 0]
        sample = {"time_seconds": clock, "tetrahedron_count": len(cells),
                  "minimum_signed_volume_ratio": min(ratios), "maximum_signed_volume_ratio": max(ratios),
                  "inverted_relative_to_reference_count": len(inverted), "inverted_cell_indices": inverted,
                  "exactly_collapsed_count": len(collapsed), "collapsed_cell_indices": collapsed,
                  "sum_absolute_tetrahedron_volumes_m3": _reported_ratio(sum(abs(d) for d in determinants), 6*denominator_cubed)}
        self.reference = reference
        self.samples.append(sample)
        return copy.deepcopy(sample)

    def report(self):
        if not self.samples:
            raise EvidenceUnavailable("no volume snapshots", "missing_observation")
        return {"definition": "exact_binary64_tet_orientation_relative_to_observed_reference_v1",
                "reference_time_seconds": self.reference["time"], "reference_is_constitutive_rest_state": False,
                "frame_count": len(self.samples), "tetrahedron_count": len(self.reference["cells"]),
                "minimum_signed_volume_ratio": min(s["minimum_signed_volume_ratio"] for s in self.samples),
                "maximum_signed_volume_ratio": max(s["maximum_signed_volume_ratio"] for s in self.samples),
                "maximum_inverted_count": max(s["inverted_relative_to_reference_count"] for s in self.samples),
                "maximum_collapsed_count": max(s["exactly_collapsed_count"] for s in self.samples),
                "samples": copy.deepcopy(self.samples),
                "arithmetic": "orientation sign exact for stored coordinates after unit normalization; magnitudes rounded to binary64",
                "interpretation": "sampled local orientation/volume only; not surface intersection, continuous inversion, constitutive energy or physical ground truth"}


def tetrahedral_deformation(rows, topologies):
    if len(rows) != len(topologies):
        raise EvidenceUnavailable("matching geometry and topology sequences required", "unsynchronized_topology")
    metric = TetrahedralQuality()
    for row, top in zip(rows, topologies):
        metric.append(row, top)
    return metric.report()
