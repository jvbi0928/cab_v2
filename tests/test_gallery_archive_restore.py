"""No real mount or delete operations: verify the cold-archive safety guards."""
import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tools import restore_gallery_archive as restore


def setup_archive(tmp_path, monkeypatch):
    core=restore.core; name='finished_case'
    source=tmp_path/'source'; dest=tmp_path/'archive'; records=tmp_path/'records'
    for path in (source/name,dest/name,records): path.mkdir(parents=True)
    monkeypatch.setattr(core,'SOURCE',source); monkeypatch.setattr(core,'DEST',dest)
    monkeypatch.setattr(core,'RECORDS',records); monkeypatch.setattr(core,'NAMES',(name,))
    monkeypatch.setattr(restore.policy,'configure',lambda: None)
    monkeypatch.setattr(core,'volume_ready',lambda: None)
    def forbidden(*args,**kwargs): raise AssertionError('dry-run guard attempted external mount')
    monkeypatch.setattr(restore.subprocess,'run',forbidden)
    (dest/name/'result.json').write_text('{"status":"PASS"}')
    core.write_new(records/(name+'.manifest.json'),{'source':str(source/name),
        'destination':str(dest/name),'inventory':core.inventory(dest/name)})
    core.write_new(records/(name+'.retired.json'),{'original_duplicate_removed':True})
    core.write_new(source/name/'ARCHIVE_MOUNT_REQUIRED.json',{'archive':str(dest/name)})
    return name,source/name,dest/name,records


def test_verified_placeholder_dry_run_does_not_mount_or_change_bytes(tmp_path,monkeypatch):
    name,source,target,_=setup_archive(tmp_path,monkeypatch)
    before=restore.core.inventory(source)
    restore.restore(name)
    assert restore.core.inventory(source)==before
    assert (target/'result.json').read_text()=='{"status":"PASS"}'


@pytest.mark.parametrize('problem',['extra_original_file','redirected_marker','changed_archive','unretired'])
def test_refuses_unsafe_restore(tmp_path,monkeypatch,problem):
    name,source,target,records=setup_archive(tmp_path,monkeypatch)
    if problem=='extra_original_file': (source/'keep.txt').write_text('user data')
    if problem=='redirected_marker': (source/'ARCHIVE_MOUNT_REQUIRED.json').write_text(json.dumps({'archive':'/elsewhere'}))
    if problem=='changed_archive': (target/'result.json').write_text('changed')
    if problem=='unretired': (records/(name+'.retired.json')).write_text('{"original_duplicate_removed":false}')
    with pytest.raises(ValueError): restore.restore(name,True)
    if problem=='extra_original_file': assert (source/'keep.txt').read_text()=='user data'


def test_already_bound_path_must_pass_read_only_mount_check(tmp_path,monkeypatch):
    name,source,_,_=setup_archive(tmp_path,monkeypatch)
    monkeypatch.setattr(restore.os.path,'ismount',lambda path: path==str(source))
    checked=[]
    monkeypatch.setattr(restore.core,'mounted',lambda value: checked.append(value))
    restore.restore(name,True)
    assert checked==[name]
