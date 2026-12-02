"""Asset-vs-driver routing and unchanged semantics/budget unit contracts."""
import copy
from pathlib import Path
import pytest
from .test_scene_package_pipeline import tmp_path,instance_fixture
from clothbenchagent.production_blender import cloth
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.asset_revision import mesh_difference,remaining_budgets,check_instance_revision,tree_hashes
from clothbenchagent.workflow_budget import WorkflowBudgetExceeded


def mesh(segments):
    vertices,faces=cloth({'shape':'rectangle','size':[1,1],'segments':segments})
    return {'vertices':vertices,'faces':faces,'tets':[]}


def reseal(instance):
    instance.pop('instance_digest',None); instance['instance_digest']=digest(instance)
    return instance


def test_same_vertex_count_and_bounds_do_not_hide_wrong_actual_tessellation():
    reference,wrong=mesh([20,20]),mesh([8,48])
    assert len(reference['vertices'])==len(wrong['vertices'])==441
    for axis in range(3):
        assert min(v[axis] for v in reference['vertices'])==min(v[axis] for v in wrong['vertices'])
        assert max(v[axis] for v in reference['vertices'])==max(v[axis] for v in wrong['vertices'])
    result=mesh_difference(wrong,reference,1e-6)
    assert result['vertex_count_matches'] and not result['topology_matches'] and not result['matches']
    assert mesh_difference(reference,reference,1e-6)['matches']


def test_legal_roundoff_and_changed_source_geometry_are_distinguished():
    reference=mesh([2,2]); nearby=copy.deepcopy(reference)
    nearby['vertices'][1][0]+=5e-7
    assert mesh_difference(nearby,reference,1e-6)['matches']
    nearby['vertices'][1][0]+=.01
    assert not mesh_difference(nearby,reference,1e-6)['matches']


def test_new_version_clamps_every_predecessor_downstream_counter():
    old=instance_fixture()
    card={'agent_calls':1,'agent_seconds':1.2,'solver_executions':1,'solver_seconds':2.2,'repair_attempts':1}
    left=remaining_budgets(old,card)
    assert left['max_agent_calls']==old['budgets']['max_agent_calls']-1
    assert left['max_agent_seconds']==old['budgets']['max_agent_seconds']-2
    assert left['max_solver_executions']==old['budgets']['max_solver_executions']-1
    assert left['max_solver_seconds']==old['budgets']['max_solver_seconds']-3
    assert left['max_repair_attempts']==old['budgets']['max_repair_attempts']-1
    card['solver_executions']=old['budgets']['max_solver_executions']
    with pytest.raises(WorkflowBudgetExceeded): remaining_budgets(old,card)


@pytest.mark.parametrize('change',['check','mode','budget','asset_identity','same_version'])
def test_revision_cannot_relax_task_or_refresh_budgets(change):
    old=instance_fixture(); new=copy.deepcopy(old); left=copy.deepcopy(old['budgets'])
    left['max_solver_executions']-=1
    new.update(package_version='new-revision',package_digest='new-materialized-package',budgets=left)
    if change=='check': new['checks'][0]['mandatory']=False
    elif change=='mode': next(iter(new['roles'].values()))['mode']='static'
    elif change=='budget': new['budgets']=dict(left,max_solver_executions=left['max_solver_executions']+1)
    elif change=='asset_identity': new['assets']=[{'asset_id':'new_unapproved','role':'other'}]
    else: new['package_version']=old['package_version']
    reseal(new)
    with pytest.raises(ValueError): check_instance_revision(old,new,'new-revision',left)


def test_new_version_keeps_checks_and_source_evidence_immutable(tmp_path):
    old=instance_fixture(); new=copy.deepcopy(old); left=dict(old['budgets'])
    left['max_solver_executions']-=1
    new.update(package_version='new-revision',package_digest='new-materialized-package',budgets=left)
    reseal(new); check_instance_revision(old,new,'new-revision',left)
    root=tmp_path/'old'; root.mkdir(); (root/'file').write_text('original failed run')
    before=tree_hashes(root); (root/'file').write_text('changed')
    assert tree_hashes(root)!=before


def test_registered_version_is_numeric_and_invalid_versions_stop_before_records(tmp_path):
    from tools.msc_asset_revision import next_version
    from clothbenchagent.asset_revision import AssetRevisionWorkflow
    assert next_version('0.1.0')=='0.1.1'
    with pytest.raises(ValueError): next_version('0.1.0-asset-r1')
    fields={'schema_version':'asset-revision-v1','scene_root':'unused','repository_root':'unused',
        'role_assets':{},'component_manifest':'unused','new_package_version':'0.1.0-asset-r1',
        'allowed_recipe_fields':[],'original_constraints':{},'skill_mode':'off','parent_campaign':{},
        'execution_budget':{},'revision_budget_root':'unused','approval':'synthetic owner'}
    with pytest.raises(ValueError,match='three-number'): AssetRevisionWorkflow(tmp_path/'untouched',fields)
    assert not (tmp_path/'untouched').exists()


def reopen_fixture(root):
    """Synthetic control records only; never claimed as production/native evidence."""
    from .test_execution_budget import budget_spec
    from clothbenchagent.contracts.scene_package import immutable_json,file_digest
    import clothbenchagent.asset_revision as module
    scene=root/'old_scene'; scene.mkdir(); production=root/'old_production'; production.mkdir()
    spec=budget_spec(root)
    authority={'implementation_sha256':file_digest(module.__file__),'execution_budget':spec,
        'revision_budget_root':str(Path(spec['root'])/'asset_revision_budget'),
        'parent_campaign':{'root':str(root/'parent_campaign'),'campaign_id':'synthetic',
            'skill_mode':'off','limits':{'max_calls':3,'max_seconds':20,'max_tokens':300}},
        'parent_proposal_totals':{'calls':0,'seconds':0,'tokens':0},
        'predecessor_files':{},'predecessor_tree_paths':[],
        'production_root':str(production),'scene_root':str(scene),'old_instance':{'instance_digest':'synthetic-instance'}}
    immutable_json(root/'revision/authority.json',authority)
    return module.AssetRevisionWorkflow(root/'revision')


def test_existing_revision_reopens_original_journals_without_shadowed_import(tmp_path):
    from clothbenchagent.asset_revision import AssetRevisionWorkflow
    owner=reopen_fixture(tmp_path)
    reopened=AssetRevisionWorkflow(owner.root)
    assert reopened.journal.path==owner.journal.path and reopened.total.summary()==owner.total.summary()
    assert reopened.journal.rows()==[]


def test_terminal_replay_does_not_call_model_or_refresh_revision_allowance(tmp_path):
    from clothbenchagent.asset_revision import AssetRevisionWorkflow
    owner=reopen_fixture(tmp_path)
    ident,_=owner.journal.reserve('synthetic-instance',{'root':str(owner.root),'authority':digest(owner.authority)},{'revisions':1})
    expected=owner._finish(ident,'NOT_ELIGIBLE','synthetic terminal test')
    no_call=lambda *args:pytest.fail('terminal replay must not perform work')
    assert AssetRevisionWorkflow(owner.root).run(no_call,no_call,no_call)==expected
    assert owner.journal.totals()=={'revisions':1}
    with pytest.raises(WorkflowBudgetExceeded): owner.journal.reserve('another',{}, {'revisions':1})


def test_unknown_leaf_work_blocks_before_diagnosis_or_model(tmp_path):
    owner=reopen_fixture(tmp_path)
    allocation={key:0 for key in owner.total.spec['limits']}; allocation['proposal_calls']=1
    owner.total.journal.reserve('unreconciled',{},allocation)
    no_call=lambda *args:pytest.fail('must block before model')
    with pytest.raises(RuntimeError,match='unknown leaf'): owner.run(no_call,no_call,no_call)
    assert owner.total.journal.totals()['proposal_calls']==1
    assert owner.journal.rows()[0]['status']=='RESERVED'


def test_extra_predecessor_file_and_parent_progress_are_not_ignored(tmp_path):
    owner=reopen_fixture(tmp_path)
    (tmp_path/'old_scene/extra').write_text('unexpected')
    with pytest.raises(ValueError,match='file set'): owner._audit()


def test_parent_campaign_progress_invalidates_remaining_allocation(tmp_path):
    owner=reopen_fixture(tmp_path)
    owner.parent.reserve('another-call',{}, {'calls':1,'seconds':1,'tokens':1})
    with pytest.raises(ValueError,match='parent proposal'): owner._audit()


@pytest.mark.parametrize('field',['stages','dependency','new_source'])
def test_rebuild_cannot_change_solver_or_sources(field):
    from clothbenchagent.asset_revision import check_rebuild_authority
    inputs={'driver':{'path':'/candidate/driver.py','category':'source','sha256':'a'},
        'python':{'path':'/env/python','category':'executable','sha256':'b'}}
    plan={'stages':{'loaded':{'argv':['/env/python','/candidate/driver.py'],'cwd':'/candidate'}},
        'execution_environment':{},'execution_budget':{},'repair_policy':{}}
    policy={'files':{'driver':{}},'dependencies':{'python':copy.deepcopy(inputs['python'])},
        'plan':copy.deepcopy(plan)}
    policy['plan']['stages']['loaded']={'argv':['{input:python}','{input:driver}'],'cwd':'{candidate_dir}'}
    check_rebuild_authority(plan,inputs,policy)
    if field=='stages': policy['plan']['stages']['loaded']['argv'][0]='/unapproved/python'
    elif field=='dependency': policy['dependencies']['python']['sha256']='changed'
    else: policy['dependencies']['new']={'path':'/new/code','category':'source','sha256':'bad'}
    with pytest.raises(ValueError): check_rebuild_authority(plan,inputs,policy)


def test_production_provider_declares_explicit_readonly_source_policy(tmp_path,monkeypatch):
    from tools import msc_asset_revision as adapter
    from clothbenchagent.proposal_access import validate_source_policy
    seen=[]
    def fake_provider(root,stage,identity,campaign,access,docs):
        validate_source_policy(access); seen.append((access,docs)); return 'synthetic-no-call'
    monkeypatch.setattr(adapter,'provider',fake_provider)
    assert adapter.model(tmp_path,'production','test',{'limits':{'max_seconds':10}})=='synthetic-no-call'
    assert seen[0][0]['file_ids']=={'production_api':'source'}
