"""Evidence of completed integration, not a motion/convergence requirement.

Native adapters supply counters/metrics with their own semantics. Static-looking
states and zero nonlinear iterations are not automatically solver failures.
"""
import math


class ActivityTracker:
    def __init__(self):
        self.previous = None
        self.count = self.completed = self.missing = self.zero_iterations = 0

    def consume(self, frame, metrics):
        evidence = frame.get('integration_activity')
        row = dict(status='UNAVAILABLE', native_integrator_calls=None,
            time_s=frame['time'], step=frame['sequence'], scene_accepted=False,
            scope='Completed-step evidence; not a live inner-iteration heartbeat or physical verdict')
        if evidence is None:
            self.missing += 1
        else:
            counter = evidence.get('integrator_calls')
            if counter is not None and (type(counter) is not int or counter < 0):
                raise ValueError('invalid native integrator activity counter')
            if counter is None:
                self.missing += 1
            else:
                if self.previous is not None and self.previous['native_integrator_calls'] is not None:
                    if counter <= self.previous['native_integrator_calls']:
                        raise ValueError('native integrator activity did not advance with recorded states')
                row['status'] = 'INITIAL_STATE' if frame['sequence'] == 0 else 'NATIVE_INTEGRATION_RECORDED'
                if frame['sequence'] > 0:self.completed += 1
            row.update(native_integrator_calls=counter, source=evidence['source'],
                native_dt_s=evidence.get('dt_s'), terminated=evidence.get('terminated'),
                numerical_metrics_ref='Same metrics record: numerical (adapter-specific stopping semantics)')
            dt = row['native_dt_s']
            if dt is not None and (type(dt) not in (float, int) or not math.isfinite(dt) or dt <= 0):
                raise ValueError('invalid native activity timestep')
            iteration = evidence.get('nonlinear_iterations')
            if iteration is not None and (type(iteration) is not int or iteration < 0):
                raise ValueError('invalid native activity iteration count')
            row['reported_nonlinear_iterations'] = iteration
            if frame['sequence'] > 0 and iteration == 0:self.zero_iterations += 1
        row['zero_free_displacement'] = (metrics.get('free_max_step_displacement_m') == 0
            if metrics.get('free_max_step_displacement_m') is not None else None)
        self.count += 1; self.previous = row
        return row

    def summary(self):
        status=('COMPLETED_STEP_ACTIVITY_RECORDED' if self.completed else 'INITIAL_STATE_ONLY') if self.count and not self.missing else 'ACTIVITY_EVIDENCE_INCOMPLETE'
        return dict(status=status,
            states=self.count, completed_integrations_observed=self.completed,
            states_without_counter=self.missing, steps_reporting_zero_nonlinear_iterations=self.zero_iterations,
            last_native_integrator_calls=self.previous['native_integrator_calls'] if self.previous else None,
            live_inner_iteration_heartbeat='unavailable', physics_certified=False,
            interpretation='Counter advancement proves recorded native integrations, not continuous CPU use, correct stopping, or correct physics. Zero iterations/displacement are context, not automatic failure.')
