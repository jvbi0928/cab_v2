"""Bounded, solver-independent qualification and continuous stability windows.

Transient non-stationarity never changes safety or quietness thresholds. It
invalidates the current validation attempt; all consumed time stays charged.
"""
import math

SCHEMA = 'bounded-stability-window-v1'
CONTINUOUS_SCHEMA = 'continuous-stability-window-v2'


def continuous_window_policy(dt, validation_seconds, extra_seconds=10.):
    """One requested window, with no hidden additional qualification window.

    observe() consumes completed intervals, not endpoint samples. Callers must
    retain the preceding endpoint so five observations mean six actual states.
    """
    for value in (dt, validation_seconds, extra_seconds):
        if type(value) not in (int,float) or not math.isfinite(value) or value<=0:
            raise ValueError('positive finite stability durations required')
    def steps(seconds):
        value=seconds/dt
        if abs(value-round(value))>1e-9:raise ValueError('stability durations must contain whole native steps')
        return int(round(value))
    result=dict(schema_version=CONTINUOUS_SCHEMA,dt=dt,validation_steps=steps(validation_seconds),
        qualification_steps=0,maximum_steps=steps(validation_seconds)+steps(extra_seconds))
    validate_window(result)
    return result


def window_policy(dt, validation_steps, qualification_seconds=.2, extra_seconds=10.):
    for value in (dt, qualification_seconds, extra_seconds):
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError('positive finite stability durations required')
    def steps(seconds):
        value = seconds / dt
        if abs(value-round(value)) > 1e-9:
            raise ValueError('stability durations must contain whole native steps')
        return int(round(value))
    result = dict(schema_version=SCHEMA, dt=dt, validation_steps=validation_steps,
                  qualification_steps=steps(qualification_seconds),
                  maximum_steps=validation_steps+steps(extra_seconds))
    validate_window(result)
    return result


def validate_window(config):
    if (set(config) != {'schema_version','dt','validation_steps','qualification_steps','maximum_steps'}
            or config['schema_version'] not in (SCHEMA,CONTINUOUS_SCHEMA)):
        raise ValueError('unknown stability window contract')
    dt = config['dt']
    if type(dt) not in (int,float) or not math.isfinite(dt) or not 0 < dt <= .1:
        raise ValueError('bounded finite stability timestep required')
    continuous=config['schema_version']==CONTINUOUS_SCHEMA
    for name in ('validation_steps','qualification_steps','maximum_steps'):
        if continuous and name=='qualification_steps':
            if type(config[name]) is not int or config[name]!=0:raise ValueError('continuous window has no additional qualification')
            continue
        if type(config[name]) is not int or config[name] < 1:
            raise ValueError('positive integer stability step counts required')
    if ((not continuous and config['qualification_steps'] < 2) or
            config['maximum_steps'] < config['validation_steps']+config['qualification_steps'] or
            config['maximum_steps']*dt > 30.):
        raise ValueError('invalid or excessive stability waiting budget')


class StabilityWindow:
    def __init__(self, config):
        validate_window(config)
        self.config = dict(config)
        self.phase = 'static_validation' if config['schema_version']==CONTINUOUS_SCHEMA else 'settling'
        self.steps = self.qualification_run = self.validation_run = 0
        self.attempts = self.rejected_windows = 0
        self.accepted_window = None
        self.failure = None

    def summary(self):
        return dict(phase=self.phase,steps=self.steps,
                    qualification_run=self.qualification_run,validation_run=self.validation_run,
                    attempts=self.attempts,rejected_windows=self.rejected_windows,
                    accepted_window=list(self.accepted_window) if self.accepted_window else None,failure=self.failure,
                    ready=self.phase == 'ready',maximum_steps=self.config['maximum_steps'],
                    required_validation_steps=self.config['validation_steps'])

    def observe(self, quiet, safe):
        if type(quiet) is not bool or type(safe) is not bool:
            raise ValueError('explicit boolean stability and safety evidence required')
        if self.phase in ('ready','failed'):
            raise ValueError('terminal stability window')
        before = self.phase
        self.steps += 1
        reason = 'continue'
        if not safe:
            self.phase = 'failed'
            self.failure = reason = 'unsafe_observation'
        elif self.config['schema_version']==CONTINUOUS_SCHEMA:
            if quiet:
                if not self.validation_run:self.attempts+=1
                self.validation_run+=1
                if self.validation_run==self.config['validation_steps']:
                    self.phase='ready'
                    self.accepted_window=[self.steps-self.validation_run+1,self.steps]
                    reason='continuous_window_passed'
            else:
                if self.validation_run:self.rejected_windows+=1
                self.validation_run=0
                reason='invalidate_window_and_settle'
        elif self.phase == 'settling':
            self.qualification_run = self.qualification_run+1 if quiet else 0
            if self.qualification_run >= self.config['qualification_steps']:
                self.phase = 'static_validation'
                self.validation_run = 0
                self.attempts += 1
                reason = 'begin_new_validation_window'
        elif not quiet:
            self.phase = 'settling'
            self.validation_run = self.qualification_run = 0
            self.rejected_windows += 1
            reason = 'invalidate_window_and_settle'
        else:
            self.validation_run += 1
            if self.validation_run == self.config['validation_steps']:
                self.phase = 'ready'
                self.accepted_window = [self.steps-self.validation_run+1,self.steps]
                reason = 'continuous_window_passed'
        if self.phase not in ('ready','failed') and self.steps >= self.config['maximum_steps']:
            self.phase = 'failed'
            self.failure = reason = 'stability_wait_budget_exhausted'
        return dict(phase_before=before,reason=reason,quiet=quiet,safe=safe,**self.summary())
