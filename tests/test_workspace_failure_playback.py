"""Synthetic scope/ownership fixtures, not actual solver or model success."""
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_native_failure_evidence import fixture as prefix_fixture
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent import workspace_failure_playback as playback
from clothbenchagent.playback_timing import schedule,times
from tools.deliver_natural_scene import page,verify_playback,verify_delivery


def fixture(tmp_path,monkeypatch,**kwargs):
    w,job=prefix_fixture(tmp_path,monkeypatch,**kwargs)
    immutable_json(w.owner/'authority.json',w.authority)
    return w,job


@pytest.mark.parametrize('status',playback.FAILED)
def test_prefix_geometry_and_scope_exclude_torn_tail_without_changing_failure(tmp_path,monkeypatch,status):
    w,job=fixture(tmp_path,monkeypatch,status=status)
    before={p:file_digest(p) for p in job.rglob('*') if p.is_file()}
    info=playback.describe(w,job.name);rows=list(playback.frames(info));report=playback.validate_info(info)
    assert len(rows)==3 and [r[0] for r in rows]==[0,1,2]
    assert [r[1] for r in rows]==info['native_times']
    assert report['source_coverage']['uncommitted_tail_bytes']['states.jsonl']>0
    assert report['stop']['candidate_status']==status and report['failure_time_s'] is None
    assert not report['scene_accepted'] and not report['whole_task_verified']
    assert info['display_specs']=={'cloth':dict(shape='shell',mode='free_dynamics')}
    assert report['requested']['time_basis']=='unavailable'
    assert all(file_digest(p)==sha for p,sha in before.items())


def test_initial_only_display_is_not_one_completed_step_or_full_delivery(tmp_path,monkeypatch):
    w,job=fixture(tmp_path,monkeypatch,count=1)
    info=playback.describe(w,job.name)
    assert len(list(playback.frames(info)))==1 and info['steps']==0 and info['duration']==0
    timing=schedule(info)
    assert timing['native_frames']==1 and timing['holds']==[1]
    assert timing['video_duration_s']==info['dt']
    assert playback.validate_info(info)['source_coverage']['completed_steps']==0
    with pytest.raises(ValueError):times(dict(info,diagnostic_only=False))


@pytest.mark.parametrize('count',[1,3])
def test_prechecked_renderer_prefix_excludes_real_torn_journal_tail(tmp_path,monkeypatch,count):
    from clothbenchagent.workspace_render_source import prefix_frames
    w,job=fixture(tmp_path,monkeypatch,count=count)
    info=playback.describe(w,job.name)
    assert info['diagnostic_report']['source_coverage']['uncommitted_tail_bytes']['states.jsonl']>0
    expected=list(playback.frames(info))
    assert list(prefix_frames(info))==expected
    # A post-preparation edit is never allowed by the renderer boundary.
    with (job/'native/states.jsonl').open('ab') as stream:stream.write(b'changed')
    with pytest.raises(ValueError,match='changed'):list(prefix_frames(info))


def test_phase_times_do_not_turn_initialization_into_requested_motion(tmp_path,monkeypatch):
    w,job=fixture(tmp_path,monkeypatch,count=4,
        phases=['initialization','initialization','static','motion'],clocks=[0.,.005,.025,.065])
    task=w.root/'source/task';task.mkdir(parents=True)
    immutable_json(task/'requirements.json',dict(schema_version='workspace-garment-requirements-v2',steps=None,duration=None,
        motion_frames=80,dt=.04,static_seconds=5.,checking_policy={'qualification_seconds':.2}))
    info=playback.describe(w,job.name);report=playback.validate_info(info)
    assert info['native_times']==[0.,.005,.025,.065]
    assert [r['completed_steps'] for r in report['phase_observations']]==[1,1,1]
    assert [r['observed_duration_s'] for r in report['phase_observations']]==pytest.approx([.005,.02,.04])
    assert report['requested']['duration_s'] is None and report['requested']['steps'] is None
    assert report['requested']['motion']==dict(source_frames=80,steps=80,dt_s=.04,duration_s=3.2)
    assert report['requested']['static']==dict(requested_duration_s=5.,additional_qualification_s=.2)
    assert report['requested']['time_basis']=='separate_initialization_static_motion'
    assert '初始化不算动作时长' in playback.notice(info)
    assert 'phase motion | observed phase time=0.04 s' in playback.banner_text(info,3)
    assert schedule(info)['holds']==[1,4,8,8]


@pytest.mark.parametrize('status',['COMPLETE','RUNNING'])
def test_nonfailed_jobs_are_not_reclassified_as_diagnostic(tmp_path,monkeypatch,status):
    w,job=fixture(tmp_path,monkeypatch,status=status)
    with pytest.raises(ValueError,match='terminal failed'):playback.describe(w,job.name)


@pytest.mark.parametrize('fault',['head','legacy','states','exit'])
def test_unsealed_or_changed_sources_refused(tmp_path,monkeypatch,fault):
    w,job=fixture(tmp_path,monkeypatch)
    path=job/'native'/dict(head='checkpoint_head.json',states='states.jsonl',exit='process_result.json').get(fault,'unused')
    if fault=='legacy':
        path=job/'native_config.json';value=load(path);value.pop('observation_protocol');path.write_text(json.dumps(value))
    else:path.write_text('{}')
    with pytest.raises((ValueError,KeyError)):playback.describe(w,job.name)


@pytest.mark.parametrize('mainline',[False,True])
@pytest.mark.parametrize('last_status',['PROCESS_FAILED','COMPLETE','RUNNING'])
def test_latest_target_not_older_failure_or_diagnostic_is_selected(tmp_path,monkeypatch,mainline,last_status):
    owner=tmp_path/'owner';jobs=owner/'jobs';jobs.mkdir(parents=True)
    for i,status,role,probe in [(1,'PROCESS_FAILED','target',False),(2,last_status,'target',False),
                               (3,'PROCESS_FAILED','diagnostic',False),(4,'PROCESS_FAILED','target',True)]:
        folder=jobs/('job_%04d'%i);folder.mkdir()
        immutable_json(folder/'spec.json',dict(kind='native',mainline={'role':role},parameter_probe=probe))
        if status!='RUNNING':immutable_json(folder/'job_result.json',dict(status=status))
    w=SimpleNamespace(owner=owner,authority={},jobs=lambda:sorted(jobs.iterdir()))
    monkeypatch.setattr('clothbenchagent.workflow_state.enabled',lambda w:mainline)
    monkeypatch.setattr('clothbenchagent.workflow_state.state',lambda w:dict(selected_target='job_0002'))
    assert playback.latest_failed_target(w)==('job_0002' if last_status=='PROCESS_FAILED' else None)


def payload(tmp_path,info):
    """Hash/disclosure fixture only; bytes below are intentionally not PNG/video."""
    out=tmp_path/'delivery';out.mkdir();images=[]
    for i,t in enumerate(info['native_times']):
        path=out/('frame_%04d.png'%i);path.write_bytes(b'SYNTHETIC IMAGE FIXTURE')
        images.append(dict(step=i,time_s=t,path=path.name,sha256=file_digest(path),diagnostic_banner=playback.banner_text(info,i)))
    (out/'original.mp4').write_bytes(b'SYNTHETIC VIDEO FIXTURE')
    (out/'index.html').write_text(page('Synthetic fixture',images,info['dt'],playback.notice(info),info))
    immutable_json(out/'failure_scope.json',info['diagnostic_report'])
    manifest=dict(source=info,images=images,native_frames=len(images),physical_duration_s=info['duration'],
        diagnostic_only=True,whole_task_verified=False,display_annotations=playback.annotations(info),
        acceptance_notice=playback.notice(info),failure_scope_sha256=file_digest(out/'failure_scope.json'),
        html_sha256=file_digest(out/'index.html'),video_sha256=file_digest(out/'original.mp4'),playback_timing=schedule(info))
    immutable_json(out/'manifest.json',manifest)
    return out,manifest


def test_diagnostic_html_stops_at_last_state_and_full_delivery_refuses_it(tmp_path,monkeypatch):
    w,job=fixture(tmp_path,monkeypatch,phases=['<script>','<script>','motion'])
    info=playback.describe(w,job.name);out,manifest=payload(tmp_path,info)
    document=(out/'index.html').read_text()
    assert 'looping=false' in document and '后续不可用' in document
    assert 'INCOMPLETE / DIAGNOSTIC ONLY' in document and '&lt;script&gt;' in document
    assert '../result.json' not in document and 'failure_scope.json' in document
    assert verify_playback(out)==manifest and playback.verify(w,job.name,out)==manifest
    with pytest.raises(ValueError,match='not full scene delivery'):verify_delivery(tmp_path)


@pytest.mark.parametrize('fault',['top_flag','acceptance','scope','image_banner','annotations','requested','source'])
def test_diagnostic_scope_cannot_be_removed_or_promoted(tmp_path,monkeypatch,fault):
    w,job=fixture(tmp_path,monkeypatch);info=playback.describe(w,job.name);out,manifest=payload(tmp_path,info)
    if fault=='top_flag':manifest['diagnostic_only']=False
    elif fault=='acceptance':manifest['source']['scene_accepted']=True
    elif fault=='scope':manifest['source']['diagnostic_report']['whole_task_verified']=True
    elif fault=='image_banner':manifest['images'][0].pop('diagnostic_banner')
    elif fault=='annotations':manifest['display_annotations']['persistent_in_png_and_mp4']=False
    elif fault=='requested':
        manifest['source']['diagnostic_report']['requested']['duration_s']=.01
        scope=out/'failure_scope.json';scope.write_text(json.dumps(manifest['source']['diagnostic_report']))
        manifest['failure_scope_sha256']=file_digest(scope)
    else:(job/'native/states.jsonl').write_bytes(b'changed')
    (out/'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises((ValueError,KeyError)):playback.verify(w,job.name,out)


def test_diagnostic_service_definition_binds_native_exit_and_never_selects_full_delivery(tmp_path,monkeypatch):
    from clothbenchagent import workspace_postprocess as service
    w,job=fixture(tmp_path,monkeypatch)
    monkeypatch.setattr(service,'enabled',lambda w:True)
    spec=service.definition(w,'diagnostic',job.name,{})
    assert spec['root'] is None and spec['kind']=='diagnostic'
    for name in ['checkpoint_head.json','process_result.json','states.jsonl']:
        assert str(job/'native'/name) in spec['bindings']
    with pytest.raises(ValueError,match='frozen task'):service.definition(w,'diagnostic',job.name,{'steps':3})


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',reason='actual single-state encoder, synthetic checkpoint data; not native evidence')
def test_real_encoder_can_display_only_initial_state_without_inventing_motion(tmp_path,monkeypatch):
    w,job=fixture(tmp_path,monkeypatch,count=1)
    info=playback.describe(w,job.name);path=immutable_json(tmp_path/'info.json',info)
    script=tmp_path/'render_fixture.py';out=tmp_path/'delivery'
    script.write_text('''import sys,json
from pathlib import Path
sys.path.insert(0,ROOT)
from clothbenchagent.workspace_failure_playback import frames,notice
from tools.deliver_natural_scene import render_frames
info=json.loads(Path(INFO).read_text())
render_frames(info,Path(OUTPUT),info['display_specs'],frames,'Synthetic initial-only encoder fixture',notice(info))
'''.replace('ROOT',repr(str(Path(__file__).resolve().parents[1]))).replace('INFO',repr(str(path))).replace('OUTPUT',repr(str(out))))
    result=subprocess.run(['/usr/local/bin/blender','--background','--threads','2','--python',str(script)],
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,universal_newlines=True,timeout=120)
    assert result.returncode==0,result.stdout[-4000:]
    rendered=verify_playback(out)
    assert rendered['native_frames']==1 and rendered['physical_duration_s']==0
    assert rendered['playback_timing']['encoded_frames']==1
    assert rendered['video_duration_s']==info['dt']
    assert rendered['source']['diagnostic_report']['source_coverage']['completed_steps']==0
    with pytest.raises(ValueError,match='not full scene delivery'):verify_delivery(tmp_path)
