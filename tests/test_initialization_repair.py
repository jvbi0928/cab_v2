"""Synthetic control-flow/security tests, not native or model success evidence."""
import copy
import json
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import instantiate_task, file_digest
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.scene_verifier.checks import build_diagnostic_feedback
from clothbenchagent.scene_verifier import initialization_repair as repair
from clothbenchagent.scene_verifier.state_diagnostics import bounded_diff
from tests.test_scene_package_pipeline import tmp_path, session_fixture, package_fixture, registered


def fixture(tmp_path, mode='off', approved=True):
    reference=tmp_path/'reference.py'
    text=('FORMAL_E = 8210\nimport os, runpy\n'
          'os.environ["TEST_NATIVE_E"] = str(FORMAL_E if os.environ["CBA_STAGE"]=="formal" else 8210)\n'
          'runpy.run_path("engine.py")\n')
    reference.write_text(text)
    package=package_fixture()
    package['assets']=[dict(asset_id='reference',path='reference.py',sha256=file_digest(reference),visibility='construction')]
    package['access']['construction_asset_ids']=['reference']
    for stage in ('loaded','probe','formal'):
        cid=stage+'_E'
        package['requirements'].append(dict(requirement_id=cid,mandatory=True,source_refs=['fixture_protocol']))
        package['checks'].append(dict(check_id=cid,requirement_refs=[cid],predicate_id='physics.parameter_range',predicate_version='1.0',
            subjects=['cloth'],stage=stage,phase_ref=stage,parameters=dict(parameter='material.youngs_modulus',minimum=8210,maximum=8210,unit='Pa'),
            evidence_requirements=['effective_parameter'],mandatory=True,dependencies=[],source_refs=['fixture_protocol']))
    instance=instantiate_task(registered(package),asset_root=tmp_path)
    base=session_fixture(tmp_path,instance=instance,skill_mode=mode)
    driver=Path(base.files['driver']['path']); engine=driver.with_name('engine.py')
    engine.write_text(driver.read_text()+'''\nimport json, os, pathlib
out=pathlib.Path(os.environ['CBA_OUTPUT_DIR'])
raw=json.loads((out / "raw.json").read_text())
times=sorted(set(r['time'] for r in raw['observations']))
raw['observations'] += [dict(kind='effective_parameter',subjects=['cloth-runtime'],time=t,
    value=float(os.environ['TEST_NATIVE_E']),unit='Pa',time_unit='s',basis='runtime_effective',metric='material.youngs_modulus') for t in times]
(out / 'raw.json').write_text(json.dumps(raw))
''')
    driver.write_text(text.replace('FORMAL_E = 8210','FORMAL_E = 16420'))
    # Keep the frozen reference inside the repository used for causal refs.
    local=driver.with_name('reference.py'); local.write_bytes(reference.read_bytes())
    base.files.update(engine=dict(category='source',path=str(engine)),reference=dict(category='asset',path=str(local),sha256=file_digest(local)))
    for node in base.capabilities['capabilities']:
        node['source_refs']=[dict(path='engine.py',sha256=file_digest(engine),symbol='make_observations',line=1)]
    base.plan['repair_policy']={'allowed_json_fields':{}}
    if approved:
        base.plan['repair_policy']['initialization_restorations']=[dict(file_id='driver',path='driver.py',
            reference_file_id='reference',reference_asset_id='reference',approved_by='synthetic test owner',
            source_review='synthetic engine reads formal E; exact baseline restoration only',
            slots={'FORMAL_E':dict(semantic_field='material.youngs_modulus',diagnostic_keys=['parameter:material.youngs_modulus'],check_ids=['formal_E'])})]
    return SceneSession(tmp_path/'actual_run',instance,base.files,base.mapping_definition,base.capabilities,base.plan,base.repository_root,skill_mode=mode)


def proposal(owner,context):
    feedback=context['feedback']; fields=feedback['initialization_repair']['fields']
    return dict(type='patch',candidate_digest=feedback['candidate_digest'],check_report_digest=feedback['check_report_digest'],
        check_ids=sorted({cid for f in fields for cid in f['check_ids']}),cause='formal initialization literal differs from reviewed reference',
        causal_argument='synthetic engine reads the actual driver literal; reference restoration should restore the observed value',
        cause_evidence=[f[k] for f in fields for k in ('source_ref','reference_ref')],selection_reason='exact reviewed restoration',
        alternatives=['retain failure if reference is not applicable'],expected_effect='actual formal E becomes frozen target',
        recheck_ids=[c['check_id'] for c in owner.instance['checks'] if c['mandatory']],
        operations=[dict(operation='restore_initialization_literal',**{k:f[k] for k in ('file_id','slot','before','after')}) for f in fields])


def failed_feedback(owner):
    for stage in ('loaded','probe','formal'): report=owner.evaluate_stage(stage)
    assert report['summary']['stage_pass'] is False
    feedback=build_diagnostic_feedback(report)
    diagnostics,initialization=owner._initialization_feedback(report)
    feedback.update(state_diagnostics=diagnostics,initialization_repair=initialization)
    return feedback


@pytest.mark.parametrize('mode',['on','off'])
def test_one_way_restoration_real_subprocesses_and_full_regression(tmp_path,mode):
    owner=fixture(tmp_path,mode); result=owner.run(lambda c:proposal(owner,c))
    assert result['status']=='ACCEPTED',result
    assert result['agent_calls']==result['repair_attempts']==1
    assert result['solver_executions']==6
    assert [e['stage'] for e in owner.executions]==['loaded','probe','formal']*2
    assert len({e['candidate_digest'] for e in owner.executions})==2
    assert any(e['event']=='state_difference_diagnosed' for e in owner.events)
    assert owner.reports[2]['summary']['final_accepted'] is False


@pytest.mark.parametrize('change',['tune','stale','source_edit','duplicate','missing_reference','unrelated','partial_regression','fake_skill','old_candidate'])
def test_patch_cannot_expand_into_parameter_tuning_or_source_rewriting(tmp_path,change):
    owner=fixture(tmp_path); feedback=failed_feedback(owner); p=proposal(owner,{'feedback':feedback})
    if change=='tune':p['operations'][0]['after']=8209
    elif change=='stale':p['operations'][0]['before']=123
    elif change=='source_edit':p['operations'][0]['operation']='python_driver_literal_replace'
    elif change=='duplicate':p['operations'].append(copy.deepcopy(p['operations'][0]))
    elif change=='missing_reference':p['cause_evidence']=p['cause_evidence'][:1]
    elif change=='unrelated':p['check_ids']=['motion']
    elif change=='partial_regression':p['recheck_ids']=['formal_E']
    elif change=='fake_skill':p['procedure_id']='invented'
    else:p['candidate_digest']='old'
    with pytest.raises(ValueError):repair.validate_patch(p,feedback,owner.plan['repair_policy'],owner.files,owner.instance,owner.repository_root)


@pytest.mark.parametrize('change',['reference_changed','body_changed','duplicate_slot','no_review','unrelated_check','symlink'])
def test_frozen_reference_is_not_agent_writable_authority(tmp_path,change):
    owner=fixture(tmp_path); policy=copy.deepcopy(owner.plan['repair_policy']); row=policy['initialization_restorations'][0]
    driver=Path(owner.files['driver']['path']); reference=Path(owner.files['reference']['path'])
    if change=='reference_changed':reference.write_text(reference.read_text().replace('8210','16420'))
    elif change=='body_changed':driver.write_text(driver.read_text()+'print("unreviewed code")\n')
    elif change=='duplicate_slot':driver.write_text(driver.read_text()+'FORMAL_E = 3\n')
    elif change=='no_review':row['source_review']=''
    elif change=='unrelated_check':row['slots']['FORMAL_E']['check_ids']=['contact']
    else:
        original=driver.with_name('old.py'); driver.rename(original); driver.symlink_to(original)
    with pytest.raises(ValueError):repair.validate_policy(policy,owner.files,owner.instance,owner.repository_root)


def test_stale_diagnostic_rejected_without_write(tmp_path):
    owner=fixture(tmp_path); feedback=failed_feedback(owner); p=proposal(owner,{'feedback':feedback})
    feedback['state_diagnostics']['details'][0]['actual_bounds']=[0,0]
    before=Path(owner.files['driver']['path']).read_text()
    assert not owner.attempt_repair(p,feedback,[])
    assert Path(owner.files['driver']['path']).read_text()==before and owner.attempts==1


def test_three_attempts_include_rejection_and_noop(tmp_path):
    owner=fixture(tmp_path)
    def provider(context):
        p=proposal(owner,context)
        if owner.agent_calls==1:p['operations'][0]['after']=99
        elif owner.agent_calls==2:p['operations']=[]
        return p
    result=owner.run(provider)
    assert result['status']=='ACCEPTED',result
    assert result['repair_attempts']==result['agent_calls']==3 and result['solver_executions']==6


def test_interrupted_initialization_journal_rolls_back_and_retains_budget(tmp_path):
    owner=fixture(tmp_path); feedback=failed_feedback(owner); p=proposal(owner,{'feedback':feedback})
    patch=repair.validate_patch(p,feedback,owner.plan['repair_policy'],owner.files,owner.instance,owner.repository_root)
    reservation=owner.ledger.reserve('interrupted',p,owner.candidate_digest)
    owner.ledger.journal(reservation['number'],patch['changes'])
    change=patch['changes'][0]; Path(change['path']).write_text(change['after'])
    resumed=SceneSession.resume(owner.root)
    assert resumed.attempts==1 and Path(change['path']).read_text()==change['before']


def test_large_diff_retains_exact_counts_but_bounded_samples():
    result=bounded_diff([0]*20000,[1]*20000)
    assert result['difference_count']==20000 and len(result['samples'])==8 and result['samples_limited']
    assert len(json.dumps(result))<1600


def test_without_approved_reference_no_restoration_route(tmp_path):
    owner=fixture(tmp_path,approved=False); feedback=failed_feedback(owner)
    assert feedback['initialization_repair'] is None
    assert feedback['state_diagnostics']['details'][0]['actual_bounds']==[16420,16420]


def test_model_view_keeps_regression_ids_and_only_owner_selected_consumers(tmp_path):
    from clothbenchagent.model_context import compact_context,encoded
    owner=fixture(tmp_path); feedback=failed_feedback(owner)
    from clothbenchagent.agent_run import build_scene_agent_context
    from clothbenchagent.proposal_access import source_inventory
    context=build_scene_agent_context(owner.instance,owner.current_mapping,feedback,[],skill_mode='off',repair_policy=owner.plan['repair_policy'])
    context.update(input_inventory=owner.files,source_inventory=source_inventory(owner.files),feedback=feedback)
    original=copy.deepcopy(context)
    result=repair.bounded_context(context,owner.plan['repair_policy'])
    assert context==original
    assert set(result['source_inventory'])=={'driver','config'}
    assert {c['check_id'] for c in result['construction_view']['checks']}=={c['check_id'] for c in owner.instance['checks']}
    for a,b in zip(result['feedback']['issues'],feedback['issues']):
        assert a['observed']==b['observed'] and a['evidence_refs']==b['evidence_refs'] and a['expected']==b['expected']
    assert result['feedback']['state_diagnostics']==feedback['state_diagnostics']
    assert len(encoded(compact_context(result)))<128*1024


def test_duplicate_evidence_is_not_sent_twice_but_observations_and_actual_refs_stay():
    from clothbenchagent.contracts.scene_package import digest
    refs=[dict(path='native.jsonl',sha256='a'*64,locator='line:'+str(i)) for i in range(100)]
    issue=dict(check_id='bad',observed=[dict(time=0,value=123)],evidence_refs=refs,
        divergence={'evidence_refs':copy.deepcopy(refs),'scope':'observed symptom'},native_semantic_binding=dict(
            check_id='bad',evidence_kinds=['effective_parameter'],metric_id='material.E',reader_id='native',profile_digest='b'*64,
            metric_definition={'meaning':'retained only by owner'}))
    context=dict(feedback={'issues':[issue]},input_inventory={},source_inventory={})
    view=repair.bounded_context(context,{})
    result=view['feedback']['issues'][0]
    assert result['evidence_refs']==refs and result['observed']==issue['observed']
    assert result['divergence']['evidence_refs_view']['sha256']==digest(refs)
    assert result['native_semantic_binding']['original_sha256']==digest(issue['native_semantic_binding'])
    assert context['feedback']['issues'][0]==issue


@pytest.mark.parametrize('bad',['missing','timeout','changed_input','bad_sha','later_frame','wrong_adapter'])
def test_state_difference_reader_does_not_trust_unbound_artifacts(tmp_path,monkeypatch,bad):
    from clothbenchagent.scene_verifier.state_diagnostics import _initial
    from clothbenchagent import cipc_state_diagnostics
    path=tmp_path/'raw.jsonl';path.write_text('{}\n')
    ref=dict(run_id='run',path='raw.jsonl',sha256=file_digest(path),locator='line:1 (derived from native snapshot)',adapter_id='cipc-native-jsonl-v1')
    row=dict(raw_refs=[ref],source_stage='formal')
    execution=dict(run_id='run',stage='formal',returncode=0,timed_out=False,inputs_unchanged=True,output_dir=str(tmp_path),
        artifacts={'raw.jsonl':dict(sha256=file_digest(path))})
    monkeypatch.setattr(cipc_state_diagnostics,'initial_input',lambda *args: {'synthetic':True})
    if bad=='missing':execution['returncode']=1
    elif bad=='timeout':execution['timed_out']=True
    elif bad=='changed_input':execution['inputs_unchanged']=False
    elif bad=='bad_sha':path.write_text('{"changed":true}\n')
    elif bad=='later_frame':ref['locator']='line:2 (derived from native snapshot)'
    else:ref['adapter_id']='runtime-json-v1'
    with pytest.raises(ValueError):_initial(row,{'run':execution},tmp_path)


def test_new_profile_metric_names_equal_native_exports_and_old_revision_retained():
    from clothbenchagent.cipc_state_port import MATERIAL_UNITS
    root=Path(__file__).resolve().parents[1]/'clothbenchagent/repository_profiles'
    old=json.loads((root/'cipc_cpu_fresh_shell_20261105.json').read_text())
    new=json.loads((root/'cipc_cpu_fresh_shell_20261105_v1_1.json').read_text())
    assert old['profile_version']=='1.0.0' and new['profile_version']=='1.1.0'
    assert set(new['metrics'])==set(MATERIAL_UNITS)|{'initial_state'}
    assert new['builds']==old['builds'] and new['source_refs']==old['source_refs']


@pytest.mark.parametrize('mode',['off','on'])
def test_initialization_restoration_reaches_existing_shared_repair_budget(tmp_path,monkeypatch,mode):
    from tests.test_shared_proposal_budget import shared_fixture
    from clothbenchagent.contracts.scene_package import digest
    owner=fixture(tmp_path,mode)
    shared,_=shared_fixture(tmp_path,'repair',task=owner.instance['instance_digest'],mode=mode)
    seen=[]
    def child(context,key):
        seen.append((context['task_type'],context['repair_kind']))
        shared.child.last_receipt={'provider_key':key,'context_digest':digest(context),
            'charged':{'calls':1,'seconds':0,'tokens':3},'usage_basis':'synthetic shared-boundary test'}
        return proposal(owner,context)
    monkeypatch.setattr(shared.child,'invoke',child)
    result=owner.run(shared)
    assert result['status']=='ACCEPTED',result
    assert seen==[('diagnostic_scene_repair','initialization_restoration')]
    assert shared.summary()['totals']['calls']==1 and shared.summary()['totals']['tokens']==3
    assert result['solver_executions']==6 and result['repair_attempts']==1


@pytest.mark.parametrize('bad',['wrong_type','nested_refs','both'])
def test_real_model_observed_shape_errors_get_explicit_feedback_without_edit(tmp_path,bad):
    owner=fixture(tmp_path); feedback=failed_feedback(owner); p=proposal(owner,{'feedback':feedback})
    if bad in ('wrong_type','both'):p['type']='repair'
    if bad in ('nested_refs','both'):p['cause_evidence']=[dict(source_ref=p['cause_evidence'][0],reference_ref=p['cause_evidence'][1])]
    before=Path(owner.files['driver']['path']).read_text()
    assert not owner.attempt_repair(p,feedback,[])
    assert Path(owner.files['driver']['path']).read_text()==before
    diagnostic=owner.events[-1]['details']['proposal_validation']
    paths={e['path'] for e in diagnostic['errors']}
    if bad in ('wrong_type','both'):assert '/type' in paths
    if bad in ('nested_refs','both'):assert '/cause_evidence/0' in paths
    assert len(diagnostic['errors'])<=12


def test_declared_contract_matches_executable_shape_validator(tmp_path):
    from jsonschema import Draft4Validator
    owner=fixture(tmp_path); feedback=failed_feedback(owner); p=proposal(owner,{'feedback':feedback})
    schema=repair.proposal_contract()['patch_json_schema']
    Draft4Validator.check_schema(schema)
    assert not list(Draft4Validator(schema).iter_errors(p))
    assert schema['properties']['type']=={'enum':['patch']}
    assert schema['properties']['cause_evidence']['items']['additionalProperties'] is False
