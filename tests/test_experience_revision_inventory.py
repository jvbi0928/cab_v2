"""Reference maintenance evidence, never an online-learning or physics metric."""
import copy
import json
import os
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_engineering_experience import card
from clothbenchagent.experience import records,store,retrieve,ingest,guidance
from clothbenchagent.contracts.scene_package import immutable_json,file_digest,digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.agent_workspace import create


def v2():return records.upgrade(card(),'coordinate_method','external curator, historical facts only')


def revision(c,parent,status='observed'):
    value=copy.deepcopy(c);value['revision']['number']+=1;value['revision']['supersedes']=[parent];value['status']=status
    return value


def test_revisions_conflicts_and_expired_latest_never_fall_back(tmp_path):
    original=v2();first=store.put(tmp_path,original);a=revision(original,first);a['statement']='Coordinates revision A'
    ak=store.put(tmp_path,a);b=copy.deepcopy(a);b['statement']='Coordinates revision B';bk=store.put(tmp_path,b)
    snap=store.snapshot(tmp_path,['dev'])
    assert not retrieve.search(snap,'coordinates','PREPARING',None)['matches']
    merged=revision(a,ak);merged['revision']['supersedes']=[ak,bk];merged['statement']='Coordinates reviewed merge'
    mk=store.put(tmp_path,merged);snap=store.snapshot(tmp_path,['dev'])
    assert [m['card_id'] for m in retrieve.search(snap,'coordinates','PREPARING',None)['matches']]==[mk]
    old_path=tmp_path/'snapshots'/(snap['snapshot_id']+'.json')
    newer=revision(merged,mk,'stale');store.put(tmp_path,newer)
    assert not retrieve.search(store.snapshot(tmp_path,['dev']),'coordinates','PREPARING',None)['matches']
    assert store.read_snapshot(old_path)==snap
    assert load(tmp_path/'cards'/(first+'.json'))==original


def test_conflict_record_does_not_erase_countercase_or_allow_group_laundering(tmp_path):
    a=v2();first=store.put(tmp_path,a)
    counter=copy.deepcopy(a);counter['revision']['entry_id']='counter';counter['applicability']['source_groups']=['heldout']
    ck=store.put(tmp_path,counter)
    newer=revision(a,first,'conflicted');newer['revision']['conflicts_with']=[ck]
    with pytest.raises(ValueError,match='source groups'):store.put(tmp_path,newer)
    newer['applicability']['source_groups'].append('heldout');nk=store.put(tmp_path,newer)
    assert nk not in store.snapshot(tmp_path,['dev'])['cards']
    assert not retrieve.search(store.snapshot(tmp_path,['dev','heldout']),'coordinates','PREPARING',None)['matches']


@pytest.mark.parametrize('fault',['unit_conflict','missing_source','nonfinite','missing_parent','wrong_parent','missing_details'])
def test_revision_and_quantity_contracts_reject_unsupported_claims(tmp_path,fault):
    c=v2();q=dict(name='gap',value=2.,unit='mm',scope='measured initialization state',evidence_indices=[0]);c['details']['observations']=[q]
    if fault=='unit_conflict':c['details']['observations'].append(dict(q,unit='m'))
    elif fault=='missing_source':q['evidence_indices']=[]
    elif fault=='nonfinite':q['value']=float('nan')
    elif fault=='missing_parent':c=revision(c,'a'*64)
    elif fault=='wrong_parent':
        old=copy.deepcopy(c);old['revision']['entry_id']='other';key=store.put(tmp_path,old);c=revision(c,key)
    elif fault=='missing_details':c.pop('details')
    with pytest.raises(ValueError):store.put(tmp_path,c)


def test_index_rebuild_tolerates_unpublished_temp_and_rejects_tampered_cards(tmp_path):
    c=v2();key=store.put(tmp_path,c);a=store.rebuild_index(tmp_path)
    (tmp_path/'cards/.pending_crash').write_text('{unfinished')
    assert store.rebuild_index(tmp_path)==a
    (tmp_path/'cards'/(key+'.json')).write_text(json.dumps(dict(c,statement='tampered')))
    with pytest.raises(ValueError,match='identity changed'):store.rebuild_index(tmp_path)


def test_failed_atomic_publish_can_be_retried_without_half_record(tmp_path,monkeypatch):
    actual=os.rename
    def failed(*args):raise OSError('simulated interrupted publish')
    monkeypatch.setattr(os,'rename',failed)
    with pytest.raises(OSError):store.put(tmp_path,v2())
    assert not list((tmp_path/'cards').glob('*.json')) and not list((tmp_path/'cards').glob('*.pending.*'))
    monkeypatch.setattr(os,'rename',actual);key=store.put(tmp_path,v2())
    assert key in store.rebuild_index(tmp_path)['cards']


def test_inventory_merges_physical_aliases_not_unrelated_equal_results(tmp_path):
    root=tmp_path/'data';(root/'run').mkdir(parents=True);(root/'other').mkdir()
    immutable_json(root/'run/result.json',dict(status='PARTIAL'))
    immutable_json(root/'other/result.json',dict(status='PARTIAL'))
    missing=tmp_path/'unmounted'
    before=file_digest(root/'run/result.json')
    inv=ingest.discover({'dataset':str(root),'alias':str(root),'absent':str(missing)},depth=1)
    assert inv['distinct_entities']==2 and inv['physical_aliases']==2 and len(inv['missing_roots'])==1
    assert any(r['equal_content_review'] for r in inv['entities'].values())
    kb=tmp_path/'kb';report=ingest.import_inventory(kb,inv,'unknown','dev',['runtime_environment'],['partial'])
    assert report['imported']==2 and report['readable_entities']==2
    assert ingest.import_inventory(kb,inv,'unknown','dev',['runtime_environment'],['partial'])==report
    assert len(list((kb/'cards').glob('*.json')))==2 and file_digest(root/'run/result.json')==before
    cards=store.snapshot(kb,['dev'])['cards']
    assert all(c['case_record']['raw_status']=='PARTIAL' for c in cards.values())
    for c in cards.values():store.verify_references(c,{'alias':[str(missing),str(root)]})


def test_inventory_retains_partial_import_dispositions_on_mutation(tmp_path):
    (tmp_path/'run').mkdir();immutable_json(tmp_path/'run/result.json',dict(status='FAILED'))
    inv=ingest.discover({'d':str(tmp_path)},depth=1)
    (tmp_path/'run/result.json').write_text('{"status":"CHANGED"}')
    r=ingest.import_inventory(tmp_path/'kb',inv,'external_agent','dev',['numerics'],['failure'])
    assert r['imported']==0 and r['records'][0]['status']=='REVIEW_REQUIRED'


def test_legacy_large_timestamp_is_lossless_not_rounded_or_accepted_by_new_contract(tmp_path):
    path=tmp_path/'old.json';path.write_text('{"mtime_ns":1790566207369838447,"status":"PARTIAL"}')
    assert ingest.historical_metadata(path)['mtime_ns']=='1790566207369838447'
    with pytest.raises(ValueError,match='integer'):load(path)
    path.write_text('{"a":1,"a":2}')
    with pytest.raises(ValueError,match='duplicate'):ingest.historical_metadata(path)


def test_archive_manifest_inventory_hashes_records_without_rehashing_geometry(tmp_path):
    data=tmp_path/'data';archive=data/'a';archive.mkdir(parents=True)
    immutable_json(archive/'result.json',dict(status='PARTIAL'))
    (archive/'large_mesh.obj').write_text('deliberately not a parsed geometry file')
    manifests=tmp_path/'manifests';manifests.mkdir()
    manifest=dict(destination='/old/mount/a',inventory={
        'result.json':dict(type='file',sha256=file_digest(archive/'result.json'),mtime_ns=1790566207369838447),
        'large_mesh.obj':dict(type='file',sha256='a'*64)})
    (manifests/'a.manifest.json').write_text(json.dumps(manifest))
    inv=ingest.discover_archives(manifests,'archive',data)
    assert inv['distinct_entities']==1
    row=next(iter(inv['entities'].values()))
    assert row['archive_verification']==dict(records_verified=1,issues=[],whole_archive_rehashed=False)
    assert row['aliases'][0]['run']=='a'
    (archive/'result.json').write_text('{"status":"CHANGED"}')
    inv=ingest.discover_archives(manifests,'archive',data)
    report=ingest.import_inventory(tmp_path/'kb',inv,'unknown','dev',['evidence_delivery'],['archive'])
    assert report['imported']==0 and report['records'][0]['status']=='REVIEW_REQUIRED'


def test_source_only_fact_filters_specific_identity_without_claiming_runtime(tmp_path):
    c=v2();c['kind']='repository_fact';c['applicability']['binding_scope']='source_text_only'
    c['details']['dependencies']=[dict(kind='source',identity='b'*64,relevance='This source argument is documented in metres, not a runtime proof.')]
    key=store.put(tmp_path,c);snap=store.snapshot(tmp_path,['dev'])
    assert not retrieve.search(snap,'coordinates','PREPARING',None)['matches']
    assert retrieve.search(snap,'coordinates','PREPARING',None,dependencies=['b'*64])['matches'][0]['card_id']==key
    c['applicability']['binding_scope']='native_behavior'
    with pytest.raises(ValueError,match='runtime/source'):records.validate(c)


def test_guidance_migration_is_lossless_and_channel_filtered(tmp_path):
    from clothbenchagent.general_engineering_knowledge import general_engineering_knowledge
    old=general_engineering_knowledge();rows=guidance.cards();assert len(rows)==len(old['lessons'])==16
    for c,lesson in zip(rows,old['lessons']):
        assert dict(id=c['title'],when=c['conditions'],guidance=c['statement'],avoid=c['limitations'],
            evidence=c['details']['actions'][0]['verification'])==lesson
        store.put(tmp_path,c)
    snap=store.snapshot(tmp_path,['engineering_guidance'])
    result=retrieve.search(snap,'geometry','PREPARING',None,general_guidance=False)
    assert not result['matches'] and result['filtered']['guidance_channel']==16
    assert general_engineering_knowledge()==old


def test_cached_retrieval_exact_get_context_refresh_and_optional_use(tmp_path):
    kb=tmp_path/'kb';chosen=None
    for i in range(10):
        c=card();c['title']='same shared title';c['statement']='服装坐标 %d'%i;chosen=store.put(kb,c)
    snap=store.snapshot(kb,['dev']);path=kb/'snapshots'/(snap['snapshot_id']+'.json')
    w=create(tmp_path/'workspace','服装坐标',mainline=True,knowledge_snapshot=path)
    from clothbenchagent.workspace_knowledge import search,get,context,record_use
    first=search(w,'服装坐标');second=search(w,'服装坐标');assert first==second
    queries=sorted((w.owner/'knowledge_queries').glob('*.json'));assert load(queries[-1])['cache_hit']
    assert get(w,chosen)['card_id']==chosen  # Exact get must not depend on top-eight title ranking.
    assert not context(w)['unchanged'] and context(w)['unchanged']
    p=dict(card_id=chosen,decision='considered',parts='Coordinate method only',rationale='Investigate source before choosing a placement.',jobs=[])
    immutable_json(w.work/'use.json',p);r=record_use(w,'work/use.json')
    assert not r['truth_promoted'] and r['decision']=='considered'
    p['card_id']='a'*64;immutable_json(w.work/'bad.json',p)
    with pytest.raises(ValueError,match='previously retrieved'):record_use(w,'work/bad.json')
