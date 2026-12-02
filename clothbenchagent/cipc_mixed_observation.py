"""Independent checks of mixed shell/tet passive observations.

No solver calls, assets, parameter recommendations, or target driver. A checked
candidate reader is still NOT an unforgeable integrator-entry observation.
The shell IB field is a rest metric, while tet IB is an inverse rest basis.
"""
import copy
import math
import numpy as np

from .contracts.strict_io import exact_fields
from .cipc_passive_readback import normalize, native_counters

FORMAT = 'cipc-passive-readback-v1'
ATOL = 1e-12
RTOL = 1e-9


def equal(label, actual, expected, atol=ATOL, rtol=RTOL):
    a = np.asarray(actual); b = np.asarray(expected)
    if a.shape != b.shape or not np.all(np.isfinite(a)) or not np.all(np.isfinite(b)) or not np.allclose(a, b, atol=atol, rtol=rtol):
        raise ValueError('passive observation differs: '+label)


def _span(value, maximum, label):
    if (not isinstance(value, list) or len(value) != 2 or
            any(type(x) is not int for x in value) or not 0 <= value[0] <= value[1] <= maximum):
        raise ValueError('invalid component '+label)
    return range(*value)


class StreamInspector:
    """Recomputes geometry/material inputs and checks each returned boundary.

    `meshes` contains owner-read external assets keyed by object ID, not data
    supplied in an observation. Fixed-index requirements are still task input;
    a separate target oracle must derive those indices from natural language.
    """
    def __init__(self, task, meshes, steps):
        self.task = task; self.meshes = meshes; self.steps = steps
        self.configuration = task['configuration']; c = self.configuration
        if (c.get('configuration_version') not in ('cipc-mixed-passive-v1','cipc-mixed-passive-v2') or
                c.get('units') != 'm_kg_s' or c.get('coordinate_system') != 'right_handed_y_up' or
                c.get('initial_velocity_m_per_s') != [0, 0, 0]):
            raise ValueError('unsupported mixed passive task semantics')
        strain=c['shell_material'].get('strain_limiting')
        if c['configuration_version']=='cipc-mixed-passive-v2' and strain is None:
            raise ValueError('v2 requires explicit strain limiting configuration')
        if strain is not None:
            exact_fields(strain,{'limit','threshold','stiffness'})
            for name,values in strain.items():
                if (not isinstance(values,list) or len(values)!=2 or
                        any(type(v) not in (int,float) or not math.isfinite(v) for v in values)):
                    raise ValueError('two finite native strain '+name+' values required')
            if any(v<0 for v in strain['stiffness']):raise ValueError('negative strain stiffness')
        ids = [o['id'] for o in task['objects']]
        configs = c['objects']
        if (len(ids) != len(set(ids)) or set(ids) != set(meshes) or
                len(configs) != len(ids) or {o['object_id'] for o in configs} != set(ids)):
            raise ValueError('task/mesh/configuration object coverage differs')
        if not steps or any(type(x) not in (int, float) or not math.isfinite(x) or x <= 0 for x in steps):
            raise ValueError('positive finite schedule required')
        self.first = self.previous = self.parts = self.pins = None
        self.count = 0; self.counters = []; self.max_fixed_drift = 0.; self.strain_updates=[]

    def _initial(self, raw, state, parts):
        c = self.configuration; x = np.asarray(state['positions']); n = len(x)
        objects = {o['id']: o for o in self.task['objects']}
        configs = {o['object_id']: o for o in c['objects']}
        if len(parts) != len(objects) or {p['object_id'] for p in parts} != set(objects):
            raise ValueError('passive component identity coverage differs')
        owners = [set(), set(), set()]; mass = np.zeros(n); pins = {}
        for p in parts:
            exact_fields(p, {'object_id', 'vertex_range', 'triangle_range', 'tetrahedron_range'})
            oid = p['object_id']; obj = objects[oid]; mesh = self.meshes[oid]
            spans = [_span(p[key], maximum, key) for key, maximum in (
                ('vertex_range', n), ('triangle_range', len(state['triangles'])),
                ('tetrahedron_range', len(state['tetrahedra'])))]
            for seen, span in zip(owners, spans):
                if seen.intersection(span): raise ValueError('overlapping native component ranges')
                seen.update(span)
            vertices, triangles, tets = spans; start = vertices.start
            if len(vertices) != len(mesh['vertices']) or not len(vertices):
                raise ValueError('native object vertex count differs')
            equal('initial object '+oid, x[list(vertices)], mesh['vertices'])
            shell = obj['role'] == 'deformable_shell'
            if obj['role'] not in ('deformable_shell', 'deformable_volume'):
                raise ValueError('unsupported mixed object role')
            fmt = 'obj-tri-v1' if shell else 'vtk-legacy-ascii-tet4-v1'
            if self.task['assets'][obj['asset']]['format'] != fmt:
                raise ValueError('object role/asset representation differs')
            elements = triangles if shell else tets
            unused = p['tetrahedron_range' if shell else 'triangle_range']
            if unused != [0, 0] or len(elements) != len(mesh['faces' if shell else 'tets']) or not len(elements):
                raise ValueError('native object element count/representation differs')
            topology = state['triangles' if shell else 'tetrahedra']
            local = [[i-start for i in topology[e]] for e in elements]
            if local != mesh['faces' if shell else 'tets'] or any(i not in vertices for e in elements for i in topology[e]):
                raise ValueError('native object topology differs from external asset')
            fixed = configs[oid]['fixed_vertex_ids']
            if len(fixed) != len(set(fixed)) or any(type(i) is not int or not 0 <= i < len(vertices) for i in fixed):
                raise ValueError('invalid fixed vertex input')
            pins.update({start+i: x[start+i].tolist() for i in fixed})
            material = c['shell_material' if shell else 'volume_material']
            rho, E, nu = (material[k] for k in ('mass_density_kg_per_m3', 'young_modulus_pa', 'poisson_ratio'))
            if not rho > 0 or not E > 0 or not -1 < nu < .5: raise ValueError('invalid mixed material')
            lam = E*nu/(1-nu*nu) if shell else E*nu/((1+nu)*(1-2*nu))
            mu = E/(2*(1+nu)); prefix = 'shell' if shell else 'volume'
            for e in elements:
                indices = topology[e]; points = x[indices]; basis = (points[1:]-points[0]).T
                if shell:
                    rest = basis.T.dot(basis)
                    volume = np.linalg.norm(np.cross(basis[:, 0], basis[:, 1]))/2*material['thickness_m']
                else:
                    volume = np.linalg.det(basis)/6
                    if not volume > 0: raise ValueError('nonpositive external tet rest volume')
                    rest = np.linalg.inv(basis)
                if not volume > 0: raise ValueError('nonpositive material rest volume')
                equal(prefix+' rest field', raw[prefix+'_rest'][e][1], rest.ravel())
                equal(prefix+' material', raw[prefix+'_material'][e][1:], [volume, lam, mu])
                mass[indices] += volume*rho/len(indices)
        for actual, total in zip(owners, (n, len(state['triangles']), len(state['tetrahedra']))):
            if actual != set(range(total)): raise ValueError('hidden or unowned native geometry')
        if not state['triangles']: raise ValueError('mixed scope requires at least one shell')
        shell = c['shell_material']; E = shell['young_modulus_pa']; nu = shell['poisson_ratio']; h = shell['thickness_m']
        equal('hinge stiffness', raw['hinge_stiffness'], E*h**3/(24*(1-nu*nu)))
        equal('lumped nodal mass', state['masses'], mass)
        entries = {(i, j): value for i, j, value in raw['mass_matrix']}
        if any(i != j and value != 0 for (i, j), value in entries.items()):
            raise ValueError('unexpected off-diagonal mass')
        equal('mass matrix diagonal', [entries.get((i, i), 0.) for i in range(3*n)], np.repeat(mass, 3))
        equal('mass-weighted gravity', raw['body_force'], (mass[:, None]*c['gravity_m_per_s2']).ravel())
        equal('initial velocity', state['velocities'], np.zeros((n, 3)))
        equal('native material reference positions', [r[1] for r in raw['nodes']], x)
        actual = {v['vertex']: v['target'] for v in state['constraints']}
        if set(actual) != set(pins): raise ValueError('fixed native vertex identities differ')
        for vertex in pins: equal('fixed native target', actual[vertex], pins[vertex])
        if raw['stitches'] or raw['stitch_ratio']: raise ValueError('hidden unsupported sewing')
        self.pins = pins

    def _parameters(self, raw, index):
        c = self.configuration; d = raw['driver_fields']; contact = c['contact']
        desired = dict(t=sum(self.steps[:index]), dt=self.steps[index-1] if index else c['nominal_time_step_s'],
            PNTol=c['solver']['newton_residual_tolerance'], gravity=c['gravity_m_per_s2'],
            bendingStiffMult=c['shell_material']['bending_stiffness_multiplier'],
            thickness=contact['surface_offset_m'], dHat2=contact['barrier_activation_distance_m']**2,
            mu=contact['friction_coefficient'], epsv2=contact['friction_velocity_epsilon_squared_m2_per_s2'],
            fricIterAmt=contact['friction_iterations'])
        strain=c['shell_material'].get('strain_limiting')
        if strain is None:
            desired.update(strain_limit=[1.,0.],strain_threshold=[1.,1.],strain_stiffness=[0.,0.])
        else:
            exact_fields(strain,{'limit','threshold','stiffness'})
            desired.update(strain_limit=strain['limit'],strain_threshold=strain['threshold'])
            if index==0:desired['strain_stiffness']=strain['stiffness']
            else:
                previous=self.previous['driver_fields']['strain_stiffness'];actual=d['strain_stiffness']
                equal('native lower strain stiffness',actual[1],previous[1],atol=0,rtol=0)
                # Pristine Library/FEM/Shell/IMPLICIT_EULER.h:606-632:
                # only the upper stiffness may double, while its previous
                # value is below 1e5. Multiple Newton updates can occur in a
                # single step. This validates a permitted transition, not the
                # unobserved internal slack condition which triggered it.
                allowed=previous[0]
                while 0<allowed<1e5 and allowed<actual[0]:allowed*=2
                equal('native adaptive upper strain stiffness',actual[0],allowed,atol=0,rtol=0)
        for name, value in desired.items(): equal('driver '+name, d[name], value)
        for name, value in dict(withCollision=contact['enabled'], staticSolve=False, elasticIPC=False,
                flow=False, split=False, zeroVel=False, withVol=bool(raw['tetrahedra'])).items():
            if d[name] is not value: raise ValueError('driver flag differs: '+name)

    def consume(self, envelope, index):
        exact_fields(envelope, {'schema_version', 'before', 'after', 'counter_text', 'components'})
        if envelope['schema_version'] != FORMAT or type(index) is not int or index != self.count or index > len(self.steps):
            raise ValueError('noncontiguous passive observation stream')
        raw = envelope['after']; state = normalize(raw); self._parameters(raw, index)
        counters = native_counters(envelope['counter_text'], self.configuration['contact']['enabled'], index)
        equal('native/driver iteration count', state['driver_iterations'], counters['iterations'], atol=0, rtol=0)
        if counters['steps'][:len(self.counters)] != self.counters:
            raise ValueError('native counter history changed')
        if index == 0:
            if envelope['before'] is not None: raise ValueError('initial passive before must be null')
            self._initial(raw, state, envelope['components'])
            self.first = copy.deepcopy(raw); self.parts = copy.deepcopy(envelope['components'])
        else:
            before = envelope['before']
            if before is None: raise ValueError('missing actual pre-call boundary readback')
            normalize(before)
            expected = copy.deepcopy(self.previous)
            expected['driver_fields']['dt'] = self.steps[index-1]
            if before != expected: raise ValueError('pre-call boundary continuity differs')
            if envelope['components'] != self.parts: raise ValueError('component ranges changed')
            immutable = ('triangles', 'tetrahedra', 'shell_rest', 'volume_rest', 'shell_material',
                'volume_material', 'mass_matrix', 'mass_shape', 'body_force', 'constraints',
                'constraint_motions', 'hinge_stiffness', 'edges', 'stitches', 'stitch_ratio', 'component_ranges', 'mu_components')
            if any(raw[key] != self.first[key] for key in immutable):
                raise ValueError('material/reference/topology/load/constraint changed during solve')
            if [r[1] for r in raw['nodes']] != [r[1] for r in self.first['nodes']] or [r[3] for r in raw['nodes']] != [r[3] for r in self.first['nodes']]:
                raise ValueError('node mass/reference changed during solve')
            difference = (np.asarray(state['positions'])-np.asarray([r[1] for r in before['positions']]))/self.steps[index-1]
            equal('returned velocity/position update', state['velocities'], difference, atol=1e-10)
        for vertex, target in self.pins.items():
            drift = max(abs(a-b) for a, b in zip(state['positions'][vertex], target))
            self.max_fixed_drift = max(self.max_fixed_drift, drift)
            equal('stationary constraint', state['positions'][vertex], target, atol=1e-10, rtol=0)
        if index and raw['driver_fields']['strain_stiffness']!=self.previous['driver_fields']['strain_stiffness']:
            self.strain_updates.append(dict(sequence=index,
                before=list(self.previous['driver_fields']['strain_stiffness']),
                after=list(raw['driver_fields']['strain_stiffness']),trigger_observed=False,
                rule='upstream upper stiffness doubling below 1e5; lower stiffness unchanged'))
        self.previous = copy.deepcopy(raw); self.counters = counters['steps']; self.count += 1
        return dict(state, sequence=index, time=state['driver_time_s'],
            completed_solve_loops=counters['completed_solve_loops'], native_iterations=counters['iterations'],
            contact_stencil_count=self.counters[-1]['contact_stencil_count'] if index else None,
            components=copy.deepcopy(self.parts))

    def summary(self):
        return dict(status='CHECKED_CALL_BOUNDARY_SAMPLES', states=self.count,
            completed_solve_loops=len(self.counters), native_iterations=sum(v['iterations'] for v in self.counters),
            contact_steps=sum(bool(v['contact_stencil_count']) for v in self.counters),
            maximum_fixed_drift_m=self.max_fixed_drift, consumed_input_witness=False,
            strain_stiffness_updates=copy.deepcopy(self.strain_updates),
            native_contact_pairs=None, physics_certified=False, adapter_registered=False,
            limitations=['Boundary samples and candidate-provided logs are not an unforgeable C++ entry channel.',
                'Contact count does not identify which objects touched.',
                'Allowed runtime strain-stiffness transitions are checked; internal slack triggers are not observed.',
                'Barrier multiplier and unexposed solver fields require independent native reference comparison.'])
