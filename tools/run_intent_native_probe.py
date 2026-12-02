"""Three-object CIPC outlet probe. NOT model-authored or full-scene acceptance.

Creates fresh diagnostic meshes with the registered rectangle generator, uses
the configured source-bound native binary and retains every child artifact.
No historical scene assets, model answers, or model-budget resets are used.
"""
import argparse
import json
import math
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest,digest,register_scene_package,instantiate_task
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.production_blender import cloth,write_obj
from clothbenchagent.scene_verifier.observations import extract_observations
from clothbenchagent.scene_verifier.checks import evaluate_checks


def protocol(meshes,expected,layout='two_pins',native_timeout=180,complete_state=False,probe_steps=2):
    """Owner-authored diagnostic obligations, not approval of the user text."""
    source=['engineering_outlet_protocol'];checks=[]
    roles={o['object_id']:dict(count=1,mode=o['mode'],representations=[o['representation']],source_refs=source) for o in meshes}
    phases={stage:dict(stage=stage,time_unit='s',start=0,end=end,max_sample_gap=.020000000001,time_tolerance=1e-12,source_refs=source)
        for stage,end in (('loaded',0),('probe',.02*probe_steps),('formal',.8 if layout=='layered_contact' else .1))}
    for stage in phases:
        for oid in roles:
            specs=[('boundary.effective_dofs',dict(expected=expected[oid],allowed=expected[oid],target_tolerance=1e-8,unit='m'),['constraint_dofs']),
                ('physics.collision_policy',dict(enabled=True,required_scope='self'),['effective_parameter']),
                ('physics.vector_parameter',dict(parameter='physics.gravity',expected=[0,-9.81,0],tolerance=1e-8,unit='m/s2',frame='world'),['effective_vector']),
                ('physics.vector_parameter',dict(parameter='motion.initial_velocity',expected=[0,0,0],tolerance=1e-8,unit='m/s',frame='world'),['effective_vector']),
                ('execution.stage_policy',dict(advance_physics=stage!='loaded',export_every_step=True,complete_sampling=True,dt=.02),['execution_state'])]
            for index,(pid,parameters,kinds) in enumerate(specs):
                cid=stage+'_'+oid+'_'+str(index)
                checks.append(dict(check_id=cid,requirement_refs=[cid],predicate_id=pid,predicate_version='1.0',subjects=[oid],
                    stage=stage,phase_ref=stage,parameters=parameters,evidence_requirements=kinds,mandatory=True,dependencies=[],source_refs=source))
            if complete_state:
                values={'material.density':(472.641509,'kg/m3'),'material.youngs_modulus':(8210,'Pa'),
                    'material.poisson_ratio':(.243,'1'),'material.thickness':(.000318,'m'),
                    'material.bending_multiplier':(100,'1'),'material.strain_limit':(1.0608,'1'),
                    'native.ipc_thickness':(.001,'m'),'native.ipc_offset':(0,'m')}
                for name,(value,unit) in values.items():
                    cid=stage+'_'+oid+'_'+name
                    tolerance=max(abs(value)*1e-10,1e-14)
                    checks.append(dict(check_id=cid,requirement_refs=[cid],predicate_id='physics.parameter_range',predicate_version='1.0',
                        subjects=[oid],stage=stage,phase_ref=stage,parameters=dict(parameter=name,minimum=value-tolerance,
                        maximum=value+tolerance,unit=unit),evidence_requirements=['effective_parameter'],mandatory=True,dependencies=[],source_refs=source))
        cid=stage+'_restart'
        checks.append(dict(check_id=cid,requirement_refs=[cid],predicate_id='execution.stage_policy',predicate_version='1.0',subjects=['left'],
            stage=stage,phase_ref=stage,parameters={'restart_from_initial':True},evidence_requirements=['execution_state'],mandatory=True,dependencies=[],source_refs=source))
    if layout=='layered_contact':
        def add(cid,pid,subjects,stage,parameters,kinds,phase_ref=None,version='1.0'):
            checks.append(dict(check_id=cid,requirement_refs=[cid],predicate_id=pid,predicate_version=version,subjects=subjects,
                stage=stage,phase_ref=phase_ref or stage,parameters=parameters,evidence_requirements=kinds,mandatory=True,dependencies=[],source_refs=source))
        for stage in ('loaded','probe','formal'):
            add(stage+'_inventory','object.inventory',list(roles),stage,{},['object_state'])
            add(stage+'_finite','numerical.finite_state',list(roles),stage,{'fields':['position','velocity','mass','body_force']},['numerical_state'])
        for oid in ('left','right','upper'):
            add(oid+'_motion','motion.displacement',[oid],'formal',dict(axis='y',sign=-1,minimum=.01,maximum=2,
                unit='m',reduction='excursion',center_definition='bbox_center'),['position'])
        add('obstacles_stationary','boundary.component_stationary',['obstacle','floor'],'formal',dict(tolerance=1e-10,unit='m'),['vertex_positions'])
        phases['contact_window']=dict(phases['formal'],start=.02)
        for a,b in (('left','obstacle'),('left','right'),('right','upper')):
            add(a+'_'+b+'_contact','interaction.contact_occurrence',[a,b],'formal',dict(metric='ipc_final_constraint_count',threshold=0,scope='sampled'),
                ['contact'],phase_ref='contact_window',version='1.1')
    assets=[dict(asset_id=o['object_id'],path=Path(o['path']).name,sha256=o['sha256'],visibility='construction',kind='development_mesh') for o in meshes]
    return dict(schema_version='1.0',package_id='intent_outlet_engineering_probe',package_version='1.0.0',definition_status='confirmed',
        sources={'engineering_outlet_protocol':dict(kind='engineering_port_test',visibility='construction',description=__doc__)},
        parameters={},roles=roles,phases=phases,checks=checks,assets=assets,references=[],metrics=[],
        requirements=[dict(requirement_id=c['check_id'],mandatory=True,source_refs=source) for c in checks],
        access=dict(cohort='shared_task',construction_asset_ids=[a['asset_id'] for a in assets]),
        budgets=dict(max_repair_attempts=3,max_solver_executions=3,max_solver_seconds=3*native_timeout,max_agent_calls=1,max_agent_seconds=1))


def layered_meshes(root):
    """Fresh procedural engineering scene; no historical meshes or animations."""
    from clothbenchagent.rounded_box import generate_rounded_box
    meshes=[];expected={}
    for oid,n,y,angle,dx in [('left',24,.9,-15,0),('right',32,1.0,8,-.04),('upper',40,1.1,25,.06),
                            ('obstacle',4,.3,0,.05),('floor',4,0,0,0)]:
        if oid=='obstacle':v,f=generate_rounded_box([.55,.6,.4],.06,4)
        else:v,f=cloth(dict(shape='rectangle',size=[2.5,2.5] if oid=='floor' else [1.4,1.2],segments=[n,n]))
        theta=math.radians(angle);c,s=math.cos(theta),math.sin(theta)
        v=[[c*x+s*z+dx,vy+y,-s*x+c*z] for x,vy,z in v]
        path=root/(oid+'.obj');write_obj(path,v,f);fixed=oid in ('floor','obstacle')
        meshes.append(dict(object_id=oid,path=str(path),sha256=file_digest(path),representation='rigid_surface' if fixed else 'cloth',
            mode='static' if fixed else 'free_dynamics',constraint_boxes=[]))
        expected[oid]=[dict(role=oid,index=0,vertex_id=i,axis=axis,kind='position',target=v[i][k])
            for i in (range(len(v)) if fixed else []) for k,axis in enumerate('xyz')]
    return meshes,expected


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('root','repository','build','native-python'):p.add_argument('--'+key,required=True)
    p.add_argument('--fault',choices=('none','extra_pin','wrong_gravity','native_material','native_rest','native_ipc_offset'),default='none')
    p.add_argument('--layout',choices=('two_pins','layered_contact'),default='two_pins')
    p.add_argument('--native-timeout',type=int,choices=(180,600,900),default=180)
    p.add_argument('--complete-state',action='store_true',help='Use the separately built fresh-state/material observation port')
    p.add_argument('--registered-dispatch',action='store_true',help='Exercise registered observer/profile dispatch and the real bridge CLI')
    a=p.parse_args();root=Path(a.root).absolute();repository=Path(a.repository).absolute();build=Path(a.build).absolute()
    if a.fault.startswith('native_') and not a.complete_state:raise ValueError('native state faults require the state port')
    if a.registered_dispatch and (not a.complete_state or a.fault!='none'):raise ValueError('registered dispatch probe requires the normal complete-state case')
    if root.exists() or root!=root.resolve():raise ValueError('new nonredirected probe directory required')
    if a.layout!='two_pins' and a.fault!='none':raise ValueError('fault controls are defined only for the two-pins diagnostic')
    root.relative_to(ROOT)
    from clothbenchagent.cipc_effective_port import PORT_ID,verify
    if a.complete_state:
        from clothbenchagent.cipc_state_port import PORT_ID
    verify(repository,build,PORT_ID)
    root.mkdir(parents=True)
    meshes=[];expected={}
    for oid,n,center in (() if a.layout=='layered_contact' else (('left',12,[-.6,1,0]),('right',16,[.6,1,.08]),('floor',4,[0,0,0]))):
        v,f=cloth(dict(shape='rectangle',size=[.8,.8] if oid!='floor' else [2.5,1.5],segments=[n,n]))
        v=[[point[0]+center[0],-point[2]+center[1],center[2]] for point in v] if oid!='floor' else v
        path=root/(oid+'.obj');write_obj(path,v,f)
        boxes=[] if oid=='floor' else [dict(minimum=[x,1,0],maximum=[x,1,1],coordinate_space='native_normalized_component_bounds') for x in (0,1)]
        meshes.append(dict(object_id=oid,path=str(path),sha256=file_digest(path),representation='rigid_surface' if oid=='floor' else 'cloth',
            mode='static' if oid=='floor' else 'dynamic_constraint',constraint_boxes=boxes))
        expected[oid]=[dict(role=oid,index=0,vertex_id=i,axis=axis,kind='position',target=v[i][k])
            for i in (range(len(v)) if oid=='floor' else [0,n]) for k,axis in enumerate('xyz')]
    if a.layout=='layered_contact':meshes,expected=layered_meshes(root)
    config=dict(schema='cipc-world-shell-regions-v4',objects=meshes,gravity=[0,-9.81,0],dt=.02,mu=.1,
        cloth=dict(density=472.641509,youngs_modulus=8210,poisson_ratio=.243,thickness=.000318,bending_multiplier=100,strain_limit=1.0608),
        ipc_thickness=.001,ipc_offset=0)
    if a.fault=='extra_pin':
        config['objects'][0]['constraint_boxes']=[dict(minimum=[0,1,0],maximum=[1,1,1],coordinate_space='native_normalized_component_bounds')]
    if a.fault=='wrong_gravity':config['gravity']=[9.81,0,0]
    immutable_json(root/'config.json',config)
    package=protocol(meshes,expected,a.layout,a.native_timeout,a.complete_state,5 if a.registered_dispatch else 2)
    registered=register_scene_package(package,root/'scene_registry',dict(author='execution-owner engineering outlet test, NOT scientific/user-text approval',
        confirmed_at='2026-11-04',package_digest=digest(package)))
    instance=instantiate_task(registered,asset_root=root)
    mapping=dict(instance_digest=instance['instance_digest'],candidate_digest=digest(config),combo_id=root.name,
        roles={oid:dict(object_ids=[oid]) for oid in expected})
    immutable_json(root/'instance.json',instance);immutable_json(root/'mapping.json',mapping)
    observer_identity=None;observer_config=None
    if a.registered_dispatch:
        from clothbenchagent.contracts.repository_profile import register_repository_profile
        from clothbenchagent.scene_verifier.observer_registry import session_observer_identity,observer_environment
        profile_path=ROOT/'clothbenchagent/repository_profiles/cipc_cpu_fresh_shell_20261105.json'
        profile=load(profile_path);registry=root/'repository_registry';roots={'repository':str(repository),'framework':str(ROOT)}
        registration=register_repository_profile(profile,registry,roots)
        observer_config=dict(adapter='cipc-shell-state-v1',center_definition='bbox_center',length_unit='m',effective_port=PORT_ID)
        reference=dict(registry_root=str(registry),profile_id=profile['profile_id'],profile_version=profile['profile_version'],
            profile_digest=registration['profile_digest'],roots=roots,observer_key='cipc_shell_state_v1',build_id='isolated_cpu_double')
        observer_identity=session_observer_identity(dict(native_observer=observer_config,repository_profile=reference,
            stages={s:dict(sources=[dict(path='observations/observations.jsonl',origin='runtime_export',adapter_id='cipc-native-jsonl-v1')]) for s in ('loaded','probe','formal')}),
            repository,{'binary':dict(category='library',path=str(next(build.glob('JGSL*.so'))))})
        immutable_json(root/'observer_identity.json',observer_identity)
    sources={path.relative_to(ROOT).as_posix():file_digest(path) for path in (ROOT/'clothbenchagent').rglob('*.py')}
    sources[Path(__file__).resolve().relative_to(ROOT).as_posix()]=file_digest(__file__)
    if a.fault.startswith('native_'):sources['tools/cipc_state_probe_child.py']=file_digest(ROOT/'tools/cipc_state_probe_child.py')
    for name,sha in sources.items():
        target=root/'source_snapshot'/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(str(ROOT/name),str(target))
        if file_digest(target)!=sha:raise ValueError('code changed during freeze')
    steps_by_stage={'loaded':0,'probe':5 if a.registered_dispatch else 2,'formal':40 if a.layout=='layered_contact' else 5}
    immutable_json(root/'probe_plan.json',dict(scope='owner-authored native outlet diagnostic, not model-authored pipeline',model_calls=0,solver_calls_planned=3,
        fault=a.fault,layout=a.layout,source_files=sources,steps=steps_by_stage,native_timeout_seconds=a.native_timeout,
        complete_state_port=a.complete_state,complete_scene_acceptance=False))
    bundles=[];receipts=[]
    for stage,steps in steps_by_stage.items():
        out=root/stage;out.mkdir();run_id=root.name+'_'+stage
        code='from clothbenchagent.cipc_shell_driver import run; from clothbenchagent.contracts.strict_io import load; import sys; run(load(sys.argv[1]),sys.argv[2],sys.argv[3],sys.argv[4],int(sys.argv[5]),effective_port=sys.argv[6],owner_output_limit_bytes=512*1024**2)'
        argv=[str(Path(a.native_python).absolute()),'-B','-c',code,str(root/'config.json'),str(repository),str(build),str(out),str(steps),PORT_ID]
        if a.fault.startswith('native_'):
            argv=[str(Path(a.native_python).absolute()),'-B',str(ROOT/'tools/cipc_state_probe_child.py'),
                str(root/'config.json'),str(repository),str(build),str(out),str(steps),PORT_ID,a.fault]
        env=dict(os.environ,CBA_RUN_ID=run_id,CBA_STAGE=stage,OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
        if a.registered_dispatch:
            argv=[str(Path(a.native_python).absolute()),'-B','-m','clothbenchagent.cipc_shell_driver','--config',str(root/'config.json'),
                '--repository',str(repository),'--build-directory',str(build),'--formal-steps',str(steps_by_stage['formal']),'--output-limit-mib','512']
            env=observer_environment(observer_config,dict(env,CBA_OUTPUT_DIR=str(out)),out)
        def limits():
            resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3))
            resource.setrlimit(resource.RLIMIT_CORE,(0,0))
        started=time.monotonic()
        timed_out=False;returncode=None
        with (out/'stdout.txt').open('xb') as stdout,(out/'stderr.txt').open('xb') as stderr:
            try:
                child=subprocess.run(argv,cwd=str(ROOT),env=env,stdout=stdout,stderr=stderr,timeout=a.native_timeout,preexec_fn=limits)
                returncode=child.returncode
            except subprocess.TimeoutExpired:
                # subprocess.run kills and waits for its direct native child.
                # Retain the budget event and partial artifacts, never accept.
                timed_out=True
        receipt=dict(stage=stage,returncode=returncode,timed_out=timed_out,seconds=time.monotonic()-started,argv=argv,run_id=run_id,
            instance_digest=instance['instance_digest'],candidate_digest=mapping['candidate_digest'],combo_id=mapping['combo_id'],mapping_digest=digest(mapping),
            artifacts={p.relative_to(out).as_posix():{'sha256':file_digest(p)} for p in out.rglob('*') if p.is_file()})
        if observer_identity:receipt['observer_identity']=observer_identity
        immutable_json(out/'execution.json',receipt);receipts.append(receipt)
        if timed_out or returncode:
            immutable_json(root/'probe_failure.json',dict(stage=stage,timed_out=timed_out,solver_calls=len(receipts),
                solver_seconds=sum(r['seconds'] for r in receipts),complete_scene_acceptance=False,model_calls=0))
            raise RuntimeError('native child failed or timed out; retained '+str(out))
        bundle=extract_observations(instance,mapping,receipt,out,[dict(path='observations/observations.jsonl',origin='runtime_export',adapter_id='cipc-native-jsonl-v1')])
        immutable_json(out/'evidence_bundle.json',bundle);bundles.append(bundle)
        if bundle['errors']:raise RuntimeError('native evidence extraction failed; retained '+str(out))
    if any(file_digest(ROOT/name)!=sha for name,sha in sources.items()):raise ValueError('code changed during native probe')
    combined=dict(bundles[-1],observations=[r for b in bundles for r in b['observations']])
    evaluated=evaluate_checks(instance,combined,mapping,'formal')
    immutable_json(root/'evaluation.json',evaluated)
    results=[dict(stage=r['stage'],object_id=r['binding_refs'][0]['object_ids'][0],
        predicate='complete_initial_state_restart' if r['expected'].get('restart_from_initial') else r['predicate_id'],
        parameter=r['expected'].get('parameter'),status=r['status'],observed=r['observed'],reason=r['reason']) for r in evaluated['checks']]
    result=dict(scope='real native outlet probe, NOT full agent pipeline or physical validation',model_calls=0,layout=a.layout,
        solver_calls=len(receipts),solver_seconds=sum(r['seconds'] for r in receipts),checks=results,
        implemented_checks_pass=all(r['status']=='PASS' for r in results if r['predicate']!='complete_initial_state_restart'),
        complete_scene_acceptance=evaluated['summary']['final_accepted'],source_snapshot_verified=True,fault=a.fault,
        evidence_path='extract_observations -> evaluate_checks; no predicate-only bypass')
    failed=[r for r in results if r['status']=='FAIL']
    expected_predicate={'extra_pin':'boundary.effective_dofs','wrong_gravity':'physics.vector_parameter'}.get(a.fault)
    result['expected_fault_detected']=bool(failed) and all(r['predicate']==expected_predicate for r in failed)
    if a.fault.startswith('native_'):
        expected={'complete_initial_state_restart'}
        if a.fault!='native_rest':expected.add('physics.parameter_range')
        result['expected_fault_detected']=(set(r['predicate'] for r in failed)==expected
            and all(r['stage']=='formal' for r in failed) and all(r['status'] in ('PASS','FAIL') for r in results))
    immutable_json(root/'probe_result.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='checks'},ensure_ascii=False),flush=True)
    return 0 if (result['implemented_checks_pass'] if a.fault=='none' else result['expected_fault_detected']) else 2


if __name__=='__main__':sys.exit(main())
