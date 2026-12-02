"""Fresh NL assets -> internal native composition -> real streamed target checks.

This does not use text_scene_runtime.bind or PlanConstruction. It deliberately
does not grant scene acceptance: full dynamics adjudication is the next stage.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.cipc_state_port import verify
from clothbenchagent.cipc_interface_probe import target_policy,execution_settings
from clothbenchagent.repository_investigation import revalidate_catalogue
from clothbenchagent.repository_probe_workflow import runtime_preflight,verify_authority
from clothbenchagent.native_target_composition import historical_knowledge,make_case,run
from clothbenchagent.model_provider_factory import provider


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('text','knowledge','implementation-snapshot','build','python','output'):p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--tokens',type=int,default=1500000)
    p.add_argument('--repairs',type=int,default=3)
    p.add_argument('--native-seconds',type=int,default=3600)
    p.add_argument('--preflight-only',action='store_true')
    p.add_argument('--stream-regression-only',action='store_true',help='Replay a retained INTERNAL small-fixture program to test the new stream port; no new model or target success')
    a=p.parse_args(argv)
    if not 0<=a.repairs<=3 or a.tokens<100000:p.error('0..3 repairs and explicit sufficient shared token grant required')
    if a.preflight_only and a.stream_regression_only:p.error('choose one validation-only mode')
    root=a.output.absolute()
    if root!=root.resolve() or root.exists() or not root.parent.is_dir():p.error('fresh canonical output under an existing parent required')
    if shutil.disk_usage(root.parent).free<6*1024**3:p.error('at least 6 GiB output reserve required')
    text=a.text.read_text().strip()
    if not text or len(text)>10000:p.error('bounded nonempty natural language required')
    catalogue=load(a.knowledge/'source_catalogue.json');revalidate_catalogue(catalogue)
    repository=Path(catalogue['scope']['authority']['repository_root']);build=a.build.resolve();python=a.python.resolve()
    if root==repository or repository in root.parents:p.error('output cannot be inside native source')
    from clothbenchagent.cipc_solver_policy import require_runtime
    require_runtime(repository,build,'full_state')
    port=verify(repository,build)
    knowledge=historical_knowledge(a.knowledge,a.implementation_snapshot,repository,build)
    from clothbenchagent.runtime_libraries import inventory
    from clothbenchagent.text_scene_runtime import engineering_policy
    libraries=inventory(load(build/'build_manifest.json')['dependency_hashes']);policy=engineering_policy(repository)
    settings=execution_settings(dict(mode='target_stream',max_steps=400,max_seconds=a.native_seconds,
        max_memory_bytes=8*1024**3,max_file_bytes=2*1024**3))
    implementation={str(path.relative_to(ROOT)):file_digest(path) for path in sorted((ROOT/'clothbenchagent').rglob('*'))
        if path.is_file() and path.suffix in ('.py','.json')}
    for name in ('run_native_target.py','run_natural_scene.py','observe_natural_scene.py','render_native_target.py','deliver_natural_scene.py',
                 'render_cipc_gallery.py','render_gallery_bright.py','render_shell_expansion.py','render_cipc_shell_trial.py'):
        path=ROOT/'tools'/name
        if path.exists():implementation['tools/'+name]=file_digest(path)
    root.mkdir()
    request=dict(schema_version='production-request-v1',request_id=root.name,original_text=text,
        units='m-s-kg',up_axis='y',handedness='right',source_refs=['original_text'])
    campaign=dict(root=str(root/'proposal_budget'),campaign_id=root.name,skill_mode='off',
        limits=dict(max_calls=6+1+a.repairs,max_seconds=900*(6+1+a.repairs),max_tokens=a.tokens))
    authority=dict(schema_version='native-target-authority-v1',purpose='fresh_target_composition_development',
        request=request,request_digest=digest(request),source_scope=catalogue['scope'],port=port,runtime_libraries=libraries,
        build_manifest_sha256=file_digest(build/'build_manifest.json'),build_result_sha256=file_digest(build/'build_result.json'),
        python=dict(path=str(python),sha256=file_digest(python)),implementation=implementation,campaign=campaign,
        policy=policy,execution=settings,maximum_repair_proposals=a.repairs,knowledge_digest=digest(knowledge),
        source_files={str(ROOT/k):v for k,v in implementation.items()},
        workflow_class='internal_agent_composed_native_target',
        source_boundary='Current approved native text only; historical INTERNAL fixture program explicitly reused. No former target driver or simulation output.',
        externally_authored_parts=['NL schema/compiler','Blender geometry tools','bounded native language and safety port','independent checks and observation port'],
        human_takeover_allowed=False,native_solver_core_writes_authorized=False,
        resource_scope='RLIMIT_AS/CPU/FSIZE and process-tree timeout; not cgroup RSS hard limit or total disk quota',
        physics_certified=False)
    authority['source_files'][str(a.text.resolve())]=file_digest(a.text)
    authority['source_files'][policy['native_material_source']['path']]=policy['native_material_source']['sha256']
    immutable_json(root/'authority.json',authority);immutable_json(root/'request.json',request)
    immutable_json(root/'engineering_policy.json',policy);immutable_json(root/'source_catalogue.json',catalogue)
    immutable_json(root/'historical_knowledge.json',knowledge)
    model=None;stage='runtime_preflight';summary=None
    try:
        preflight=dict(fixture=load(a.knowledge/'fixtures/case_0/fixture.json'))
        runtime_preflight(root/'runtime_preflight',repository,build,python,preflight,authority)
        if a.preflight_only:
            summary=dict(status='PREFLIGHT_ONLY',model_calls=0,native_target_steps=0,scene_accepted=False)
        elif a.stream_regression_only:
            stage='retained_fixture_stream_regression'
            from clothbenchagent.native_target_composition import execute
            from clothbenchagent.native_target_observation import evaluate
            from clothbenchagent.workflow_budget import WorkflowJournal
            case=dict(fixture=dict(preflight['fixture'],stationary_tolerance_m=1e-10,native_parameters={}),
                expected=load(a.knowledge/'fixtures/case_0/expected.json'))
            import copy
            replay=copy.deepcopy(knowledge['validated_example_program'])
            # Explicit EXTERNAL safety-port regression, never new autonomous
            # authorship. The disabled barrier leaves fixture physics unchanged.
            replay['setup']+= [dict(op='set',field=field,value=dict(call='JGSL.Vector2d',args=value))
                for field,value in [('s',[1.06,0.]),('kappa_s',[0.,0.])]]
            program=immutable_json(root/'owner_vector_regression_program.json',replay)
            immutable_json(root/'regression_authorship.json',dict(origin='external_framework_test',
                base_program_digest=digest(knowledge['validated_example_program']),added_fields=['s','kappa_s'],
                native_target=False,model_authored_extension=False))
            journal=WorkflowJournal(root/'stream_regression_budget',dict(scope='retained_fixture_replay_not_target'),
                dict(calls=1,seconds=settings['max_seconds']))
            execution=execute(root/'stream_regression',case,program,authority,repository,build,python,journal)
            checked=evaluate(case,root/'stream_regression',execution['identity'],root/'stream_regression_checks')
            summary=dict(status='STREAM_COMPATIBILITY_VERIFIED' if checked['status']=='TARGET_BINDING_VERIFIED' else 'STREAM_COMPATIBILITY_FAILED',
                model_calls=0,native_target_steps=0,native_fixture_steps=case['fixture']['steps'],scene_accepted=False,
                origin='Retained INTERNAL base plus explicitly OWNER-authored vector safety regression, not a new autonomous target trial',checks=checked,native_budget=journal.totals())
        else:
            from tools.run_natural_scene import author,frozen
            from clothbenchagent.scene_production import SceneProduction
            # Reuse only the solver-independent interpretation and asset path.
            # No old target adapter or candidate enters these calls.
            access=dict(repository_root=str(ROOT),file_ids={'driver':'source'},max_file_bytes=4096,max_total_bytes=4096)
            readers={s:provider(root,s,digest(request),campaign,access,[],120000) for s in ('author_extract','author_review')}
            model=readers['author_extract'];stage='natural_language_interpretation'
            plan,proposal,audit=author(root,authority,readers['author_extract'],readers['author_review'])
            print(json.dumps(dict(stage=stage,status='MODEL_READINGS_AGREE_NOT_GROUND_TRUTH')),flush=True)
            frozen(authority['source_files']);stage='fresh_asset_production'
            production_policy=dict(blender='/usr/local/bin/blender',blender_version='Blender 4.5.4 LTS',preview_fps=50,
                allowed_asset_ids=[],budgets=dict(max_tool_calls=34,max_wall_seconds=240,max_memory_bytes=8*1024**3,
                    max_disk_bytes=256*1024**2,max_outputs=200,max_asset_repairs=0,max_retries=0,max_agent_calls=0,max_agent_tokens=0))
            produced=SceneProduction(root/'production',request,production_policy,{},root).run(proposal,audit)
            if produced['status']!='PRODUCED':raise ValueError('fresh production failed: '+str(produced.get('reason',produced['status'])))
            frozen(authority['source_files']);stage='target_contract'
            case=make_case(plan,root/'production',policy,root/'target')
            target=dict(authority,case_digest=digest(case),production_result_sha256=file_digest(root/'production/production_result.json'),
                parent_authority_sha256=file_digest(root/'authority.json'))
            immutable_json(root/'target_authority.json',target)
            stage='internal_native_composition'
            model=provider(root,'native_composition',digest(request),campaign,catalogue['access'],[],300000)
            result=run(model,request,catalogue,knowledge,case,target_policy(),root/'composition',repository,build,python,target,a.repairs)
            frozen(authority['source_files']);verify_authority(target,build)
            summary=dict(status=result['status'],target_driver_composed=result['target_driver_composed'],scene_accepted=False,
                physics_certified=False,natural_language_only_scene_input=True,fresh_assets=len(produced['assets']),
                old_target_driver_reused=False,external_intervention_during_trial=False,
                interpretation='Two independent model readings agree; not independent semantic ground truth',
                composition_result_sha256=file_digest(root/'composition/result.json'),
                native_budget=result['native_budget'],repair_proposals_used=result['repair_proposals_used'])
    except Exception as exc:
        summary=dict(status='STOPPED',stage=stage,error=type(exc).__name__+': '+str(exc),scene_accepted=False,physics_certified=False)
    finally:
        if summary is None:summary=dict(status='INTERRUPTED',stage=stage,scene_accepted=False)
        if model is not None:
            summary['model_budget']=model.summary();immutable_json(root/'budget_summary.json',model.summary())
        summary['workflow_class']='internal_agent_composed_native_target'
        immutable_json(root/'result.json',summary)
    print(json.dumps(summary,ensure_ascii=False),flush=True)
    return 0 if summary['status'] in ('PREFLIGHT_ONLY','STREAM_COMPATIBILITY_VERIFIED','TARGET_EXECUTED_REVIEW_REQUIRED','TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED') else 2


if __name__=='__main__':sys.exit(main())
