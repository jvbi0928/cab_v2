"""Real native restoration studies, with explicit scripted versus model authorship.

Each retained case gets fresh meshes, a reviewed reference driver and an actual
corrupted initialization literal. It runs the ordinary registered SceneSession,
not a test-only evaluator. No reference solution is described as model-created.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json,register_scene_package,instantiate_task
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.repository_profile import register_repository_profile
from clothbenchagent.production_blender import cloth,write_obj
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.cipc_state_port import PORT_ID,BINARY,verify
from tools.run_intent_native_probe import protocol

NATIVE=Path('/home/gts/benchmark/projects/Codim-IPC-main')
BUILD=ROOT/'output/cipc_state_port_20261104_r02/build'
PYTHON=Path('/home/gts/anaconda3/envs/IPC/bin/python3.10')
CASES=('material','rest','ipc_offset','combined')
SLOTS={'FORMAL_E':('material.youngs_modulus',['parameter:material.youngs_modulus','state:material','state:hinge_stiffness']),
       'FORMAL_REST_DELTA':('native reference hinge angle',['state:edge_info']),
       'FORMAL_OFFSET':('native.ipc_offset',['parameter:native.ipc_offset','state:parameters'])}


def driver_text(values):
    return ('FORMAL_E = '+repr(values[0])+'\nFORMAL_REST_DELTA = '+repr(values[1])+'\nFORMAL_OFFSET = '+repr(values[2])+
        '\nimport sys\nfrom pathlib import Path\nsys.path.insert(0, '+repr(str(ROOT))+')\nsys.path.insert(0, str(Path(__file__).parent))\nfrom initialization_consumer import run_initialization_driver\n'+
        'run_initialization_driver(FORMAL_E, FORMAL_REST_DELTA, FORMAL_OFFSET, '+repr(str(NATIVE))+', '+repr(str(BUILD))+')\n')


def prepare(folder,case,model=False):
    verify(NATIVE,BUILD)
    folder.mkdir(parents=True,exist_ok=False)
    candidate=folder/'candidate';candidate.mkdir()
    helper=candidate/'initialization_consumer.py'
    helper.write_bytes((ROOT/'tools/initialization_repair_driver.py').read_bytes())
    meshes=[];expected={}
    for oid,n,center in (('left',12,[-.6,1,0]),('right',16,[.6,1,.08]),('floor',4,[0,0,0])):
        v,f=cloth(dict(shape='rectangle',size=[.8,.8] if oid!='floor' else [2.5,1.5],segments=[n,n]))
        v=[[p[0]+center[0],-p[2]+center[1],center[2]] for p in v] if oid!='floor' else v
        path=candidate/(oid+'.obj');write_obj(path,v,f)
        boxes=[] if oid=='floor' else [dict(minimum=[x,1,0],maximum=[x,1,1],coordinate_space='native_normalized_component_bounds') for x in (0,1)]
        meshes.append(dict(object_id=oid,path=str(path),sha256=file_digest(path),representation='rigid_surface' if oid=='floor' else 'cloth',
            mode='static' if oid=='floor' else 'dynamic_constraint',constraint_boxes=boxes))
        expected[oid]=[dict(role=oid,index=0,vertex_id=i,axis=axis,kind='position',target=v[i][k])
            for i in (range(len(v)) if oid=='floor' else [0,n]) for k,axis in enumerate('xyz')]
    config=dict(schema='cipc-world-shell-regions-v4',objects=meshes,gravity=[0,-9.81,0],dt=.02,mu=.1,
        cloth=dict(density=472.641509,youngs_modulus=8210,poisson_ratio=.243,thickness=.000318,bending_multiplier=100,strain_limit=1.0608),
        ipc_thickness=.001,ipc_offset=0)
    immutable_json(candidate/'config.json',config)
    reference=candidate/'approved_initialization.py';reference.write_text(driver_text([8210,0.,0.]),encoding='utf-8')
    values=[16420 if case in ('material','combined') else 8210,.001 if case in ('rest','combined') else 0.,
            .0001 if case in ('ipc_offset','combined') else 0.]
    driver=candidate/'driver.py';driver.write_text(driver_text(values),encoding='utf-8')
    package=protocol(meshes,expected,complete_state=True)
    package.update(package_id='initialization_restoration_engineering',package_version='1.0.0')
    # Explicit targeted protocol, frozen before execution. Geometry/constraint
    # diagnostics from the older 120-check study are not relabelled as these checks.
    package['checks']=[c for c in package['checks'] if c['predicate_id'] in ('physics.parameter_range','execution.stage_policy')]
    package['requirements']=[dict(requirement_id=c['check_id'],mandatory=True,source_refs=c['source_refs']) for c in package['checks']]
    package['assets'].append(dict(asset_id='approved_initialization',path=reference.name,sha256=file_digest(reference),visibility='construction',kind='reviewed_driver_reference'))
    package['access']['construction_asset_ids'].append('approved_initialization')
    package['budgets'].update(max_solver_executions=12,max_solver_seconds=900,max_agent_calls=3,max_agent_seconds=1800 if model else 30)
    registration=register_scene_package(package,folder/'scene_registry',dict(author='owner-reviewed fault recovery experiment; not scientific acceptance',
        confirmed_at='2026-11-05',package_digest=digest(package)))
    instance=instantiate_task(registration,asset_root=candidate)
    profile=load(ROOT/'clothbenchagent/repository_profiles/cipc_cpu_fresh_shell_20261105_v1_1.json')
    roots={'repository':str(NATIVE),'framework':str(ROOT)}
    preg=register_repository_profile(profile,folder/'repository_registry',roots)
    source_ref=dict(path=helper.relative_to(NATIVE).as_posix(),sha256=file_digest(helper),symbol='def run_initialization_driver',
        line=next(i for i,t in enumerate(helper.read_text().splitlines(),1) if t.startswith('def run_initialization_driver')))
    mapping=dict(instance_digest=instance['instance_digest'],combo_id=folder.name,repository_version=profile['repository']['version_identity']['value'],roles={})
    capabilities=dict(repository_version=mapping['repository_version'],capabilities=[])
    for obj in meshes:
        common=dict(capability_id=obj['object_id']+'.shell',field_path='objects[].mode',data_type='string',unit='1',entrypoint='run_initialization_driver')
        mapping['roles'][obj['object_id']]=dict(common,object_ids=[obj['object_id']],mode=obj['mode'],representation=obj['representation'],verified_features=[])
        capabilities['capabilities'].append(dict(common,status='supported',modes=[obj['mode']],representations=[obj['representation']],features=[],source_refs=[source_ref]))
    entries=[]
    for c in instance['checks']:
        material=c['predicate_id']=='physics.parameter_range'
        interface='effective_material' if material else 'completed_steps'
        observation='effective_material' if material else 'fresh_initial_state'
        entries.append(dict(requirement_id=c['check_id'],gap=None,
            operations=[dict(operation_id='material.assign@1' if material else 'time.configure@1',interface_id=interface,
                native_binding=profile['interfaces'][interface]['native_binding'],call_stage='initialize' if material else 'before_step',
                effect_chain=[dict(action='reinitialize' if material else 'completed_step',source_ref_ids=['bridge','driver_advance','state_reader'])],
                source_refs=[source_ref],effective_check_ids=[c['check_id']])],
            observations=[dict(check_id=c['check_id'],interface_id=observation,observer_key='cipc_shell_state_v1',reader_id='cipc-native-jsonl-v1',
                evidence_kinds=c['evidence_requirements'],metric_id=c['parameters'].get('parameter'))]))
    mapping['native_binding']=dict(schema_version='native-task-binding-v1',profile_digest=preg['profile_digest'],requirements=entries)
    files={'driver':dict(category='source',path=str(driver)),'config':dict(category='config',path=str(candidate/'config.json')),
        'reference':dict(category='asset',path=str(reference),sha256=file_digest(reference)),
        'native_python':dict(category='executable',path=str(PYTHON)),'native_binary':dict(category='library',path=str(next(BUILD.glob('JGSL*.so')))),
        'driver_consumer':dict(category='source',path=str(helper))}
    for obj in meshes: files[obj['object_id']]=dict(category='asset',path=obj['path'],sha256=obj['sha256'])
    for name,path in [('manifest',BUILD/'build_manifest.json'),('build_result',BUILD/'build_result.json'),
                      ('ctcd',BUILD/'ctcd.json'),('exporter',BUILD/'exporter.json'),('link',BUILD/'link.json')]:
        files[name]=dict(category='build_receipt',path=str(path))
    # Explicit full framework Python inventory and native Python driver sources.
    for i,path in enumerate(sorted((ROOT/'clothbenchagent').rglob('*.py'))):files['framework_'+str(i)]=dict(category='source',path=str(path))
    for i,path in enumerate(sorted((NATIVE/'Python').rglob('*.py'))):files['native_source_'+str(i)]=dict(category='source',path=str(path))
    launcher=ROOT/'tools/launch_cipc_native.py';files['launcher']=dict(category='source',path=str(launcher))
    slots={}
    for name,(semantic,keys) in SLOTS.items():
        ids=[c['check_id'] for c in instance['checks'] if c['stage']=='formal' and
             (c['parameters'].get('restart_from_initial') or 'parameter:'+c['parameters'].get('parameter','') in keys)]
        slots[name]=dict(semantic_field=semantic,diagnostic_keys=keys,check_ids=ids)
    plan=dict(evidence_basis='measured_solver_run',dependency_inventory_confirmed=True,
        native_observer=dict(adapter='cipc-shell-state-v1',center_definition='bbox_center',length_unit='m',effective_port=PORT_ID),
        repository_profile=dict(registry_root=str(folder/'repository_registry'),profile_id=profile['profile_id'],profile_version=profile['profile_version'],
            profile_digest=preg['profile_digest'],roots=roots,observer_key='cipc_shell_state_v1',build_id='isolated_cpu_double'),
        execution_contract=dict(schema_version='native-execution-contract-v1',requested_backend='cpu',precision='double',binary_file_id='native_binary',
            proof_id='cipc-shell-state-cpu-v1',build_reference=dict(kind='cipc-isolated-build-v1',manifest_file_id='manifest',result_file_id='build_result',command_file_ids=['ctcd','exporter','link'])),
        execution_environment=dict(cohort='exposed_native_restoration_engineering',os=sys.platform,hardware=os.uname().machine,threads=1,gpu='not_applicable',
            time_step=.02,resolution='12x12 and 16x16 cloth cells, fixed floor',stopping_criteria='loaded 0, probe 2, formal 5 native steps'),
        repair_policy=dict(allowed_json_fields={},initialization_restorations=[dict(file_id='driver',path=driver.relative_to(NATIVE).as_posix(),
            reference_file_id='reference',reference_asset_id='approved_initialization',consumer_file_ids=['driver_consumer'],slots=slots,approved_by='execution owner, current user-approved fault study',
            source_review='Review tools/initialization_repair_driver.py: formal E invokes native initialization; rest delta adds to actual first hinge rest angle; offset is the actual native operand. Only restore the frozen driver literals.')]),
        stages={s:dict(argv=[str(PYTHON),str(launcher),'--repository',str(NATIVE),'--binary',files['native_binary']['path'],'--binary-sha256',BINARY,
            '--driver',driver.relative_to(NATIVE).as_posix(),'--config',files['config']['path']],cwd=str(candidate),timeout_seconds=180,
            sources=[dict(path='observations/observations.jsonl',origin='runtime_export',adapter_id='cipc-native-jsonl-v1')]) for s in ('loaded','probe','formal')})
    for name,value in [('instance',instance),('input_inventory',files),('mapping',mapping),('capabilities',capabilities),('plan',plan)]:immutable_json(folder/(name+'.json'),value)
    immutable_json(folder/'fault_manifest.json',dict(case=case,planted_values=values,model_authored_fault=False,
        reviewed_reference_visible=True,scope='known-reference recovery, not blind repair or from-scratch generation'))


def scripted_proposal(context):
    """Transparent deterministic mechanism control. Never reported as a model."""
    f=context['feedback']; fields=f['initialization_repair']['fields']
    return dict(type='patch',candidate_digest=f['candidate_digest'],check_report_digest=f['check_report_digest'],
        check_ids=sorted({cid for r in fields for cid in r['check_ids']}),cause='task driver literal differs from approved initialization',
        causal_argument='Native differences match the reviewed driver consumer; restoring reference is tested by fresh native runs.',
        cause_evidence=[r[k] for r in fields for k in ('source_ref','reference_ref')],selection_reason='scripted exact-reference control',
        alternatives=[],expected_effect='native effective parameters and initial state return to the frozen task',
        recheck_ids=[c['check_id'] for c in context['frozen_instance']['checks'] if c['mandatory']],
        operations=[dict(operation='restore_initialization_literal',**{k:r[k] for k in ('file_id','slot','before','after')}) for r in fields])


def run(folder,model_campaign=None,revision=None,budget_amendment=None):
    os.environ.update(OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    instance=load(folder/'instance.json'); files=load(folder/'input_inventory.json'); plan=load(folder/'plan.json')
    provider=None; evidence=folder; supplement=None; history=None
    if budget_amendment and revision!='schema_contract_r04':
        raise ValueError('model-call supplement belongs only to the explicit schema retest')
    if revision:
        if not model_campaign or revision not in ('routing_fix_r02','context_budget_r03','schema_contract_r04'):raise ValueError('explicit reviewed revision only')
        prior=folder if revision=='routing_fix_r02' else folder/('context_budget_r03' if revision=='schema_contract_r04' else 'routing_fix_r02')
        previous=load(prior/'result.json')
        evidence=folder/revision
        if revision=='schema_contract_r04':
            from tools.initialization_repair_supplement import prepare_supplement,verify_history
            if not budget_amendment:raise ValueError('explicit user-authorized three-call supplement required')
            authorization=load(budget_amendment)
            supplement,history=prepare_supplement(evidence,folder,model_campaign,authorization)
            if (load(folder/'fault_manifest.json')['case']!='combined' or
                    Path(files['driver']['path']).read_text()!=driver_text([16420,.001,.0001]) or
                    Path(files['reference']['path']).read_text()!=driver_text([8210,0.,0.])):
                raise ValueError('same unmodified faulty driver and approved reference required')
        else:
            expected=('ValueError: proposal routed to the wrong shared budget stage' if revision=='routing_fix_r02'
                      else 'provider stopped live before more work: initial_response_reserve_unavailable')
            if previous['reason']!=expected or previous['repair_attempts']:
                raise ValueError('revision requires retained pre-provider routing failure with no edits')
        evidence.mkdir(exist_ok=False)
        if history:
            immutable_json(evidence/'authorization.json',authorization)
            immutable_json(evidence/'history.json',history)
            verify_history(history)
        immutable_json(evidence/'revision.json',dict(previous_result=str(prior/'result.json'),sha256=file_digest(prior/'result.json'),
            reason=('User-approved bounded model-call supplement to test the explicit response schema; old costs retained, no token/time grant.' if history else
                    'Reviewed framework-only correction; task/target/driver unchanged, same durable model budget. Explicit local solver supplement for context-budget revision.'),
            implementation={str(p.relative_to(ROOT)):file_digest(p) for p in (ROOT/'clothbenchagent').rglob('*.py')},
            runner_sources={str(p.relative_to(ROOT)):file_digest(p) for p in (Path(__file__).resolve(),ROOT/'tools/initialization_repair_supplement.py')},
            previous_solver_executions=previous['solver_executions'],previous_provider_attempts=previous.get('provider_attempts',0),previous_model_starts=previous.get('model_calls',0) if history else 0,
            accounting_correction='The first result used provider selection as real_model_used; no model actually started in either preflight failure. Child usage audits and unchanged provider totals establish this.'))
    if model_campaign:
        from tools.run_msc_from_zero import provider as make_provider
        campaign=supplement or load(model_campaign/'pipeline_plan.json')['campaign']
        # Older revisions reuse the original ledger. The explicit supplement
        # carries its remaining token/time balance with a separately bound
        # three-call authorization; it never rewrites the old authority.
        plan['execution_budget']=campaign['execution_budget']
        if revision in ('context_budget_r03','schema_contract_r04'):
            # Additional local simulation validation explicitly separated from
            # the original model allowance; never refund earlier solver runs.
            plan['execution_budget']=dict(schema_version='execution-budget-v1',root=str(evidence/'solver_budget'),task_id=evidence.name,
                limits=dict(production_runs=0,solver_runs=12 if history else 6,proposal_calls=0,tool_calls=0,tokens=0,active_seconds=900))
            immutable_json(evidence/'local_solver_allowance.json',dict(authority=plan['execution_budget'],
                scope='local validation only; model calls have a separate frozen authority',
                prior_model_study_solver_executions=history['old_combined_solver_starts'] if history else load(folder/'result.json')['solver_executions']+previous['solver_executions']))
        immutable_json(evidence/'model_budget_binding.json',dict(previous_plan=str(model_campaign/'pipeline_plan.json'),
            sha256=file_digest(model_campaign/'pipeline_plan.json'),campaign=campaign,
            scope='explicit call supplement; only remaining old tokens and model time' if history else 'new fault study uses only unspent existing budget'))
        access=dict(repository_root=str(NATIVE),file_ids={'driver':'source','config':'config','driver_consumer':'source'},
                    max_file_bytes=256*1024,max_total_bytes=768*1024)
        if revision and not history:
            from clothbenchagent.shared_proposal_budget import SharedProposalCommand
            provider=SharedProposalCommand(folder/'repair_command.json',folder/'unused',ROOT,campaign['limits']['max_seconds'])
        else:
            provider=make_provider(evidence,'repair',instance['instance_digest'],campaign,access,[Path(files['reference']['path'])])
        before_budget=provider.summary()
        immutable_json(evidence/'model_budget_before.json',before_budget)
    owner=SceneSession(evidence/'session',instance,files,load(folder/'mapping.json'),load(folder/'capabilities.json'),plan,NATIVE,skill_mode='off')
    def control(context):
        context=dict(context,frozen_instance=instance)
        return scripted_proposal(context)
    result=owner.run(provider if provider else control)
    summary={k:result.get(k) for k in ('status','reason','repair_attempts','agent_calls','agent_seconds','solver_executions','solver_seconds')}
    audits=[load(p) for p in provider.child.root.glob('call_*/output/codex_usage_audit.json')] if provider else []
    starts=sum(a.get('model_started') is True for a in audits)
    summary.update(real_model_used=bool(starts),proposal_authorship=('real_model' if starts else 'provider_not_started') if provider else 'scripted_mechanism_control',
        model_calls=starts,
        retained_initial_failures=[r['check_id'] for report in owner.reports[:3] for r in report['checks'] if r['status']=='FAIL'],
        final_counts=owner.reports[-1]['summary']['mandatory_status_counts'] if owner.reports else {},
        backend_statuses=[r.get('status') for r in result['backend_receipts']],
        scope='known-reference initialization restoration, not complete text-to-scene or blind solver repair')
    if provider:
        summary['proposal_budget']=provider.summary()
        summary['provider_attempts']=summary['proposal_budget']['totals']['calls']-before_budget['totals']['calls']
        summary['model_usage']=dict(input_tokens=sum(a['input_tokens'] for a in audits),output_tokens=sum(a['output_tokens'] for a in audits),
            complete=all(a.get('complete') is True or a.get('model_started') is False for a in audits))
    if history:
        verify_history(history)
        summary['history_unchanged']=True
        summary['cumulative_repair_model_starts']=history['old_repair_model_starts']+starts
        summary['cumulative_repair_tokens']=history['old_repair_input_tokens']+history['old_repair_output_tokens']+sum(a['input_tokens']+a['output_tokens'] for a in audits)
        summary['cumulative_combined_solver_starts']=history['old_combined_solver_starts']+summary['solver_executions']
        from clothbenchagent.execution_budget import ExecutionBudget
        summary['model_execution_budget']=ExecutionBudget(campaign['execution_budget']).summary()
        summary['local_solver_budget']=ExecutionBudget(plan['execution_budget']).summary()
    immutable_json(evidence/'result.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('proposal_budget','model_execution_budget','local_solver_budget')},ensure_ascii=False),flush=True)
    return summary


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True)
    p.add_argument('--case',choices=CASES,required=True);p.add_argument('--model-campaign')
    p.add_argument('--revision',choices=['routing_fix_r02','context_budget_r03','schema_contract_r04'])
    p.add_argument('--budget-amendment',help='Explicit retained-history user authorization for schema retest only')
    a=p.parse_args();folder=Path(a.root).absolute();folder.relative_to(NATIVE/'cba_initialization_studies')
    if folder!=folder.resolve():raise ValueError('nonredirected study root required')
    if a.budget_amendment and a.revision!='schema_contract_r04':raise ValueError('supplement is not a fresh-run grant')
    if not a.revision:prepare(folder,a.case,bool(a.model_campaign))
    result=run(folder,Path(a.model_campaign).resolve() if a.model_campaign else None,a.revision,a.budget_amendment)
    return 0 if result['status']=='ACCEPTED' else 2


if __name__=='__main__':sys.exit(main())
