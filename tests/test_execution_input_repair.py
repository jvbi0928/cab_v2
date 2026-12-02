"""Synthetic subprocess fixtures; never counted as real C-IPC/model evidence."""
import copy
import json
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest, instantiate_task
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.scene_verifier.checks import build_diagnostic_feedback
from clothbenchagent.scene_verifier import execution_repair as module
from tests.test_scene_package_pipeline import tmp_path, session_fixture, package_fixture, registered


def fixture(tmp_path, skill_mode='off', approved=True):
    asset=tmp_path/'asset.obj'
    asset.write_text('synthetic fixture asset, not a cloth simulation\n')
    package=package_fixture()
    package['assets']=[{'asset_id':'fixture_asset','path':'asset.obj','sha256':file_digest(asset),'visibility':'construction'}]
    package['access']['construction_asset_ids']=['fixture_asset']
    instance=instantiate_task(registered(package),asset_root=tmp_path)
    base=session_fixture(tmp_path,instance=instance,skill_mode=skill_mode)
    repository=base.repository_root
    driver=Path(base.files['driver']['path'])
    engine=repository/'engine.py'
    engine.write_bytes(driver.read_bytes())
    driver.write_text('import json, pathlib, runpy\nconfig=json.loads(pathlib.Path("config.json").read_text())\n'
                      'pathlib.Path(config["asset_path"]).read_bytes()\nrunpy.run_path("engine.py")\n')
    for node in base.capabilities['capabilities']:
        node['source_refs']=[{'path':'engine.py','sha256':file_digest(engine),'symbol':'make_observations','line':1}]
    base.files['engine']={'category':'source','path':str(engine)}
    base.files['fixture_asset']={'category':'asset','path':str(asset),'sha256':file_digest(asset)}
    config=Path(base.files['config']['path'])
    value=json.loads(config.read_text()); value['asset_path']=str(repository/'absent.obj')
    config.write_text(json.dumps(value))
    base.plan['repair_policy']={'allowed_json_fields':{}}
    if approved:
        base.plan['repair_policy']['asset_path_repairs']=[dict(file_id='config',pointer='/asset_path',
             asset_file_id='fixture_asset',asset_id='fixture_asset')]
    return SceneSession(repository/'evidence',instance,base.files,base.mapping_definition,base.capabilities,
                        base.plan,repository,skill_mode=skill_mode)


def proposal(owner,context):
    feedback=context['feedback']; diagnosis=feedback['execution_repair']
    return dict(type='patch',candidate_digest=feedback['candidate_digest'],check_report_digest=feedback['check_report_digest'],
        check_ids=[],cause='synthetic path points to an absent file',causal_argument='source reads the configured asset_path before executing fixture engine',
        selection_reason='frozen registered input path only',alternatives=[],expected_effect='loader can read the registered fixture asset',
        recheck_ids=[c['check_id'] for c in owner.instance['checks']],
        cause_evidence=[diagnosis['stderr_ref'],{'path':'driver.py','sha256':file_digest(owner.files['driver']['path']),'locator':'line 3 asset read'}],
        operations=[dict(operation='json_field_replace',file_id='config',pointer='/asset_path',
            before=json.loads(Path(owner.files['config']['path']).read_text())['asset_path'],after=owner.files['fixture_asset']['path'])])


@pytest.mark.parametrize('mode',['on','off'])
def test_real_subprocess_exception_then_bounded_model_fixture_patch_and_full_regression(tmp_path,mode):
    owner=fixture(tmp_path,mode)
    result=owner.run(lambda c:proposal(owner,c))
    assert result['status']=='ACCEPTED',result
    assert result['repair_attempts']==1 and result['agent_calls']==1 and result['solver_executions']==4
    assert [e['stage'] for e in owner.executions]==['loaded','loaded','probe','formal']
    assert owner.executions[0]['returncode']==1 and all(e['returncode']==0 for e in owner.executions[1:])
    assert owner.reports[0]['summary']['mandatory_status_counts']['FAIL']==0
    assert len({e['candidate_digest'] for e in owner.executions})==2
    assert any(e['event']=='execution_repair_routing' for e in owner.events)


def test_no_permission_retains_execution_error_without_calling_model(tmp_path):
    owner=fixture(tmp_path,approved=False)
    def forbidden(context):raise AssertionError('unapproved call')
    result=owner.run(forbidden)
    assert result['status']=='ERROR' and result['reason']=='solver_execution_error'
    assert result['agent_calls']==result['repair_attempts']==0 and result['solver_executions']==1


@pytest.mark.parametrize('change',['timeout','signal','oom_code','identity','owner_error','native_error','log_tamper','wrong_exception','no_source_frame','wrong_missing_path'])
def test_other_execution_failures_do_not_open_asset_path_route(tmp_path,change):
    owner=fixture(tmp_path)
    owner.evaluate_stage('loaded')
    execution=copy.deepcopy(owner.executions[-1])
    if change=='timeout':execution['timed_out']=True
    elif change=='signal':execution['returncode']=-11
    elif change=='oom_code':execution['returncode']=137
    elif change=='identity':execution['inputs_unchanged']=False
    elif change=='owner_error':execution['error']='backend proof rejected'
    elif change=='native_error':execution['native_execution_diagnostics']=[{'category':'gpu_out_of_memory'}]
    else:
        path=Path(execution['output_dir'])/'stderr.txt'
        text=path.read_text()
        if change=='log_tamper':text+='tampered\n'
        elif change=='wrong_exception':text=text.replace('FileNotFoundError:','PermissionError:')
        elif change=='no_source_frame':text=text.replace(str(owner.files['driver']['path']),'unknown.py')
        else:text=text.replace('absent.obj','some_unapproved_path.obj')
        path.write_text(text)
        if change!='log_tamper':execution['artifacts']['stderr.txt']={'sha256':file_digest(path),'bytes':path.stat().st_size}
    assert module.diagnose(execution,owner.plan['repair_policy'],owner.files,owner.instance,owner.repository_root) is None


@pytest.mark.parametrize('change',['physics','wrong_asset','stale_before','source_edit','duplicate','fake_physical_fail','missing_log','missing_source','old_candidate'])
def test_patch_cannot_escape_input_restoration_boundary(tmp_path,change):
    owner=fixture(tmp_path); report=owner.evaluate_stage('loaded')
    feedback=build_diagnostic_feedback(report)
    feedback['execution_repair']=module.diagnose(owner.executions[-1],owner.plan['repair_policy'],owner.files,owner.instance,owner.repository_root)
    p=proposal(owner,{'feedback':feedback})
    if change=='physics':p['operations'][0]['pointer']='/gravity'
    elif change=='wrong_asset':p['operations'][0]['after']=owner.files['driver']['path']
    elif change=='stale_before':p['operations'][0]['before']='different'
    elif change=='source_edit':p['operations'][0]['operation']='python_driver_literal_replace'
    elif change=='duplicate':p['operations'].append(copy.deepcopy(p['operations'][0]))
    elif change=='fake_physical_fail':p['check_ids']=['objects']
    elif change=='missing_log':p['cause_evidence']=p['cause_evidence'][1:]
    elif change=='missing_source':p['cause_evidence']=p['cause_evidence'][:1]
    else:p['candidate_digest']='stale'
    with pytest.raises(ValueError):module.validate_patch(p,feedback,owner.plan['repair_policy'],owner.files,owner.instance,owner.repository_root)


def test_rejected_and_noop_submissions_share_three_attempt_budget(tmp_path):
    owner=fixture(tmp_path)
    def model(context):
        p=proposal(owner,context)
        if owner.agent_calls==1:p['operations'][0]['after']='unauthorized.obj'
        elif owner.agent_calls==2:p['operations']=[]
        return p
    result=owner.run(model)
    assert result['status']=='ACCEPTED',result
    assert result['repair_attempts']==result['agent_calls']==3 and result['solver_executions']==4


def test_forged_or_stale_diagnosis_cannot_be_applied(tmp_path):
    owner=fixture(tmp_path); report=owner.evaluate_stage('loaded')
    feedback=build_diagnostic_feedback(report)
    feedback['execution_repair']=module.diagnose(owner.executions[-1],owner.plan['repair_policy'],owner.files,owner.instance,owner.repository_root)
    p=proposal(owner,{'feedback':feedback})
    feedback['execution_repair']['execution_run_id']='forged'
    assert owner.attempt_repair(p,feedback,[]) is False
    assert owner.attempts==1 and json.loads(Path(owner.files['config']['path']).read_text())['asset_path'].endswith('absent.obj')


def test_changed_registered_asset_is_not_a_path_fix(tmp_path):
    owner=fixture(tmp_path)
    Path(owner.files['fixture_asset']['path']).write_text('changed asset')
    with pytest.raises(ValueError,match='unchanged'):module.validate_policy(owner.plan['repair_policy'],owner.files,owner.instance)


@pytest.mark.parametrize('mode',['off','on'])
def test_execution_route_crosses_shared_provider_boundary(tmp_path,monkeypatch,mode):
    from tests.test_shared_proposal_budget import shared_fixture
    owner=fixture(tmp_path,mode)
    shared,_=shared_fixture(tmp_path,'repair',task=owner.instance['instance_digest'],mode=mode)
    seen=[]
    def child(context,key):
        seen.append(context['task_type'])
        shared.child.last_receipt={'provider_key':key,'context_digest':digest(context),
            'charged':{'calls':1,'seconds':0,'tokens':3},'usage_basis':'synthetic integration fixture'}
        return proposal(owner,context)
    monkeypatch.setattr(shared.child,'invoke',child)
    result=owner.run(shared)
    assert result['status']=='ACCEPTED',result
    assert seen==['execution_input_repair']
    assert shared.summary()['totals']['calls']==1 and shared.summary()['totals']['tokens']==3
    assert result['repair_attempts']==1 and result['solver_executions']==4
