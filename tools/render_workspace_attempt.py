"""Render one explicitly selected completed attempt, never promote a failed campaign.

Unlike the normal latest-target delivery, this owner-only diagnostic view may
show an earlier complete attempt after a later repair failed. Both statuses and
identities are retained in the manifest and visible notice. No result is edited.
"""
import argparse
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.agent_workspace import Workspace
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.native_workspace import observations
from tools.deliver_natural_scene import delivery_path,render_frames,verify_delivery
from tools.render_native_target import frames


def attempt_source(root,job):
    root=Path(root).resolve()
    if not isinstance(job,str) or not re.fullmatch(r'job_[0-9]{4,}',job):raise ValueError('explicit known job required')
    w=Workspace(root/'workspace')
    w.verify()
    if w.running():raise ValueError('settle active jobs before diagnostic delivery')
    overall=load(root/'result.json');actual=load(w.owner/'scene_result.json');req=load(root/'requirements.json')
    if (file_digest(w.owner/'scene_result.json')!=overall['workspace_result_sha256'] or
            actual['requirements_digest']!=digest(req) or actual['status']!=overall['status']):
        raise ValueError('overall result/requirements binding changed')
    check_path=w.owner/'scene_checks'/job/'scene_check.json'
    check=load(check_path)
    if check.get('status')!='TARGET_BINDING_VERIFIED' or check.get('requirements_digest')!=digest(req):
        raise ValueError('this attempt lacks complete independent target binding verification')
    for _ in observations(w,job):pass
    jobs=[p for p in w.jobs() if load(p/'spec.json').get('kind')=='native']
    latest=jobs[-1]
    latest_status=load(latest/'job_result.json')['status']
    native=w.owner/'jobs'/job/'native'
    paths=[root/'result.json',root/'requirements.json',w.owner/'authority.json',w.owner/'frozen_implementation.zip',
        w.owner/'scene_result.json',check_path,native/'stream_manifest.json',w.owner/'jobs'/job/'job_result.json',
        w.owner/'jobs'/job/'candidate_sources.zip',latest/'job_result.json',Path(__file__)]
    info=dict(raw_path=str(native/'states.jsonl'),raw_sha256=file_digest(native/'states.jsonl'),
        steps=req['steps'],dt=req['dt'],duration=req['duration'],object_id='cloth',mode=req['mode'],run_id=job,
        status='COMPLETED_ATTEMPT_PLAYBACK_NOT_CAMPAIGN_SUCCESS',scene_accepted=False,
        campaign_status=actual['status'],diagnostic_status=check.get('diagnostic_status','INSUFFICIENT_EVIDENCE'),
        latest_native_job=latest.name,latest_native_job_status=latest_status,
        shown_attempt_is_latest=(latest.name==job),external_candidate_edits=actual.get('external_candidate_edits'),
        bindings={str(p):file_digest(p) for p in paths})
    return info


def render(root,job,name):
    root=Path(root).resolve();out=delivery_path(root,name)
    info=attempt_source(root,job)
    notice=('明确选取的完整作业 '+job+'；诊断 '+info['diagnostic_status']+'。整体实验 '+info['campaign_status']+
        '；最后原生作业 '+info['latest_native_job']+' 为 '+info['latest_native_job_status']+
        '。本回放不是后续修复成功，也不授予物理合格；原始异常帧全部保留。')
    render_frames(info,out,{'cloth':dict(shape='rectangle',mode=info['mode'])},frames,root.name+' / '+job,notice)
    verified=verify_delivery(root,name)
    report=dict(status='DELIVERED_COMPLETED_ATTEMPT_NOT_CAMPAIGN_SUCCESS',job=job,scene_accepted=False,
        campaign_status=info['campaign_status'],latest_native_job=info['latest_native_job'],
        latest_native_job_status=info['latest_native_job_status'],frames=verified['native_frames'],
        manifest_sha256=file_digest(out/'manifest.json'))
    immutable_json(root/(name+'_result.json'),report)
    return report


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--job',required=True)
    p.add_argument('--output-name',required=True)
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None)
    print(render(a.root,a.job,a.output_name),flush=True)
