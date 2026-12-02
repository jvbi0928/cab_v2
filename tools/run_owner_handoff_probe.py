#!/usr/bin/env python3
"""Opt-in real model + isolated slow job; NOT a cloth simulation benchmark."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.agent_workspace import create,Workspace
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_session import configure,Session


def audit(root):
    """Read-only audit of retained receipts, including failed probes."""
    w=Workspace(root);config=load(w.owner/'model_config.json')
    result=load(sorted((w.owner/'tasks').glob('*/result.json'))[-1])
    records=[]
    for p in sorted((w.owner/'turns').glob('*/events.jsonl')):
        records.extend(json.loads(line) for line in p.read_text().splitlines())
    waits=[r for r in records if r.get('event')=='OWNER_WAIT_COMPLETED']
    # Inspect only call names and token metadata, not model reasoning content.
    wrapper_waits=0;rollouts=list((w.owner/'session/sessions').rglob('*.jsonl'))
    for p in rollouts:
        with p.open() as stream:
            for line in stream:
                row=json.loads(line);payload=row.get('payload',{})
                if row.get('type')=='response_item' and payload.get('type') in ('function_call','custom_tool_call'):
                    if payload.get('name') in ('wait','functions.wait'):wrapper_waits+=1
    jobs=[dict(job=p.name,result=load(p/'job_result.json') if (p/'job_result.json').exists() else None) for p in w.jobs()]
    starts={r['call_id']:i for i,r in enumerate(records) if r.get('event')=='OWNER_WAIT_STARTED'}
    intervals=[]
    for i,r in enumerate(records):
        if r.get('event')!='OWNER_WAIT_COMPLETED':continue
        begin=starts.get(r['call_id'])
        intervals.append(dict(paired=begin is not None,
            tokens_before=records[begin]['usage']['total_tokens'] if begin is not None else None,
            tokens_after=r['usage']['total_tokens'],
            no_model_turn_started=begin is not None and not any(x.get('method')=='turn/started' or
                x.get('event')=='OWNER_RESUME_REQUESTED' for x in records[begin+1:i])))
    job_ok=False
    if len(jobs)==1 and jobs[0]['result']:
        job=jobs[0];process=job['result'].get('process',{})
        stdout=w.owner/'jobs'/job['job']/'process/stdout.txt'
        job_ok=(job['result'].get('status')=='COMPLETE' and process.get('returncode')==0 and
            process.get('timed_out') is False and process.get('wall_seconds',0)>=75 and
            stdout.is_file() and 'OWNER_HANDOFF_PROBE_DONE' in stdout.read_text())
    report=dict(scope='real model and isolated sleep job only; not autonomous simulation validation',
        status=result['status'],thread_id=result['thread_id'],usage=result.get('usage'),
        usage_complete=result['usage_complete'],unknown_token_reserve=result['unknown_token_reserve'],
        wrapper_wait_calls=wrapper_waits,owner_waits=waits,
        provider_turn_ids=[i for t in result['turns'] for i in t.get('provider_turn_ids',[])],
        jobs=jobs,handoff_exists=(w.work/'handoff.md').is_file(),model=config['model'],
        same_thread=len({t.get('thread_id') for t in result['turns']})==1,scene_accepted=False)
    report['independent_validation']=dict(single_successful_75s_job=job_ok,
        provider_rollouts_available=bool(rollouts),idle_intervals=intervals)
    report['mechanism_verified']=bool(report['status']=='AGENT_TASK_COMPLETE' and report['usage_complete'] and
        report['same_thread'] and wrapper_waits==0 and rollouts and job_ok and intervals and
        all(x['paired'] and x['no_model_turn_started'] for x in intervals) and report['handoff_exists'])
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--output',type=Path)
    mode.add_argument('--audit-existing',type=Path,help='read-only; never restart a job/model or replace its report')
    args=parser.parse_args()
    if args.audit_existing:
        report=audit(args.audit_existing.absolute())
    else:
        root=args.output.absolute()
        if root.exists():parser.error('fresh output required; never overwrite or restart a probe')
        request=('This is a scheduling mechanism probe, NOT a simulation. In work/ write a small Python '
            'program that records time.monotonic(), sleeps for 75 seconds, and prints the elapsed seconds '
            'and the marker OWNER_HANDOFF_PROBE_DONE. Execute that program exactly ONCE with a 110 second '
            'job limit, then use await_job for the existing job. Do not create unrelated diagnostics. '
            'If the owner hands off a slow tool, follow its pending receipt and end your turn; it will '
            'resume you with the actual result. Once the result arrives, write work/handoff.md stating '
            'the job identity, result and elapsed time. Never claim a simulation or physics pass.')
        w=create(root,request,limits=dict(max_jobs=1,max_job_seconds=110,max_total_job_seconds=110,
                                         max_tool_calls=30,max_work_bytes=1024**2))
        configure(w,max_tokens=250000,max_turns=3,max_seconds=900,tokens_per_turn=250000,
                  token_policy='observed_development')
        immutable_json(root/'implementation.json',{str(p.relative_to(ROOT)):file_digest(p) for p in
            [ROOT/'clothbenchagent/workspace_session.py',ROOT/'clothbenchagent/workspace_tool_handoff.py',Path(__file__).resolve()]})
        Session(root).run_task(seconds=300)
        report=audit(root)
        immutable_json(root/'probe_report.json',report)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report['mechanism_verified'] else 2


if __name__=='__main__':raise SystemExit(main())
