"""Pilot plumbing tests, not real model outcomes."""
from collections import Counter
import pytest
from .test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import immutable_json
from tools import msc_completion_study as study
from tools.test_msc_real_model_reliability import prepare


def test_predeclared_denominators_and_counterbalanced_pairs():
    rows=study.definitions()
    assert len({r['id'] for r in rows})==12
    assert Counter((r['kind'],r['skill']) for r in rows)=={
        ('fresh','on'):3,('fresh','off'):3,('fault','on'):3,('fault','off'):3}
    for a,b in zip(rows[::2],rows[1::2]):
        assert {a['skill'],b['skill']}=={'on','off'}
        assert a['kind']==b['kind'] and a.get('fault_case')==b.get('fault_case')


def test_explicit_off_command_and_no_previous_assets(tmp_path):
    row=next(r for r in study.definitions() if r['kind']=='fresh' and r['skill']=='off')
    command=study.command(tmp_path,row)
    assert command[command.index('--skill')+1]=='off'
    assert '--prior-failed-run' not in command and '--baseline' not in command
    assert command[command.index('--budget-amendment')+1].endswith('fresh_authorization_off.json')


@pytest.mark.parametrize('mode',[None,'OFF',False])
def test_invalid_fault_treatment_rejected_before_reading_baseline(tmp_path,mode):
    with pytest.raises(ValueError,match='treatment'):
        prepare(tmp_path/'new',tmp_path/'absent',skill_mode=mode)


@pytest.mark.parametrize('field',['skill','procedures'])
def test_off_provenance_rejects_skill_leak(tmp_path,field):
    context={'skill_mode':'off','skill':None,'procedures':[]}
    context[field]=['forbidden Skill content']
    immutable_json(tmp_path/'repair_ledger/call_1/owner_context.json',context)
    with pytest.raises(ValueError,match='off context'):
        study.treatment_evidence(tmp_path,'off')


def test_off_provenance_accepts_common_contract(tmp_path):
    immutable_json(tmp_path/'repair_ledger/call_1/owner_context.json',{
        'skill_mode':'off','skill':None,'procedures':[],
        'capability_contract':{'operation':'object_motion_mode@1'}})
    assert len(study.treatment_evidence(tmp_path,'off'))==1


def test_unknown_interruption_is_not_implicitly_restarted(tmp_path,monkeypatch):
    row=study.definitions()[0]
    monkeypatch.setattr(study,'verify_lock',lambda root:{})
    (tmp_path/'dispatch'/row['id']).mkdir(parents=True)
    with pytest.raises(ValueError,match='reconciliation'):
        study.run_one(tmp_path,row)


def test_report_counts_not_run_and_dispatch_failure_separately(tmp_path,monkeypatch):
    rows=study.definitions()
    monkeypatch.setattr(study,'verify_lock',lambda root:{'trials':rows,'scope':'synthetic',
        'code_lock':{'digest':'synthetic'},'baseline':str(tmp_path/'baseline')})
    immutable_json(tmp_path/'dispatch'/rows[0]['id']/'receipt.json',{'returncode':1,'wall_seconds':1})
    result=study.report(tmp_path)
    assert result['trials'][0]['status']=='DISPATCH_FAILED'
    assert result['summary']['fresh_on']['planned']==3
    assert result['summary']['fresh_on']['not_run']==2
    assert result['summary']['fresh_on']['successful']==0
    assert not result['all_trials_concluded'] and not result['tokens_complete']
