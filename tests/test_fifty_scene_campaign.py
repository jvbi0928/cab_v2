"""Synthetic tests only; not evidence of a real model or native simulation."""
import copy
from pathlib import Path
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.native_execution_limits import schedule,output_bytes
from clothbenchagent.text_scene_runtime import candidate_namespace,ROOT
from tools.run_fifty_scene_campaign import catalog,CATALOG,publish
from tools.deliver_natural_scene import page,native_frames


@pytest.mark.parametrize('seconds,steps',[(.1,5),(1.2,60),(4.,200),(8.,400)])
def test_long_schedule_keeps_exact_requested_window(seconds,steps):
    assert schedule(seconds,.02,.1)==dict(probe=5,formal=steps)


@pytest.mark.parametrize('seconds',[0,8.02,4.01,float('nan'),True])
def test_invalid_or_unaligned_horizons_rejected(seconds):
    with pytest.raises(ValueError):schedule(seconds,.02,.1)


def test_output_limits_do_not_allow_arbitrary_unbounded_storage():
    assert output_bytes(4*1024**3)==4*1024**3
    for value in (True,0,5*1024**3):
        with pytest.raises(ValueError):output_bytes(value)


def test_external_root_only_moves_tiny_candidates_inside_repo(tmp_path):
    a=candidate_namespace(tmp_path/'one');b=candidate_namespace(tmp_path/'two')
    assert a!=b and a.startswith('output/external_scene_candidates/')
    assert ROOT in (ROOT/a).parents
    assert candidate_namespace(ROOT/'output'/'test')=='output/test/candidates'
    with pytest.raises(ValueError):candidate_namespace(ROOT)
    link=tmp_path/'link';link.symlink_to(tmp_path,target_is_directory=True)
    with pytest.raises(ValueError):candidate_namespace(link/'trial')


def test_catalog_extracts_exactly_50_plain_inputs():
    rows=catalog(CATALOG);assert len(rows)==50
    b01=next(r for r in rows if r['case_id']=='B01')
    assert '81×81' in b01['original_text'] and '仿真 4 秒' in b01['original_text']
    assert '当前差距' not in b01['original_text']
    assert all('自主完成' in row['original_text'] for row in rows)


def test_playback_escapes_labels_and_has_real_frame_controls():
    text=page('</script><img>',[dict(path='frame_0000.png',step=0,time_s=0)],.02)
    assert '<h1>&lt;/script&gt;&lt;img&gt;</h1>' in text
    assert '上一帧' in text and '下一帧' in text and 'requestAnimationFrame' in text
    assert 'interpolate' not in text


def test_registry_never_fakes_missing_animation(tmp_path):
    (tmp_path/'pages').mkdir()
    cases=[dict(case_id='B01',title='test',original_text='原文')]
    publish(tmp_path,dict(cases=cases,selected=['B01']),{})
    assert 'NOT_STARTED' in (tmp_path/'index.html').read_text()
    assert '<iframe' not in (tmp_path/'pages/B01.html').read_text()


def test_native_playback_rejects_missing_frames(tmp_path,monkeypatch):
    import json
    import tools.deliver_natural_scene as delivery
    monkeypatch.setattr(delivery,'surface_groups',lambda row:[])
    monkeypatch.setattr(delivery,'validate_snapshot_clock',lambda step,clock,previous,sequence:sequence+1)
    row=dict(run_id='r',length_unit='m',coordinate_space='world',components=[],time=0,native_snapshot=dict(step={}))
    raw=tmp_path/'frames.jsonl';raw.write_text(json.dumps(row)+'\n')
    with pytest.raises(ValueError,match='incomplete'):
        list(native_frames(dict(raw_path=str(raw),run_id='r',dt=.02,steps=200)))


@pytest.mark.parametrize('module_name',['cipc_shell_driver','cipc_scene_driver'])
def test_native_cli_long_horizon_and_storage_are_owner_inputs(module_name,tmp_path,monkeypatch):
    import importlib,sys
    module=importlib.import_module('clothbenchagent.'+module_name)
    captured=[]
    monkeypatch.setattr(module,'run',lambda *args,**kwargs:captured.append((args,kwargs)))
    monkeypatch.setattr(module.resource,'setrlimit',lambda *args:None)
    monkeypatch.setenv('CBA_STAGE','formal');monkeypatch.setenv('CBA_OUTPUT_DIR',str(tmp_path))
    monkeypatch.delenv('CBA_EFFECTIVE_PORT',raising=False)
    config=tmp_path/'config.json';config.write_text('{}')
    argv=['driver','--config',str(config),'--repository',str(tmp_path),'--build-directory',str(tmp_path),
        '--formal-steps','200','--output-limit-mib','4096']
    monkeypatch.setattr(sys,'argv',argv);module.main()
    assert captured[0][0][4]==200 and captured[0][1]['owner_output_limit_bytes']==4*1024**3
    if module_name=='cipc_shell_driver':assert captured[0][1]['owner_formal_steps']==200
    argv[argv.index('200')]='401'
    with pytest.raises((ValueError,SystemExit)):module.main()
