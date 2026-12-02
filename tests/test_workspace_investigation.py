"""Mechanism tests. Synthetic references/choices are not autonomous successes."""
import copy
import json
import os
from pathlib import Path
import time

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench,invoke
from tests.test_workspace_scene import policy,plan,raw_reading
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.repository_reference import git_blob,reference_manifest,investigate,example_sources
from clothbenchagent.workspace_decisions import (PARAMETERS,commit_parameters,selected_choice,
    effective_requirements,record_decision,source_reference,validate_values)
from clothbenchagent.workspace_scene import reading_contract,normalize_reading,requirements,interpret,workspace_policy
from clothbenchagent.workspace_progress import progress,request_cancel,check_cancel
from clothbenchagent.workspace_knowledge import remember,import_note


def reference(tmp_path):
    repo=tmp_path/'repo';ref=tmp_path/'reference'
    for root in (repo,ref):
        for name,text in [('Library/solver.h','// original\n'),('Python/Drivers/base.py','pass\n'),
            ('Projects/FEMShell/example.py','print("original example")\n'),('Projects/FEMShell/batch.py','print("launch")\n')]:
            p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text)
    files=[p for p in ref.rglob('*') if p.is_file()]
    manifest=dict(schema_version='repository-reference-v1',upstream='https://example.invalid/synthetic',commit='1'*40,
        tree={p.relative_to(ref).as_posix():git_blob(p.read_bytes()) for p in files},
        downloaded={p.relative_to(ref).as_posix():file_digest(p) for p in files},
        examples=['Projects/FEMShell/example.py','Projects/FEMShell/batch.py'])
    immutable_json(ref/'reference.json',manifest)
    (repo/'Library/solver.h').write_text('// local change\n')
    (repo/'Projects/FEMShell/old_target_answer.py').write_text('print("must not leak")\n')
    return repo,ref


def parameter_workspace(tmp_path,explicit=None,native=None):
    source=tmp_path/'native';source.mkdir();(source/'material.py').write_text('# synthetic engineering evidence\n# E and bending coefficient are coupled\n')
    contract=dict(schema_version='agent-parameter-contract-v1',user_values=explicit or {},defaults_allowed=True)
    return create(tmp_path/'trial','Synthetic, not autonomous or physics acceptance evidence',{'native':str(source)},
        parameter_contract=contract,native=native)


def citation(w):
    p=w.root/'source/native/material.py'
    return dict(path='source/native/material.py',sha256=file_digest(p),start=1,end=2,quote='synthetic engineering evidence')


def candidate(w,**changes):
    values=dict(density=500.,youngs_modulus=20000.,poisson_ratio=.25,thickness=.001,
        bending_multiplier=1.,strain_limit=1.1,mu=.1,offset=0.,dhat2=1e-6,kappa_s=[1000.,0.])
    values.update(changes)
    row=dict(parameters=values,sources={k:[citation(w)] for k in PARAMETERS},rationale='Synthetic selection for protocol testing, not calibration.')
    (w.work/'selection.json').write_text(json.dumps(row))
    return row


def job(w,name='job_0001',kind='native',terminal=None):
    folder=w.owner/'jobs'/name;folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind=kind,seconds=1,argv=['python3','test.py'],input_inventory={}))
    if terminal:immutable_json(folder/'job_result.json',dict(status=terminal))
    return folder


def test_reference_exposes_original_examples_and_batch_but_not_local_target_answers(tmp_path):
    from tools.run_workspace_scene import native_sources
    repo,ref=reference(tmp_path)
    w=create(tmp_path/'trial','Synthetic example scope',native_sources(repo,ref))
    assert (w.root/'source/upstream_examples/example.py').is_file()
    assert (w.root/'source/local_examples/batch.py').is_file()
    assert not any('old_target_answer' in p for p in w.authority['source_inventory'])
    report=investigate(repo,ref)
    assert report['modified']==['Library/solver.h']
    assert report['local_only']==['Projects/FEMShell/old_target_answer.py']
    assert report['reference_status']=='PINNED_TEXT_COMPARISON'
    assert investigate(repo)['reference_status']=='UNAVAILABLE'


def test_reference_rejects_modified_download_and_symlink(tmp_path):
    repo,ref=reference(tmp_path);p=ref/'Projects/FEMShell/example.py'
    p.write_text('changed')
    with pytest.raises(ValueError,match='changed'):reference_manifest(ref)
    p.unlink();p.symlink_to(repo/'Projects/FEMShell/example.py')
    with pytest.raises(ValueError,match='redirected'):reference_manifest(ref)


def test_explicit_file_scope_is_bounded_and_rejects_redirects(tmp_path):
    source=tmp_path/'native';source.mkdir();(source/'ok.py').write_text('pass')
    (source/'secret.py').write_text('secret')
    w=create(tmp_path/'trial','test',{'files':[str(source/'ok.py')]})
    assert sorted(w.authority['source_inventory'])==['files/ok.py']
    (source/'link.py').symlink_to(source/'ok.py')
    with pytest.raises(ValueError):create(tmp_path/'bad','test',{'files':[str(source/'link.py')]})


def test_new_reader_extracts_authority_without_owner_parameter_answers(tmp_path):
    p=workspace_policy();request=dict(original_text='All synthetic fixture requirements.')
    raw=raw_reading();raw['parameter_requirements']=dict(values={'thickness':.001},sources={'thickness':request['original_text']},
        defaults_allowed=True,permission_quote=request['original_text'])
    c=reading_contract(request,p)
    assert 'parameter_requirements' in c['response_schema']
    assert 'ordinary_scene_execution_policy' not in c
    assert c['workspace_clock_policy']['default_dt_seconds']==.02
    assert not any('conflicting clocks remain unresolved' in s for s in c['instructions'])
    result=interpret(tmp_path,request,p,[lambda c:copy.deepcopy(raw),lambda c:copy.deepcopy(raw)])
    req=requirements(result,p)
    assert req['material'] is None and req['native_parameters'] is None
    assert req['parameter_contract']['user_values']=={'thickness':.001}
    assert req['dt']==.01
    assert '82100' not in json.dumps(c)
    assert 'cloth' not in p and 'native_material_source' not in p


@pytest.mark.parametrize('change',[lambda r:r.pop('parameter_requirements'),
    lambda r:r['parameter_requirements'].update(defaults_allowed='yes'),
    lambda r:r['parameter_requirements'].update(permission_quote='invented quote'),
    lambda r:r['parameter_requirements']['values'].update(thickness=-1),
    lambda r:r.update(unresolved=['unsupported material model'])])
def test_parameter_reader_does_not_erase_ambiguity_or_invent_permission(change):
    raw=raw_reading();raw['parameter_requirements']=dict(values={},sources={},defaults_allowed=True,
        permission_quote='All synthetic fixture requirements.')
    change(raw)
    with pytest.raises(ValueError):normalize_reading(dict(original_text='All synthetic fixture requirements.'),raw,dict(policy(),agent_parameter_selection=True))


def test_no_default_permission_remains_no_permission():
    raw=raw_reading();raw['material_policy']='explicit_physical_parameters'
    raw['parameter_requirements']=dict(values={'thickness':.001},sources={'thickness':'All synthetic fixture requirements.'},
        defaults_allowed=False,permission_quote=None)
    result,_=normalize_reading(dict(original_text='All synthetic fixture requirements.'),raw,dict(policy(),agent_parameter_selection=True))
    assert result['material_policy']=='explicit_physical_parameters'
    assert result['parameter_contract']['defaults_allowed'] is False


def test_choice_keeps_user_values_provenance_and_actual_job_binding(tmp_path):
    w=parameter_workspace(tmp_path,{'thickness':.001});candidate(w)
    result=commit_parameters(w,'work/selection.json');chosen=selected_choice(w)
    assert result['choice_digest']==digest(chosen)
    assert 'NOT_SCIENTIFIC' in result['evidence_status']
    req=dict(parameter_contract=w.authority['parameter_contract'],material=None,native_parameters=None)
    effective=effective_requirements(w,req,dict(engineering_choice=chosen))
    assert effective['material']['youngs_modulus']==20000 and req['material'] is None
    candidate(w,thickness=.002)
    with pytest.raises(ValueError,match='user parameter'):commit_parameters(w,'work/selection.json')
    with pytest.raises(ValueError,match='binding'):effective_requirements(w,req,{})
    job(w,terminal='PROCESS_FAILED');candidate(w,youngs_modulus=10000)
    with pytest.raises(ValueError,match='frozen'):commit_parameters(w,'work/selection.json')


def test_parameter_choice_can_be_revised_before_first_native_job_but_old_choices_retained(tmp_path):
    w=parameter_workspace(tmp_path);candidate(w);commit_parameters(w,'work/selection.json')
    candidate(w,youngs_modulus=10000);commit_parameters(w,'work/selection.json')
    assert len(list((w.owner/'engineering').glob('*.json')))==2
    assert selected_choice(w)['parameters']['youngs_modulus']==10000


@pytest.mark.parametrize('change',[lambda r:r.update(sha256='0'*64),lambda r:r.update(quote='fake'),
    lambda r:r.update(start=0),lambda r:r.update(end=999),lambda r:r.update(path='work/selection.json'),
    lambda r:r.update(path='source/task/requirements.json')])
def test_parameter_sources_must_be_real_authorized_lines(tmp_path,change):
    w=parameter_workspace(tmp_path);row=citation(w);change(row)
    with pytest.raises(ValueError):source_reference(w,row)


@pytest.mark.parametrize('name,value',[('density',0),('youngs_modulus',float('nan')),('thickness',True),
    ('mu',-1),('poisson_ratio',.5),('kappa_s',[1]),('kappa_s',[1,float('inf')]),('unknown',1)])
def test_parameter_safety_not_scene_presets(name,value):
    with pytest.raises(ValueError):validate_values({name:value},complete=False)


def test_new_parameter_contract_requires_commit_before_native_job(tmp_path,monkeypatch):
    w=parameter_workspace(tmp_path);w.authority['native']={'synthetic':True}
    with pytest.raises(ValueError,match='commit_parameters'):w.start_job(['python3','test.py'],1,native_assets=['work/mesh.obj'])
    assert not w.jobs()


def test_optional_decision_links_real_jobs_without_claiming_hypothesis_true(tmp_path):
    w=parameter_workspace(tmp_path);folder=job(w,kind='exploratory',terminal='PROCESS_FAILED')
    note=dict(question='Why failed?',hypothesis='An untested idea',next_action='Inspect source',expected_observation='A distinguishing result',
        sources=[citation(w)],jobs=['job_0001'])
    (w.work/'decision.json').write_text(json.dumps(note))
    r=record_decision(w,'work/decision.json')
    assert r['evidence_status']=='AGENT_HYPOTHESIS_NOT_VERIFIED_FACT'
    saved=json.loads((w.owner/'decisions/decision_0001.json').read_text())
    assert saved['job_evidence']['job_0001']['outcome_sha256']==file_digest(folder/'job_result.json')


def test_progress_is_worker_bound_and_never_guesses_internal_convergence(tmp_path):
    w=bench(tmp_path);folder=job(w);(folder/'native').mkdir()
    identity=dict(workspace_authority_digest=digest(w.authority))
    immutable_json(folder/'native_config.json',dict(identity=identity))
    now=time.monotonic()
    row=dict(identity=identity,phase='REQUESTED',call_id=4,operation='call',method='advance',completed_steps=2,
        native_time=.02,updated_monotonic=now-10,call_started_monotonic=now-20)
    immutable_json(folder/'native/progress.json',row)
    p=progress(w,'job_0001')
    assert p['active_call_seconds']>=20 and p['completed_steps']==2
    assert 'unavailable' in p['inner_iteration_metrics'] and 'converged' not in p
    row['identity']={};(folder/'native/progress.json').write_text(json.dumps(row))
    with pytest.raises(ValueError,match='identity'):progress(w,'job_0001')


def test_cancellation_is_bound_idempotent_and_does_not_signal_arbitrary_pids(tmp_path):
    w=bench(tmp_path);folder=job(w)
    r=request_cancel(w,'job_0001','No useful progress; preserve partial evidence')
    assert not r['cancelled'] and w.running()==['job_0001']
    assert request_cancel(w,'job_0001','repeat')['status']==r['status']
    with pytest.raises(RuntimeError,match='AGENT_REQUESTED_CANCEL'):check_cancel(w,folder)
    immutable_json(folder/'job_result.json',dict(status='CANCELLED'))
    assert request_cancel(w,'job_0001','repeat')['status']=='ALREADY_TERMINAL'
    with pytest.raises(ValueError):request_cancel(w,'../another_job','not allowed')


def test_repository_note_reuse_is_explicit_and_source_changes_invalidate(tmp_path):
    w=parameter_workspace(tmp_path)
    note=dict(topic='parameter_coupling',claim='Synthetic source states a coupling.',scope='This source only.',
        limitations='Not runtime tested.',sources=[citation(w)])
    (w.work/'note.json').write_text(json.dumps(note));r=remember(w,'work/note.json')
    path=w.root/r['path'];assert not (w.root/'evidence/knowledge').exists()
    imported=import_note(w,path)
    assert (w.root/imported['path']).exists()
    retained=json.loads((w.root/imported['path']).read_text())
    assert retained['semantic_neutrality_certified'] is False
    assert 'target_solution_reuse' not in retained
    (w.root/'source/native/material.py').write_text('new source')
    with pytest.raises(ValueError,match='identity'):import_note(w,path)


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='installed native repository and pinned upstream reference')
def test_installed_repository_projection_includes_launchers_without_local_gallery_answers(tmp_path):
    from tools.run_workspace_scene import native_sources,ROOT
    from tests.test_native_workspace import NATIVE
    repo=Path(NATIVE['repository']);ref=ROOT/'repository_references/cipc_upstream'
    manifest=reference_manifest(ref);report=investigate(repo,ref)
    w=create(tmp_path/'source_audit','OWNER source availability audit, no model or scene driver.',native_sources(repo,ref))
    w.verify();scope=w.authority['source_inventory']
    examples=[v['original_path'] for k,v in scope.items() if k.startswith('upstream_examples/')]
    assert sorted(examples)==sorted(str(ref/p) for p in manifest['examples'])
    assert any('batch' in Path(p).name for p in examples)
    local=[v['original_path'] for k,v in scope.items() if k.startswith('local_examples/')]
    assert all(Path(p).relative_to(repo).as_posix() in manifest['examples'] for p in local)
    assert not any(str(repo/p) in local for p in report['local_only'])
    comparisons=[v['original_path'] for k,v in scope.items() if k.startswith('upstream_comparison/')]
    assert any(p.endswith('/IMPLICIT_EULER.h') for p in comparisons)


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='real native process cancellation, no model')
def test_real_native_job_can_be_cancelled_with_progress_and_evidence_retained(tmp_path):
    from tests.test_native_workspace import NATIVE,DRIVER,mesh_text
    w=create(tmp_path/'trial','OWNER cancellation fixture, not autonomous scene evidence.',native=NATIVE)
    (w.work/'mesh.obj').write_text(mesh_text())
    # Pause after true native steps while the native context is still open.
    code=DRIVER.replace('    print(client.status())','    import time\n    print("WAITING_FOR_OWNER_CANCEL",flush=True)\n    time.sleep(30)')
    (w.work/'driver.py').write_text(code)
    name=w.start_job(['python3','driver.py'],45,native_assets=['work/mesh.obj'])['job']
    deadline=time.monotonic()+35;observed=False
    while time.monotonic()<deadline:
        state=w.poll(name,0,1)
        if (state.get('native_progress') or {}).get('completed_steps')==3:
            observed=True;break
        if state['status']!='RUNNING':break
        time.sleep(.05)
    assert observed,state
    r=request_cancel(w,name,'Synthetic controlled cancellation after three observed steps')
    assert r['status']=='CANCELLATION_REQUESTED_NOT_YET_TERMINAL'
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
        state=w.poll(name,0,1)
        if state['status']!='RUNNING':break
        time.sleep(.05)
    assert state['status']=='FINISHED' and state['result']['status']=='CANCELLED',state
    assert not state['result']['scene_accepted']
    assert (w.owner/'jobs'/name/'native/states.jsonl').is_file()
    from clothbenchagent.native_workspace import observations
    with pytest.raises(ValueError):list(observations(w,name))


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='real material readback against committed selection, no model')
@pytest.mark.parametrize('changed_material',[False,True])
def test_real_parameter_choice_is_checked_against_native_state_not_driver_claims(tmp_path,changed_material):
    from tests.test_native_workspace import NATIVE,DRIVER,mesh_text
    from clothbenchagent.workspace_scene import check_job
    w=parameter_workspace(tmp_path,{'youngs_modulus':20000.},native=NATIVE)
    candidate(w);commit_parameters(w,'work/selection.json')
    (w.work/'mesh.obj').write_text(mesh_text())
    # EXTERNAL regression fixture, never supplied as an internal agent answer.
    program=DRIVER.replace('    sim.withCollision=False',
        "    sim.withCollision=True\n    sim.mu=.1\n    sim.bendingStiffMult=1\n    sim.s=client.vector('JGSL.Vector2d',1.1,0)\n    sim.kappa_s=client.vector('JGSL.Vector2d',1000,0)")
    program=program.replace('    sim.initialize(500,20000,.25,.001,0)',
        '    sim.initialize(500,'+('10000' if changed_material else '20000')+',.25,.001,0)\n    sim.initialize_OIPC(.001,0)')
    (w.work/'driver.py').write_text(program)
    name=w.start_job(['python3','driver.py'],30,native_assets=['work/mesh.obj'])['job']
    deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        state=w.poll(name,0,1)
        if state['status']!='RUNNING':break
        time.sleep(.05)
    assert state['status']=='FINISHED' and state['result']['status']=='COMPLETE',state
    p=plan();g=p['groups'][0]
    g.update(geometry=dict(size=[.3,.2],segments=[4,3]),mode='free_dynamics',fixed_regions=[])
    g['placement']['center']=[0,.8,0]
    p.update(duration=.015,gravity=[0,-3,0],requested_execution=dict(dt=.005,output_interval=.005),
        parameter_contract=w.authority['parameter_contract'])
    req=requirements(p,workspace_policy())
    result=check_job(w,req,name,w.owner/'parameter_check')
    assert result['status']==('BINDING_REJECTED' if changed_material else 'TARGET_BINDING_VERIFIED'),result
    if changed_material:assert any('effective material differs: youngs_modulus' in i['error'] for i in result['issues'])
    assert result['engineering_choice_digest']==digest(selected_choice(w))
    assert result['effective_parameters']['youngs_modulus']==20000.
    assert not result['scene_accepted'] and not result['physics_certified']
