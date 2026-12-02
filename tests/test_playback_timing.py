import json
import os
from pathlib import Path
import subprocess
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.playback_timing import times,schedule


def test_playback_does_not_invent_acceptance_and_escapes_explicit_notice():
    from tools.deliver_natural_scene import page
    text=page('fixture',[dict(path='0.png',step=0,time_s=0.)],.02)
    assert '工程检查通过' not in text and '不代表检查通过' in text
    explicit=page('fixture',[],.02,'REVIEW_REQUIRED <pending>')
    assert 'REVIEW_REQUIRED &lt;pending&gt;' in explicit and '工程检查通过' not in explicit


def test_uniform_and_noninteger_fps_clocks_are_preserved():
    assert schedule(dict(steps=3,dt=.02,duration=.06))['holds']==[1]*4
    r=schedule(dict(steps=3,dt=.03,duration=.09))
    assert (r['fps'],r['fps_base'])==(100,3)
    assert r['video_duration_s']==pytest.approx(.12)


def test_variable_initialization_is_sample_and_hold_not_interpolated():
    info=dict(steps=3,dt=.04,duration=.065,native_times=[0.,.005,.025,.065])
    r=schedule(info)
    assert r['native_frames']==4 and r['holds']==[1,4,8,8]
    assert r['encoded_frames']==21 and r['video_duration_s']==pytest.approx(.105)
    assert r['starts']==[1,2,6,14]
    assert times(info)==info['native_times']


@pytest.mark.parametrize('change',[dict(native_times=[0,.02,.01]),dict(native_times=[0,.01]),
    dict(duration=.04),dict(native_times=[0,float('nan'),.02]),dict(dt=0)])
def test_missing_retimed_nonfinite_or_invalid_clock_rejected(change):
    info=dict(steps=2,dt=.01,duration=.02,native_times=[0,.01,.02]);info.update(change)
    with pytest.raises(ValueError):schedule(info)


def test_unrepresentable_encoder_budget_is_not_silently_retimed():
    with pytest.raises(ValueError,match='encoder'):
        schedule(dict(steps=2,dt=.000001,duration=.000002))


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',reason='opt-in actual image/video encoder; synthetic display fixture only')
def test_real_variable_clock_html_and_video_encoding(tmp_path):
    from clothbenchagent.contracts.scene_package import immutable_json,file_digest
    from tools.deliver_natural_scene import verify_delivery
    fixture=immutable_json(tmp_path/'fixture.json',dict(description='Synthetic rendering fixture, NOT native/autonomous evidence'))
    info=dict(raw_path=str(fixture),raw_sha256=file_digest(fixture),steps=2,dt=.04,duration=.06,
        native_times=[0.,.02,.06],bindings={str(fixture):file_digest(fixture)})
    path=immutable_json(tmp_path/'info.json',info);root=Path(__file__).resolve().parents[1]
    script=tmp_path/'render_fixture.py'
    script.write_text('''import sys,json
from pathlib import Path
sys.path.insert(0,ROOT)
from tools.deliver_natural_scene import render_frames
info=json.loads(Path(INFO).read_text())
def frames(info):
    for i,t in enumerate(info['native_times']):
        yield i,t,[('cloth',[[-.3,1,0],[.3,1,0],[.3,1,.6],[-.3,1,.6]],[[0,1,2],[0,2,3]])]
render_frames(info,Path(OUTPUT),{'cloth':{'shape':'rectangle','mode':'free_dynamics'}},frames,'Encoder fixture','Synthetic display test, not simulation evidence')
'''.replace('ROOT',repr(str(root))).replace('INFO',repr(str(path))).replace('OUTPUT',repr(str(tmp_path/'delivery'))))
    result=subprocess.run(['/usr/local/bin/blender','--background','--threads','2','--python',str(script)],
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,universal_newlines=True,timeout=120)
    assert result.returncode==0,result.stdout[-4000:]
    verified=verify_delivery(tmp_path)
    assert verified['native_frames']==3 and verified['playback_timing']['encoded_frames']==5
    assert verified['video_duration_s']==pytest.approx(.1)
    assert [x['time_s'] for x in verified['images']]==[0.,.02,.06]
