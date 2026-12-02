"""Diagnostic playback of committed failed-job states, never full delivery.

Solver provenance stays at observation_source. This module adds display scope,
phase clocks and a reader which cannot consume uncommitted or torn tail bytes.
"""
from pathlib import Path

from .contracts.scene_package import digest,file_digest,number
from .contracts.strict_io import load
from .native_state_journal import HEAD,JOURNAL,PROTOCOL,verified_prefix

STATUS='FAILED_RUN_DIAGNOSTIC_PREFIX'
FAILED=('PROCESS_FAILED','CANCELLED','SUPERVISOR_ERROR','SUPERVISOR_INTERRUPTED')
ADAPTER_FAILED=FAILED+('STAGE_REQUIREMENT_FAILED','STAGE_EVIDENCE_UNAVAILABLE')
ROOT=Path(__file__).resolve().parents[1]


def display_hold(spec,clocks,last):
    """A final display hold, not an extra integrated interval.

    Replayed sample clocks are common to providers; native_dt is not. For an
    initial-only adapter prefix use its frozen planned first interval and label
    that distinction. Never infer a successful step or add a geometry sample.
    """
    if len(clocks)>1:
        value=number(clocks[-1])-number(clocks[-2]);basis='last_completed_sample_interval'
    elif spec.get('kind')=='adapter_target':
        target=spec['adapter_target']
        if 'schedule' in target:
            from .adapter_schedule import validate
            value=number(validate(target['schedule'])['stages'][0]['dt'])
        else:
            sizes=target.get('step_sizes')
            if not isinstance(sizes,list) or not sizes:raise ValueError('initial-only display needs a frozen planned interval')
            value=number(sizes[0])
        basis='planned_first_interval_initial_state_only_not_integrated'
    else:
        value=number(last['native_dt']);basis='initial_native_parameter_not_integrated'
    if value<=0:raise ValueError('positive interval required for last-sample display hold')
    return value,basis


def requirements(workspace):
    path=workspace.root/'source/task/requirements.json'
    return load(path) if path.exists() else {}


def latest_failed_target(workspace):
    """Do not select an older failure or a diagnostic instead of the main target."""
    from .workflow_state import enabled,state
    if enabled(workspace):job=state(workspace)['selected_target']
    else:
        candidates=[]
        for folder in workspace.jobs():
            spec=load(folder/'spec.json')
            if spec.get('kind') in ('native','adapter_target') and not spec.get('parameter_probe') and (
                    spec.get('mainline') or {}).get('role','target')=='target':candidates.append(folder.name)
        job=candidates[-1] if candidates else None
    if not job:return None
    from .workspace_progress import job_folder
    folder=job_folder(workspace,job);spec=load(folder/'spec.json')
    if (spec.get('kind') not in ('native','adapter_target') or spec.get('parameter_probe') or
            (spec.get('mainline') or {}).get('role','target')!='target' or not (folder/'job_result.json').exists()):return None
    statuses=ADAPTER_FAILED if spec['kind']=='adapter_target' else FAILED
    return job if load(folder/'job_result.json').get('status') in statuses else None


def describe(workspace,job):
    """Exhaust the verified prefix before admitting it to any display process."""
    from .workspace_progress import job_folder
    from .repository_execution import observation_source
    from .native_failure_evidence import supported
    workspace.verify();folder=job_folder(workspace,job);spec=load(folder/'spec.json')
    adapted=spec.get('kind')=='adapter_target';native=folder/('adapter' if adapted else 'native')
    result=load(folder/'job_result.json')
    if result.get('status') not in (ADAPTER_FAILED if adapted else FAILED) or not (adapted or supported(folder)):
        raise ValueError('diagnostic playback requires a terminal failed job with committed native checkpoints')
    rows,binding=observation_source(workspace,job,diagnostic_prefix=True)
    if binding['source_manifest_kind']!=('adapter-target-stream-v1' if adapted else PROTOCOL):raise ValueError('committed diagnostic prefix required')
    clocks=[];phases=[];segments=[];initial=last=None;component_identity=None
    for state,_ in rows:
        if initial is None:initial=state
        components=state.get('components')
        key=digest(components)
        if component_identity is not None and key!=component_identity:raise ValueError('display component identity changed')
        component_identity=key
        phase=state.get('phase','unspecified')
        if not isinstance(phase,str) or not 1<=len(phase)<=80:raise ValueError('bounded native phase label required')
        clocks.append(state['time']);phases.append(phase)
        if not segments or segments[-1]['phase']!=phase:
            segments.append(dict(phase=phase,first_state=state['sequence'],last_state=state['sequence'],
                completed_steps=0,observed_duration_s=0.))
        segments[-1]['last_state']=state['sequence']
        if last is not None:
            segments[-1]['completed_steps']+=1
            segments[-1]['observed_duration_s']+=state['time']-last['time']
        last=state
    coverage=binding['source_coverage']
    if adapted:
        if not clocks:raise ValueError('failed adapter has no sealed observed state; no trajectory to render')
        coverage=dict(coverage,extent='committed_diagnostic_prefix',whole_task_verified=False,
            committed_states=len(clocks),completed_steps=len(clocks)-1,last_committed_time=clocks[-1],
            native_returncode=(result.get('process') or {}).get('returncode'),
            native_timed_out=(result.get('process') or {}).get('timed_out'),
            commit_scope='Terminal-sealed, replay-verified qualified adapter responses; not native worker checkpoint authority',
            observation_origin=binding['observation_origin'])
    if not clocks or len(clocks)!=coverage['committed_states'] or clocks[-1]!=coverage['last_committed_time']:
        raise ValueError('diagnostic playback coverage differs from checkpoint')
    dt,hold_basis=display_hold(spec,clocks,last)
    req=requirements(workspace)
    requested=dict(steps=req.get('steps'),duration_s=req.get('duration'),
        time_basis='requested_simulation_window' if req else 'unavailable')
    if req.get('schema_version')=='workspace-garment-requirements-v2':
        motion_frames=req['motion_frames'];motion_dt=number(req['dt'])
        if type(motion_frames) is not int or motion_frames<=0 or motion_dt<=0:
            raise ValueError('positive frozen garment motion count and dt required')
        requested.update(time_basis='separate_initialization_static_motion',
            motion=dict(source_frames=motion_frames,steps=motion_frames,dt_s=motion_dt,duration_s=motion_frames*motion_dt),
            static=dict(requested_duration_s=req.get('static_seconds'),
                additional_qualification_s=req.get('checking_policy',{}).get('qualification_seconds')),
            initialization=dict(requested_duration_s=None,scope='Measured native duration, not part of requested motion'))
    stop=dict(candidate_status=result['status'],native_returncode=coverage['native_returncode'],
        native_timed_out=coverage['native_timed_out'],
        recorded_error=str(result.get('adapter_error') or result.get('error') or '')[:2000],
        reason_scope='Process/owner record, not a physics verdict or an inferred root cause')
    report=dict(schema_version='failed-native-playback-scope-v1',job=job,status=STATUS,
        diagnostic_only=True,scene_accepted=False,physics_certified=False,whole_task_verified=False,
        source_coverage=coverage,requested=requested,phase_observations=segments,stop=stop,
        last_committed_time_s=clocks[-1],failure_time_s=None,
        explanation='Every committed sample is shown. Uncommitted bytes remain retained but excluded. Last sample time is not the exact failure time. Phase labels are observations, not qualification passes.')
    paths=[workspace.owner/'authority.json',folder/'spec.json',folder/'job_result.json',folder/'native_config.json',
        native/HEAD,native/JOURNAL,native/'states.jsonl',native/'raw_states.jsonl',native/'process_result.json',
        native/'process_invocation.json',native/'worker_ready.json',native/'python_runtime_manifest.json',
        Path(__file__),ROOT/'tools/render_workspace_scene.py',ROOT/'tools/deliver_natural_scene.py']
    if adapted:
        paths=[workspace.owner/'authority.json',folder/'spec.json',folder/'job_result.json',
            folder/'inputs/task.json',folder/'adapter_validation.json',native/'stream_manifest.json',
            Path(__file__),ROOT/'tools/render_workspace_scene.py',ROOT/'tools/deliver_natural_scene.py']
        manifest=load(native/'stream_manifest.json')
        paths += [native/name for name in manifest['files']]
        paths += [p for p in (folder/'snapshots').rglob('*') if p.is_file()]
    for path in (folder/'candidate_sources.zip',folder/'cancel_request.json',native/'native_result.json',
                 native/'stream_manifest.json',workspace.root/'source/task/requirements.json'):
        if path.exists():paths.append(path)
    info=dict(raw_path=str(native/'states.jsonl'),raw_sha256=file_digest(native/'states.jsonl'),
        run_id=job,status=STATUS,steps=len(clocks)-1,dt=dt,duration=clocks[-1],native_times=clocks,
        last_sample_hold_basis=hold_basis,
        native_phases=phases,source_identity=binding['source_identity'],source_head=load(native/('stream_manifest.json' if adapted else HEAD)),
        diagnostic_only=True,scene_accepted=False,physics_certified=False,diagnostic_report=report,
        bindings={str(p):file_digest(p) for p in paths})
    if adapted:
        info.update(reader='adapter-target-stream-v1',workspace=str(workspace.root),observation_origin=binding['observation_origin'])
        objects=spec['adapter_target']['task']['objects']
        if not initial.get('components') and len(objects)!=1:raise ValueError('multi-object display needs observed component ranges')
        info['object_id']=objects[0]['id']
    from .playback_timing import times
    times(info)
    # Display style is derived from observed components, not an idealized scene
    # reconstructed from the user's request or a particular solver's driver.
    specs={c['object_id']:dict(shape='body' if c['kind']=='body' else c['kind'],
        mode='prescribed_motion' if c['kind']=='body' else 'free_dynamics') for c in initial.get('components',[])}
    if not specs:specs={info.get('object_id','cloth'):dict(shape='shell',mode='free_dynamics')}
    info['display_specs']=specs
    return info


def frames(info):
    from .workspace_objects import frame_groups
    from .playback_timing import times
    clocks=times(info);count=0
    if info.get('reader')=='adapter-target-stream-v1':
        from .agent_workspace import Workspace
        from .adapter_target import observations
        w=Workspace(Path(info['workspace']));w.verify()
        root=w.owner/'jobs'/info['run_id']/'adapter'
        if load(root/'stream_manifest.json')!=info['source_head'] or file_digest(root/'states.jsonl')!=info['raw_sha256']:
            raise ValueError('diagnostic adapter display source changed')
        rows=observations(w,info['run_id'],diagnostic_prefix=True)
    else:rows=verified_prefix(Path(info['raw_path']).parent,info['source_identity'],info['source_head'])
    for i,(state,_) in enumerate(rows):
        if i>=len(clocks) or state['sequence']!=i or state['time']!=clocks[i]:raise ValueError('diagnostic sample changed')
        groups=frame_groups(state) if state.get('components') else [(info.get('object_id','cloth'),state['positions'],state['triangles'])]
        yield i,state['time'],groups;count+=1
    if count!=len(clocks):raise ValueError('missing diagnostic display sample')


def notice(info):
    report=info['diagnostic_report'];coverage=report['source_coverage']
    text=('未完成仿真，仅供诊断；不代表目标通过或自主任务成功。作业 '+info['run_id']+'：'+report['stop']['candidate_status']+
        '。完整封存 '+str(coverage['committed_states'])+' 个状态，完成 '+str(coverage['completed_steps'])+
        ' 步，最后封存时刻 '+format(report['last_committed_time_s'],'.9g')+
        ' 秒；这不是精确故障时刻。此后的状态不可用，不补帧、不重跑。')
    if report['requested']['time_basis']=='separate_initialization_static_motion':
        text+='服装阶段时长分别记账，初始化不算动作时长。'
    if info.get('reader')=='adapter-target-stream-v1':
        text+=' 数据来自有限验收的内部适配器及已封存响应，不是不可伪造的原生检查点通道。'
    return text


def annotations(info):
    return dict(kind='diagnostic_incomplete_banner',persistent_in_png_and_mp4=True,
        heading='INCOMPLETE / DIAGNOSTIC ONLY',last_sample_time_s=info['duration'],
        completed_steps=info['steps'],geometry_unchanged=True)


def validate_info(info):
    from .playback_timing import times
    clocks=times(info);report=info['diagnostic_report'];coverage=report['source_coverage']
    if (info.get('diagnostic_only') is not True or info.get('status')!=STATUS or
            info.get('scene_accepted') is not False or info.get('physics_certified') is not False or
            report.get('status')!=STATUS or report.get('job')!=info['run_id'] or
            report.get('diagnostic_only') is not True or report.get('whole_task_verified') is not False or
            report.get('scene_accepted') is not False or report.get('physics_certified') is not False or
            coverage.get('extent')!='committed_diagnostic_prefix' or coverage.get('whole_task_verified') is not False or
            coverage.get('committed_states')!=len(clocks) or coverage.get('completed_steps')!=info['steps'] or
            coverage.get('last_committed_time')!=clocks[-1] or report.get('last_committed_time_s')!=clocks[-1] or
            report.get('failure_time_s') is not None or report['stop']['candidate_status'] not in (
                ADAPTER_FAILED if info.get('reader')=='adapter-target-stream-v1' else FAILED) or
            len(info['native_phases'])!=len(clocks)):
        raise ValueError('diagnostic display scope/coverage changed or promoted')
    return report


def banner_text(info,index):
    phase=info['native_phases'][index]
    first=index
    while first>0 and info['native_phases'][first-1]==phase:first-=1
    elapsed=info['native_times'][index]-info['native_times'][max(0,first-1)]
    return ('INCOMPLETE / DIAGNOSTIC ONLY\n'
        'state {} | t={:.6g} s | last saved={:.6g} s\nphase {} | observed phase time={:.6g} s').format(
            index,info['native_times'][index],info['duration'],phase[:24],elapsed)


def verify(workspace,job,output):
    from tools.deliver_natural_scene import verify_playback
    rendered=verify_playback(output)
    if rendered['source']!=describe(workspace,job):raise ValueError('diagnostic playback source differs from retained failed job')
    return rendered
