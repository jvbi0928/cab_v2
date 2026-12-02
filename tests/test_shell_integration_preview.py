"""Synthetic engineering-preview provenance tests, never physical evidence."""
import copy
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_shell_pilot_evidence import fixture
from clothbenchagent.contracts.scene_package import file_digest
from tools.render_cipc_shell_integration import integration_frames


def prepare(tmp_path, candidate='S02', fault=None):
    root=tmp_path/'engineering'; root.mkdir()
    prefix='normal/' if candidate in ('S02','S03') else ''
    path=root/(prefix+'execution/observations/observations.jsonl'); path.parent.mkdir(parents=True)
    _,rows=fixture()
    for r in rows: r['run_id']=root.name+('_normal' if candidate in ('S02','S03') else '')
    if fault=='identity': rows[-1]['run_id']='different'
    if fault=='time': rows[-1]['time']+=.001
    if fault=='frame': rows.pop()
    if fault=='topology': rows[-1]['native_snapshot']['triangles'].pop()
    path.write_text('\n'.join(json.dumps(r) for r in rows)+'\n')
    process=root/(prefix+'process.json'); process.write_text(json.dumps({'exit_code':0,'timeout':False}))
    authority={'evidence_level':'owner_authored_native_integration_test','candidate_id':candidate,
        'model_calls':0,'fresh_assets':True,'allowed_asset_ids':[]}
    if fault=='origin': authority['evidence_level']='autonomous_development_native_preview'
    if fault=='model': authority['model_calls']=1
    (root/'authority.json').write_text(json.dumps(authority))
    if candidate in ('S02','S03'):
        (root/'normal/result.json').write_text(json.dumps({'control_passed':fault!='normal_fail'}))
    result={'status':'PASS','agent_closed_loop_success':False,'formal_ready':False,
        'artifacts':{str(p.relative_to(root)):file_digest(p) for p in root.rglob('*') if p.is_file()}}
    if fault=='autonomous': result['agent_closed_loop_success']=True
    if fault=='failed': result['status']='FAIL'
    if fault=='hash': path.write_text(path.read_text()+'\n')
    (root/'result.json').write_text(json.dumps(result))
    return root


@pytest.mark.parametrize('candidate',['S01','S02','S03'])
def test_engineering_preview_keeps_origin_and_exact_frames(tmp_path,candidate):
    root=prepare(tmp_path,candidate)
    frames,path,cid=integration_frames(root)
    assert cid==candidate and [f[0] for f in frames]==[0,10,20,30]
    assert path.is_file() and len(frames[0][2][0][1])==441


@pytest.mark.parametrize('fault',['identity','time','frame','topology','origin','model','normal_fail','autonomous','failed','hash'])
@pytest.mark.parametrize('candidate',['S02','S03'])
def test_engineering_preview_refuses_false_labels_or_changed_evidence(tmp_path,fault,candidate):
    with pytest.raises(ValueError): integration_frames(prepare(tmp_path,candidate,fault=fault))
