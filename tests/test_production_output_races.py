"""Deterministic filesystem races, plus explicitly opt-in actual Blender tests."""
import os
from pathlib import Path
import pytest
import clothbenchagent.scene_production as production
from clothbenchagent.contracts.strict_io import load
from .test_scene_package_pipeline import tmp_path
from .test_scene_production import authoring_fixture


def scan(root,live=True,**kw):
    return production.scan_output_tree(root,kw.pop('max_files',60),kw.pop('max_bytes',2**20),live=live,**kw)


@pytest.mark.parametrize('live',[True,False])
def test_rename_between_enumeration_and_stat_only_tolerated_while_live(tmp_path,monkeypatch,live):
    root=tmp_path/'tree'; root.mkdir(); temporary=root/'scene.blend@'; temporary.write_bytes(b'synthetic')
    original=os.stat; seen=[]
    def rename_then_stat(path,*args,**kw):
        if path=='scene.blend@' and kw.get('dir_fd') is not None and not seen:
            seen.append(path); temporary.rename(root/'scene.blend')
        return original(path,*args,**kw)
    monkeypatch.setattr(production.os,'stat',rename_then_stat)
    if live:
        sampled=scan(root)
        assert sampled['transient_disappearances']==1
    else:
        with pytest.raises(FileNotFoundError): scan(root,live=False)
    assert seen and (root/'scene.blend').read_bytes()==b'synthetic'
    final=scan(root,live=False)
    assert final['files']=={'scene.blend':9} and final['bytes']==9


def test_rename_after_stat_uses_captured_size_without_second_lookup(tmp_path,monkeypatch):
    p=tmp_path/'temporary'; p.write_bytes(b'12345'); original=os.stat
    def stat_then_rename(path,*args,**kw):
        info=original(path,*args,**kw)
        if path=='temporary' and kw.get('dir_fd') is not None: p.rename(tmp_path/'final')
        return info
    monkeypatch.setattr(production.os,'stat',stat_then_rename)
    sample=scan(tmp_path)
    assert sample['bytes']==5 and sample['transient_disappearances']==0


@pytest.mark.parametrize('live',[True,False])
def test_missing_root_never_treated_as_a_transient_file(tmp_path,live):
    with pytest.raises(FileNotFoundError): scan(tmp_path/'missing',live=live)


@pytest.mark.parametrize('kind',['file','directory','dangling'])
def test_symlinks_are_rejected_even_during_live_sampling(tmp_path,kind):
    target=tmp_path/'target'
    if kind=='file': target.write_bytes(b'private')
    elif kind=='directory': target.mkdir()
    (tmp_path/'link').symlink_to(target,target_is_directory=kind=='directory')
    with pytest.raises(ValueError,match='redirected'): scan(tmp_path)


def test_directory_replaced_by_symlink_cannot_redirect_traversal(tmp_path,monkeypatch):
    tree=tmp_path/'tree'; tree.mkdir(); folder=tree/'child'; folder.mkdir()
    outside=tmp_path/'outside'; outside.mkdir(); (outside/'secret').write_bytes(b'no access')
    original=os.open; seen=[]
    def switch(path,flags,*args,**kw):
        if path=='child' and kw.get('dir_fd') is not None:
            folder.rename(tree/'old_child'); folder.symlink_to(outside,target_is_directory=True); seen.append(path)
        return original(path,flags,*args,**kw)
    monkeypatch.setattr(production.os,'open',switch)
    with pytest.raises(OSError): scan(tree)
    assert seen


@pytest.mark.parametrize('error',[PermissionError,OSError])
def test_permission_and_io_errors_are_not_ignored(tmp_path,monkeypatch,error):
    (tmp_path/'file').write_bytes(b'1'); original=os.stat
    def broken(path,*args,**kw):
        if path=='file' and kw.get('dir_fd') is not None: raise error('synthetic I/O failure')
        return original(path,*args,**kw)
    monkeypatch.setattr(production.os,'stat',broken)
    with pytest.raises(error): scan(tmp_path)


@pytest.mark.parametrize('live',[True,False])
@pytest.mark.parametrize('which',['bytes','count','time'])
def test_limits_still_apply_during_live_and_final_inventory(tmp_path,live,which):
    (tmp_path/'one').write_bytes(b'123'); (tmp_path/'two').write_bytes(b'4')
    kw={'bytes':{'max_bytes':3},'count':{'max_files':1},'time':{'deadline':-1}}[which]
    with pytest.raises(RuntimeError,match='budget exceeded'): scan(tmp_path,live=live,**kw)


def test_special_output_files_are_not_silently_excluded(tmp_path):
    os.mkfifo(str(tmp_path/'fifo'))
    with pytest.raises(ValueError,match='file type'): scan(tmp_path)


def test_deleted_subdirectory_is_transient_only_while_live(tmp_path,monkeypatch):
    folder=tmp_path/'empty'; folder.mkdir(); original=os.open; seen=[]
    def vanish(path,flags,*args,**kw):
        if path=='empty' and kw.get('dir_fd') is not None:
            folder.rmdir(); seen.append(path)
        return original(path,flags,*args,**kw)
    monkeypatch.setattr(production.os,'open',vanish)
    assert scan(tmp_path)['transient_disappearances']==1 and seen


def test_failed_process_launch_is_not_written_as_terminal_at_start(tmp_path,monkeypatch):
    request,proposal,audit,policy=authoring_fixture()
    monkeypatch.setattr(production.subprocess,'check_output',lambda *a,**kw:b'Blender 4.5.4 LTS\n')
    def fail(*args,**kwargs):raise OSError('synthetic launch failure')
    monkeypatch.setattr(production.subprocess,'Popen',fail)
    root=tmp_path/'failed';owner=production.SceneProduction(root,request,policy);result=owner.run(proposal,audit)
    invocation=load(root/'invocation.json')
    assert invocation['schema_version']=='production-invocation-v1' and invocation['status']=='STARTED'
    assert 'returncode' not in invocation and 'assets' not in invocation
    assert result['status']=='TOOL_ERROR' and result['failure_domain']=='tool_execution'
    assert 'synthetic launch failure' in result['reason']
    assert load(root/'production_result.json')==result
    assert owner.run(proposal,audit)==result


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',reason='actual Blender opt-in')
def test_actual_blender_repeated_exports(tmp_path):
    request,proposal,audit,policy=authoring_fixture()
    outputs=[]
    for index in range(3):
        result=production.SceneProduction(tmp_path/str(index),request,policy).run(proposal,audit)
        assert result['status']=='PRODUCED' and result['returncode']==0
        assert result['output_monitor']['version']=='fd-sampled-output-v1'
        invocation=load(tmp_path/str(index)/'invocation.json')
        assert invocation['schema_version']=='production-invocation-v1' and invocation['status']=='STARTED'
        assert invocation['terminal_result']=='production_result.json'
        assert 'returncode' not in invocation and 'assets' not in invocation
        assert result['schema_version']=='production-result-v1' and result['status']=='PRODUCED'
        outputs.append(result['assets']['cloth']['sha256'])
    assert len(set(outputs))==1


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',reason='actual Blender opt-in')
@pytest.mark.parametrize('withhold',['cloth.obj','scene.blend','backend_manifest.json'])
def test_actual_blender_missing_final_artifact_remains_failure(tmp_path,monkeypatch,withhold):
    request,proposal,audit,policy=authoring_fixture()
    original=production.scan_output_tree; removed=[]
    def remove_before_final(root,*args,**kwargs):
        if kwargs.get('live') is False and not removed:
            path=Path(root)/'artifacts'/withhold
            path.rename(path.with_name('withheld_'+path.name)); removed.append(str(path))
        return original(root,*args,**kwargs)
    monkeypatch.setattr(production,'scan_output_tree',remove_before_final)
    rejected=production.SceneProduction(tmp_path/'missing',request,policy).run(proposal,audit)
    assert removed and rejected['status']=='TOOL_ERROR'
    assert rejected['returncode']==0 and rejected['failure_domain']=='export_reread'
    assert not rejected['publication_ready']
