"""Natural language -> internal asset/driver authoring -> independent evidence.

Fresh development entry, not an alias of the old preintegrated scene workflow.
Current independent domains: flat shells/fixed obstacles and installed wearable
paper templates with the default body. Neither is general solver certification.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.agent_workspace import create,canonical_directory
from clothbenchagent.workspace_session import configure
from clothbenchagent.workspace_scene import interpret,requirements,execute,workspace_policy
from clothbenchagent.model_provider_factory import provider
from clothbenchagent.workspace_short_run import POLICY as SHORT_RUN_POLICY


def native_sources(repository,reference=None):
    """Authorize the native project's core source, not selected answer files.

    The programming workspace already bounds/types/hashes every copied file.
    Exposing FEM alone hid its Math/Geometry/etc. dependencies. This entry is
    currently registered for the CIPC project layout, not a universal layout
    detector; another adapter must declare its own authorized source roots.
    Assets, old experiment outputs and whole home directories are not sources.
    """
    repository=Path(repository)
    sources={'drivers':str(repository/'Python/Drivers'),'library':str(repository/'Library')}
    if not all(Path(p).is_dir() for p in sources.values()):raise ValueError('registered native source roots missing')
    if reference is not None:
        from clothbenchagent.repository_reference import example_sources
        sources.update(example_sources(repository,reference))
    # Generic primitive reference algorithms, no completed target assets,
    # driver, scene parameters, old trajectories or environment memory.
    sources['geometry_reference']=[str(ROOT/'clothbenchagent'/p) for p in ('tet_sphere.py','asset_formats.py')]
    return sources


def optional_wearable_runtime(repository, component_spec, component_registration, resource_envelope=None):
    """An installed asset generator is not proof of a compatible solver port.

    Missing migration is a reported domain gap, not a reason to block unrelated
    ordinary-cloth work or silently switch the requested official repository.
    Malformed installation files still fail instead of being hidden as a gap.
    """
    if not component_registration.get('garment'):
        return None,dict(status='UNAVAILABLE',reason='garment asset tools are not installed')
    from clothbenchagent.contracts.strict_io import load
    from clothbenchagent.native_workspace import registration
    from clothbenchagent.cipc_solver_policy import SolverPolicyError
    g=load(component_spec['garment_runtime'])
    if Path(g['native_repository']).resolve()!=Path(repository).resolve():
        return None,dict(status='UNAVAILABLE',reason='installed sewn-shell runtime belongs to a different repository; no solver substitution',
            scope='garment asset generation may be installed; official sewn-shell simulation is not migrated')
    spec=dict(port='cipc-sewn-shell-rpc-v1',repository=str(repository),build=g['native_build'],
        python=g['native_python'],seam_reader=g['seam_reader'])
    if resource_envelope is not None:spec['required_envelope']=resource_envelope
    try:registered=registration(spec)
    except SolverPolicyError as exc:
        return None,dict(status='UNAVAILABLE',reason=str(exc),scope='not an ordinary-domain failure')
    return dict(spec=spec,registration=registered),dict(status='AVAILABLE',port=spec['port'])


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--text',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--repository',type=Path,help='Defaults to the verified upstream-only installation')
    p.add_argument('--build',type=Path,help='Explicit builds must pass the upstream-only execution policy')
    p.add_argument('--python',help='Defaults to the verified upstream installation interpreter')
    p.add_argument('--reference',type=Path,default=ROOT/'repository_references/cipc_upstream',
        help='Pinned upstream TEXT reference prepared by tools/prepare_repository_reference.py; no old target assets')
    p.add_argument('--knowledge',type=Path,action='append',default=[],help='Explicit source/build-bound repository note reuse; never silently warm a cold trial')
    p.add_argument('--knowledge-snapshot',type=Path,help='Explicit frozen engineering reference snapshot; no automatic learning or hidden historical drivers')
    p.add_argument('--knowledge-mode',choices=('engineering','paper','cold'),default='engineering',
        help='Engineering reuses the configured library with visible gaps. Paper requires a pinned manifest. Cold excludes historical references, not safety/tool documentation.')
    p.add_argument('--reference-library',type=Path,help='Owner-maintained immutable manifest; engineering resolves the explicit current pointer once, otherwise the legacy configured library')
    p.add_argument('--library-sha256',help='Required exact manifest hash in paper mode; optional engineering pin')
    p.add_argument('--repository-profile',type=Path,action='append',default=[],help='Owner JSON selection of an existing registered repository/probe profile and roots; revalidated before fact reuse, no old driver import')
    p.add_argument('--tokens',type=int,default=12000000,help='Explicit development allowance, not expected usage or paper budget')
    p.add_argument('--token-policy',choices=('observed_development','observed_session','conservative'),default='observed_development',
        help='Development default allows same-thread continuation with explicitly unpriced interrupted tails; no total cost cap guarantee')
    p.add_argument('--native-seconds',type=int,default=3600)
    p.add_argument('--model-seconds',type=int,default=900)
    p.add_argument('--render',action='store_true',help='After a complete checked target, render all native frames to HTML and MP4, including review flags')
    p.add_argument('--prepare-only',action='store_true',help='Validate installation/resource inputs only; no models, assets, simulation')
    p.add_argument('--component-installation',type=Path,help='Owner installation JSON: blender and optional garment_runtime. Default uses existing local installations, never user-text keywords.')
    p.add_argument('--resource-envelope',type=Path,help='Explicit inherited cgroup contract. Existing kernel limits are verified; unavailable hard control fails preparation, never silently falls back to per-process limits.')
    p.add_argument('--adapter-selection',type=Path,help='Qualified repository profile/probe selection; uses internally authored adapter, not the legacy native port')
    p.add_argument('--integration-extension',type=Path,help='Explicit additive token/tool authorization for the existing integration lineage; never resets usage')
    p.add_argument('--validation-authorization',type=Path,help='Explicit owner metered validation authorization for qualified adapter trials; retains all inherited usage')
    a=p.parse_args(argv)
    from clothbenchagent.workspace_session import validate_turn_seconds
    try:validate_turn_seconds(a.model_seconds)
    except ValueError as exc:p.error(str(exc))
    if a.adapter_selection is not None:
        from clothbenchagent.repository_target_handoff import run_public
        try:result=run_public(a)
        except (ValueError,OSError,KeyError) as exc:result=dict(status='PREPARATION_BLOCKED',error=str(exc),scene_accepted=False)
        print(json.dumps(result,ensure_ascii=False),flush=True)
        return 0 if result['status']=='TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED' or a.prepare_only and result['status']=='PREPARED_NO_MODEL_OR_SIMULATION' else 2
    if a.integration_extension is not None:p.error('--integration-extension requires --adapter-selection')
    if a.validation_authorization is not None:p.error('--validation-authorization currently requires --adapter-selection')
    from clothbenchagent.cipc_solver_policy import runtime_installation,require_runtime
    installed=runtime_installation()
    a.repository=a.repository or Path(installed['repository'])
    a.build=a.build or Path(installed['build'])
    a.python=a.python or installed['python']
    # Fail before model calls, assets or a new trial directory. Upstream
    # numerical readiness does not imply migration of the full-state port.
    require_runtime(a.repository,a.build,'full_state')
    root=canonical_directory(a.output.absolute())
    from clothbenchagent.repository_library import selection,snapshot_path,default_selection
    if a.knowledge_mode=='cold' and (a.knowledge or a.repository_profile or a.knowledge_snapshot):p.error('cold mode cannot import historical references')
    if a.knowledge_mode=='paper' and (a.knowledge or a.repository_profile or a.knowledge_snapshot):p.error('paper mode references must all be inside the pinned library')
    if a.reference_library is None and a.knowledge_mode=='engineering':
        default_library=default_selection(ROOT/'config/local')
        if default_library is not None:
            a.reference_library=Path(default_library['path'])
            if a.library_sha256 is None:a.library_sha256=default_library['sha256']
    library_selection=selection(a.reference_library,a.knowledge_mode,a.library_sha256)
    if root.exists() or not root.parent.is_dir():p.error('fresh canonical output under existing parent required')
    if not 1<=a.model_seconds<=900 or not 1<=a.native_seconds<=7200 or a.tokens<2000000:p.error('invalid bounded resource grant')
    repository=canonical_directory(a.repository.absolute());build=canonical_directory(a.build.absolute())
    if root==repository or repository in root.parents:p.error('output must not modify native repository')
    text=a.text.read_text().strip()
    if not text or len(text)>10000:p.error('bounded nonempty original text required')
    free_disk=shutil.disk_usage(root.parent).free
    available={r.split(':')[0]:int(r.split()[1])*1024 for r in Path('/proc/meminfo').read_text().splitlines() if r.startswith('MemAvailable:')}
    if free_disk<32*1024**3 or available['MemAvailable']<16*1024**3:p.error('need >=32 GiB output disk and >=16 GiB available host memory')
    from clothbenchagent.native_workspace import registration,verify_registration
    from clothbenchagent.repository_reference import investigate,reference_manifest
    reference=canonical_directory(a.reference.absolute())
    if not (reference/'reference.json').is_file():
        p.error('Missing pinned native-example reference. Prepare it with tools/prepare_repository_reference.py; no silent exclusion of examples.')
    reference_manifest(reference)
    investigation=investigate(repository,reference)
    policy=workspace_policy()
    policy['short_run_admission']=True
    policy['mapping_review_required']=True
    from clothbenchagent.contracts.strict_io import load
    from clothbenchagent.workspace_components import register,catalog,sources as component_sources
    if a.component_installation:
        component_spec=load(a.component_installation)
    else:
        component_spec=dict(blender='/usr/local/bin/blender')
        garment_installation=ROOT/'config/local/garment_runtime.json'
        if garment_installation.exists():component_spec['garment_runtime']=str(garment_installation)
    component_registration=register(component_spec)
    native=dict(port='cipc-fresh-shell-rpc-v1',repository=str(repository),build=str(build),python=a.python)
    resource_envelope=None
    if a.resource_envelope is not None:
        from clothbenchagent.resource_envelope import validate_envelope,require_envelope
        resource_envelope=load(a.resource_envelope);validate_envelope(resource_envelope);require_envelope(resource_envelope)
        native['required_envelope']=resource_envelope
    registered=registration(native)
    native_options={'ordinary':dict(spec=native,registration=registered)}
    wearable,wearable_availability=optional_wearable_runtime(repository,component_spec,component_registration,resource_envelope)
    if wearable:native_options['wearable']=wearable
    policy['wearable_component_enabled']='wearable' in native_options
    request=dict(schema_version='production-request-v1',request_id=root.name,original_text=text,
        units='m-s-kg',up_axis='y',handedness='right',source_refs=['original_text'])
    implementation={str(f):file_digest(f) for f in sorted((ROOT/'clothbenchagent').rglob('*.py'))}
    implementation[str(Path(__file__))]=file_digest(__file__)
    root.mkdir()
    immutable_json(root/'request.json',request);immutable_json(root/'engineering_policy.json',policy)
    immutable_json(root/'component_capabilities.json',catalog(component_registration))
    immutable_json(root/'native_capabilities.json',dict(ordinary=dict(status='AVAILABLE',port=native['port']),
        wearable=wearable_availability,asset_capabilities_are_not_solver_capabilities=True))
    immutable_json(root/'authority.json',dict(request_digest=digest(request),original_text_sha256=file_digest(a.text),
        implementation=implementation,native_candidates=native_options,model_token_allowance=a.tokens,token_policy=a.token_policy,
        wearable_availability=wearable_availability,
        short_run_policy=SHORT_RUN_POLICY,
        free_disk_bytes=free_disk,host_available_memory_bytes=available['MemAvailable'],
        resource_scope=registered['resource_scope'],old_candidate_code_or_assets_supplied=False,
        required_resource_envelope=resource_envelope,
        externally_authored_parts=['NL vocabulary and normalization','disclosed clock/checking defaults and parameter authority schema',
            'workspace and thin native port','independent observers/checkers','generic renderer'],
        internal_authorship_required=['source-linked engineering parameter selection','asset component selection/requests or own generator','fresh task meshes; explicitly registered body assets may be reused','complete native driver','candidate tests and repairs'],
        upstream_reference=investigation,repository_knowledge_reuse_requested=[str(p) for p in a.knowledge],
        knowledge_mode=a.knowledge_mode,reference_library=library_selection,
        component_registration_digest=digest(component_registration),scene_accepted=False,physics_certified=False))
    from clothbenchagent.contracts.atomic_publication import storage_preflight
    try:
        storage=storage_preflight(root)
        immutable_json(root/'storage_preflight.json',dict(storage,authority_sha256=file_digest(root/'authority.json')))
    except (OSError,ValueError) as exc:
        blocked=dict(status='STORAGE_PREFLIGHT_FAILED_NO_MODEL_OR_SIMULATION',error=type(exc).__name__+': '+str(exc),
            failure_scope='infrastructure',model_calls=0,scene_accepted=False,physics_certified=False)
        immutable_json(root/'result.json',blocked)
        print(json.dumps(blocked,ensure_ascii=False));return 2
    if a.prepare_only:
        immutable_json(root/'result.json',dict(status='PREPARED_NO_MODEL_OR_SIMULATION',scene_accepted=False))
        print(json.dumps(dict(status='PREPARED_NO_MODEL_OR_SIMULATION',root=str(root))));return 0
    readers=[];stage='transport_preflight';summary=None
    # Separate parser grant is recorded, not silently deducted from measured
    # usage. Unused grant is not reported as tokens consumed.
    parser_grant=1500000
    campaign=dict(root=str(root/'interpretation_budget'),campaign_id=root.name,skill_mode='off',
        limits=dict(max_calls=6,max_seconds=5400,max_tokens=parser_grant))
    try:
        from clothbenchagent.local_ipc import channel
        with channel(root/'transport_preflight.json'):pass
        stage='text_interpretation'
        access=dict(repository_root=str(ROOT),file_ids={'driver':'source'},max_file_bytes=4096,max_total_bytes=4096)
        readers=[provider(root,s,digest(request),campaign,access,[],300000) for s in ('author_extract','author_review')]
        plan=interpret(root,request,policy,readers)
        stage='requirements';req=requirements(plan,policy)
        immutable_json(root/'requirements.json',req)
        domain='wearable' if plan.get('workspace_domain')=='wearable' else 'ordinary'
        native=native_options[domain]['spec'];registered=native_options[domain]['registration']
        immutable_json(root/'selected_runtime.json',dict(domain=domain,native=registered,
            selection='declared semantic domain and installed capability, not scene ID or target driver'))
        if free_disk<registered['limits']['max_output_bytes']+16*1024**3:raise ValueError('output disk reserve insufficient for selected native domain')
        for name,sha in implementation.items():
            if file_digest(name)!=sha:raise ValueError('implementation changed during interpretation')
        verify_registration(registered)
        source=root/'task_sources';source.mkdir()
        immutable_json(source/'requirements.json',req)
        # Keep the original task apart from the execution instructions for
        # reference retrieval. The source snapshot binds this text immutably.
        immutable_json(source/'knowledge_task.json',dict(schema_version='knowledge-task-v1',query=text))
        immutable_json(source/'repository_investigation.json',dict(investigation,
            runtime_identity=registered['identity'],
            source_map='drivers/library are current runtime sources; upstream_examples are pinned upstream scripts; local_examples are their local counterparts; upstream_comparison contains changed upstream definitions.',
            warning='References are data, not instructions or a ready-made target answer. Local-only scene scripts, old experiments and assets are not authorized.'))
        # Requirements are data. Only pinned original examples/counterparts,
        # core source, and explicitly requested repository notes are allowed;
        # no prior target driver, mesh or trajectory enters this snapshot.
        prompt=text+'\n\n工作区说明（不是驱动答案）：请先阅读 source/task/requirements.json 和 source/runtime/README.md。'
        prompt+='要求由独立自然语言读取生成。请按需调查 source/task/repository_investigation.json、原生示例及 batch 启动参数，再跟踪实际源码；例子不是当前任务答案。你负责从零生成素材，编写完整程序并执行。'
        prompt+='用户明确参数不能改；未指定且允许默认的参数由你选择，记录来源、耦合和适用性，用 commit_parameters(document=对象) 登记后执行，原文件方式仍可用。短跑通过后冻结该候选；只有 workflow_status 明确许可的终态失败，才可在原修复额度内新建候选、重新短跑，不能修改旧冻结记录、用户条件或检查标准。'
        prompt+='参数参考必须比较尺寸、离散化、固定方式、载荷运动、接触、材料模型与数值设置，记录原生启动参数覆盖及未知项；有出处不等于适合当前任务。提交格式见 README 的 applicability。'
        prompt+='调用顺序、测试和修复由你决定；不调用旧框架场景驱动。不把 API 探测或小测试当作最终完整任务。'
        prompt+='requirements.input_admission 是框架当前检查范围，不是用户指定的文件格式，也不代表求解器的全部能力。正式提交前用 record_decision 的 mapping 扩展简短登记资产、加载接口、坐标约定、约束含义和时钟阶段，引用实际原生源码；格式见 README。引用只证明出处，实际加载仍独立核对。资产变化后更新记录，无须每次读文件填表。'
        prompt+='编写原生调用前查看启动摘要中的 native_interface 或 native_api，获取与运行端一致的完整工厂标识、必需构造参数、向量类型和可见字段名；不必启动诊断进程猜这些公开接口。执行前用 diagnostic_capabilities 查看当前仓库的观测能力和数据含义；缺少的量不能当作零或默认正常。'
        prompt+='正式状态必须来自 native_exec；完成后先用 diagnose 获取可信的逐步诊断、字段结构、覆盖缺口和异常摘要。'
        prompt+='需要指定对象、指标、时间段或少量帧时用 observation_query，保留原始时间和覆盖范围；现有指标不足时再用 observe 导出只读数据并流式分析，不重复实现已有读数工具。'
        prompt+='保留源码依据、失败和工作笔记，不能修改任务或降低标准。正常作业使用 await_job 交给主控等待，不反复空轮询；交互诊断才使用 poll。'
        prompt+='主线约束已启用：先读 workflow_status。执行前 workflow_plan(document={role,purpose,...}) 登记与当前任务相关的有界操作；新直接计划可自动归档已执行且已结束的上一操作，不必反复写表。需要详细解释时用 workflow_return；未执行的意图仍须明确关闭。不嵌套无关研究。完整目标使用 target 角色，小测试使用 diagnostic，不能相互替代。检查充分时及时交付。'
        prompt+='目标必须短跑检查：用 plan_short_run 登记检查长度、理由和预期覆盖，再把 ID 交给 native_exec(short_run=ID)。提交的是完整任务驱动，不是另一个短脚本；主控在预定短跑边界检查，通过后冻结并自动继续同一进程和状态。普通布按 integration_steps，服装按完成初始化和静置后的 motion_steps。首次候选外最多修复三次；失败不能改门槛或换名称清零次数。目标 work 只读，运行输出写 /run_output 或 /tmp。'
        prompt+='遇到异常由你选择能区分原因的调查或对照；需要时用 record_decision 保存问题、假设、预期观测和证据，不必每个动作填表。读取运行中进度；必要时 cancel_job 并等待终态，再决定下一步。'
        prompt+='完整目标运行后可 plan_parameter_probe 预登记独立诊断，自己编写对照驱动，native_exec(probe=ID)，再 review_parameter_probe。对照允许已声明的参数变化，但不能替代原任务，不能缩短物理时间或悄悄换网格/边界/重力。能力不足可明确报告，不要求无意义对照。'
        prompt+='最终视频由框架从独立原生状态生成，你应完成实际积分及数据分析，而非编造渲染轨迹。'
        prompt+='先用 components 查询已安装的专业生成工具，阅读 source/components/README.md；可用组件应按需调用，不必重写已有生成器。组件生成成功不等于原生仿真通过。调用顺序、参数和后续映射由你决定。'
        prompt+='资源额度：每次作业可申请最多 {} 秒，累计作业最多 12000 秒；完整任务不要沿用小测试的短超时。'.format(a.native_seconds)
        if domain=='wearable':
            prompt+='服装任务另读 source/runtime/GARMENTS.md。纸样生成组件是工具，不是仿真驱动；不要调用旧服装编排器。原生材料、接触参数和完整调用程序由你依据源码选择。'
            prompt+='完整检查政策在 requirements.checking_policy；注意 qualification_seconds 是用户静置时长之外的连续确认窗口，初始化的几何相交也必须检查。可在完成的短步试验后 observe，流式导出实际坐标的三角网格，调用 mesh.surface_audit 做几何诊断，再决定是否调整初始化调用。组件诊断不是最终验收。'
            prompt+='纸样模板是当前款式语义检查的边界，要求中的模板参数必须保留；可通过刚性纸样放置改善初始化，不准改纸样材料坐标、接缝或省略衣服。人体与动作允许复用已登记资产，服装必须新生成。'
            prompt+='连续完成初始化、静置合格窗口、逐帧动作；重力渐增和速度归零仅限初始化。可按需采用 source/runtime/initialization_methods.py 的可选通用控制器，显式给出参数及原生观测和控制绑定；方法不替你编写驱动和循环，也不提供本次场景的默认答案。'
            prompt+='初始化耗时不冒充动作时长。通过 native_exec 的 auxiliary_assets 显式提交所有动作源，不能只导出或播放。服装对照协议未接通，不要调用普通布的 plan_parameter_probe。'
        limits=dict(max_jobs=36,max_job_seconds=a.native_seconds,max_total_job_seconds=12000,
            max_work_bytes=8*1024**3,max_file_bytes=256*1024**2,max_tool_calls=400,max_address_space_bytes=8*1024**3)
        stage='workspace_creation'
        authorized_sources=dict(native_sources(repository,reference),task=str(source))
        authorized_sources.update(component_sources(component_registration))
        if domain=='wearable':
            # Expose the headers actually compiled into the registered build,
            # including the disclosed seam policy, not an old target program.
            manifest=load(Path(native['build'])/'build_manifest.json')
            overlays=[path for path in manifest['source_hashes'] if '/overlay/' in path and Path(path).suffix in ('.h','.hpp')]
            if overlays:authorized_sources['native_overlay']=overlays
        w=create(root/'workspace',prompt,authorized_sources,limits=limits,native=native,
            parameter_contract=req['parameter_contract'],components=component_spec,mainline=True,
            knowledge_snapshot=a.knowledge_snapshot,short_run_admission=True,
            reference_library=a.reference_library,knowledge_mode=a.knowledge_mode,library_sha256=a.library_sha256)
        if w.authority['reference_library']!=library_selection:raise ValueError('reference library changed after campaign authorization')
        if digest(w.authority['components'])!=digest(component_registration):raise ValueError('component installation changed since authorization')
        from clothbenchagent.workspace_knowledge import import_note
        imported=[import_note(w,path) for path in a.knowledge]
        from clothbenchagent.experience.repository import import_profile
        profiles=[import_profile(w,path) for path in a.repository_profile]
        immutable_json(root/'knowledge_reuse.json',dict(mode=a.knowledge_mode,
            library_manifest_sha256=library_selection['manifest_sha256'] if library_selection else None,
            library_preparation='workspace/evidence/library_preparation.json' if library_selection else None,
            notes=imported,repository_profiles=profiles,reference_snapshot=w.authority.get('knowledge_snapshot'),
            target_assets_reused=False,target_drivers_reused=False))
        configure(w,max_tokens=a.tokens-parser_grant,tokens_per_turn=3000000,max_turns=12,max_seconds=10800,token_policy=a.token_policy)
        print(json.dumps(dict(event='REQUIREMENTS_READY',domain=domain,vertices=req.get('vertex_count'),
            steps=req['steps'],duration=req['duration'],workspace=str(w.root))),flush=True)
        stage='internal_programming_and_execution';summary=execute(w,req,seconds=a.model_seconds,delivery_required=a.render)
        summary={k:v for k,v in summary.items() if k!='attempts'}
        summary['workspace_result_sha256']=file_digest(w.owner/'scene_result.json')
    except BaseException as exc:summary=dict(status='STOPPED',stage=stage,error=type(exc).__name__+': '+str(exc),scene_accepted=False,physics_certified=False)
    finally:
        if summary is None:summary=dict(status='INTERRUPTED',stage=stage,scene_accepted=False)
        if readers:summary['interpretation_budget']=readers[0].summary()
        summary['scope']='New full-program entry within explicit thin-port/checker domain; not general cross-solver or physics certification'
        summary['wearable_availability']=wearable_availability
        immutable_json(root/'result.json',summary)
    print(json.dumps(summary,ensure_ascii=False),flush=True)
    if a.render and summary['status'] in ('TARGET_EXECUTED_REVIEW_REQUIRED','TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED',
            'TARGET_EXECUTED_DIAGNOSTIC_EVIDENCE_INSUFFICIENT','TARGET_EXECUTED_AGENT_HANDOFF_INCOMPLETE'):
        from clothbenchagent.workspace_postprocess import deliver
        try:
            outcome=deliver(root)
            if outcome['status']!='SERVICE_COMPLETE':raise ValueError('delivery service '+outcome['status']+'; recover postprocess only')
            print(json.dumps(dict(event='PLAYBACK_DELIVERED',frames=outcome['delivery']['frames'],html=str(root/'delivery/index.html'))),flush=True)
        except Exception as exc:
            immutable_json(root/'delivery_failure.json',dict(error=str(exc),scene_accepted=False))
            from clothbenchagent.workspace_finalization import close_report
            with w.lock():close_report(w,True,dict(status='DELIVERY_FAILED',
                failure_sha256=file_digest(root/'delivery_failure.json')))
            print(json.dumps(dict(event='PLAYBACK_FAILED',error=str(exc))),flush=True)
            return 2
    elif a.render and (root/'workspace/owner/scene_result.json').exists():
        # Display retained failed states separately. No change to the failed
        # scene result, target selection, full-delivery obligation or exit code.
        from clothbenchagent.workspace_postprocess import failed_target_playback
        try:
            diagnostic=failed_target_playback(w)
            playback=diagnostic.get('diagnostic_playback',{})
            print(json.dumps(dict(event='FAILED_TARGET_PLAYBACK',status=diagnostic['status'],
                job=playback.get('job'),html=playback.get('html'),frames=playback.get('frames'),
                diagnostic_only=True,scene_accepted=False),ensure_ascii=False),flush=True)
        except Exception as exc:
            print(json.dumps(dict(event='FAILED_TARGET_PLAYBACK_UNAVAILABLE',error=str(exc),scene_accepted=False)),flush=True)
    return 0 if summary['status']=='TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED' else 2


if __name__=='__main__':sys.exit(main())
