"""Real reference preparation/reuse, no model or solver certification."""
import json
import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_workspace_investigation import parameter_workspace,citation
from tests.test_engineering_experience import card
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import file_digest,immutable_json,digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.repository_library import publish,selection,install
from clothbenchagent.workspace_knowledge import remember,search,import_note
from clothbenchagent.experience import store


def library(tmp_path):
    original=parameter_workspace(tmp_path)
    remember(original,dict(topic='units',claim='Synthetic reusable units fact',scope='This exact synthetic source only',
        limitations='Not a target solution or a physics claim',sources=[citation(original)]))
    (original.work/'target.py').write_text('DO NOT IMPORT A HISTORICAL TARGET')
    c=card();store.put(tmp_path/'kb',c);s=store.snapshot(tmp_path/'kb',['dev'])
    chosen=publish(tmp_path/'library',tmp_path/'kb/snapshots'/(s['snapshot_id']+'.json'),[original.root],
        description='Explicit external fixture selection')
    return original,chosen


def test_engineering_default_pointer_changes_selection_not_old_manifests(tmp_path):
    from clothbenchagent.repository_library import default_selection
    old=publish(tmp_path/'config/engineering_library',description='Old immutable library')
    first=default_selection(tmp_path/'config')
    assert first==dict(path=old['origin'],sha256=old['manifest_sha256'])
    new=publish(tmp_path/'config/revision_2',description='Explicit new library')
    immutable_json(tmp_path/'config/engineering_library_current.json',dict(schema_version='engineering-library-selection-v1',
        manifest='revision_2/library.json',sha256=new['manifest_sha256']))
    assert default_selection(tmp_path/'config')==dict(path=new['origin'],sha256=new['manifest_sha256'])
    assert file_digest(old['origin'])==old['manifest_sha256']
    # This resolved value is fixed even if a later maintainer selects differently.
    assert first['path']==old['origin'] and selection(mode='cold') is None


@pytest.mark.parametrize('change',['escape','hash','missing'])
def test_invalid_default_pointer_does_not_fall_back_silently(tmp_path,change):
    from clothbenchagent.repository_library import default_selection
    selected=publish(tmp_path/'config/engineering_library')
    row=dict(schema_version='engineering-library-selection-v1',manifest='engineering_library/library.json',sha256=selected['manifest_sha256'])
    if change=='escape':row['manifest']='../outside/library.json'
    elif change=='hash':row['sha256']='f'*64
    else:row['manifest']='missing/library.json'
    immutable_json(tmp_path/'config/engineering_library_current.json',row)
    with pytest.raises((ValueError,OSError)):default_selection(tmp_path/'config')


def test_reference_library_reuses_valid_facts_and_methods_not_target_code(tmp_path):
    old,selected=library(tmp_path)
    w=create(tmp_path/'new','cloth units',sources={'native':str(tmp_path/'native')},mainline=True,
        reference_library=selected['origin'])
    report=install(w)
    assert len(report['imported'])==1 and not report['unavailable']
    assert w.authority['knowledge_snapshot'] and len(search(w,'units')['matches'])>=1
    assert not list(w.work.iterdir()) and not w.jobs()
    assert not list(w.root.rglob('target.py'))
    assert install(w)==report
    # Source snapshots remain usable after the original workspace is unavailable.
    source_note=next((old.owner/'repository_notes').glob('*.json'))
    source_note.unlink()
    assert search(w,'units')['matches']


@pytest.mark.parametrize('change',['source','document','missing'])
def test_engineering_stale_references_are_visible_gaps_without_jobs(tmp_path,change):
    old,selected=library(tmp_path)
    note=next(e for e in selected['entries'] if e['kind']=='repository_note')
    from pathlib import Path
    path=Path(note['absolute_path'])
    if change=='source':(tmp_path/'native/material.py').write_text('changed source\n')
    elif change=='document':path.write_text('{}')
    else:path.unlink()
    w=create(tmp_path/'new','cloth',sources={'native':str(tmp_path/'native')},mainline=True,reference_library=selected['origin'])
    report=install(w)
    assert report['unavailable'] and not report['imported'] and not w.jobs()
    assert search(w,'units')['unavailable_repository_references']


def test_paper_pins_selection_and_never_silently_falls_back(tmp_path):
    old,selected=library(tmp_path)
    with pytest.raises(ValueError,match='pinned'):selection(selected['origin'],'paper')
    with pytest.raises(ValueError,match='identity'):selection(selected['origin'],'paper','b'*64)
    (tmp_path/'native/material.py').write_text('changed source\n')
    with pytest.raises(ValueError,match='paper library'):
        create(tmp_path/'new','cloth',sources={'native':str(tmp_path/'native')},mainline=True,
            reference_library=selected['origin'],knowledge_mode='paper',library_sha256=selected['manifest_sha256'])
    assert load(tmp_path/'new/owner/library_preparation.json')['status']=='BLOCKED_PINNED_REFERENCE_UNAVAILABLE'
    assert not list((tmp_path/'new/owner/jobs').iterdir())


def test_cold_excludes_history_but_preserves_tools_and_current_task_investigation(tmp_path):
    old,selected=library(tmp_path)
    with pytest.raises(ValueError,match='cold'):create(tmp_path/'bad','cloth',knowledge_mode='cold',reference_library=selected['origin'])
    w=create(tmp_path/'new','cloth',sources={'native':str(tmp_path/'native')},mainline=True,knowledge_mode='cold')
    note=next((old.owner/'repository_notes').glob('*.json'))
    with pytest.raises(ValueError,match='cold'):import_note(w,note)
    from clothbenchagent.workspace_briefing import prepare
    assert prepare(w)['general_guidance']['lessons']  # Workflow/tool invariants are not ablated.
    assert not search(w,'units')['matches']
    remember(w,dict(topic='units',claim='New current-task investigation',scope='Synthetic source',
        limitations='Source-linked claim, not new validation',sources=[citation(w)]))
    assert search(w,'units')['matches']


def test_manifest_path_escape_and_historical_source_tamper_rejected(tmp_path):
    old,selected=library(tmp_path)
    manifest=load(selected['origin']);manifest['entries'][0]['path']='../private.json'
    path=tmp_path/'bad.json';path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError):selection(path)
    (old.root/'source/native/material.py').write_text('edited old snapshot')
    with pytest.raises(ValueError,match='identity'):publish(tmp_path/'bad_library',workspaces=[old.root])
