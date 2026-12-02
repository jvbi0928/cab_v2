"""Optional load-before-release advice, with no native calls or physical defaults.

Loading tolerances are NOT final acceptance tolerances. The author binds every
observation/control to the repository. The owner still checks the unassisted
endpoint and its one existing continuous static window independently.
Readiness describes the latest endpoint, not permission to stop the owner.
While the owner continues initialization, hold full load without assistance
and re-evaluate readiness inside the same original step budget.
"""
import copy
import math

if __package__:
    from .seam_loading import SeamLoading, PARAMETERS, OBSERVATIONS, validate
else:
    from seam_loading import SeamLoading, PARAMETERS, OBSERVATIONS, validate

EXTRA = dict(
    reset_until_step='integer >= 0 and < maximum_steps; upper allowance, never a mandatory waiting period',
    loading_interval_s='positive minimum observed safe closed duration between load increments',
    loading_speed_limit_m_s='positive assembly loading bound, >= final quiet speed; not acceptance',
    loading_displacement_limit_m='positive assembly loading bound, >= final quiet displacement; not acceptance',
    maximum_release_trials='positive integer; bounded withdrawal/re-assistance attempts inside original allowance')


def contract():
    return dict(parameters=dict(PARAMETERS, **EXTRA), observation_fields=dict(
        OBSERVATIONS, velocity_reset_applied='boolean actual control before this completed solve'),
        calls='command(); bind native controls; complete one interval; retain state BEFORE next reset; observe(actual). Repeat if the owner continues initialization, including after READY_FOR_STATIC.',
        defaults=None, physical_acceptance=False,
        terminal='READY_FOR_STATIC is revocable current-endpoint advice, not a terminal state or owner acceptance. Continue full-load unassisted observations until the owner changes stage or the original budget ends. Then run the existing owner static window.',
        compatibility='Early release requires initialization-relaxation-plan-v2; v1 intentionally waits past its fixed cutoff.')


def validate_parameters(p):
    if not isinstance(p, dict) or set(p) != set(PARAMETERS) | set(EXTRA):
        raise ValueError('complete explicit coordinated loading parameters required')
    validate({k: p[k] for k in PARAMETERS})
    if type(p['reset_until_step']) is not int or not 0 <= p['reset_until_step'] < p['maximum_steps']:
        raise ValueError('reset allowance must leave an unassisted interval')
    if type(p['maximum_release_trials']) is not int or p['maximum_release_trials'] < 1:
        raise ValueError('positive bounded release trials required')
    for key in ('loading_interval_s', 'loading_speed_limit_m_s', 'loading_displacement_limit_m'):
        if type(p[key]) not in (int, float) or not math.isfinite(p[key]) or p[key] <= 0:
            raise ValueError('positive finite loading bound required: ' + key)
    if (p['loading_speed_limit_m_s'] < p['quiet_speed_m_s'] or
            p['loading_displacement_limit_m'] < p['quiet_displacement_m']):
        raise ValueError('assembly loading bounds cannot be tighter than final quiet bounds')


class CoordinatedSeamLoading:
    def __init__(self, parameters):
        validate_parameters(parameters)
        self.p = copy.deepcopy(parameters)
        self.steps = 0
        self.time = self.loading_time = self.quiet_time = 0.
        self.quiet_steps = self.stalled = self.release_trials = 0
        self.previous_gap = None
        self.stiffness = self.p['initial_stiffness']
        self.gravity_fraction = 0.
        self.assisting = self.p['reset_until_step'] > 0
        self.phase = 'closing'
        self.failure = None
        self.ever_ready = False
        self.owner_wait_intervals = 0

    def command(self):
        if self.phase == 'failed':
            raise ValueError('terminal coordinated loading controller')
        if self.steps >= self.p['maximum_steps']:
            raise ValueError('coordinated initialization budget exhausted')
        if self.phase in ('ready', 'owner_pending'):
            return dict(seam_stiffness=self.stiffness, gravity_fraction=1.,
                        reset_velocity=False, phase=self.phase)
        return dict(seam_stiffness=self.stiffness, gravity_fraction=self.gravity_fraction,
                    reset_velocity=self.assisting and self.steps < self.p['reset_until_step'], phase=self.phase)

    def observe(self, m):
        if not isinstance(m, dict) or set(m) != set(OBSERVATIONS) | {'velocity_reset_applied'}:
            raise ValueError('complete actual coordinated loading observations required')
        was_owner_waiting = self.phase in ('ready', 'owner_pending')
        command = self.command()
        if type(m['velocity_reset_applied']) is not bool or m['velocity_reset_applied'] != command['reset_velocity']:
            raise ValueError('actual velocity control differs from advice')
        # Reuse the structural/consumed-control checks, NOT the old transitions.
        # Validate before mutation, so a malformed observation is recoverable.
        probe = SeamLoading({k: self.p[k] for k in PARAMETERS})
        probe.steps = self.steps
        probe.stiffness = command['seam_stiffness']
        probe.gravity_fraction = command['gravity_fraction']
        probe.observe({k: m[k] for k in OBSERVATIONS})
        self.steps += 1
        self.time += m['dt']
        p = self.p
        quiet = m['speed_m_s'] <= p['quiet_speed_m_s'] and m['displacement_m'] <= p['quiet_displacement_m']
        closed = m['seam_gap_m'] <= p['closed_gap_m']
        full = m['effective_gravity_fraction'] == 1.
        unassisted = not m['velocity_reset_applied']
        reason = 'observe_completed_response'
        condition = ('open_seams' if not closed else 'target_load_not_restored' if not full else
                     'closed_but_unquiet' if not quiet else 'await_unassisted_endpoint' if not unassisted else
                     'current_endpoint_ready')
        if m['safe'] is not True:
            self.phase = 'failed'
            self.failure = 'EVIDENCE_UNAVAILABLE' if m['safe'] is None else 'VERIFIED_FAILURE'
            reason = 'retain_completed_prefix'
        else:
            loadable = closed and m['speed_m_s'] <= p['loading_speed_limit_m_s'] and m['displacement_m'] <= p['loading_displacement_limit_m']
            self.loading_time = self.loading_time + m['dt'] if loadable else 0.
            self.quiet_time = self.quiet_time + m['dt'] if full and closed and quiet else 0.
            self.quiet_steps = self.quiet_steps + 1 if full and closed and quiet else 0
            progress = 1. if self.previous_gap is None else (self.previous_gap - m['seam_gap_m']) / max(self.previous_gap, 1e-30)
            self.stalled = self.stalled + 1 if quiet and not closed and progress < p['stall_relative_progress'] else 0
            if was_owner_waiting:
                # Do not restart assembly or erase counters when the owner
                # needs more intervals (minimum count or independent checks).
                self.assisting = False
                self.gravity_fraction = 1.
                self.owner_wait_intervals += 1
                self.phase = 'ready' if full and closed and quiet and unassisted else 'owner_pending'
                reason = ('owner_pending_current_endpoint_revalidated_ready' if self.phase == 'ready' else
                          'owner_pending_current_endpoint_not_ready:' + condition)
            elif full and closed and quiet and unassisted:
                self.phase = 'ready'
                self.ever_ready = True
                self.assisting = False
                self.gravity_fraction = 1.
                reason = 'unassisted_full_load_endpoint_ready_for_existing_static_window'
            elif self.stalled >= p['stall_steps'] and self.stiffness < p['maximum_stiffness']:
                self.stiffness = min(p['maximum_stiffness'], self.stiffness * p['stiffness_factor'])
                self.loading_time = self.quiet_time = 0.
                self.quiet_steps = self.stalled = 0
                reason = 'tighten_quiet_stalled_open_seam_within_bounds'
            elif not full and self.loading_time + 1e-12 >= p['loading_interval_s']:
                self.gravity_fraction = min(1., self.gravity_fraction + p['gravity_increment'])
                self.loading_time = self.quiet_time = 0.
                self.quiet_steps = 0
                self.phase = 'loading'
                reason = 'restore_load_within_assembly_bounds_not_final_quiet_gate'
            elif full:
                self.phase = 'settling' if self.assisting else 'release'
                if self.assisting and self.quiet_steps >= 2 and self.quiet_time + 1e-12 >= p['quiet_duration_s']:
                    self.assisting = False
                    self.release_trials += 1
                    self.quiet_time = 0.
                    self.quiet_steps = 0
                    self.phase = 'release'
                    reason = 'withdraw_after_full_load_observed_settling'
                elif unassisted and self.steps < p['reset_until_step'] and self.release_trials < p['maximum_release_trials']:
                    self.assisting = True
                    self.quiet_time = 0.
                    self.quiet_steps = 0
                    self.phase = 'settling'
                    reason = 'bounded_reassistance_after_measured_release_response'
                elif not quiet:
                    reason = 'closed_but_unquiet_observe_within_original_budget' if closed else 'reopened_seam_observe_within_original_budget'
            if self.steps >= p['reset_until_step']:
                self.assisting = False
            self.previous_gap = m['seam_gap_m']
        if self.phase not in ('ready', 'failed') and self.steps >= p['maximum_steps']:
            self.phase = 'failed'
            self.failure = 'BUDGET_EXHAUSTED'
            reason = 'bounded_initialization_exhausted:' + condition
        return dict(step=self.steps, time_s=self.time,
                    status=self.failure or ('READY_FOR_STATIC' if self.phase == 'ready' else 'PENDING'),
                    reason=reason, pending_condition=condition, release_trials=self.release_trials,
                    current_endpoint_ready=self.phase == 'ready', ever_ready=self.ever_ready,
                    owner_wait_intervals=self.owner_wait_intervals,
                    applied_command=command,
                    next_command=None if self.phase == 'failed' or self.steps >= p['maximum_steps'] else self.command(),
                    physics_accepted=False, native_convergence='NOT_ASSESSED',
                    scope='Optional advice from supplied observations, not independent native evidence or physical acceptance.')
