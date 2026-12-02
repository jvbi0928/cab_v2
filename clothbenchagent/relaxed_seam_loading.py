"""Optional solver-neutral, residual-free assistance/release loading advice.

All values come from the author. No native call, asset, damping constant or
acceptance authority is provided. This controller's READY means ready to enter
the owner's existing static window, never physical acceptance.
"""
import copy

if __package__:
    from .seam_loading import SeamLoading, validate, PARAMETERS, OBSERVATIONS
else:
    from seam_loading import SeamLoading, validate, PARAMETERS, OBSERVATIONS


def contract():
    return dict(parameters=dict(PARAMETERS,
        reset_until_step='integer >= 0 and < maximum_steps; 0 explicitly selects natural decay'),
        observation_fields=dict(OBSERVATIONS,velocity_reset_applied='boolean actual control before this completed solve'),
        calls='make(method, parameters); command(); execute native control and one interval; observe(actual pre-next-reset observations).',
        defaults=None,physical_acceptance=False,
        terminal='READY_FOR_STATIC: run the existing independent continuous static window, not another helper window.')


def validate_parameters(parameters):
    if not isinstance(parameters,dict) or set(parameters)!=set(PARAMETERS)|{'reset_until_step'}:
        raise ValueError('complete explicit assisted loading parameters required')
    validate({k:v for k,v in parameters.items() if k!='reset_until_step'})
    end=parameters['reset_until_step']
    if type(end) is not int or not 0<=end<parameters['maximum_steps']:
        raise ValueError('reset allowance must leave a completed unassisted interval')


class RelaxedSeamLoading(SeamLoading):
    def __init__(self,parameters):
        validate_parameters(parameters)
        base={k:v for k,v in parameters.items() if k!='reset_until_step'}
        super().__init__(base)
        self.reset_until_step=parameters['reset_until_step']
        self.assisting=self.reset_until_step>0

    def command(self):
        command=super().command()
        command['reset_velocity']=self.assisting and self.steps+1<=self.reset_until_step
        return command

    def observe(self,m):
        # Validate against the same observation schema before mutating state.
        if not isinstance(m,dict) or set(m)!=set(OBSERVATIONS)|{'velocity_reset_applied'}:
            raise ValueError('complete actual assisted loading observations required')
        command=self.command()
        if type(m['velocity_reset_applied']) is not bool or m['velocity_reset_applied']!=command['reset_velocity']:
            raise ValueError('observed velocity control differs from declared advice')
        basic={k:v for k,v in m.items() if k!='velocity_reset_applied'}
        # A copy checks sequence/types/control bindings; its proposed transitions
        # are discarded. This avoids maintaining a second field validator.
        probe=SeamLoading(self.p)
        probe.steps=self.steps;probe.stiffness=self.stiffness;probe.gravity_fraction=self.gravity_fraction
        probe.observe(basic)
        p=self.p;self.steps+=1;self.time+=m['dt'];reason='hold_controls_while_observing'
        if m['safe'] is not True:
            self.failure='EVIDENCE_UNAVAILABLE' if m['safe'] is None else 'VERIFIED_FAILURE'
            self.phase='failed';reason='retain_completed_prefix'
        else:
            quiet=m['speed_m_s']<=p['quiet_speed_m_s'] and m['displacement_m']<=p['quiet_displacement_m']
            closed=m['seam_gap_m']<=p['closed_gap_m']
            unassisted=not m['velocity_reset_applied']
            progress=1. if self.previous_gap is None else (self.previous_gap-m['seam_gap_m'])/max(self.previous_gap,1e-30)
            self.stalled=self.stalled+1 if quiet and not closed and progress<p['stall_relative_progress'] else 0
            self.quiet_time=self.quiet_time+m['dt'] if quiet and closed and unassisted else 0.
            self.quiet_steps=self.quiet_steps+1 if quiet and closed and unassisted else 0
            settled=self.quiet_steps>=2 and self.quiet_time+1e-12>=p['quiet_duration_s']
            if self.stalled>=p['stall_steps'] and self.stiffness<p['maximum_stiffness']:
                self.stiffness=min(p['maximum_stiffness'],self.stiffness*p['stiffness_factor'])
                self.assisting=self.steps<self.reset_until_step
                self._reset_window();reason='tighten_quiet_stalled_open_seam'
            elif quiet and closed and self.gravity_fraction==1. and unassisted and self.steps>self.reset_until_step:
                # One quiet endpoint then the owner's original static window.
                self.phase='ready';reason='unassisted_full_load_endpoint_ready_for_static'
            elif settled:
                self.gravity_fraction=min(1.,self.gravity_fraction+p['gravity_increment'])
                self.phase='loading';self.assisting=self.steps<self.reset_until_step
                self._reset_window();reason='increase_load_after_unassisted_quiet_closure'
            elif quiet and closed and self.assisting:
                self.assisting=False;self._reset_window();reason='withdraw_assistance_then_observe_free_response'
            if self.steps>=self.reset_until_step:self.assisting=False
            self.previous_gap=m['seam_gap_m']
        if self.phase not in ('ready','failed') and self.steps>=p['maximum_steps']:
            self.phase='failed';self.failure='BUDGET_EXHAUSTED';reason='bounded_initialization_exhausted'
        return dict(step=self.steps,time_s=self.time,
            status=self.failure or ('READY_FOR_STATIC' if self.phase=='ready' else 'PENDING'),
            reason=reason,applied_command=copy.deepcopy(command),
            next_command=None if self.phase in ('ready','failed') else self.command(),
            physics_accepted=False,native_convergence='NOT_ASSESSED',
            scope='Supplied observations only; owner static window and geometry checks remain authoritative.')
