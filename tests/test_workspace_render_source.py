"""Synthetic display transport, not a simulation or autonomous trial."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.workspace_render_source import read_service
from clothbenchagent import workspace_postprocess


def display_fixture(tmp_path):
    states=tmp_path/'states.jsonl'
    rows=[dict(sequence=i,time=i*.02,positions=[[0,0,0],[.1,0,0],[0,.1,i*.001]],triangles=[[0,1,2]]) for i in range(2)]
    states.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    evidence=tmp_path/'evidence.json';immutable_json(evidence,dict(origin='synthetic_test_not_solver'))
    info=dict(raw_path=str(states),raw_sha256=file_digest(states),steps=1,dt=.02,duration=.02,
        object_id='fixture_fabric',mode='dynamic_constraint',run_id='job_0001',status='SYNTHETIC_TRANSPORT_ONLY',
        scene_accepted=False,bindings={str(evidence):file_digest(evidence)})
    service=tmp_path/'delivery_job_0001';attempt=service/'attempt_0001';attempt.mkdir(parents=True)
    spec=dict(kind='delivery',job='job_0001',python=sys.executable,bindings=info['bindings'],
        render_source=dict(schema_version='checked-render-source-v1',info=info,
            specs={'fixture_fabric':dict(shape='rectangle',mode='dynamic_constraint')},
            title='Synthetic display transport',notice='合成测试，不是仿真或自主实验。'))
    immutable_json(service/'spec.json',spec);immutable_json(attempt/'request.json',dict(seconds=120))
    return service,attempt,spec,states,evidence


def test_display_boundary_needs_no_jsonschema_or_solver_packages(tmp_path):
    service,attempt,spec,states,evidence=display_fixture(tmp_path)
    script=('import sys; from clothbenchagent.workspace_render_source import read_service; '
        'from tools.render_workspace_scene import frames; '
        's=read_service(sys.argv[1],sys.argv[2],sys.argv[3]); '
        'assert len(list(frames(s["info"])))==2; '
        'assert "jsonschema" not in sys.modules; assert "numpy" not in sys.modules')
    r=subprocess.run([sys.executable,'-S','-B','-c',script,str(service/'spec.json'),digest(spec),str(attempt/'payload')],
        cwd=str(workspace_postprocess.ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    assert r.returncode==0,r.stderr
    argv=workspace_postprocess.command(None,service,attempt,spec)
    assert '--service-spec' in argv and '--python-exit-code' in argv and '--root' not in argv


@pytest.mark.parametrize('fault',['source','evidence','spec','digest','output'])
def test_display_transport_rejects_tampering(tmp_path,fault):
    service,attempt,spec,states,evidence=display_fixture(tmp_path)
    sha=digest(spec);output=attempt/'payload'
    if fault=='source':states.write_text('changed')
    if fault=='evidence':evidence.write_text('{}')
    if fault=='spec':(service/'spec.json').write_text('{}')
    if fault=='digest':sha='0'*64
    if fault=='output':output=tmp_path/'outside'
    with pytest.raises((ValueError,KeyError)):read_service(service/'spec.json',sha,output)


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',reason='real Blender display transport opt-in, no solver/model')
def test_real_blender_consumes_prechecked_states_without_native_validation_dependencies(tmp_path):
    service,attempt,spec,states,evidence=display_fixture(tmp_path)
    argv=workspace_postprocess.command(None,service,attempt,spec)
    r=subprocess.run(argv,cwd=str(workspace_postprocess.ROOT),env=workspace_postprocess.ENV,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=120)
    assert r.returncode==0,(r.stdout[-6000:],r.stderr[-6000:])
    from tools.deliver_natural_scene import verify_playback
    view=verify_playback(attempt/'payload')
    assert view['source']==spec['render_source']['info'] and view['native_frames']==2
    assert view['interpolation'] is False and view['geometry_modifiers']==[]
    assert (attempt/'payload/index.html').is_file() and (attempt/'payload/original.mp4').stat().st_size>0


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1' or not os.environ.get('CBA_RETAINED_ADAPTER_ROOT'),
    reason='opt-in retained real adapter data through owner prepare and isolated renderer, no model/new simulation')
def test_real_archived_adapter_owner_preparation_and_render_transport(tmp_path):
    from clothbenchagent.workspace_archive import ArchivedReadOnlyWorkspace
    from clothbenchagent.contracts.strict_io import load
    from tools.deliver_natural_scene import verify_playback
    root=Path(os.environ['CBA_RETAINED_ADAPTER_ROOT']).resolve()
    w=ArchivedReadOnlyWorkspace(root/'workspace');w.verify()
    actual=load(root/'result.json');job=actual['selected_job'];req=load(root/'requirements.json')
    receipt=w.owner/'jobs'/job/'job_result.json';before=file_digest(receipt)
    spec=workspace_postprocess.definition(w,'delivery',job,req,root)
    service=tmp_path/('delivery_'+job);attempt=service/'attempt_0001';attempt.mkdir(parents=True)
    immutable_json(service/'spec.json',spec);immutable_json(attempt/'request.json',dict(seconds=600))
    process=subprocess.run(workspace_postprocess.command(w,service,attempt,spec),
        cwd=str(workspace_postprocess.ROOT),env=workspace_postprocess.ENV,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=600)
    assert process.returncode==0,(process.stdout[-6000:],process.stderr[-6000:])
    files=workspace_postprocess.verify_payload(w,spec,attempt)
    assert 'index.html' in files and 'original.mp4' in files
    view=verify_playback(attempt/'payload')
    assert view['native_frames']==req['steps']+1 and view['source']==spec['render_source']['info']
    assert file_digest(receipt)==before
