"""Source-linked execution clocks, separate from immutable physical duration.

An unspecified step is an Agent decision, not an extraction default. The same
resolver feeds tool help, prefix admission, execution and display checks.
"""
import math


def schedule(duration, dt, output_interval):
    for value in (duration, dt, output_interval):
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError('positive finite duration, dt and output interval required')
    count = round(duration / dt)
    if output_interval != dt or not 1 <= count <= 400 or abs(count * dt - duration) > 1e-10:
        raise ValueError('exact 1..400 integration steps and one output per step required')
    return dict(dt=dt, output_interval=output_interval, steps=count, duration=duration)


def requirements(plan, policy):
    explicit = plan.get('requested_execution', {})
    if not policy.get('agent_clock_selection'):
        dt = explicit.get('dt', policy['dt'])
        return schedule(plan['duration'], dt, explicit.get('output_interval', dt))
    contract = dict(version='source-selected-clock-v1', duration=plan['duration'],
                    user_values=explicit, maximum_steps=400, output='every_integrator_step')
    if 'dt' in explicit:
        return dict(schedule(plan['duration'], explicit['dt'], explicit.get('output_interval', explicit['dt'])),
                    clock_contract=contract)
    return dict(dt=None, output_interval=explicit.get('output_interval'), steps=None,
                duration=plan['duration'], clock_contract=contract)


def validate_choice(workspace, value, contract):
    from .contracts.strict_io import exact_fields
    from .workspace_decisions import bounded_text, source_reference
    exact_fields(value, {'dt', 'output_interval', 'sources', 'rationale'})
    bounded_text(value['rationale'], 'clock selection rationale')
    if not isinstance(value['sources'], list) or not 1 <= len(value['sources']) <= 6:
        raise ValueError('clock needs actual repository source references')
    for source in value['sources']:
        source_reference(workspace, source)
    for name, wanted in contract['user_values'].items():
        if value[name] != wanted:
            raise ValueError('explicit user clock changed: ' + name)
    return dict(value, **schedule(contract['duration'], value['dt'], value['output_interval']))


def selected_requirements(workspace, req):
    """Resolve current pre-freeze help/plan; jobs retain their own exact choice."""
    if not req.get('clock_contract'):
        return req
    from .workspace_decisions import selected_choice, effective_requirements
    return effective_requirements(workspace, req, dict(engineering_choice=selected_choice(workspace)))
