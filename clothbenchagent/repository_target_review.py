"""Post-run checker repair/review, in separate immutable evidence storage.

No model, solver, adapter or asset is executed/edited. A historical autonomous
failure remains a failure; a newer reviewer can establish a separate judgment
on its retained states and deliver those states with that distinction visible.
"""
import fcntl
from pathlib import Path
import zipfile

from .contracts import strict_io
from .contracts.scene_package import digest,file_digest,immutable_json
from .workspace_archive import ArchivedReadOnlyWorkspace,verify_implementation

ROOT=Path(__file__).resolve().parents[1]


def evidence_bindings(workspace,job):
    folder=workspace.owner/'jobs'/job
    paths=[workspace.owner/'authority.json',workspace.owner/'frozen_implementation.zip',
        workspace.owner/'scene_result.json',workspace.root.parent/'result.json',workspace.root.parent/'requirements.json']
    paths += [p for base in (folder,workspace.root/'source',workspace.owner/'decisions',
        workspace.owner/'engineering',workspace.owner/'scene_checks'/job) if base.exists()
        for p in base.rglob('*') if p.is_file()]
    if any(p.is_symlink() for p in paths):raise ValueError('redirected historical evidence')
    return {str(p):file_digest(p) for p in paths}


def review(root,job,output):
    from .adapter_target import check_job
    from .workspace_scene_recovery import check_jobs,original
    root=Path(root).resolve();out=Path(output).absolute();w=ArchivedReadOnlyWorkspace(root/'workspace')
    if out.exists() or out!=out.resolve() or not out.parent.is_dir() or root in out.parents or out in root.parents:
        raise ValueError('fresh canonical review output separate from original trial required')
    with (w.owner/'session.lock').open('rb') as lease:
        try:fcntl.flock(lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('model still active; retain original frozen implementation until settled')
        w.verify()
        if w.running():raise ValueError('unresolved native jobs; do not review live output')
        jobs=check_jobs(w)
        targets=[key for key in jobs if not strict_io.load(w.owner/'jobs'/key/'spec.json').get('parameter_probe')]
        if not targets or job!=targets[-1]:raise ValueError('review requires latest target, not an older favorable candidate')
        folder=w.owner/'jobs'/job;spec=strict_io.load(folder/'spec.json');terminal=strict_io.load(folder/'job_result.json')
        if spec.get('kind')!='adapter_target' or terminal.get('status')!='COMPLETE':
            raise ValueError('complete sealed adapter target required; failed prefixes use diagnostic playback')
        prior,req,_=original(w)
        bindings=evidence_bindings(w,job)
        implementation={p.relative_to(ROOT).as_posix():file_digest(p) for base in (ROOT/'clothbenchagent',ROOT/'tools')
            for p in sorted(base.rglob('*.py'))}
        out.mkdir()
        with zipfile.ZipFile(str(out/'review_implementation.zip'),'x',zipfile.ZIP_DEFLATED) as archive:
            for name in implementation:archive.write(str(ROOT/name),name)
        plan=dict(schema_version='retained-target-review-plan-v1',original_root=str(root),job=job,
            original_status=prior['status'],original_bindings=bindings,analysis_implementation=implementation,
            analysis_archive_sha256=file_digest(out/'review_implementation.zip'),
            new_model_calls=0,new_simulation_steps=0,external_candidate_edits=0,
            scope='Owner checker maintenance/review of retained output; NOT autonomous repair or a new trial.')
        immutable_json(out/'review_plan.json',plan)
        report=check_job(w,req,job,out/'check')
        if evidence_bindings(w,job)!=bindings:raise ValueError('historical evidence changed during review')
        if any(file_digest(ROOT/name)!=sha for name,sha in implementation.items()):
            raise ValueError('review implementation changed while reviewing')
        passed=report.get('status')=='TARGET_BINDING_VERIFIED'
        result=dict(schema_version='retained-target-review-v1',status='RETAINED_TARGET_CHECKED' if passed else 'RETAINED_TARGET_NOT_VERIFIED',
            original_status=prior['status'],original_root=str(root),job=job,
            plan_sha256=file_digest(out/'review_plan.json'),check_sha256=file_digest(out/'check/scene_check.json'),
            check_status=report['status'],diagnostic_status=report.get('diagnostic_status'),
            new_model_calls=0,new_simulation_steps=0,external_candidate_edits=0,
            scene_accepted=False,physics_certified=False,autonomous_workflow_relabelled=False,
            bundle_digest=spec['adapter_target']['bundle_digest'],requirements_digest=digest(req),
            source_observation_origin=terminal['origin'],scope=plan['scope'])
        immutable_json(out/'request.json',strict_io.load(root/'request.json'))
        immutable_json(out/'result.json',result)
    return result


def verify(output):
    out=Path(output).resolve();result=strict_io.load(out/'result.json');plan=strict_io.load(out/'review_plan.json',max_bytes=16*1024**2)
    if result.get('schema_version')!='retained-target-review-v1' or result['plan_sha256']!=file_digest(out/'review_plan.json'):
        raise ValueError('review plan binding differs')
    if (result['check_sha256']!=file_digest(out/'check/scene_check.json') or
            plan['analysis_archive_sha256']!=file_digest(out/'review_implementation.zip')):
        raise ValueError('review check/implementation changed')
    verify_implementation(out/'review_implementation.zip',plan['analysis_implementation'])
    w=ArchivedReadOnlyWorkspace(Path(plan['original_root'])/'workspace');w.verify()
    if evidence_bindings(w,plan['job'])!=plan['original_bindings']:raise ValueError('review original evidence changed')
    report=strict_io.load(out/'check/scene_check.json')
    expected='RETAINED_TARGET_CHECKED' if report.get('status')=='TARGET_BINDING_VERIFIED' else 'RETAINED_TARGET_NOT_VERIFIED'
    if (result['status']!=expected or result['original_root']!=plan['original_root'] or result['job']!=plan['job'] or
            result['check_status']!=report['status'] or result['diagnostic_status']!=report.get('diagnostic_status') or
            result['requirements_digest']!=report['requirements_digest'] or
            any(result[k]!=0 for k in ('new_model_calls','new_simulation_steps','external_candidate_edits')) or
            any(result[k] is not False for k in ('scene_accepted','physics_certified','autonomous_workflow_relabelled'))):
        raise ValueError('review result/scope differs from retained report')
    return result


def render(output):
    """Run in Blender; shared renderer, no idealized replacement geometry."""
    from .native_target_observation import lines
    from tools.render_workspace_scene import frames
    from tools.deliver_natural_scene import render_frames,verify_playback
    out=Path(output).resolve();result=verify(out)
    if result['status']!='RETAINED_TARGET_CHECKED':raise ValueError('verified retained binding required for full review playback')
    w=ArchivedReadOnlyWorkspace(Path(result['original_root'])/'workspace');job=result['job']
    folder=w.owner/'jobs'/job;native=folder/'adapter';req=strict_io.load(w.root/'source/task/requirements.json')
    # verify() binds every raw/export/projected artifact to the completed check.
    clocks=[state['time'] for state in lines(native/'states.jsonl')]
    bindings={str(p):file_digest(p) for p in (out/'review_plan.json',out/'review_implementation.zip',out/'result.json',out/'check/scene_check.json')}
    bindings.update(strict_io.load(out/'review_plan.json',max_bytes=16*1024**2)['original_bindings'])
    obj=strict_io.load(folder/'spec.json')['adapter_target']['task']['objects'][0]['id']
    info=dict(raw_path=str(native/'states.jsonl'),raw_sha256=file_digest(native/'states.jsonl'),
        steps=len(clocks)-1,dt=req['dt'],duration=clocks[-1],native_times=clocks,object_id=obj,
        mode=req['mode'],run_id=job,status=result['status'],scene_accepted=False,bindings=bindings,
        review_scope='Retrospective owner checker recovery; not autonomous end-to-end acceptance.')
    notice=('内部 Agent 完成的原始仿真；本页是维护者修复检查器后对封存数据的复核与交付，不是内部 Agent 自主修复成功。'
        '原运行结果 '+result['original_status']+' 保留；未重跑求解，未修改配置、素材或轨迹。'
        '观察数据来自有限验收的内部适配器，不是不可伪造的原生观测通道；尚非物理正确性认证。')
    if (w.owner/'preparation.json').exists():notice+=' 素材来自同一任务此前生成的准备阶段，不是本次接续重新生成。'
    render_frames(info,out/'delivery',{obj:dict(shape='rectangle',mode=req['mode'])},frames,out.name,notice)
    verified=verify_playback(out/'delivery')
    delivery=dict(status='REVIEW_PLAYBACK_DELIVERED',native_frames=verified['native_frames'],
        manifest_sha256=file_digest(out/'delivery/manifest.json'),simulation_restarted=False,
        autonomous_workflow_relabelled=False,scene_accepted=False)
    immutable_json(out/'delivery_result.json',delivery)
    return delivery
