"""Solver-neutral initialization planning and observed intervention accounting.

This module neither drives a solver nor selects parameters. A declaration is
not evidence of execution. Observation providers must bind native before/after
states and reject unsupported controls. Existing continuous static validation
is the relaxation test; no second qualification window is added.
"""
import copy
import math

SCHEMA = 'initialization-relaxation-plan-v1'
COORDINATED_SCHEMA = 'initialization-relaxation-plan-v2'
POLICY = 'declared-initialization-relaxation-v1'
STRATEGIES = ('natural_decay', 'native_velocity_reset', 'native_damping')


def _schema(version):
    from .workspace_proposal_contract import obj, text, array, source_schema
    return obj(dict(
        schema_version=dict(enum=[version]),
        strategy=dict(enum=list(STRATEGIES)),
        rationale=text(3000, True),
        native_binding=text(3000, True),
        sources=array(source_schema(), 1, 8),
        withdraw_after_step=dict(type='integer', minimum=0),
        observation_order=dict(enum=['retain_completed_state_before_next_intervention']),
        exit_condition=dict(enum=['full_load_closed_safe_quiet_unassisted_endpoint']),
        validation=dict(enum=['existing_continuous_static_window']),
        failure_action=dict(enum=['retain_prefix_and_use_existing_repair_budget'])),
        description='Explicit initialization dissipation/relaxation plan, not a driver. '
        'Natural decay is an explicit evidence-based choice, not a missing plan. '
        'Native damping needs a provider that verifies its controls and restoration. '
        'Extra interventions end in initialization; target physical damping is retained. '
        'The requested static window is the only final continuous validation window. '
        + ('V2: withdraw_after_step is an upper intervention allowance, not a mandatory waiting period. '
           'Restore target load while assistance is available, then withdraw based on observed state. '
           'Bounded re-assistance is permitted only inside initialization and before the allowance expires. '
           'A genuinely unassisted full-load quiet endpoint may qualify before that deadline.'
           if version == COORDINATED_SCHEMA else 'V1: the endpoint must occur after the fixed withdrawal step.'))


def schema():
    return dict(oneOf=[_schema(SCHEMA), _schema(COORDINATED_SCHEMA)])


def validate(plan, maximum_steps, supported=STRATEGIES):
    from .workspace_proposal_contract import validate_value
    validate_value(plan, schema(), 'adapter_exec', root='document.initialization_plan')
    if type(maximum_steps) is not int or maximum_steps < 1:
        raise ValueError('positive bounded initialization required')
    if plan['strategy'] not in supported:
        raise ValueError('initialization strategy lacks actual control/readback coverage: '+plan['strategy'])
    cutoff = plan['withdraw_after_step']
    if cutoff >= maximum_steps:
        raise ValueError('initialization must leave a completed unassisted interval after withdrawal')
    if (plan['strategy'] == 'natural_decay') != (cutoff == 0):
        raise ValueError('natural decay has no artificial intervention; assisted strategies need a positive bounded withdrawal step')
    return copy.deepcopy(plan)


def verify_sources(workspace, plan):
    from .workspace_decisions import source_reference
    for source in plan['sources']:
        source_reference(workspace, source)


def validate_sewn_binding(plan, configuration):
    """Coverage of the current passive sewn reader, not universal solver APIs."""
    init = configuration['initialization']
    value = validate(plan, init['max_steps'], ('natural_decay', 'native_velocity_reset'))
    if init['velocity_reset_steps'] != value['withdraw_after_step']:
        raise ValueError('initialization plan withdrawal differs from native configuration reset allowance')
    return value


class RelaxationAudit:
    """Account verified interventions; quietness/geometry remain owner checks."""
    def __init__(self, plan, maximum_steps):
        self.plan = validate(plan, maximum_steps)
        self.last = None
        self.interventions = []
        self.completed_intervals = 0

    def consume(self, state):
        if not state['sequence']:
            return
        row = state.get('initialization_intervention')
        if not isinstance(row, dict) or type(row.get('changed_velocity')) is not bool:
            raise ValueError('actual initialization intervention evidence unavailable')
        phase, step = state['phase'], state['phase_step']
        changed = row['changed_velocity']
        if changed:
            if (phase != 'initialization' or self.plan['strategy'] != 'native_velocity_reset'
                    or step > self.plan['withdraw_after_step']):
                raise ValueError('observed intervention outside declared initialization scope')
            for key in ('pre_speed_m_s', 'post_speed_m_s', 'pre_kinetic_energy_j', 'post_kinetic_energy_j'):
                if type(row.get(key)) not in (int, float) or not math.isfinite(row[key]) or row[key] < 0:
                    raise ValueError('finite before/after intervention evidence required')
            if row['post_speed_m_s'] != 0 or row['post_kinetic_energy_j'] != 0:
                raise ValueError('native velocity reset did not restore zero velocity')
            self.interventions.append(dict(sequence=state['sequence'], phase_step=step, **row))
        self.completed_intervals += 1
        self.last = dict(phase=phase, step=step, changed_velocity=changed)

    def released_endpoint(self):
        return bool(self.last and self.last['phase'] == 'initialization'
                    and (self.plan['schema_version'] == COORDINATED_SCHEMA or
                         self.last['step'] > self.plan['withdraw_after_step'])
                    and not self.last['changed_velocity'])

    def summary(self):
        return dict(plan=self.plan, completed_intervals=self.completed_intervals,
                    observed_interventions=list(self.interventions),
                    scope='Caller-boundary state changes, not an unforgeable native call witness. '
                    'A zero-to-zero reset cannot be distinguished from no call; it cannot erase measured motion.',
                    scene_accepted=False)
