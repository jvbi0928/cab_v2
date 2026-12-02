"""Thin translation of reviewed dynamic shell readback, never a scene solution.

This adapter does not instrument the solver, parse optional log fragments as
complete evidence, prescribe numerical tolerances, or infer unobserved energy.
"""
import copy

from .diagnostic_contract import measurement, validate_catalog
from .motion_diagnostics import key, MotionDiagnostics
from .native_cipc import validate_snapshot_clock

PORT = 'cipc-fresh-shell-rpc-v1'
ADAPTER = 'cipc-dynamic-shell-diagnostics-v1'
SOURCE = 'compiled overlay FEM/Shell/IMPLICIT_EULER.h:779-996,1036-1039; Library/FEM/Shell/CBA_OBSERVATION.h:26-40'


def descriptor(quantity, unit, definition, value_type='scalar', norm='none', normalization='none',
               stage='completed_dynamic_step', availability='supported', reason=None, nonnegative=False):
    value = dict(quantity=quantity, unit=unit, definition=definition, value_type=value_type,
        norm=norm, normalization=normalization, stage=stage, scope='native dynamic shell solve',
        source=SOURCE, availability=availability, nonnegative=nonnegative)
    if reason:
        value['reason'] = reason
    return value


CATALOG = validate_catalog(dict(
    converged=descriptor('algorithm_convergence', '1',
        'Native stopping decision: resRecord.size >= 3 and L2Norm <= NewtonTol and not Terminate. Not physical correctness.', 'boolean'),
    iterations=descriptor('nonlinear_iteration_count', '1', 'Native PNIter returned at capture; not a linear CG iteration count.', 'integer', nonnegative=True),
    stopping_metric=descriptor('cipc_newton_stopping_metric', 'm/s',
        'Captured L2Norm stopping variable. Normally rolling maximum of last three Newton direction RMS/h values; '
        'tiny-step, gradient-descent, moving-DBC and friction branches may override it. Not the linear-system or force-balance residual.',
        norm='Euclidean norm of Newton direction over vertices',
        normalization='sqrt(sum direction^2 / (node_count - DBC.size)) / h; native rolling/branch rules', nonnegative=True),
    stopping_tolerance=descriptor('cipc_newton_stopping_metric_tolerance', 'm/s',
        'Consumed NewtonTol for the native stopping variable, not a universal physical tolerance.', nonnegative=True),
    contact_stencil_count=descriptor('cipc_contact_stencil_count', '1',
        'Number of retained native contact stencils; not unique physical contact points or penetration depth.', 'integer', nonnegative=True),
    linear_relative_residual=descriptor('relative_linear_system_residual', '1',
        'A relative linear equation residual would require its equation, norm, denominator and evaluation stage.',
        availability='unsupported', reason='Not exported by this native state port; occasional log lines are not complete per-step evidence.'),
    elastic_energy=descriptor('physical_energy', 'J', 'Physical elastic energy, not the incremental solver objective.',
        availability='unsupported', reason='No trusted per-step elastic-energy readback.'),
    damping_work=descriptor('physical_work', 'J', 'Damping work over an explicitly specified interval.',
        availability='unsupported', reason='No trusted damping-work readback.'),
    contact_work=descriptor('physical_work', 'J', 'Contact work over an explicitly specified interval.',
        availability='unsupported', reason='No trusted contact-work readback.'),
    incremental_objective=descriptor('solver_incremental_objective', 'native_objective_units',
        'Discrete optimization objective; not physical total energy even when printed as Eprev.',
        availability='unsupported', reason='Objective is not captured in the authoritative per-step state stream.')))


class CipcDiagnostics:
    def __init__(self, binding=None):
        self.binding = copy.deepcopy(binding)
        self.previous_time = None
        self.sequence = 0
        self.catalog = copy.deepcopy(CATALOG)
        if (binding or {}).get('identity',{}).get('port_id')=='cipc-upstream-readonly-shell-state-v1':
            source=('Pinned upstream Library/FEM/Shell/IMPLICIT_EULER.h:650-901; '
                'additive CBA_UPSTREAM_OBSERVATION.h, entry/completion hooks and CBA_RUNTIME_SNAPSHOT.h; '
                'see bound port identity/overlay hashes for the exact compiled revision')
            for item in self.catalog.values():item['source']=source

    @staticmethod
    def activity_evidence(sequence,step,trace,terminated=None):
        calls=trace.get('process_integrator_calls')
        if calls is not None and (type(calls) is not int or calls!=sequence):
            raise ValueError('native integration activity counter differs from captured step')
        if step['sequence']!=sequence:
            raise ValueError('native activity snapshot sequence mismatch')
        return dict(source='CIPC native integrator trace and completed-step capture',
            integrator_calls=calls,dt_s=step.get('h') if step['available'] else None,
            nonlinear_iterations=step.get('iterations') if step['available'] else None,
            terminated=terminated)

    def capabilities(self):
        return dict(schema_version='solver-diagnostic-capabilities-v1', adapter=ADAPTER,
            binding=self.binding, binding_status='OWNER_VERIFIED_RUNTIME' if self.binding else 'UNVERIFIED_CALLER_INPUT',
            scope='Dynamic shell solve, optionally with fully stationary tetrahedral obstacles in a separately reviewed witness build. Dynamic volume inputs and static solves are not certified.',
            catalog=self.catalog,
            common_fields=dict(positions='m', time='s', velocities='m/s', masses='kg', forces='N',
                constraints='world target in m plus explicit constrained DOFs'),
            parameter_probes=dict(scope='same loaded mesh, initial reference, supports, gravity and duration; separate diagnostic material/numerical variants',
                controls={'tolerance':'Native Newton stopping setting only, not force-balance accuracy'},
                limitation='Unplanned derived changes, including contact stiffness, reject controlled attribution; no alternative binary or remeshing in this workspace.'),
            limits=['No cross-solver universal residual threshold', 'No total energy balance without elastic energy and external/dissipative work',
                    'No convergence assertion at initial state', 'No scene acceptance from these diagnostics'])

    def snapshot(self, row):
        if row['length_unit'] != 'm' or row['coordinate_space'] != 'world':
            raise ValueError('world meters required')
        snap = row['native_snapshot']
        step = snap['step']
        sequence = validate_snapshot_clock(step, row['time'], self.previous_time, self.sequence)
        nodes = snap['nodes']
        ids = [n['id'] for n in nodes]
        if any(type(i) is not int for i in ids) or sorted(ids) != list(range(len(nodes))):
            raise ValueError('node IDs must be complete and unique')
        nodes = sorted(nodes, key=lambda n: n['id'])
        constraints = []
        for c in snap['constraints']:
            if len(c) != 5 or type(c[1]) not in (int, float) or c[1] != int(c[1]):
                raise ValueError('invalid native constrained vertex')
            constraints.append(dict(vertex=int(c[1]), target=c[2:], dofs=[0, 1, 2]))
        values = {}
        mapping = dict(converged='converged', iterations='iterations', stopping_metric='residual', stopping_tolerance='tolerance')
        for name, item in self.catalog.items():
            if item['availability'] != 'supported':
                continue
            if not step['available']:
                values[name] = measurement(self.catalog, name, status='not_applicable', reason='Initial snapshot: no integrator solve yet.')
            else:
                if name == 'contact_stencil_count':
                    raw = step.get('stencils')
                    if raw is not None and not isinstance(raw, list):
                        raise ValueError('invalid contact stencil inventory')
                    value = len(raw) if raw is not None else None
                else:
                    value = step.get(mapping[name])
                values[name] = measurement(self.catalog, name, value, reason='Field absent from native step capture.' if value is None else None)
        frame = dict(run_id=row['run_id'], sequence=sequence, time=row['time'], length_unit='m', time_unit='s', coordinate_space='world',
            vertex_ids=list(range(len(nodes))), topology_identity=key([row['components'], snap['triangles'], snap['tetrahedra']]),
            positions=[n['position'] for n in nodes], velocities=[n['velocity'] for n in nodes], masses=[n['mass'] for n in nodes],
            forces=[n['body_force'] for n in nodes], constraints=constraints, numerical=values)
        trace=row.get('integration_trace',snap.get('integration_trace',{}))
        frame['integration_activity']=self.activity_evidence(sequence,step,trace,row.get('native_terminated'))
        self.previous_time, self.sequence = row['time'], sequence
        return frame

    def adapt(self, state, raw, job):
        parameters = raw['input']['parameters']
        if parameters.get('static_solve') is True:
            raise ValueError('static solve is outside the dynamic adapter; stopping-metric unit differs')
        snap = raw['snapshot']
        for field, native in (('positions', 'position'), ('velocities', 'velocity'), ('masses', 'mass'), ('forces', 'body_force')):
            if state[field] != [n[native] for n in snap['nodes']]:
                raise ValueError('normalized state differs from native snapshot: '+field)
        if (state['triangles'] != [r[1:] for r in snap['triangles']] or
                state['constraints'] != [dict(vertex=int(r[1]), target=r[2:], dofs=[0, 1, 2]) for r in snap['constraints']] or
                state['sequence'] != snap['step']['sequence'] or raw['trace']['process_integrator_calls'] != state['sequence']):
            raise ValueError('normalized/native topology, constraints or step identity mismatch')
        return self.snapshot(dict(run_id=job, length_unit='m', coordinate_space='world', time=state['time'], native_snapshot=snap,
            integration_trace=raw['trace'],native_terminated=parameters.get('terminate'),
            components=[dict(object_id='native_inventory', vertex_count=len(state['positions']))]))

    @staticmethod
    def parameters(state, raw):
        return raw['input']['parameters']

    @staticmethod
    def probe_contract(state, raw):
        from .contracts.scene_package import digest
        # These fields are checked against the probe's material/contact
        # selection by the registered shell checker; all other controls must
        # match baseline unless an explicit supported numerical change exists.
        physical={'bending','s','kappa_s','mu','offset','dhat2'}
        initial=dict(positions=state['positions'],triangles=state['triangles'],
            velocities=state['velocities'],constraints=state['constraints'],rest_metric=raw['input']['rest_metric'])
        if 'components' in state:
            initial.update(tetrahedra=state['tetrahedra'],volume_material=raw['snapshot']['volume_material'],
                components=[{k:v for k,v in c.items() if k!='material'} for c in state['components']])
        return dict(initial_identity=digest(initial),
            controls={k:v for k,v in raw['input']['parameters'].items() if k not in physical},
            numerical_bounds={'tolerance':[1e-8,1e-3]},dt_bounds=[1e-6,.1])

    @staticmethod
    def decorate(row, flags, previous):
        """Compatibility names remain CIPC-only; generic engine never reads these."""
        mapping = dict(native_converged='converged', native_iterations='iterations', native_direction_rms_per_dt='stopping_metric',
            native_tolerance='stopping_tolerance', native_contact_stencil_count='contact_stencil_count')
        for old, name in mapping.items():
            row[old] = row['numerical'][name]['value']
        for flag in flags:
            if flag['kind'] == 'abrupt_kinetic_collapse':
                flag['previous_contact_stencils'] = previous.get('native_contact_stencil_count') if previous else None
                flag['contact_stencils'] = row['native_contact_stencil_count']
        return row


class CipcMotionScreen(MotionDiagnostics):
    """Compatibility for legacy CIPC snapshots; algorithm shared with all adapters."""
    def __init__(self):
        self.adapter = CipcDiagnostics()
        super().__init__(self.adapter.catalog)

    def consume(self, row):
        previous = self.previous['metrics'] if self.previous else None
        value, flags = super().consume(self.adapter.snapshot(row))
        self.adapter.decorate(value, flags, previous)
        return value, flags
