"""Solver-independent, evidence-driven garment initialization state machine.

This controls initialization, not the final physical experiment. Adapters must
report pre-relaxation velocities, displacement, effective forces and geometry.
No garment names, frame-specific transitions or solver API calls belong here.
"""
import math


def policy(mode='ramp', target='gravity'):
    """Legacy compatibility only; new callers supply their own full policy."""
    from .initialization_defaults import legacy_policy
    result = legacy_policy(mode, target)
    validate_policy(result)
    return result


def _number(value, lower=0., upper=float('inf')):
    return type(value) in (int, float) and math.isfinite(value) and lower <= value <= upper


def measurement_violations(m, command, step, time_s, p):
    """Explain the existing gate clause by clause, without relaxing it.

    Values come from the supplied measurement. This function does not certify
    its provenance; native owner records remain authoritative. No raw arrays
    or arbitrarily large candidate values are copied into error feedback.
    """
    issues=[]
    def small(v):
        if v is None or type(v) is bool:return v
        if type(v) in (int,float):return v if math.isfinite(v) else str(v)
        if isinstance(v,str):return v[:240]
        if isinstance(v,list) and len(v)<=3 and all(type(x) in (int,float) and math.isfinite(x) for x in v):return v
        return dict(type=type(v).__name__,length=len(v) if isinstance(v,(dict,list)) else None)
    def check(ok,field,actual,expected,unit=None):
        if not ok:issues.append(dict(field=field,actual=small(actual),expected=expected,unit=unit))
    if not isinstance(m,dict):
        check(False,'measurement',m,'object');return issues
    units=dict(seam_max_m='m',cloth_max_speed_m_s='m/s',displacement_max_m='m',
        body_max_error_m='m',maximum_stretch='1',effective_force_error_n='N')
    for key,unit in units.items():check(_number(m.get(key)),key,m.get(key),'finite nonnegative number',unit)
    check(m.get('step')==step,'step',m.get('step'),step)
    check(_number(m.get('time_s')) and abs(m['time_s']-time_s)<1e-9,'time_s',m.get('time_s'),dict(value=time_s,absolute_error_less_than=1e-9),'s')
    native=m.get('native_step');native=native if isinstance(native,dict) else {}
    for key,expected in (('available',True),('sequence',step),('converged',True),('collision_enabled',True),('h',command['dt'])):
        ok=native.get(key) is True if expected is True else native.get(key)==expected
        check(ok,'native_step.'+key,native.get(key),expected,'s' if key=='h' else None)
    for key in ('residual','tolerance'):
        check(_number(native.get(key)),'native_step.'+key,native.get(key),'finite nonnegative number','native adapter-defined')
    if _number(native.get('residual')) and _number(native.get('tolerance')):
        check(native['residual']<=native['tolerance'],'native_step.residual',native['residual'],dict(maximum=native['tolerance']),'native adapter-defined')
    check(m.get('effective_gravity')==command['gravity'],'effective_gravity',m.get('effective_gravity'),command['gravity'],'m/s^2')
    for key,limit in (('effective_force_error_n',1e-12),('maximum_stretch',p['stretch_max']),('body_max_error_m',p['body_error_max_m'])):
        if _number(m.get(key)):check(m[key]<=limit,key,m[key],dict(maximum=limit),units[key])
    geometry=m.get('geometry');geometry=geometry if isinstance(geometry,dict) else {}
    for key in ('body_triangle_intersections','nonadjacent_cloth_intersections'):
        check(type(geometry.get(key)) is int and geometry[key]==0,'geometry.'+key,geometry.get(key),dict(type='integer',value=0),'count')
    return issues


def validate_policy(p):
    expected = {'mode', 'target', 'dt', 'min_dt', 'initial_stiffness', 'maximum_stiffness',
        'stiffness_factor', 'seam_max_m', 'speed_max_m_s', 'displacement_max_m',
        'body_error_max_m', 'stretch_max', 'stable_steps', 'free_window_s',
        'gravity_m_s2', 'gravity_increment', 'motion_spike_m', 'stall_relative_progress'}
    if set(p) != expected or p['mode'] not in ('fixed', 'ramp') or p['target'] not in ('sewn', 'gravity'):
        raise ValueError('unknown initialization policy')
    for key in expected - {'mode', 'target', 'gravity_m_s2'}:
        if not _number(p[key]) or p[key] <= 0:
            raise ValueError('positive finite policy value required: '+key)
    if (not p['min_dt'] <= p['dt'] <= .1 or
            not p['initial_stiffness'] <= p['maximum_stiffness'] <= 1000 or
            p['stiffness_factor'] <= 1 or p['stretch_max'] < 1 or
            type(p['stable_steps']) is not int or p['stable_steps'] < 2 or
            not 0 < p['gravity_increment'] <= 1 or not 0 < p['stall_relative_progress'] < 1 or
            not p['free_window_s'] >= 2*p['dt']):
        raise ValueError('unsafe initialization policy bounds')
    g = p['gravity_m_s2']
    if not isinstance(g, list) or len(g) != 3 or not all(_number(x, -100, 100) for x in g) or not any(g):
        raise ValueError('nonzero finite physical gravity required')


class InitializationController:
    def __init__(self, config):
        validate_policy(config)
        import copy
        self.p = copy.deepcopy(config)
        self.phase = 'closing'
        self.stiffness = config['initial_stiffness']
        self.dt = config['dt']
        self.gravity_fraction = 0.
        self.stable = 0
        self.free_time = 0.
        self.stalled = 0
        self.previous_gap = None
        self.steps = 0
        self.time = 0.
        self.failure = None

    def command(self):
        if self.phase in ('ready', 'failed'):
            raise ValueError('terminal initialization controller')
        return dict(phase=self.phase, dt=self.dt, seam_stiffness=self.stiffness,
            gravity_fraction=self.gravity_fraction,
            gravity=[x*self.gravity_fraction for x in self.p['gravity_m_s2']],
            reset_velocity_after_step=self.phase in ('closing', 'gravity_ramp'))

    def observe(self, m):
        """Consume a completed step BEFORE any deliberate velocity reset."""
        command = self.command()
        self.steps += 1
        self.time += self.dt
        previous_phase = self.phase
        p = self.p
        violations = measurement_violations(m,command,self.steps,self.time,p)
        valid = not violations
        reason = 'continue'
        if not valid:
            # Do not keep simulating after a collision or invalid observation.
            # A future rollback requires a complete, validated native checkpoint.
            self.phase, self.failure, reason = 'failed', 'invalid_or_unsafe_native_state', 'stop_unsafe_state'
        else:
            quiet = m['cloth_max_speed_m_s'] <= p['speed_max_m_s'] and m['displacement_max_m'] <= p['displacement_max_m']
            closed = m['seam_max_m'] <= p['seam_max_m']
            self.stable = self.stable+1 if quiet and closed else 0
            if self.phase in ('free_sewn', 'free_gravity'):
                self.free_time = self.free_time + self.dt if quiet and closed else 0.
            if self.phase == 'closing':
                if self.stable >= p['stable_steps']:
                    self.phase = 'free_sewn'
                    reason = 'verify_without_velocity_reset'
            elif self.phase == 'free_sewn' and self.free_time+1e-12 >= p['free_window_s'] and self.stable >= p['stable_steps']:
                if p['target'] == 'sewn':
                    self.phase = 'ready'
                    reason = 'undamped_sewing_window_passed'
                else:
                    self.phase = 'gravity_ramp'
                    self.gravity_fraction = p['gravity_increment']
                    reason = 'start_physical_gravity_ramp'
            elif self.phase == 'gravity_ramp' and self.stable >= p['stable_steps']:
                if self.gravity_fraction >= 1.:
                    self.phase = 'free_gravity'
                    reason = 'verify_full_gravity_without_reset'
                else:
                    self.gravity_fraction = min(1., self.gravity_fraction+p['gravity_increment'])
                    reason = 'increase_effective_gravity'
                    self.stable = 0
            elif self.phase == 'free_gravity' and self.free_time+1e-12 >= p['free_window_s'] and self.stable >= p['stable_steps']:
                self.phase = 'ready'
                reason = 'undamped_full_gravity_window_passed'
            # Loads can reopen seams in ANY initialization phase. Preserve the
            # current physical gravity and require a NEW undamped window after
            # tightening, rather than waiting forever or relaxing seam tolerance.
            if p['mode'] == 'ramp' and self.phase not in ('ready', 'failed'):
                gap = m['seam_max_m']
                progress = ((self.previous_gap-gap)/max(self.previous_gap, 1e-12)) if self.previous_gap is not None else 1.
                self.stalled = self.stalled+1 if quiet and not closed and progress < p['stall_relative_progress'] else 0
                if self.stalled >= p['stable_steps'] and self.stiffness < p['maximum_stiffness']:
                    self.stiffness = min(p['maximum_stiffness'], self.stiffness*p['stiffness_factor'])
                    self.phase = 'gravity_ramp' if self.gravity_fraction > 0. else 'closing'
                    self.stalled = self.stable = 0
                    self.free_time = 0.
                    reason = 'tighten_stationary_open_seams'
                self.previous_gap = gap
            # Adaptive reduction applies to the NEXT step, not a fabricated retry.
            # Initial collapse is expected; start judging spikes from step 2.
            if self.phase not in ('ready', 'failed') and self.steps > 1 and m['displacement_max_m'] > p['motion_spike_m'] and self.dt > p['min_dt']:
                self.dt = max(p['min_dt'], self.dt*.5)
                reason += '+reduce_next_step'
        if self.phase != previous_phase:
            self.stable = 0
            self.free_time = 0.
            self.stalled = 0
        return dict(step=self.steps, phase_before=previous_phase, phase_after=self.phase, reason=reason,
            applied_command=command, next_command=self.command() if self.phase not in ('ready', 'failed') else None,
            failure=self.failure, violations=violations,
            failure_scope='supplied_measurement_gate; consult retained native evidence, not a unique root-cause diagnosis' if violations else None,
            initialization_ready=self.phase == 'ready', physics_accepted=False)
