"""Controlled Python driver edits; subprocess fixtures, not solver experiments."""
import copy
from pathlib import Path
import pytest

from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.scene_verifier.driver_patch import inspect_slots,validate_policy,prepare_operations
from clothbenchagent.scene_verifier.session import SceneSession
from tests.test_scene_package_pipeline import tmp_path,session_fixture,proposal_fixture


def fixture(tmp_path, source_pinned=False):
    base = session_fixture(tmp_path,offset=1,skill_mode='off')
    driver = Path(base.files['driver']['path'])
    engine = driver.with_name('engine.py')
    engine.write_text(driver.read_text().replace('config["offset"]','float(os.environ["CBA_TEST_OFFSET"])'))
    driver.write_text('SHIFT = 1\nimport os, runpy\nos.environ["CBA_TEST_OFFSET"] = str(SHIFT)\nrunpy.run_path("engine.py")\n')
    base.files['engine'] = {'path':str(engine),'category':'source'}
    for capability in base.capabilities['capabilities']:
        capability['source_refs'] = [{'path':'driver.py' if source_pinned else 'engine.py',
            'sha256':file_digest(driver if source_pinned else engine),
            'symbol':'SHIFT' if source_pinned else 'make_observations','line':1}]
    slot = {'semantic_field':'world_offset','allowed_values':[0,1,2],'check_ids':['alignment']}
    record = {'file_id':'driver','path':'driver.py','skeleton_sha256':inspect_slots(driver.read_text(),['SHIFT'])[1],
        'approved_by':'synthetic fixture owner, not a native port authorization',
        'source_review':'test driver consumes SHIFT only as X position; engine immutable','slots':{'SHIFT':slot}}
    base.plan['repair_policy']['python_driver_slots'] = [record]
    owner = SceneSession(tmp_path/'actual_run',base.instance,base.files,base.mapping_definition,
        base.capabilities,base.plan,base.repository_root,skill_mode='off')
    return owner,driver,record


def proposal(owner,context,after=0):
    value = proposal_fixture(owner,context)
    value.pop('procedure_id'); value.pop('procedure_version')
    value['operations'] = [{'operation':'python_driver_literal_replace','file_id':'driver','slot':'SHIFT','before':1,'after':after}]
    return value


def test_driver_patch_reexecutes_all_stages_with_new_identity(tmp_path):
    owner,driver,_ = fixture(tmp_path)
    result = owner.run(lambda context:proposal(owner,context))
    assert result['status']=='ACCEPTED',result['reason']
    assert result['repair_attempts']==1 and result['solver_executions']==4
    assert driver.read_text().startswith('SHIFT = 0\n')
    assert len({r['candidate_digest'] for r in owner.executions})==2
    assert [r['stage'] for r in owner.executions]==['loaded','loaded','probe','formal']


def test_source_binding_reaudit_failure_rolls_back_before_rejection(tmp_path):
    owner,driver,_ = fixture(tmp_path,source_pinned=True)
    original = driver.read_text()
    result = owner.run(lambda context:proposal(owner,context))
    assert result['status']!='ACCEPTED'
    assert result['repair_attempts']==3
    assert driver.read_text()==original
    assert all(e['details']['reason'].startswith('patch invalidates source') for e in owner.events if e['event']=='repair_rejected')


def test_third_driver_attempt_works_after_rejection_and_noop(tmp_path):
    owner,driver,_ = fixture(tmp_path)
    values = iter([999,1,0])
    result = owner.run(lambda context:proposal(owner,context,next(values)))
    assert result['status']=='ACCEPTED',result['reason']
    assert result['repair_attempts']==3 and result['solver_executions']==4
    assert any(e['event']=='repair_no_op' for e in owner.events)


@pytest.mark.parametrize('change',['physics','precision','unknown_slot','unapproved_value','extra_source','stale_before',
    'ambiguous','body_edit','missing_approval','symlink','unrelated'])
def test_driver_source_scope_is_not_arbitrary_code_permission(tmp_path,change):
    owner,driver,record = fixture(tmp_path)
    policy = copy.deepcopy(owner.plan['repair_policy'])
    spec = policy['python_driver_slots'][0]
    operation = {'operation':'python_driver_literal_replace','file_id':'driver','slot':'SHIFT','before':1,'after':0}
    if change=='physics': spec['slots']['SHIFT']['semantic_field']='dt'
    elif change=='precision': spec['slots']['SHIFT']['semantic_field']='precision'
    elif change=='unknown_slot': operation['slot']='KERNEL'
    elif change=='unapproved_value': operation['after']=999
    elif change=='extra_source': operation['source']='import subprocess'
    elif change=='stale_before': operation['before']=2
    elif change=='ambiguous': driver.write_text(driver.read_text()+'SHIFT = 1\n')
    elif change=='body_edit': driver.write_text(driver.read_text().replace('str(SHIFT)','str(0)'))
    elif change=='missing_approval': spec['approved_by']=''
    elif change=='unrelated': spec['slots']['SHIFT']['check_ids']=['contact']
    else:
        original = driver.with_name('original.py'); driver.rename(original); driver.symlink_to(original)
    with pytest.raises(ValueError):
        prepare_operations([operation],policy,owner.files,owner.instance,owner.repository_root,{'alignment'})


def test_pending_driver_journal_resumes_without_resetting_budget(tmp_path):
    owner,driver,_ = fixture(tmp_path)
    owner.evaluate_stage('loaded')
    operation = {'operation':'python_driver_literal_replace','file_id':'driver','slot':'SHIFT','before':1,'after':0}
    changes = prepare_operations([operation],owner.plan['repair_policy'],owner.files,owner.instance,owner.repository_root,{'alignment'})
    reservation = owner.ledger.reserve('interrupted_fixture',operation,owner.candidate_digest)
    owner.ledger.journal(reservation['number'],changes)
    driver.write_text(changes[0]['after'])
    resumed = SceneSession.resume(owner.root)
    assert resumed.attempts==1
    assert driver.read_text()==changes[0]['before']
