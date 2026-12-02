"""Versioned control bounds for the sewn observation mapping; no driver.

v1 verifies the historical declared linear ramps. v2 permits Agent-authored
feedback inside explicit bounds. Both retain actual force/state verification.
"""
import math

VERSIONS=('cipc-sewn-prescribed-v1','cipc-sewn-prescribed-v2')


def feedback(configuration):
    return configuration.get('configuration_version')=='cipc-sewn-prescribed-v2'


def validate_feedback(configuration):
    sewing=configuration['sewing'];init=configuration['initialization']
    if set(sewing)!={'loaded_state_stiffness_n_per_m','stiffness_bounds_n_per_m'}:
        raise ValueError('feedback sewing declares initial value and bounds, not a fixed ramp')
    if set(init)!={'min_steps','max_steps','velocity_reset_steps'}:
        raise ValueError('feedback initialization declares step bounds and explicit reset allowance')
    bounds=sewing['stiffness_bounds_n_per_m']
    if not isinstance(bounds,list) or len(bounds)!=2:raise ValueError('two stiffness bounds required')
    values=bounds+[sewing['loaded_state_stiffness_n_per_m']]
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in values):
        raise ValueError('positive finite stiffness bounds and initial value required')
    if not bounds[0]<=values[2]<=bounds[1]:raise ValueError('initial stiffness outside declared bounds')
    if any(type(init[k]) is not int for k in init) or not 1<=init['min_steps']<=init['max_steps']:
        raise ValueError('bounded initialization intervals required')
    if not 0<=init['velocity_reset_steps']<=init['max_steps']:raise ValueError('bounded reset allowance required')
    return bounds


def stiffness_in_bounds(configuration,value):
    bounds=validate_feedback(configuration)
    return type(value) in (int,float) and math.isfinite(value) and bounds[0]<=value<=bounds[1]
