"""Owner-verified display inputs for a dependency-isolated renderer.

The framework's Python checks schema/native evidence. Blender checks the exact
prepared bytes and draws retained states; it does not need the solver's or the
framework validator's Python dependencies. No target execution happens here.
"""
from pathlib import Path

from .contracts.strict_io import load
from .contracts.scene_package import digest,file_digest


def prepare(workspace,kind,job,req,root=None):
    workspace.verify()
    folder=workspace.owner/'jobs'/job
    if kind=='diagnostic':
        from .workspace_failure_playback import describe,notice
        info=describe(workspace,job)
        return dict(schema_version='checked-render-source-v1',info=info,
            specs=info['display_specs'],title='Failed native job '+job,notice=notice(info))
    if kind!='delivery':raise ValueError('display source requires delivery or diagnostic service')
    from .workspace_scene_recovery import resolve,RENDERABLE
    from .workspace_scene import retained_check
    from .repository_execution import stream_root
    from .native_target_observation import lines
    actual,requirements,bindings=resolve(workspace)
    if actual['status'] not in RENDERABLE or actual.get('selected_job')!=job or requirements!=req:
        raise ValueError('display source requires current checked target')
    # Full semantic replay was done by the independent owner checker. Positive
    # new reports allow byte-identity validation; legacy reports replay fully.
    checked=retained_check(workspace,req,job)
    if checked['status']!='TARGET_BINDING_VERIFIED':raise ValueError('display target lacks verified binding')
    native=stream_root(workspace,job);timestamps=[];initial=None
    for state in lines(native/'states.jsonl'):
        if initial is None:initial=state
        timestamps.append(state['time'])
    if initial is None:raise ValueError('empty display stream')
    # Bind underlying snapshots/inputs too, not just the derived display mesh.
    paths=[p for p in folder.rglob('*') if p.is_file()]
    paths += [workspace.owner/'authority.json',workspace.owner/'frozen_implementation.zip',
        workspace.owner/'scene_checks'/job/'scene_check.json']
    if any(p.is_symlink() for p in paths):raise ValueError('redirected display evidence')
    bindings.update({str(p):file_digest(p) for p in paths})
    garment=req.get('schema_version')=='workspace-garment-requirements-v2'
    spec=load(folder/'spec.json');object_id='cloth'
    if req.get('clock_contract'):
        from .workspace_decisions import execution_requirements
        req=execution_requirements(workspace,req,spec)
    if spec.get('kind')=='adapter_target' and not req.get('objects') and not garment:
        objects=spec['adapter_target']['task']['objects']
        if len(objects)!=1:raise ValueError('single-object display requires exactly one mapped object')
        object_id=objects[0]['id']
    info=dict(raw_path=str(native/'states.jsonl'),raw_sha256=file_digest(native/'states.jsonl'),
        steps=len(timestamps)-1 if garment else req['steps'],dt=req['dt'],
        duration=timestamps[-1] if garment else req['duration'],object_id=object_id,mode=req['mode'],
        run_id=job,status=actual['status'],scene_accepted=False,bindings=bindings)
    origin=('内部 Agent 从零生成并执行；' if actual.get('workflow_class')=='internal_agent_full_program_from_natural_language'
        else '已保存的原生作业；来源以运行记录为准，不作为内部 Agent 自主成功证明；')
    if (workspace.owner/'preparation.json').exists():
        origin='同一自然语言任务的接续执行；沿用本任务先前生成的素材与原始来源，不是本次修订重新从零生成；'
    notice=origin+'完整原生状态回放。'+actual['status']+'。尚非物理正确性认证；异常帧不删除、不替换。'
    if spec.get('kind')=='adapter_target':
        notice+=(' 数据由内部 Agent 编写的适配器读取并经独立数组检查，非不可伪造原生观测通道；不复用历史场景素材。')
        if workspace.authority['adapter_target'].get('unregistered_validation'):
            notice+=' 本次为明示授权的未注册适配器全流程验证；历史数值对照差异保留，不宣称适配器正式验收通过。'
    if actual.get('original_stop'):notice+=' 检查中断后续接；原始 STOPPED 记录保留，恢复阶段未调用模型或重跑仿真。'
    specs={object_id:dict(shape='rectangle',mode=req['mode'])}
    if req.get('objects'):
        info['objects']=req['objects'];specs={o['object_id']:dict(shape=o['shape'],mode=o['mode']) for o in req['objects']}
    if garment:
        info.update(native_times=timestamps,objects=initial['components'],
            phase_scope='Includes actual initialization, static qualification and motion; no frame omitted or retimed')
        specs={c['object_id']:dict(shape='body' if c['kind']=='body' else 'garment',
            mode='prescribed_motion' if c['kind']=='body' else 'free_dynamics') for c in initial['components']}
        notice+=' 服装纸样为本次生成，人体和动作是明示复用的默认资产；初始化、静置与动作均按真实时刻回放。'
    if info['raw_sha256']!=checked['state_stream_sha256']:
        raise ValueError('display state changed after owner verification')
    return dict(schema_version='checked-render-source-v1',info=info,specs=specs,title=Path(root).name,notice=notice)


def read_service(path,expected_digest,output):
    """Data/hash-only renderer boundary: deliberately no validator imports."""
    path=Path(path);spec=load(path);out=Path(output).absolute()
    if digest(spec)!=expected_digest or spec.get('kind') not in ('delivery','diagnostic'):
        raise ValueError('render service identity changed')
    source=spec.get('render_source',{})
    if (source.get('schema_version')!='checked-render-source-v1' or
            source['info']['run_id']!=spec['job'] or path.is_symlink() or
            out!=out.resolve() or path.parent not in out.parents):
        raise ValueError('render source/output identity changed')
    info=source['info']
    if any(p in info['bindings'] and info['bindings'][p]!=sha for p,sha in spec['bindings'].items()):
        raise ValueError('contradictory prepared evidence identity')
    bindings=dict(spec['bindings']);bindings.update(info['bindings'])
    if any(Path(p).is_symlink() or file_digest(p)!=sha for p,sha in bindings.items()):
        raise ValueError('prepared render evidence changed')
    if file_digest(info['raw_path'])!=info['raw_sha256']:
        raise ValueError('prepared display stream changed')
    if (spec['kind']=='diagnostic')!=bool(info.get('diagnostic_only')):
        raise ValueError('diagnostic prefix/full display distinction changed')
    return source


def prefix_frames(info):
    """Draw only the owner-verified committed prefix, without native imports.

    This is used only behind read_service's bound display input. Uncommitted
    bytes may follow a failed native journal prefix: retain but never display
    or parse that tail. The owner still revalidates the raw prefix on publish.
    """
    from itertools import islice
    from .native_target_observation import lines
    from .workspace_failure_playback import validate_info
    from .workspace_objects import frame_groups
    from .playback_timing import times
    validate_info(info);clocks=times(info)
    if file_digest(info['raw_path'])!=info['raw_sha256']:raise ValueError('prepared diagnostic stream changed')
    count=0
    for i,state in enumerate(islice(lines(info['raw_path']),len(clocks))):
        if state['sequence']!=i or state['time']!=clocks[i]:raise ValueError('diagnostic sample changed')
        groups=(frame_groups(state) if state.get('components') else
            [(info.get('object_id','cloth'),state['positions'],state['triangles'])])
        yield i,state['time'],groups;count+=1
    if count!=len(clocks):raise ValueError('missing diagnostic display sample')
    if file_digest(info['raw_path'])!=info['raw_sha256']:raise ValueError('diagnostic source changed during rendering')
