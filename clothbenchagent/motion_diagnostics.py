"""General dynamic-trajectory screening in SI; no solver or scene imports.

One frame in memory. Native scalar meanings live in an adapter's catalog, not
in global residual/energy thresholds. No status here certifies physical validity.
"""
import datetime
import hashlib
import json
import math

import numpy as np

from .diagnostic_contract import normalize_measurements, validate_catalog

POLICY = dict(schema_version='general-motion-screen-v2',
    kinetic_energy_ratio_max=1e-4, previous_free_rms_speed_min_m_s=0.01,
    maximum_jsonl_line_bytes=32*1024**2,
    interpretation='Review heuristic, not a physical acceptance threshold. Contact/constraints/forces are context, not automatic excuses.',
    no_flags_mean='No screened anomaly detected; NOT physically validated',
    velocity_estimate='Backward position difference / actual time interval, labelled estimated; never silently native.',
    energy_scope='Free-DOF kinetic energy only; no inference of conservation without other energies and external work.',
    supported_scope='Dynamic trajectories with stable vertex correspondence and topology; remeshing needs a correspondence adapter.')


def key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def replay_metric(value):
    """Deterministic physical payload; one explicit wall-clock metadata field.

    Native time, step counters, numerical results and all unknown fields remain
    compared exactly. The enclosing stream hash still binds original metadata.
    """
    result=dict(value)
    if 'observed_at_utc' in result:
        stamp=result.pop('observed_at_utc')
        if not isinstance(stamp,str) or len(stamp)>64:
            raise ValueError('invalid diagnostic observation timestamp')
        try:parsed=datetime.datetime.fromisoformat(stamp)
        except (ValueError,TypeError):raise ValueError('invalid diagnostic observation timestamp')
        if parsed.tzinfo is None or parsed.utcoffset()!=datetime.timedelta(0):
            raise ValueError('diagnostic observation timestamp must be UTC')
    return result


class MotionDiagnostics:
    def __init__(self, catalog=None):
        from .solver_activity import ActivityTracker
        self.activity = ActivityTracker()
        self.catalog = validate_catalog(catalog or {})
        self.previous = None
        self.identity = None
        self.flags = []
        self.count = 0
        self.coverage = {}

    @property
    def status(self):
        if self.flags:
            return 'REVIEW_REQUIRED'
        if not self.count or any(c.get('unavailable', 0) for c in self.coverage.values()):
            return 'INSUFFICIENT_EVIDENCE'
        return 'NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS'

    def consume(self, frame):
        if (frame.get('length_unit'), frame.get('time_unit'), frame.get('coordinate_space')) != ('m', 's', 'world'):
            raise ValueError('world SI units required; adapter must convert explicitly')
        i, t = frame['sequence'], frame['time']
        if type(i) is not int or i != self.count or not finite(t) or t < 0:
            raise ValueError('missing, duplicate or invalid frame clock')
        prev = self.previous['metrics'] if self.previous else None
        if prev and t <= prev['time_s']:
            raise ValueError('dynamic trajectory time must increase')
        if np.asarray(frame['positions']).dtype.kind not in 'iuf':
            raise ValueError('numeric positions required')
        p = np.asarray(frame['positions'], dtype=float)
        n = len(p)
        if not n or p.shape != (n, 3) or not np.isfinite(p).all():
            raise ValueError('finite Nx3 positions required')
        ids = frame['vertex_ids']
        if (len(ids) != n or any(type(v) is not int for v in ids) or len(set(ids)) != n or
                not isinstance(frame['topology_identity'], str) or not frame['topology_identity']):
            raise ValueError('stable vertex and topology identity required')
        identity = key([frame['run_id'], ids, frame['topology_identity']])
        if self.identity is not None and identity != self.identity:
            raise ValueError('run, ownership or topology changed; explicit correspondence adapter required')
        coverage = {}

        def array(name, shape):
            raw = frame.get(name)
            coverage[name] = 'measured' if raw is not None else 'unavailable'
            if raw is None:
                return None
            if np.asarray(raw).dtype.kind not in 'iuf':
                raise ValueError('numeric array required: '+name)
            value = np.asarray(raw, dtype=float)
            if value.shape != shape or not np.isfinite(value).all():
                raise ValueError('invalid finite array: '+name)
            return value

        v = array('velocities', (n, 3))
        velocity_source = 'native' if v is not None else 'unavailable'
        if v is None and prev:
            v = (p-self.previous['positions'])/(t-prev['time_s'])
            velocity_source = 'estimated_position_difference'
            coverage['velocities'] = 'estimated'
        m = array('masses', (n,))
        force = array('forces', (n, 3))
        if m is not None and (m < 0).any():
            raise ValueError('negative mass')
        constraints = frame.get('constraints')
        coverage['constraints'] = 'measured' if constraints is not None else 'unavailable'
        free = None
        target_error = None
        membership = None
        if constraints is not None:
            free = np.ones((n, 3), dtype=bool)
            target_error = 0.
            index = {vertex: k for k, vertex in enumerate(ids)}
            seen = set()
            membership = []
            for c in constraints:
                vertex, dofs, target = c['vertex'], c['dofs'], c['target']
                if (type(vertex) is not int or vertex not in index or not isinstance(dofs, list) or not dofs or
                        any(type(d) is not int or d not in (0, 1, 2) for d in dofs) or len(set(dofs)) != len(dofs) or
                        len(target) != 3 or not all(finite(x) for x in target)):
                    raise ValueError('invalid constrained vertex/DOFs/target')
                for d in dofs:
                    if (vertex, d) in seen:
                        raise ValueError('duplicate constrained DOF')
                    seen.add((vertex, d))
                    membership.append([vertex, d])
                    free[index[vertex], d] = False
                target_error = max(target_error, float(np.linalg.norm(p[index[vertex], dofs]-np.asarray(target)[dofs])))
        active = free.any(axis=1) if free is not None else None
        mass = float(m[active].sum()) if m is not None and active is not None else None
        kinetic = float((0.5*m[:, None]*(v*free)**2).sum()) if m is not None and v is not None and free is not None else None
        # A zero mass assigned to a moving/free vertex is not evidence of zero kinetic energy.
        if m is not None and active is not None and (m[active] <= 0).any():
            mass = kinetic = None
            coverage['masses'] = 'unavailable'
        rms = math.sqrt(2*kinetic/mass) if kinetic is not None and mass else 0. if mass == 0 else None
        coverage['free_kinetic_energy'] = 'derived' if kinetic is not None else 'unavailable'
        delta = (p-self.previous['positions'])*free if prev and free is not None else None
        displacement = np.linalg.norm(delta, axis=1) if delta is not None else None
        speed = np.linalg.norm(v*free, axis=1) if v is not None and free is not None else None
        numerical = normalize_measurements(self.catalog, frame.get('numerical', {}))
        # Unsupported internals are declared limitations, not failed steps.
        for name, item in self.catalog.items():
            if item['availability'] == 'supported':
                coverage['native.'+name] = numerical[name]['status']
        state = dict(step=i, time_s=t, observed_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            vertex_count=n, free_vertex_count=int(active.sum()) if active is not None else None,
            fixed_vertex_count=int((~active).sum()) if active is not None else None,
            free_mass_kg=mass, free_kinetic_energy_J=kinetic, free_mass_weighted_rms_speed_m_s=rms,
            velocity_source=velocity_source,
            free_max_speed_m_s=float(speed[active].max()) if speed is not None and active.any() else 0. if speed is not None else None,
            free_max_step_displacement_m=float(displacement[active].max()) if displacement is not None and active.any() else 0. if displacement is not None else None,
            free_rms_step_displacement_m=float(np.sqrt(np.mean(displacement[active]**2))) if displacement is not None and active.any() else 0. if displacement is not None else None,
            constrained_target_max_error_m=target_error,
            free_center_of_mass_m=((p[active]*m[active, None]).sum(axis=0)/mass).tolist() if mass else None,
            constraint_membership_sha256=key(sorted(membership)) if membership is not None else None,
            constraint_targets_sha256=key(constraints) if constraints is not None else None,
            nodal_mass_sha256=key(m.tolist()) if m is not None else None,
            body_forces_sha256=key(force.tolist()) if force is not None else None,
            numerical=numerical, coverage=coverage)
        state['solver_activity'] = self.activity.consume(frame, state)
        comparable = (prev and kinetic is not None and prev['free_kinetic_energy_J'] is not None and
            velocity_source == prev['velocity_source'] and all(state[k] == prev[k] for k in
            ('constraint_membership_sha256', 'nodal_mass_sha256')))
        state['kinetic_ratio_to_previous'] = kinetic/prev['free_kinetic_energy_J'] if comparable and prev['free_kinetic_energy_J'] > 0 else None
        state['context_changes'] = [k for k in ('constraint_membership_sha256', 'constraint_targets_sha256',
            'nodal_mass_sha256', 'body_forces_sha256') if prev and state[k] != prev[k]]
        flags = []
        for name, item in self.catalog.items():
            if item['quantity'] == 'algorithm_convergence' and item['value_type'] == 'boolean' and numerical[name]['value'] is False:
                flags.append(dict(kind='native_reports_nonconvergence', metric=name, step=i, time_s=t))
        if (comparable and prev['free_mass_weighted_rms_speed_m_s'] is not None and
                prev['free_mass_weighted_rms_speed_m_s'] >= POLICY['previous_free_rms_speed_min_m_s'] and
                state['kinetic_ratio_to_previous'] is not None and state['kinetic_ratio_to_previous'] <= POLICY['kinetic_energy_ratio_max']):
            flags.append(dict(kind='abrupt_kinetic_collapse', step=i, time_s=t, previous_step=prev['step'],
                ratio=state['kinetic_ratio_to_previous'], previous_kinetic_energy_J=prev['free_kinetic_energy_J'],
                kinetic_energy_J=kinetic, velocity_source=velocity_source,
                previous_max_displacement_m=prev['free_max_step_displacement_m'], max_displacement_m=state['free_max_step_displacement_m'],
                context_changes=state['context_changes'],
                native_activity=state['solver_activity'],
                disposition='REVIEW_REQUIRED; do not equate this flag with proven solver failure'))
        # Overflow in derived values must not be serialized as plausible evidence.
        json.dumps(state, allow_nan=False)
        for name, status in coverage.items():
            counts = self.coverage.setdefault(name, {})
            counts[status] = counts.get(status, 0)+1
        self.flags.extend(flags)
        self.previous = dict(positions=p, metrics=state)
        self.identity = identity
        self.count += 1
        return state, flags
