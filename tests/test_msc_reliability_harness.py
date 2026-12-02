import copy
import pytest
from tools.test_msc_real_model_reliability import CASES,plant,relocate
from tests.test_scene_package_pipeline import tmp_path


@pytest.mark.parametrize('case',list(CASES))
def test_planted_fault_changes_exactly_one_mode_and_keeps_input(case):
    initial={'objects':[{'object_id':'base','mode':'static'}]+[
        {'object_id':'layer_'+str(i),'mode':'free_dynamics'} for i in range(1,6)]+[
        {'object_id':'ball','mode':'free_dynamics'}], 'gravity':[0,-9.81,0]}
    saved=copy.deepcopy(initial)
    faulty,manifest=plant(initial,*CASES[case])
    index=int(manifest['pointer'].split('/')[2])
    assert initial==saved and initial!=faulty
    faulty['objects'][index]['mode']=manifest['original_value']
    assert faulty==initial


def test_relocation_only_changes_exact_source_paths_not_embedded_content():
    original={'entrypoint':'old/driver.py','rows':[{'path':'old/driver.py','sha256':'same'}],
              'description':'mentions old/driver.py but not a path field'}
    new=relocate(original,'old/driver.py','new/driver.py')
    assert new['entrypoint']==new['rows'][0]['path']=='new/driver.py'
    assert new['rows'][0]['sha256']=='same' and new['description']==original['description']
    assert original['entrypoint']=='old/driver.py'


def test_preprocess_rejection_is_zero_inference_not_an_incomplete_model_bill(tmp_path):
    from clothbenchagent.contracts.scene_package import immutable_json
    from tools.report_msc_reliability import token_usage
    immutable_json(tmp_path/'repair_ledger/call_1/receipt.json', {
        'usage_basis':'owner admission failed before provider process; no model invoked',
        'returncode':None,'charged':{'tokens':0}})
    result=token_usage(tmp_path)
    assert result['complete'] is True and result['total_tokens']==0
    assert result['calls'][0]['model_started'] is False


def test_unknown_empty_receipt_does_not_become_zero_model_use(tmp_path):
    from clothbenchagent.contracts.scene_package import immutable_json
    from tools.report_msc_reliability import token_usage
    immutable_json(tmp_path/'repair_ledger/call_1/receipt.json', {'returncode':None,'charged':{'tokens':0}})
    result=token_usage(tmp_path)
    assert result['complete'] is False
    assert result['calls'][0]['model_started'] is None


@pytest.mark.parametrize('started,expected', [([],False),([False],False),([None],None),
    ([False,None],None),([True],True),([None,True],True)])
def test_model_start_unknown_is_not_reported_as_proven_no_invocation(started,expected):
    from tools.report_msc_reliability import model_invocation_status
    assert model_invocation_status({'calls':[{'model_started':v} for v in started]}) is expected
