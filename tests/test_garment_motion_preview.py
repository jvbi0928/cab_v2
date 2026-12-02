"""Synthetic presentation/evidence tests, not native simulation evidence."""
import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from tools.make_garment_motion_preview import verified_scope,make


def fixture(root,accepted):
    native=root/'simulation';native.mkdir()
    immutable_json(native/'request.json',{'synthetic':True})
    sources={str(native/'request.json'):file_digest(native/'request.json')}
    if accepted:
        immutable_json(native/'dynamics_audit.json',dict(dynamics_gate_passed=True,errors=[]))
        immutable_json(root/'result.json',dict(status='ACCEPTED',scene_run_dir=str(native)))
        immutable_json(root/'workflow_acceptance.json',dict(checks={'synthetic':True},
            native_audit_sha256=file_digest(native/'dynamics_audit.json')))
        sources.update({str(p):file_digest(p) for p in (root/'result.json',root/'workflow_acceptance.json',native/'dynamics_audit.json')})
    return dict(source=sources,scope=('Registered autonomous-NL workflow engineering preview; not formal scientific acceptance'
        if accepted else 'Engineering sewing preview, NOT accepted garment or NL autonomy'))


@pytest.mark.parametrize('accepted',[True,False])
def test_scope_and_playback_caption(tmp_path,accepted):
    data=fixture(tmp_path,accepted);assert verified_scope(data)==accepted
    images=[]
    for step in (1,2):
        path=tmp_path/('step_%04d.png'%step);path.write_bytes(b'synthetic image bytes')
        images.append(dict(path=path.name,sha256=file_digest(path),step=step,time_s=step*.04,
            phase='body_motion',motion_frame={'source_frame':step-1},seam_max_m=.0001))
    data['images']=images;immutable_json(tmp_path/'manifest.json',data);make(tmp_path)
    page=(tmp_path/'motion.html').read_text()
    assert ('本次自然语言自主流程已通过' in page)==accepted
    receipt=json.loads((tmp_path/'motion_manifest.json').read_text())
    assert receipt['interpolation'] is False and receipt['frames']==2


def test_scope_cannot_promote_engineering_run(tmp_path):
    data=fixture(tmp_path,False);data['scope']='Registered autonomous-NL workflow engineering preview; not formal scientific acceptance'
    with pytest.raises(ValueError,match='scope'):verified_scope(data)


def test_unbound_acceptance_is_rejected(tmp_path):
    data=fixture(tmp_path,True);del data['source'][str(tmp_path/'result.json')]
    with pytest.raises(ValueError,match='bound'):verified_scope(data)


def test_changed_evidence_is_rejected(tmp_path):
    data=fixture(tmp_path,True);(tmp_path/'result.json').write_text('{}')
    with pytest.raises(ValueError,match='changed'):verified_scope(data)


@pytest.mark.parametrize('defect',['failed_audit','false_check','wrong_native_path'])
def test_invalid_acceptance_is_not_promoted(tmp_path,defect):
    data=fixture(tmp_path,True)
    if defect=='failed_audit':
        p=tmp_path/'simulation/dynamics_audit.json';d=json.loads(p.read_text());d['dynamics_gate_passed']=False
    elif defect=='false_check':
        p=tmp_path/'workflow_acceptance.json';d=json.loads(p.read_text());d['checks']['synthetic']=False
    else:
        p=tmp_path/'result.json';d=json.loads(p.read_text());d['scene_run_dir']='wrong'
    p.write_text(json.dumps(d));data['source'][str(p)]=file_digest(p)
    with pytest.raises(ValueError,match='acceptance evidence'):verified_scope(data)
