import copy
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from tools.run_msc_from_zero import validate_observation_authorization


def authority(tmp_path):
    baseline=tmp_path/'accepted'
    immutable_json(baseline/'result.json',{'status':'ACCEPTED'})
    root=tmp_path/'fresh'
    return root,{'schema_version':'fresh-replication-authorization-v1','token_mode':'observe_only',
        'user_message':'可以：两次从零复跑和三种真实模型故障修复。','skill_mode':'on',
        'output_roots':[str(root)],'baseline_root':str(baseline),
        'baseline_result_sha256':file_digest(baseline/'result.json')}


def test_independent_replication_can_bind_accepted_baseline_without_importing_history(tmp_path):
    root,a=authority(tmp_path)
    validate_observation_authorization(a,root,None,'on')
    assert not root.exists()


@pytest.mark.parametrize('bad',['root','skill','prior','hash','approval','schema'])
def test_replication_authority_cannot_expand_task_or_reset_a_continuation(tmp_path,bad):
    root,a=authority(tmp_path)
    prior=None
    if bad=='root': root=tmp_path/'unauthorized'
    elif bad=='skill': a['skill_mode']='off'
    elif bad=='prior': prior=tmp_path/'earlier'
    elif bad=='hash': a['baseline_result_sha256']='0'*64
    elif bad=='approval': a['user_message']=''
    elif bad=='schema': a['schema_version']='unknown'
    with pytest.raises(ValueError): validate_observation_authorization(a,root,prior,'on')


def test_fresh_observation_without_reusing_baseline_or_failed_run(tmp_path):
    root = tmp_path/'fresh'
    value = {'schema_version':'fresh-token-observation-authorization-v1',
        'token_mode':'observe_only','user_message':'先不限制 token，跑一次真正自主流程并计数。',
        'output_root':str(root),'skill_mode':'off',
        'scope':'fresh_assets_autonomous_construction_native_checks',
        'allow_candidate_takeover':False,'preserve_non_token_limits':True}
    validate_observation_authorization(value,root,None,'off')
    for key,bad in [('output_root',str(tmp_path/'other')),('skill_mode','on'),
                    ('scope','anything'),('allow_candidate_takeover',True),
                    ('preserve_non_token_limits',False),('user_message','')]:
        changed = dict(value, **{key:bad})
        with pytest.raises(ValueError):
            validate_observation_authorization(changed,root,None,'off')
    with pytest.raises(ValueError):
        validate_observation_authorization(value,root,tmp_path/'prior','off')
