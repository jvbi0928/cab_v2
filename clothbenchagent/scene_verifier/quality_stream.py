"""Bounded-memory geometry diagnostics for complete, identified frame streams.

The same formulas as cloth_quality; retains a reference and three recent
geometries per object, not an entire simulation. Scalar samples are preserved.
This class does not establish provenance or planned coverage: the caller must.
"""
from collections import deque
import copy
import math

from ..contracts.scene_package import number
from .cloth_quality import _edges, edge_deformation, temporal_motion, vertex_frame
from .predicates import EvidenceUnavailable


class StreamingClothQuality:
    def __init__(self, representations):
        self.representations = dict(representations)
        self.initial, self.recent, self.values = {}, {}, {}
        self.times = []

    def append(self, rows):
        positions = [r for r in rows if r["kind"] == "vertex_positions"]
        topologies = [r for r in rows if r["kind"] == "mesh_topology"]
        expected = set(self.representations)
        for selected in (positions, topologies):
            if len(selected) != len(expected) or {tuple(r["subjects"]) for r in selected} != {(i,) for i in expected}:
                raise EvidenceUnavailable("complete unique per-object frame inventory required", "partial_frame")
        times = {r["time"] for r in positions + topologies}
        if len(times) != 1:
            raise EvidenceUnavailable("synchronized geometry/topology required", "unsynchronized_topology")
        clock = number(times.pop())
        if self.times and clock <= self.times[-1]:
            raise ValueError("strictly increasing frame times required")
        tops = {r["subjects"][0]: r for r in topologies}
        # Validate all objects before committing any scalar sample for a frame.
        pending = {}
        for row in positions:
            oid, top = row["subjects"][0], tops[row["subjects"][0]]
            points = vertex_frame(row)
            if top["value"].get("complete") is not True:
                raise EvidenceUnavailable("complete topology required", "partial_topology")
            if self.representations[oid] == "cloth":
                _edges(top["value"], points)
            reference = vertex_frame(self.initial[oid][0]) if oid in self.initial else points
            if oid in self.initial:
                first, first_top = self.initial[oid]
                if (set(row["value"]) != set(first["value"]) or row["identity_source_ref"] != first["identity_source_ref"]):
                    raise EvidenceUnavailable("material identity/membership changed", "topology_changed")
                # Conservative for general streams; no remeshing correspondence
                # is inferred merely because vertex counts happen to match.
                if top["value"] != first_top["value"]:
                    raise EvidenceUnavailable("topology changed; audited correspondence required", "topology_changed")
            frames = list(self.recent.get(oid, []))[-2:] + [row]
            motion = temporal_motion(frames)["samples"][0] if len(frames) == 3 else None
            edge = None
            if self.representations[oid] == "cloth" and oid in self.initial:
                first, first_top = self.initial[oid]
                edge = edge_deformation([first, row], [first_top, top])
            drift = number(max(math.sqrt(sum((a-b)**2 for a,b in zip(v, reference[k]))) for k,v in points.items()))
            pending[oid] = (row, top, motion, edge, drift)
        for oid, (row, top, motion, edge, drift) in pending.items():
            if oid not in self.initial:
                self.initial[oid] = (row, top)
                self.recent[oid] = deque(maxlen=3)
                self.values[oid] = {"motion_samples": [], "edge_samples": [], "vertex_count": len(row["value"]),
                                    "maximum_vertex_displacement_from_reference_m": 0.}
            self.values[oid]["maximum_vertex_displacement_from_reference_m"] = max(drift, self.values[oid]["maximum_vertex_displacement_from_reference_m"])
            self.recent[oid].append(row)
            if motion is not None:
                self.values[oid]["motion_samples"].append(motion)
            if edge is not None:
                if not self.values[oid]["edge_samples"]:
                    self.values[oid]["edge_samples"].append(edge["samples"][0])
                self.values[oid]["edge_samples"].append(edge["samples"][-1])
                self.values[oid]["edge_count"] = edge["edge_count"]
        self.times.append(clock)

    def report(self):
        objects = {}
        for oid, values in copy.deepcopy(self.values).items():
            motion, edges = values["motion_samples"], values["edge_samples"]
            weight = sum(v["dual_time_weight_seconds"] for v in motion)
            objects[oid] = dict(values, motion_status="MEASURED" if motion else "UNAVAILABLE",
                                edge_status="MEASURED" if edges else "UNAVAILABLE" if self.representations[oid] == "cloth" else "NOT_APPLICABLE",
                                time_weighted_mean_acceleration_m_s2=sum(v["mean_acceleration_m_s2"]*v["dual_time_weight_seconds"] for v in motion)/weight if weight else None,
                                maximum_acceleration_m_s2=max(v["max_acceleration_m_s2"] for v in motion) if motion else None,
                                maximum_absolute_relative_edge_strain=max(v["maximum_absolute_relative_edge_strain"] for v in edges) if edges else None)
        return {"scope": "stored-coordinate diagnostics for observed prefix only, not planned-window acceptance",
                "sample_times_seconds": list(self.times), "objects": objects,
                "reference_is_constitutive_rest_state": False, "affects_acceptance": False,
                "allows_physics_repair": False}
