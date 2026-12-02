"""Owner-controlled bounded stages, independent of solver and scene names.

The adapter receives commands, never permission to choose acceptance or to
skip an interval. A condition can only come from an owner observation provider.
This module is scheduling infrastructure, not a physics checker.
"""
import copy
import math

from .contracts import strict_io

SCHEMA = 'bounded-adapter-schedule-v1'
MAX_STEPS = 2000
OUTCOMES = ('READY','PENDING','VERIFIED_FAILURE','EVIDENCE_UNAVAILABLE')


class StageTerminated(ValueError):
    """An owner-observed terminal condition, not a native process crash."""


def outcome(status, reason, evidence=None):
    if status not in OUTCOMES or not isinstance(reason,str) or not 1<=len(reason)<=1000:
        raise ValueError('bounded explicit owner stage outcome required')
    if evidence is not None and not isinstance(evidence,dict):raise ValueError('stage evidence must be bounded metadata')
    row=dict(status=status,reason=reason,evidence=evidence or {})
    strict_io.validate_data(row)
    if len(strict_io.canonical(row))>16384:raise ValueError('stage outcome exceeds metadata grant')
    return row


def schema():
    from .workspace_proposal_contract import obj, array
    return obj(dict(schema_version=dict(enum=[SCHEMA]), stages=array(obj(dict(
        id=dict(type='string',pattern='^[a-z][a-z0-9_.-]{0,99}$'),
        dt=dict(type='number',minimum=0,exclusiveMinimum=True),
        min_steps=dict(type='integer',minimum=1,maximum=MAX_STEPS),
        max_steps=dict(type='integer',minimum=1,maximum=MAX_STEPS),
        completion=dict(enum=['count','verified_condition']))),1,16)),
        description='Ordered bounded stages; count has min_steps=max_steps. A verified_condition requires an independent owner checker, not candidate diagnostics. Total maximum is 2000 intervals.')


def validate(value, allow_conditions=True):
    from .repository_adapter_protocol import identifier
    strict_io.validate_data(value)
    strict_io.exact_fields(value, {'schema_version','stages'})
    if value['schema_version']!=SCHEMA:raise ValueError('unknown bounded schedule version')
    stages=value['stages']
    if not isinstance(stages,list) or not 1<=len(stages)<=16:raise ValueError('1..16 bounded stages required')
    seen=set();total=0
    for stage in stages:
        strict_io.exact_fields(stage, {'id','dt','min_steps','max_steps','completion'})
        identifier(stage['id'])
        if stage['id'] in seen:raise ValueError('duplicate stage identity')
        seen.add(stage['id'])
        if type(stage['dt']) not in (float,int) or not math.isfinite(stage['dt']) or stage['dt']<=0:
            raise ValueError('positive finite stage interval required')
        lo,hi=stage['min_steps'],stage['max_steps']
        if type(lo) is not int or type(hi) is not int or not 1<=lo<=hi<=MAX_STEPS:
            raise ValueError('bounded integer stage counts required')
        mode=stage['completion']
        if mode not in ('count','verified_condition'):raise ValueError('unknown stage completion mode')
        if mode=='count' and lo!=hi:raise ValueError('count stage requires equal minimum and maximum')
        if mode=='verified_condition' and not allow_conditions:
            raise ValueError('conditional stages require an independent owner observation provider; use bounded count stages for adapter probes')
        total+=hi
    if total>MAX_STEPS:raise ValueError('total stage interval limit exceeded')
    return value


def maximum_steps(value):
    return sum(s['max_steps'] for s in value['schedule']['stages']) if 'schedule' in value else len(value['step_sizes'])


def coverage(value, state_count, completed):
    """Do not invent an exact state count before a conditional stage has ended."""
    if 'schedule' not in value:return dict(expected_states=len(value['step_sizes'])+1)
    return dict(expected_states=state_count if completed else None,
        minimum_states=1+sum(s['min_steps'] for s in value['schedule']['stages']),
        maximum_states=1+maximum_steps(value),schedule_kind=SCHEMA)


class Schedule:
    def __init__(self, value, terminal_on_exhaustion=True):
        self.value=copy.deepcopy(validate(value))
        self.terminal_on_exhaustion=terminal_on_exhaustion
        self.started=False;self.closed=False;self.failed=False
        self.stage_index=0;self.stage_steps=0;self.total_steps=0;self.time=0.
        self.completed=[]
        self.terminal_outcome=None

    def command(self):
        if self.failed or self.closed:raise ValueError('schedule is terminal')
        if not self.started:return dict(op='initialize',arguments={})
        if self.stage_index==len(self.value['stages']):return dict(op='close',arguments={})
        stage=self.value['stages'][self.stage_index]
        return dict(op='advance',arguments=dict(dt=float(stage['dt']),stage=stage['id'],stage_step=self.stage_steps+1))

    def observe(self, command, ready=None):
        if command!=self.command():raise ValueError('command skipped, repeated or changed a bounded interval')
        op=command['op']
        decision=None
        if isinstance(ready,dict):
            strict_io.exact_fields(ready,{'status','reason','evidence'})
            decision=outcome(**ready)
            ready=decision['status']=='READY'
        if op=='initialize':
            if ready is not None and decision is None:raise ValueError('initial export is not a completed interval')
            self.started=True
            self._terminal(decision)
            return
        if op=='close':
            if ready is not None:raise ValueError('close is not an interval')
            self.closed=True;return
        stage=self.value['stages'][self.stage_index]
        conditional=stage['completion']=='verified_condition'
        if conditional and type(ready) is not bool:raise ValueError('independent stage readiness must be an explicit boolean')
        if not conditional and ready is not None:raise ValueError('count stages do not consume a readiness claim')
        self.stage_steps+=1;self.total_steps+=1;self.time+=float(stage['dt'])
        self._terminal(decision)
        done=self.stage_steps>=stage['min_steps'] and (ready if conditional else True)
        if done:
            self.completed.append(dict(id=stage['id'],steps=self.stage_steps,end_time=self.time))
            self.stage_index+=1;self.stage_steps=0
        elif self.stage_steps>=stage['max_steps']:
            if self.terminal_on_exhaustion:
                # PENDING is an explicit owner observation, not a candidate
                # concern. Failure to satisfy it within the declared bound is
                # a completion failure, NOT proof of numerical instability.
                # A legacy boolean supplies no evidence classification.
                self._terminal(outcome(
                    'VERIFIED_FAILURE' if decision is not None else 'EVIDENCE_UNAVAILABLE',
                    'Bounded stage exhausted without independent readiness: '+stage['id'],
                    dict(condition_outcome=decision,max_steps=stage['max_steps'],
                        scope='Declared bounded completion only; no inference of physical instability.')))
            self.failed=True
            raise ValueError('bounded stage exhausted without independent readiness: '+stage['id'])

    def _terminal(self,decision):
        if decision is not None and decision['status'] in ('VERIFIED_FAILURE','EVIDENCE_UNAVAILABLE'):
            self.failed=True
            self.terminal_outcome=dict(decision,stage=self.value['stages'][self.stage_index]['id'],
                stage_step=self.stage_steps,completed_intervals=self.total_steps,time_s=self.time)
            raise StageTerminated(decision['status']+': '+decision['reason'])

    def receipt(self):
        result=dict(schema_version=SCHEMA,schedule=self.value,started=self.started,closed=self.closed,
            failed=self.failed,completed_stages=copy.deepcopy(self.completed),
            stage_index=self.stage_index,stage_steps=self.stage_steps,total_steps=self.total_steps,
            time=self.time,all_stages_completed=self.stage_index==len(self.value['stages']))
        if self.terminal_outcome is not None:result['terminal_outcome']=copy.deepcopy(self.terminal_outcome)
        return result


def stage_ready(schedule, command, inspector, legacy=False):
    """Only the owner-selected provider can authorize a conditional transition."""
    if command['op'] not in ('initialize','advance'):return None
    stage=schedule.value['stages'][schedule.stage_index]
    if stage['completion']=='count':return None
    decision=getattr(inspector,'stage_outcome',None)
    if callable(decision) and not legacy:
        return decision(stage['id'],command['arguments'].get('stage_step',0))
    if command['op']=='initialize':return None
    if inspector is None or not callable(getattr(inspector,'stage_ready',None)):
        raise ValueError('independent stage checker unavailable')
    return inspector.stage_ready(stage['id'],command['arguments']['stage_step'])
