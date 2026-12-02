"""Opt-in C-IPC component snapshots. Imported only by an instrumented driver.

Requires rebuilt JGSL CBA_Runtime_Snapshot/CBA_Reset_Observation bindings.
This recorder produces data, never check statuses or acceptance decisions.
"""
import itertools
import json
import os
from pathlib import Path

from .contracts.scene_package import file_digest, number


def stencil_vertices(stencil):
    """Decode IPC.h 3D stencils, including negative node IDs vs multiplicity.

    Regular PP/PE's fourth negative entry is multiplicity, NOT a vertex ID.
    Nonnegative first entry means EE/mollified EE: all four encode vertices.
    """
    if len(stencil) != 4 or any(type(v) is not int for v in stencil) or stencil[1] < 0:
        raise ValueError("invalid 3D IPC stencil")
    a, b, c, d = stencil
    if a < 0:
        if c < -1 or (c < 0 and d >= 0):
            raise ValueError("invalid PP/PE/PT encoding")
        return [-a-1, b] + ([c] if c >= 0 else []) + ([d] if d >= 0 else [])
    return [v if v >= 0 else -v-1 for v in stencil]


def _vec(values):
    if len(values) != 3:
        raise ValueError("3D vector required")
    return [number(v) for v in values]


def validate_snapshot_clock(step, clock, previous, sequence):
    """Internal clock integrity, not a task acceptance tolerance.

    The audited driver advances t by the same double h passed to the solver.
    JSON round trips retain those doubles, so missing/retimed steps need not
    be accepted using an invented time tolerance.
    """
    number(clock)
    if previous is None:
        if clock != 0 or step.get("available") is not False or step.get("sequence") != 0:
            raise ValueError("native stream must begin with the actual loaded t=0 snapshot")
        return 0
    if (step.get("available") is not True or type(step.get("sequence")) is not int or
            step["sequence"] != sequence + 1 or number(step["h"]) <= 0 or
            clock <= previous or clock != previous + step["h"]):
        raise ValueError("native step sequence/clock missing, duplicated or inconsistent with integrator h")
    return step["sequence"]


def snapshot_rows(snapshot, components, clock, settings, center_definition):
    """Translate one actual backend snapshot; usable in tests without JGSL."""
    if center_definition not in ("centroid", "bbox_center", "center_of_mass"):
        raise ValueError("explicit supported center_definition required")
    port=settings.get('effective_port')
    if port is not None:
        from .cipc_effective_port import identity
        if port!=identity(port.get('port_id')):raise ValueError('unregistered native effective-quantity port')
    state_input=None;initial_digest=None
    if port and port['port_id']=='cipc-ie-fresh-shell-state-v1':
        from .cipc_state_port import validate_input,validate_binding,fresh_digest
        state_input=validate_input(snapshot['integration_input'])
        validate_binding(state_input,snapshot)
        trace=snapshot['integration_trace'];step=snapshot['step']
        if type(trace['process_integrator_calls']) is not int or trace['process_integrator_calls']!=step['sequence']:
            raise ValueError('integrator lifetime and recorded step clocks disagree')
        if not step['available']:
            initial_digest=fresh_digest(snapshot,port)
        elif trace['input_json'] or state_input['parameters']['h']!=step['h']:
            raise ValueError('invalid completed native input epoch')
    if any(type(node["id"]) is not int for node in snapshot["nodes"]):
        raise ValueError("actual node IDs must be integers")
    nodes = {node["id"]: node for node in snapshot["nodes"]}
    count = snapshot["node_count"]
    if (type(count) is not int or count < 1 or len(nodes) != len(snapshot["nodes"]) or
            set(nodes) != set(range(count)) or snapshot["node_attribute_count"] != count):
        raise ValueError("incomplete/ambiguous actual node inventory")
    owners, elements, ids = {}, {"cloth": set(), "deformable": set()}, set()
    for component in components:
        oid = component["object_id"]
        if not isinstance(oid, str) or not oid or oid in ids:
            raise ValueError("duplicate component identity")
        ids.add(oid)
        start, e_start, end, e_end = component["range"]
        if any(type(v) is not int for v in component["range"]) or not 0 <= start < end <= count or not 0 <= e_start < e_end:
            raise ValueError("invalid actual loader range")
        for vid in range(start, end):
            if vid in owners:
                raise ValueError("overlapping loaded component ranges")
            owners[vid] = oid
        kind = component["representation"]
        if kind in ('rigid_surface','kinematic_surface'):
            kind = 'cloth'  # same native triangle storage, separate mechanical identity below
        if kind not in elements:
            raise ValueError("unsupported native component representation")
        actual = snapshot["triangles" if kind == "cloth" else "tetrahedra"]
        if any(len(row) != (4 if kind == "cloth" else 5) or any(type(v) is not int for v in row) for row in actual):
            raise ValueError("invalid native element topology")
        subset = [row for row in actual if e_start <= row[0] < e_end]
        if {r[0] for r in subset} != set(range(e_start, e_end)) or len(subset) != e_end-e_start:
            raise ValueError("element range does not match loaded topology")
        if any(any(v not in range(start,end) for v in row[1:]) for row in subset):
            raise ValueError("element membership crosses declared component")
        if elements[kind].intersection(range(e_start,e_end)):
            raise ValueError("overlapping element ranges")
        elements[kind].update(range(e_start,e_end))
    if set(owners) != set(nodes) or any(elements[k] != {r[0] for r in snapshot[t]} for k,t in (("cloth","triangles"),("deformable","tetrahedra"))):
        raise ValueError("unregistered actual nodes/elements: cannot claim complete inventory")
    constrained, moving = {}, set()
    for row in snapshot["constraints"]:
        index, vertex, *target = row
        if int(vertex) != vertex or int(vertex) not in nodes or int(vertex) in constrained:
            raise ValueError("invalid or duplicate actual Dirichlet vertex")
        constrained[int(vertex)] = _vec(target)
    dbc_indices = [row[0] for row in snapshot["constraints"]]
    if dbc_indices != list(range(len(dbc_indices))):
        raise ValueError("ambiguous Dirichlet entry indices")
    for motion in snapshot["constraint_motions"]:
        start, end, vx, vy, vz, omega = motion
        if not 0 <= start <= end <= len(dbc_indices):
            raise ValueError("invalid motion-to-constraint range")
        if any(number(v) != 0 for v in (vx,vy,vz,omega)):
            moving.update(int(snapshot["constraints"][i][1]) for i in range(start,end))
    external=snapshot.get('external_dirichlet_driver')
    if external is not None:
        # This record comes from the target-only C++ extension, not from a
        # requested mode flag. Check its exact current entries against JGSL's
        # separate storage snapshot and the actual integrator step clock.
        from .contracts.strict_io import exact_fields
        exact_fields(external, {'schema','sequence','h','constraints'})
        step=snapshot['step']
        if (external['schema']!='cipc-native-target-driver-v1' or type(external['sequence']) is not int or
                external['sequence']!=step['sequence'] or not external['constraints'] or
                number(external['h'])!=(step['h'] if step['available'] else 0)):
            raise ValueError('external native target driver clock or identity differs')
        tracked=set()
        for row in external['constraints']:
            if (len(row)!=5 or type(row[0]) is not int or not 0<=row[0]<len(dbc_indices) or
                    list(row)!=list(snapshot['constraints'][row[0]]) or int(row[1]) in tracked):
                raise ValueError('external driver does not match actual native Dirichlet entries')
            tracked.add(int(row[1]))
        moving.update(tracked)
    rows = []
    def emit(kind, subjects, value, unit="1", **extra):
        rows.append(dict(kind=kind, subjects=subjects, value=value, unit=unit, time=number(clock), time_unit="s", **extra))
    for component in components:
        oid, kind = component["object_id"], component["representation"]
        start, e_start, end, e_end = component["range"]
        subset = [nodes[i] for i in range(start,end)]
        selected = [i-start for i in range(start,end) if i in constrained]
        mode = ("free_dynamics" if not selected else "static" if len(selected) == end-start and not moving.intersection(range(start,end))
                else "prescribed" if len(selected) == end-start else "dynamic_constraint")
        if kind in ('rigid_surface','kinematic_surface') and len(selected) != end-start:
            raise ValueError('rigid surface requires a complete native kinematic constraint inventory')
        positions = [_vec(n["position"]) for n in subset]
        masses = [number(n["mass"]) for n in subset]
        if any(m < 0 for m in masses):
            raise ValueError("negative nodal mass")
        # A finite-state PASS needs every declared native field on every node.
        # Strict JSON/native parsing errors remain errors, never invented NaN
        # witnesses or zero-valued substitute states. No derived cached flag.
        if all(all(k in n for k in ("position", "velocity", "mass", "body_force")) for n in subset):
            for n in subset:
                _vec(n["velocity"])
                _vec(n["body_force"])
            emit("numerical_state", [oid], {"finite": True,
                 "fields": ["position", "velocity", "mass", "body_force"], "nonfinite": []},
                 basis="source_audited_numeric_export")
        lo = [min(v[k] for v in positions) for k in range(3)]
        hi = [max(v[k] for v in positions) for k in range(3)]
        # The complete node/element partition was independently checked above.
        # Include every actual component, not only the candidate's mapped roles.
        emit("object_state", [oid], {"present": True, "mode": mode, "representation": kind},
             scene_inventory={"complete": True, "object_ids": sorted(ids)})
        emit("bounds", [oid], {"min": lo, "max": hi}, "m")
        emit("vertex_positions", [oid], {str(i): v for i,v in enumerate(positions)}, "m", component_complete=True,
             vertex_identity="stable_material_vertex_ids", identity_source_ref="cipc-native-v1:fixed_loader_ranges")
        emit("constraint", [oid], {"vertex_ids": selected, "constraint_type": "dirichlet", "complete": True,
                                  "targets": {str(i-start): constrained[i] for i in range(start,end) if i in constrained}})
        emit("constraint_dofs", [oid], {"complete": True, "dofs": [
            {"vertex_id": i-start, "axis": axis, "kind": "position", "target": constrained[i][k]}
            for i in range(start,end) if i in constrained for k,axis in enumerate("xyz")]}, "m")
        surface = kind in ('cloth', 'rigid_surface','kinematic_surface')
        actual_cells = snapshot["triangles" if surface else "tetrahedra"]
        cells = [[vertex-start for vertex in row[1:]] for row in actual_cells if e_start <= row[0] < e_end]
        emit("mesh_topology", [oid], {"complete": True, "faces": cells if surface else [],
                                     "tets": cells if kind == "deformable" else []})
        center = None
        if center_definition == "centroid":
            center = [sum(v[k] for v in positions)/len(positions) for k in range(3)]
        elif center_definition == "bbox_center":
            center = [(a+b)/2 for a,b in zip(lo,hi)]
        elif sum(masses) > 0:
            center = [sum(m*v[k] for m,v in zip(masses,positions))/sum(masses) for k in range(3)]
        # Missing/zero mass never becomes an invented zero center.
        if center is not None:
            emit("position", [oid], center, "m", center_definition=center_definition)
        def parameter(name, value, unit):
            emit("effective_parameter", [oid], number(value), unit, metric=name, basis="runtime_effective")
        native_step=snapshot['step']
        execution_state={'sequence':native_step['sequence'],
            'step_dt':number(native_step['h']) if native_step['available'] else 0}
        if initial_digest:
            execution_state.update(initial_state_digest=initial_digest,state_scope='complete_integration_state_v1')
        emit('execution_state',[oid],execution_state,basis='native_completed_step_clock')
        if clock==0 and native_step['available'] is False and native_step['sequence']==0:
            velocity=[_vec(n['velocity']) for n in subset]
            emit('effective_vector',[oid],{'minimum':[min(v[k] for v in velocity) for k in range(3)],
                'maximum':[max(v[k] for v in velocity) for k in range(3)],'sample_count':len(subset),'complete':True},
                'm/s',metric='motion.initial_velocity',basis='runtime_effective',coordinate_space='world',state_epoch='initial')
        if port is not None:
            if all(m>0 for m in masses) and all('body_force' in n for n in subset):
                gravity=[[_vec(n['body_force'])[k]/m for k in range(3)] for n,m in zip(subset,masses)]
                emit('effective_vector',[oid],{'minimum':[min(v[k] for v in gravity) for k in range(3)],
                    'maximum':[max(v[k] for v in gravity) for k in range(3)],'sample_count':len(subset),'complete':True},
                    'm/s2',metric='physics.gravity',basis='runtime_effective',coordinate_space='world',
                    derivation='per-node bodyForce/mass under source-bound gravity-only bridge')
            # The inspected native path has no component-self exclusion; both
            # scopes use this switch. Initial admission uses driver storage;
            # subsequent samples use the actual native integrator argument.
            enabled=native_step['collision_enabled'] if native_step['available'] else settings['collision_enabled']
            if type(enabled) is not bool:raise ValueError('native collision flag must be Boolean')
            for scope in ('self','external'):
                parameter('collision.'+scope+'_enabled',int(enabled),'1')
            parameter('collision.enabled',int(enabled),'1')
            parameter('time.step',native_step['h'] if native_step['available'] else settings['dt'],'s')
            if not settings['mu_components']:
                parameter('collision.friction',native_step['mu'] if native_step['available'] else settings['mu'],'1')
        if state_input is not None:
            from .cipc_state_port import material_quantities,MATERIAL_UNITS
            for name,value in material_quantities(state_input,component).items():
                emit('effective_parameter',[oid],value,MATERIAL_UNITS[name],metric=name,basis='runtime_effective')
        parameter("total_mass", sum(masses), "kg")
        for axis in range(3):
            velocities = [_vec(n["velocity"])[axis] for n in subset]
            parameter("velocity_"+"xyz"[axis]+"_min", min(velocities), "m/s")
            parameter("velocity_"+"xyz"[axis]+"_max", max(velocities), "m/s")
            if all("body_force" in n for n in subset) and sum(masses) > 0:
                parameter("body_force_per_mass_"+"xyz"[axis], sum(_vec(n["body_force"])[axis] for n in subset)/sum(masses), "m/s2")
                if all(m > 0 for m in masses):
                    accelerations = [_vec(n["body_force"])[axis]/m for n,m in zip(subset,masses)]
                    parameter("body_force_per_mass_"+"xyz"[axis]+"_min", min(accelerations), "m/s2")
                    parameter("body_force_per_mass_"+"xyz"[axis]+"_max", max(accelerations), "m/s2")
        material = [r for r in snapshot["shell_material" if surface else "volume_material"] if e_start <= r[0] < e_end]
        if len(material) == e_end-e_start and {r[0] for r in material} == set(range(e_start,e_end)):
            for col,name in ((2,"lame_lambda"),(3,"shear_mu")):
                values = [number(r[col]) for r in material]
                parameter(name+"_min", min(values), "Pa")
                parameter(name+"_max", max(values), "Pa")
        parameter("configured_dt", settings["dt"], "s")
        parameter("collision_enabled", int(settings["collision_enabled"]), "1")
        # Source-audited driver storage, separately named from the native
        # constitutive Lamé coefficients/masses above. Historical snapshots
        # without these fields remain readable and do not acquire evidence.
        # These settings belong to the shared native shell initialization,
        # including fully constrained/kinematic shell obstacles, not just the
        # semantic cloth role. Do not export them for a volume, or invent them
        # when an older recorder did not capture the driver storage. For fixed
        # obstacles this reports initialization, not measured bending response.
        if surface:
            for key, unit in (("shell_thickness", "m"), ("shell_bending_multiplier", "1")):
                if key in settings:
                    parameter(key, settings[key], unit)
        # Only a uniform coefficient is supported here; heterogeneous pair
        # tables must not be flattened into the global fallback.
        if not settings["mu_components"]:
            parameter("uniform_friction_mu", settings["mu"], "1")
    step = snapshot["step"]
    if step.get("available"):
        for oid in sorted(ids):
            emit("effective_parameter", [oid], step["h"], "s", metric="integrator_dt", basis="runtime_effective")
            emit("effective_parameter", [oid], int(step["collision_enabled"]), metric="integrator_collision_enabled", basis="runtime_effective")
            if not settings["mu_components"]:
                emit("effective_parameter", [oid], step["mu"], metric="integrator_uniform_friction_mu", basis="runtime_effective")
            emit("metric", [oid], step["residual"], "m/s", metric="ipc_newton_direction_rms_per_dt")
        # This explicitly measures the final Newton constraint set. It is not
        # force, penetration, or a continuous-time contact guarantee.
        if step["collision_enabled"] and step["converged"]:
            counts = {pair: 0 for pair in itertools.combinations(sorted(ids),2)}
            for stencil in step["stencils"]:
                vertices = stencil_vertices(stencil)
                if any(v not in owners for v in vertices):
                    raise ValueError("contact stencil refers to an unknown vertex")
                pair = tuple(sorted({owners[v] for v in vertices}))
                if len(pair) > 2:
                    raise ValueError("contact stencil crosses more than two components")
                if len(pair) == 2:
                    counts[pair] += 1
            for pair,count in counts.items():
                emit("contact", list(pair), count, metric="ipc_final_constraint_count", basis="native_pair_metric")
    return rows


class CIPCRecorder:
    def __init__(self, output, backend, center_definition, length_unit, effective_port=None):
        if length_unit != "m":
            raise ValueError("first C-IPC adapter requires explicitly declared meter task coordinates")
        if center_definition not in ("centroid", "bbox_center", "center_of_mass"):
            raise ValueError("explicit center definition required")
        if not all(hasattr(backend, n) for n in ("CBA_Runtime_Snapshot", "CBA_Reset_Observation")):
            raise RuntimeError("JGSL lacks native observation bindings; rebuild the reviewed C-IPC source, do not substitute legacy telemetry")
        self.backend, self.center = backend, center_definition
        if effective_port is not None:
            from .cipc_effective_port import identity
            if effective_port!=identity(effective_port.get('port_id')):raise ValueError('unregistered effective port')
        self.effective_port=effective_port
        self.run_id = os.environ["CBA_RUN_ID"]
        self.output = Path(output).resolve()
        self.output.mkdir(parents=True, exist_ok=False)
        self.components, self.times, self.sequence = [], set(), 0
        self.previous_time = None
        self.target_driver = None
        self.initial_input = None
        self.backend.CBA_Reset_Observation()

    def register(self, object_id, counter, asset, representation):
        if self.times:
            raise ValueError("cannot add components after recording began")
        if representation not in ("cloth", "deformable", "rigid_surface","kinematic_surface"):
            raise ValueError("unsupported native component representation")
        self.components.append({"object_id": object_id, "range": [int(counter[i]) for i in range(4)],
                                "asset_sha256": file_digest(asset), "asset": str(Path(asset).resolve()),
                                "representation": representation})

    def capture(self, sim):
        if (sim.dim != 3 or sim.precision != "double" or sim.staticSolve or sim.split or sim.flow or
                sim.seqDBC >= 0 or sim.lv_fn >= 0 or sim.zeroVel or sim.normalFlowMag or
                sim.MDBC_tmax2 >= sim.MDBC_tmin2 or sim.DBCPopBackAmt or
                any(getattr(sim, k) != 1 for k in ("scaleXMultStep","scaleYMultStep","scaleZMultStep"))):
            raise ValueError("this native observer has not audited the selected alternate update path")
        if self.effective_port is not None and (sim.elasticIPC or len(sim.stitchInfo) or self.target_driver is not None):
            raise ValueError('effective port does not cover alternate elasticity, stitches or external motion drivers')
        snapshot = self.backend.CBA_Runtime_Snapshot(sim.X, sim.nodeAttr, sim.DBC, sim.DBCMotion,
                       sim.Elem, sim.tet, sim.elasticity, sim.tetElasticity, sim.bodyForce)
        if self.effective_port and self.effective_port['port_id']=='cipc-ie-fresh-shell-state-v1':
            from .cipc_state_port import read_input
            trace=self.backend.CBA_Input_Trace()
            if sim.t==0:
                raw=read_input(self.backend,sim,snapshot);self.initial_input=raw
            else:
                if not trace['input_json']:raise ValueError('native integrator path lacks full input evidence')
                raw=json.loads(trace['input_json'])
                if trace['process_integrator_calls']==1 and raw!=self.initial_input:
                    raise ValueError('first native step did not consume the recorded initial state')
            # input_json is decoded once, avoiding a duplicate giant JSON string.
            snapshot['integration_trace']=dict(trace,input_json='')
            snapshot['integration_input']=raw
        if self.target_driver is not None:
            if (type(self.target_driver).__module__!='CBA_TARGETS' or type(self.target_driver).__name__!='TargetDriver'):
                raise ValueError('source-bound native target extension required, not a Python mode declaration')
            snapshot['external_dirichlet_driver']=self.target_driver.snapshot()
        step = snapshot["step"]
        sequence = validate_snapshot_clock(step, sim.t, self.previous_time, self.sequence)
        settings = {"dt": sim.dt, "frame_dt": sim.frame_dt, "frame_count": sim.frame_num,
                    "collision_enabled": sim.withCollision, "mu": sim.mu, "mu_components": list(sim.muComp)}
        if self.effective_port is not None:settings['effective_port']=self.effective_port
        if hasattr(sim, "shell_thickness"):
            settings["shell_thickness"] = sim.shell_thickness
            settings["shell_bending_multiplier"] = sim.bendingStiffMult
        rows = snapshot_rows(snapshot, self.components, sim.t, settings, self.center)
        record = {"schema_version": "cipc-native-v1", "run_id": self.run_id, "time": sim.t, "components": self.components,
                  "settings": settings, "native_snapshot": snapshot, "observations": rows,
                  "contact_semantics": "final_newton_constraint_set_sampled_at_completed_substeps",
                  "center_definition": self.center, "coordinate_space": "world", "length_unit": "m"}
        # JSONL avoids rewriting preceding steps. Every raw snapshot is retained
        # and the harness hashes the actual completed execution artifacts.
        with (self.output / "observations.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False)+"\n")
        self.times.add(sim.t)
        self.previous_time, self.sequence = sim.t, sequence
