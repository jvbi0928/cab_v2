"""Revision imports must not depend on digest ordering or hide failed parents."""
import copy
from tests.test_scene_package_pipeline import tmp_path
from tests.test_engineering_experience import card
from clothbenchagent.experience import store,records
from clothbenchagent.contracts.scene_package import digest,file_digest


def source(tmp_path):
    evidence=tmp_path/'evidence';evidence.mkdir();(evidence/'reference.txt').write_text('Synthetic retained source')
    first=card();first['evidence']=[dict(dataset_id='fixture',path='reference.txt',sha256=file_digest(evidence/'reference.txt'))]
    first=records.upgrade(first,'import.synthetic','Test author')
    parent=store.put(tmp_path/'source',first)
    second=copy.deepcopy(first);second['statement']='Revised synthetic statement'
    second['revision'].update(number=2,supersedes=[parent]);child=store.put(tmp_path/'source',second)
    row=store.snapshot(tmp_path/'source',['dev'])
    row['cards']={child:row['cards'][child],parent:row['cards'][parent]}  # Child deliberately first.
    return row,{'fixture':str(evidence)},parent,child


def test_child_first_snapshot_import_keeps_complete_ancestry(tmp_path):
    row,datasets,parent,child=source(tmp_path)
    result=store.import_snapshot(tmp_path/'target',row,datasets,['method'])
    assert set(result['imported'])=={parent,child} and not result['unavailable']
    frozen=store.snapshot(tmp_path/'target',['dev'])
    assert set(frozen['cards'])=={parent,child}
    assert store.revision_view(frozen['cards'])['superseded']==[parent]
    assert store.import_snapshot(tmp_path/'target',row,datasets,['method'])==result


def test_unavailable_parent_is_reported_as_ancestry_not_misleading_missing_file(tmp_path):
    row,datasets,parent,child=source(tmp_path)
    broken=copy.deepcopy(row['cards'][parent]);broken['evidence'][0]['path']='missing.txt'
    changed=digest(broken)
    revised=copy.deepcopy(row['cards'][child]);revised['revision']['supersedes']=[changed]
    newest=digest(revised);row['cards']={newest:revised,changed:broken}
    result=store.import_snapshot(tmp_path/'target',row,datasets,['method'])
    reasons={r['card_id']:r for r in result['unavailable']}
    assert not result['imported'] and reasons[newest]['stage']=='revision_ancestry'
    assert reasons[changed]['stage']=='reference_validation' and reasons[newest]['missing_card_ids']==[changed]
