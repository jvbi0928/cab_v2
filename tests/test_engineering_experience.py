"""Engineering reference maintenance fixtures, not learning or scene successes."""
import copy
import json
import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.experience import records,store,ingest,retrieve
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import digest,immutable_json


def card():
    return dict(schema_version='engineering-experience-v1',kind='method',
        title='服装人体坐标对齐',statement='先核对原点与单位，再计算变换；无相交不代表穿衣位置正确。',
        modules=['geometry_coordinates'],tags=['服装','人体','coordinates'],
        conditions='需要明确的坐标关系和真实读回。',limitations='不能直接复制某次实验的固定高度偏移。',
        status='observed',origin=dict(author='external_agent',description='Expert experiment record'),
        evidence=[dict(dataset_id='development',path='run/result.json',sha256='a'*64)],
        applicability=dict(stages=['PREPARING','REPAIRING'],source_groups=['dev'],runtime_identity_digest=None),
        case_record=None)


def test_content_addressed_repeat_import_snapshot_and_group_filter(tmp_path):
    c=card();key=store.put(tmp_path,c)
    assert store.put(tmp_path,c)==key
    # The retained concurrency lock is metadata, not a second knowledge card.
    # Still reject any unexpected pending file or duplicate published record.
    assert {p.name for p in (tmp_path/'cards').iterdir()}=={key+'.json','.cba-publication.lock'}
    test=copy.deepcopy(c);test['applicability']['source_groups']=['dev','heldout'];store.put(tmp_path,test)
    frozen=store.snapshot(tmp_path,['dev'])
    assert list(frozen['cards'])==[key]
    p=tmp_path/'snapshots'/(frozen['snapshot_id']+'.json')
    assert store.read_snapshot(p)==frozen
    test['statement']='changed later';store.put(tmp_path,test)
    assert store.read_snapshot(p)==frozen
    changed=dict(frozen,snapshot_id='0'*64);p.write_text(json.dumps(changed))
    with pytest.raises(ValueError,match='identity'):store.read_snapshot(p)


@pytest.mark.parametrize('change',[
    lambda c:c['evidence'][0].update(path='../secret'),
    lambda c:c['evidence'][0].update(path='/outside'),
    lambda c:c.update(evidence=[]),lambda c:c.update(status='PASS'),
    lambda c:c.update(kind='repository_fact'),lambda c:c['origin'].update(author='autonomous_success'),
])
def test_invalid_or_unbound_claim_is_not_published(tmp_path,change):
    c=card();change(c)
    with pytest.raises((ValueError,TypeError)):store.put(tmp_path,c)
    assert not (tmp_path/'cards').exists()


def test_retrieval_filters_before_ranking_and_understands_chinese(tmp_path):
    c=card();key=store.put(tmp_path,c)
    stale=copy.deepcopy(c);stale['applicability']['runtime_identity_digest']='b'*64;store.put(tmp_path,stale)
    conflict=copy.deepcopy(c);conflict['status']='conflicted';store.put(tmp_path,conflict)
    snap=store.snapshot(tmp_path,['dev'])
    result=retrieve.search(snap,'人体位置不对，服装对齐','PREPARING','c'*64)
    assert [r['card_id'] for r in result['matches']]==[key]
    assert result['filtered']['version']==1 and result['filtered']['status']==1
    assert not retrieve.search(snap,'服装','PACKAGING',None)['matches']
    assert not retrieve.search(snap,'服装','PREPARING',None,allowed_groups=['heldout'])['matches']


def test_import_retains_empty_errors_and_failed_stage_gates(tmp_path):
    run=tmp_path/'run';(run/'continuous').mkdir(parents=True)
    immutable_json(run/'result.json',dict(status='PARTIAL'))
    immutable_json(run/'continuous/dynamics_audit.json',dict(errors=[],initialization_gate_passed=True,dynamics_gate_passed=False))
    c=ingest.import_run('historical',tmp_path,'run','external_agent','dev',['initialization'],['服装'])
    assert c['case_record']['errors']==[] and c['case_record']['dynamics_gate_passed'] is False
    assert c['case_record']['raw_status']=='PARTIAL' and c['status']=='observed'
    assert c['origin']['author']=='external_agent'
    assert store.verify_references(c,{'historical':str(tmp_path)})['semantic_claim_verified'] is False
    with pytest.raises(ValueError,match='missing dataset'):store.verify_references(c,{})
    (run/'result.json').write_text('{}')
    with pytest.raises(ValueError,match='changed'):store.verify_references(c,{'historical':str(tmp_path)})


def test_workspace_receives_only_explicit_snapshot_and_retains_query(tmp_path):
    c=card();store.put(tmp_path/'kb',c);snap=store.snapshot(tmp_path/'kb',['dev'])
    path=tmp_path/'kb/snapshots'/(snap['snapshot_id']+'.json')
    warm=create(tmp_path/'warm','生成服装并和人体对齐',mainline=True,knowledge_snapshot=path)
    result=warm.dispatch('search',dict(op='knowledge_search',query='服装人体对齐'))
    data=json.loads(result['contentItems'][0]['text'])
    assert result['success'] and len(data['matches'])==1
    assert data['matches'][0]['card']['origin']['author']=='external_agent'
    assert list((warm.owner/'knowledge_queries').glob('query_*.json'))
    cold=create(tmp_path/'cold','same request')
    result=cold.dispatch('search',dict(op='knowledge_search',query='服装'))
    assert not json.loads(result['contentItems'][0]['text'])['matches']
    (warm.owner/'knowledge_snapshot.json').write_text('{}')
    with pytest.raises(ValueError,match='snapshot changed'):warm.verify()
