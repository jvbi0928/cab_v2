"""Render every retained authoritative frame; does not grant scene acceptance."""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.agent_workspace import Workspace
from clothbenchagent.repository_execution import observations,stream_root
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest,digest,immutable_json
from tools.deliver_natural_scene import render_frames,verify_delivery,verify_playback
from tools.render_native_target import frames as single_frames


def frames(info):
    if not info.get('objects'):
        yield from single_frames(info);return
    from clothbenchagent.native_target_observation import lines
    from clothbenchagent.workspace_objects import frame_groups
    from clothbenchagent.playback_timing import times
    clocks=times(info)
    count=0
    for i,state in enumerate(lines(info['raw_path'])):
        if i>info['steps'] or state['sequence']!=i or abs(state['time']-clocks[i])>1e-9:
            raise ValueError('missing/retimed native display state')
        yield i,state['time'],frame_groups(state);count+=1
    if count!=info['steps']+1:raise ValueError('incomplete display coverage')


def render(root,output=None):
    from clothbenchagent.workspace_scene_recovery import resolve,RENDERABLE
    root=Path(root).resolve();w=Workspace(root/'workspace')
    actual,req,bindings=resolve(w)
    if actual['status'] not in RENDERABLE:
        raise ValueError('completed and independently checked target required')
    job=actual['selected_job'];native=stream_root(w,job)
    timestamps=[];initial=None
    for state,_ in observations(w,job):
        if initial is None:initial=state
        timestamps.append(state['time'])
    garment=req.get('schema_version')=='workspace-garment-requirements-v2'
    bindings.update({str(p):file_digest(p) for p in (native/'stream_manifest.json',
        w.owner/'scene_checks'/job/'scene_check.json',Path(__file__))})
    info=dict(raw_path=str(native/'states.jsonl'),raw_sha256=file_digest(native/'states.jsonl'),
        steps=len(timestamps)-1 if garment else req['steps'],dt=req['dt'],duration=timestamps[-1] if garment else req['duration'],object_id='cloth',mode=req['mode'],
        run_id=job,status=actual['status'],scene_accepted=False,
        bindings=bindings)
    origin=('内部 Agent 从零生成并执行；' if actual.get('workflow_class')=='internal_agent_full_program_from_natural_language'
        else '已保存的原生作业；来源以运行记录为准，不作为内部 Agent 自主成功证明；')
    if (w.owner/'preparation.json').exists():
        origin='同一自然语言任务的接续执行；沿用本任务先前生成的素材与原始来源，不是本次修订重新从零生成；'
    notice=origin+'完整原生状态回放。'+actual['status']+'。尚非物理正确性认证；异常帧不删除、不替换。'
    if load(w.owner/'jobs'/job/'spec.json').get('kind')=='adapter_target':
        notice+=' 数据经有限验收的内部 Agent 适配器读取，非不可伪造原生观测通道；沿用已验收适配器，不复用历史场景素材。'
    if actual.get('original_stop'):notice+=' 检查中断后续接；原始 STOPPED 记录保留，恢复阶段未调用模型或重跑仿真。'
    specs={'cloth':dict(shape='rectangle',mode=req['mode'])}
    if req.get('objects'):
        info['objects']=req['objects'];specs={o['object_id']:dict(shape=o['shape'],mode=o['mode']) for o in req['objects']}
    if garment:
        info.update(native_times=timestamps,objects=initial['components'],
            phase_scope='Includes actual initialization, static qualification and motion; no frame omitted or retimed')
        specs={c['object_id']:dict(shape='body' if c['kind']=='body' else 'garment',
            mode='prescribed_motion' if c['kind']=='body' else 'free_dynamics') for c in initial['components']}
        notice+=' 服装纸样为本次生成，人体和动作是明示复用的默认资产；初始化、静置与动作均按真实时刻回放。'
    out=Path(output).resolve() if output else root/'delivery'
    if output and w.owner/'postprocess' not in out.parents:raise ValueError('unpublished output must be inside owner postprocess storage')
    render_frames(info,out,specs,frames,root.name,notice)
    verified=verify_playback(out)
    result=dict(status='DELIVERED_UNCERTIFIED_EVIDENCE',scene_accepted=False,
        frames=verified['native_frames'],manifest_sha256=file_digest(out/'manifest.json'))
    if not output:immutable_json(root/'delivery_result.json',result)
    return result


def render_failure(workspace,job,output):
    from clothbenchagent.workspace_failure_playback import describe,frames as prefix_frames,notice,verify
    w=Workspace(Path(workspace));out=Path(output).resolve()
    if w.owner/'postprocess' not in out.parents:raise ValueError('diagnostic rendering requires private postprocess output')
    info=describe(w,job)
    render_frames(info,out,info['display_specs'],prefix_frames,'Failed native job '+job,notice(info))
    verified=verify(w,job,out)
    return dict(status='DIAGNOSTIC_PREFIX_RENDERED',diagnostic_only=True,scene_accepted=False,
        physics_certified=False,frames=verified['native_frames'])


def render_service(path,expected_digest,output):
    from clothbenchagent.workspace_render_source import read_service
    source=read_service(path,expected_digest,output)
    info=source['info'];iterator=frames
    if info.get('diagnostic_only'):
        from clothbenchagent.workspace_render_source import prefix_frames as iterator
    render_frames(info,Path(output),source['specs'],iterator,source['title'],source['notice'])
    # Revalidate evidence after rendering as well; do not publish torn sources.
    read_service(path,expected_digest,output)
    return verify_playback(Path(output))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path)
    p.add_argument('--workspace',type=Path);p.add_argument('--diagnostic-job')
    p.add_argument('--output',type=Path,help='Owner-only unpublished service output')
    p.add_argument('--service-spec',type=Path,help='Owner-checked display source; no native/schema dependencies in Blender')
    p.add_argument('--service-sha256')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None)
    if a.service_spec:
        if not a.service_sha256 or not a.output or a.root or a.workspace or a.diagnostic_job:
            p.error('prepared rendering requires only --service-spec, --service-sha256 and --output')
        render_service(a.service_spec,a.service_sha256,a.output)
    elif a.service_sha256:p.error('--service-sha256 requires --service-spec')
    elif a.diagnostic_job:
        if not a.workspace or not a.output or a.root:p.error('diagnostic playback needs only --workspace, --diagnostic-job and --output')
        render_failure(a.workspace,a.diagnostic_job,a.output)
    else:
        if not a.root or a.workspace:p.error('normal playback needs --root, not --workspace')
        render(a.root,a.output)
