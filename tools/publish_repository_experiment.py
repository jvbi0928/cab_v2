"""Publish factual experiment delivery links/accounting, never qualification."""
import argparse
import json
from pathlib import Path
import shutil
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.agent_workspace import Workspace
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_revision import accounting
from tools.deliver_natural_scene import verify_playback


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',required=True,type=Path)
    p.add_argument('--review',required=True,type=Path)
    a=p.parse_args();w=Workspace(a.workspace.resolve());w.verify()
    if not w.authority.get('experiment_authorization') or w.running():raise ValueError('settled authorized experiment required')
    cost=accounting(w.root);config=load(w.owner/'model_config.json');state=load(w.owner/'session_state.json')
    if not state.get('complete'):raise ValueError('model handoff has not completed')
    manifest=verify_playback(w.root/'delivery')
    review=load(a.review/'inspection.json');source=load(a.review/'frames.json')
    if file_digest(a.review/'frames.json')!=manifest['source']['raw_sha256']:raise ValueError('reviewed display source mismatch')
    if review['frames']!=manifest['native_frames'] or review['scene_accepted'] is not False:raise ValueError('review scope mismatch')
    if (w.root/'result.json').exists() or (w.root/'request.json').exists():raise ValueError('do not overwrite an earlier publication')
    folder=w.root/'owner_review';folder.mkdir()
    for name in ('inspection.json','frames.json'):
        shutil.copyfile(str(a.review/name),str(folder/name))
    inherited=config.get('inherited_accounting',{}).get('usage',{})
    new_usage={k:state['usage'][k]-inherited.get(k,0) for k in ('input_tokens','output_tokens','cached_input_tokens','total_tokens')}
    failures=[]
    for d in sorted((w.owner/'tools').iterdir()):
        r=load(d/'result.json')
        if not r.get('success'):
            req=load(d/'request.json')['arguments']
            failures.append(dict(operation=req['op'],receipt=str(d/'result.json')))
    jobs=[]
    for d in w.jobs():
        r=load(d/'job_result.json');spec=load(d/'spec.json')
        jobs.append(dict(job=d.name,kind=spec['kind'],status=r['status'],process=r.get('process'),charged_seconds=r['charged_seconds']))
    immutable_json(w.root/'request.json',dict(original_text=w.authority['request'],experiment_authorization=w.authority['experiment_authorization']))
    result=dict(status='EXPERIMENT_COMPLETED_AND_DELIVERED_NOT_FORMAL_ACCEPTANCE',scene_accepted=False,
        native_frames=manifest['native_frames'],physical_duration_s=manifest['physical_duration_s'],
        video_duration_s=manifest['video_duration_s'],video_last_frame_hold_is_not_simulated_time=True,
        native_iterations=review['native_iterations'],fixed_max_drift_m=review['fixed_max_drift_m'],
        original_adapter_qualification_difference='DEFERRED_BY_USER_NOT_RESOLVED',
        public_natural_language_pipeline='NOT_USED; explicit internal-agent repository experiment entry',
        short_gate='Driver self-check/freeze and same-process continuation, NOT independent owner short admission',
        externally_authored_parts=['experimental workspace permission and source/tool access','independent read-only review','generic render and publication'],
        internally_authored_parts=['fresh asset component requests','source-based material choices','new scene configuration and driver','native execution and post-run geometry analysis'],
        reused_parts=['official solver environment','previous internal adapter bytes and source-bound notes'],
        usage_this_experiment=new_usage,usage_scope='Observed input/output counters; cached input INCLUDED. Excludes outer maintenance conversation; unknown inherited tails retained.',
        cumulative_usage=state['usage'],unknown_token_reserve=cost['unknown_token_reserve'],
        unpriced_token_tail_turns=cost.get('unpriced_token_tail_turns',0),tool_refusals=failures,jobs=jobs,
        delivery=dict(html='delivery/index.html',video='delivery/original.mp4',manifest='delivery/manifest.json'),
        inspection='owner_review/inspection.json',model_handoff='work/handoff.md',
        artifact_sha256={name:file_digest(w.root/name) for name in ('delivery/manifest.json','owner_review/inspection.json','work/handoff.md')})
    immutable_json(w.root/'result.json',result)
    print(json.dumps({k:result[k] for k in ('status','native_frames','physical_duration_s','usage_this_experiment')},ensure_ascii=False))


if __name__=='__main__':main()
