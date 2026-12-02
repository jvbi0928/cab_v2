"""Optional observation-driven loading advice; no solver or acceptance calls.

No garment type, body, native parameter default, velocity reset or residual
surrogate is encoded here. The caller binds actual observations and controls.
Owner checks, not this helper, authorize stage transitions and physical success.
"""
import copy
import math

PARAMETERS=dict(initial_stiffness='positive native coefficient',maximum_stiffness='positive native coefficient, >= initial',
    stiffness_factor='dimensionless, > 1',gravity_increment='fraction in (0,1]',closed_gap_m='positive metres',
    quiet_speed_m_s='positive metres/second',quiet_displacement_m='positive metres',quiet_duration_s='positive seconds',
    stall_steps='integer >= 2',stall_relative_progress='fraction in (0,1)',maximum_steps='integer >= 2')
OBSERVATIONS=dict(sequence='integer, previous sequence + 1',dt='positive actual completed interval in seconds',
    seam_gap_m='nonnegative metres',speed_m_s='nonnegative pre-reset metres/second',displacement_m='nonnegative metres',
    effective_stiffness='actual consumed native coefficient',effective_gravity_fraction='actual consumed fraction',
    safe='true: measured required conditions passed; false: verified violation; null: required evidence unavailable')


def contract():
    return dict(parameters=dict(PARAMETERS),observation_fields=dict(OBSERVATIONS),
        calls='make(method, parameters); command(); observe(observation) after one actual completed interval; repeat until terminal.',
        defaults=None,physical_acceptance=False)


def validate(p):
    fields=set(PARAMETERS)
    if not isinstance(p,dict) or set(p)!=fields:raise ValueError('complete explicit seam loading parameters required')
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in p.values()):
        raise ValueError('positive finite seam loading parameters required')
    if (p['initial_stiffness']>p['maximum_stiffness'] or p['stiffness_factor']<=1 or
            p['gravity_increment']>1 or p['stall_relative_progress']>=1 or
            any(type(p[k]) is not int or p[k]<2 for k in ('stall_steps','maximum_steps'))):
        raise ValueError('invalid seam loading bounds')


class SeamLoading:
    def __init__(self,parameters):
        validate(parameters);self.p=copy.deepcopy(parameters)
        self.phase='closing';self.steps=0;self.time=0.;self.quiet_time=0.;self.quiet_steps=0
        self.stalled=0;self.previous_gap=None;self.failure=None
        self.stiffness=self.p['initial_stiffness'];self.gravity_fraction=0.

    def command(self):
        if self.phase in ('ready','failed'):raise ValueError('terminal seam loading controller')
        return dict(seam_stiffness=self.stiffness,gravity_fraction=self.gravity_fraction,
            reset_velocity=False,phase=self.phase)

    def observe(self,m):
        expected=set(OBSERVATIONS)
        if not isinstance(m,dict) or set(m)!=expected:raise ValueError('complete actual loading observations required')
        command=self.command()
        if type(m['sequence']) is not int or m['sequence']!=self.steps+1:raise ValueError('noncontiguous loading observation')
        for key in expected-{'safe','sequence'}:
            if type(m[key]) not in (float,int) or not math.isfinite(m[key]) or m[key]<0:
                raise ValueError('invalid loading observation: '+key)
        if m['dt']<=0:raise ValueError('positive actual completed interval required')
        if m['safe'] is not None and type(m['safe']) is not bool:raise ValueError('explicit safety observation or unknown required')
        if (m['effective_stiffness']!=command['seam_stiffness'] or
                m['effective_gravity_fraction']!=command['gravity_fraction']):
            raise ValueError('observed controls differ from advice; rebind or author a different controller')
        self.steps+=1;self.time+=m['dt'];p=self.p;reason='hold_controls_while_observing'
        if m['safe'] is not True:
            self.failure='EVIDENCE_UNAVAILABLE' if m['safe'] is None else 'VERIFIED_FAILURE'
            self.phase='failed';reason='retain_completed_prefix'
        else:
            quiet=m['speed_m_s']<=p['quiet_speed_m_s'] and m['displacement_m']<=p['quiet_displacement_m']
            closed=m['seam_gap_m']<=p['closed_gap_m']
            self.quiet_time=self.quiet_time+m['dt'] if quiet and closed else 0.
            self.quiet_steps=self.quiet_steps+1 if quiet and closed else 0
            # Time and at least two completed intervals: no reset velocity can
            # manufacture a quiet window, and one export cannot prove stability.
            settled=self.quiet_steps>=2 and self.quiet_time+1e-12>=p['quiet_duration_s']
            progress=1. if self.previous_gap is None else (self.previous_gap-m['seam_gap_m'])/max(self.previous_gap,1e-30)
            self.stalled=self.stalled+1 if quiet and not closed and progress<p['stall_relative_progress'] else 0
            if self.stalled>=p['stall_steps'] and self.stiffness<p['maximum_stiffness']:
                self.stiffness=min(p['maximum_stiffness'],self.stiffness*p['stiffness_factor'])
                reason='tighten_quiet_stalled_open_seam';self._reset_window()
            elif settled:
                if self.gravity_fraction<1.:
                    self.gravity_fraction=min(1.,self.gravity_fraction+p['gravity_increment'])
                    self.phase='loading';reason='increase_load_after_observed_quiet_closure';self._reset_window()
                else:
                    self.phase='ready';reason='full_load_quiet_closure_observed'
            self.previous_gap=m['seam_gap_m']
        if self.phase not in ('ready','failed') and self.steps>=p['maximum_steps']:
            self.phase='failed';self.failure='BUDGET_EXHAUSTED';reason='bounded_initialization_exhausted'
        return dict(step=self.steps,time_s=self.time,status=self.failure or ('READY' if self.phase=='ready' else 'PENDING'),
            reason=reason,applied_command=command,next_command=None if self.phase in ('ready','failed') else self.command(),
            physics_accepted=False,native_convergence='NOT_ASSESSED',
            scope='Advice from supplied observations only; independent native checks remain authoritative.')

    def _reset_window(self):
        self.quiet_time=0.;self.quiet_steps=0;self.stalled=0
