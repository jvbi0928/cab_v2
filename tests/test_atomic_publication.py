"""Filesystem transport tests, including real removable-volume runs when selected."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts import atomic_publication as publication
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.contracts.strict_io import load


def test_no_hardlink_dependency_and_actual_preflight(tmp_path,monkeypatch):
    def unavailable(*a,**k):raise PermissionError('synthetic filesystem without hard links')
    monkeypatch.setattr(os,'link',unavailable)
    result=publication.storage_preflight(tmp_path)
    assert result['status']=='OPERATIONS_VERIFIED' and not result['hard_links_required']
    assert not list(tmp_path.glob('storage_probe_*'))


def test_atomic_copy_is_independent_and_never_exposes_partial_bytes(tmp_path,monkeypatch):
    source=tmp_path/'source';source.write_bytes(b'complete source')
    expected=dict(bytes=source.stat().st_size,sha256=file_digest(source));dest=tmp_path/'dest/file'
    original=os.rename
    def fail(*args):raise OSError('interrupted before rename')
    monkeypatch.setattr(os,'rename',fail)
    with pytest.raises(OSError):publication.copy_file(source,dest,expected,tmp_path/'staging',tmp_path/'lock',1000)
    assert not dest.exists() and source.read_bytes()==b'complete source'
    assert list((tmp_path/'staging').glob('*.pending.*'))
    monkeypatch.setattr(os,'rename',original)
    publication.copy_file(source,dest,expected,tmp_path/'staging',tmp_path/'lock',1000)
    assert source.stat().st_ino!=dest.stat().st_ino
    dest.write_bytes(b'tampered')
    with pytest.raises(ValueError):publication.copy_file(source,dest,expected,tmp_path/'staging',tmp_path/'lock',1000)
    assert source.read_bytes()==b'complete source'


def test_staging_quota_rejected(tmp_path):
    src=tmp_path/'src';src.write_bytes(b'original')
    expected=dict(bytes=8,sha256=file_digest(src))
    with pytest.raises(OSError,match='staging exhausted'):
        publication.copy_file(src,tmp_path/'dest',expected,tmp_path/'staging',tmp_path/'lock',7)


def test_symlinks_rejected(tmp_path):
    src=tmp_path/'src';src.write_bytes(b'original')
    link=tmp_path/'link'
    # exFAT does not support symlinks; its actual no-link behavior is covered by
    # preflight/concurrency/copy tests, not misreported as a symlink success.
    try:link.symlink_to(src)
    except OSError:pytest.skip('This filesystem cannot create the symlink test fixture')
    with pytest.raises(ValueError,match='redirected'):publication.write_bytes(link,b'original')


def test_directory_sync_failure_is_retried_without_changing_content(tmp_path,monkeypatch):
    path=tmp_path/'record';original=publication.sync_directory
    def fail(*args):raise OSError('synthetic directory sync failure')
    monkeypatch.setattr(publication,'sync_directory',fail)
    with pytest.raises(OSError):publication.write_bytes(path,b'whole')
    assert path.read_bytes()==b'whole'
    # Matching bytes alone must not suppress the previously failed durability
    # operation. A changed value must still be refused, even on recovery.
    with pytest.raises(OSError):publication.write_bytes(path,b'whole')
    with pytest.raises(ValueError):publication.write_bytes(path,b'changed')
    monkeypatch.setattr(publication,'sync_directory',original)
    publication.write_bytes(path,b'whole')


@pytest.mark.parametrize('same',[True,False])
def test_real_competing_processes_never_overwrite_each_other(tmp_path,same):
    target=tmp_path/'shared.json'
    program='''import sys,time
from clothbenchagent.contracts.atomic_publication import write_bytes
try:
    write_bytes(sys.argv[1],sys.argv[2].encode())
except ValueError:
    sys.exit(3)
'''
    values=['first']*6 if same else ['first','second']*3
    children=[subprocess.Popen([sys.executable,'-B','-c',program,str(target),value],cwd=str(Path(__file__).resolve().parents[1])) for value in values]
    codes=[p.wait(timeout=15) for p in children]
    assert set(codes).issubset({0,3}) and 0 in codes
    if same:assert codes==[0]*6 and target.read_text()=='first'
    else:assert 3 in codes and target.read_text() in ('first','second')


def test_store_and_service_use_same_filesystem_safe_primitive(tmp_path,monkeypatch):
    from clothbenchagent.experience import store
    from clothbenchagent.workspace_postprocess import record
    def unavailable(*a,**k):raise PermissionError('no hard links')
    monkeypatch.setattr(os,'link',unavailable)
    store.atomic_json(tmp_path/'card.json',dict(a=1,b=2))
    store.atomic_json(tmp_path/'card.json',dict(b=2,a=1))
    record(tmp_path/'receipt.json',dict(complete=True))
    assert load(tmp_path/'card.json')==dict(a=1,b=2)
    assert load(tmp_path/'receipt.json')==dict(complete=True)


def test_check_storage_error_is_structured_and_bounds_handoff(tmp_path,monkeypatch):
    from tests.test_workflow_mainline import intent,propose
    from tests.test_agent_workspace import invoke
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.contracts.scene_package import immutable_json
    from clothbenchagent import workflow_state as flow
    from clothbenchagent.workflow_scheduler import settled_checks
    task=tmp_path/'task';task.mkdir();immutable_json(task/'requirements.json',dict(synthetic=True))
    w=create(tmp_path/'w','Synthetic task, owner storage fault',sources={'task':str(task)},mainline=True)
    propose(w,intent('target','READY'));binding=flow.authorize_execution(w,'native','a'*64)
    f=w.owner/'jobs/job_0001';f.mkdir()
    immutable_json(f/'spec.json',dict(kind='native',seconds=1,mainline=binding))
    flow.execution_started(w,f.name,binding)
    immutable_json(f/'job_result.json',dict(status='COMPLETE',charged_seconds=1))
    before=file_digest(f/'job_result.json')
    def failure(*a,**k):raise PermissionError('synthetic storage publication failure')
    monkeypatch.setattr('clothbenchagent.workspace_postprocess.run',failure)
    result=settled_checks(w,f.name)
    assert result['service_state']=='SERVICE_STORAGE_UNAVAILABLE' and result['failure_scope']=='infrastructure'
    ok,row=invoke(w,'status',op='workflow_status')
    assert ok['success'] and row['finalization_reason'] and flow.state(w)['selected_target']==f.name
    ok,row=invoke(w,'no_repair',op='write',path='work/changed_driver.py',content='pass',expected_sha256=None)
    assert not ok['success'] and not (w.work/'changed_driver.py').exists()
    ceiling=flow.state(w)['finalization_tool_ceiling']
    for i in range(ceiling-2):invoke(w,'read_%s'%i,op='workflow_status')
    with pytest.raises(ValueError,match='finalization tool reserve exhausted'):invoke(w,'beyond',op='workflow_status')
    assert file_digest(f/'job_result.json')==before and len(w.jobs())==1
