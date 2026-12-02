"""Synthetic preview provenance tests, not Agent or native success evidence."""
import json
import math

import pytest

from clothbenchagent.contracts.scene_package import file_digest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_shell_pilot_evidence import fixture
from tools.render_cipc_shell_trial import trial_frames,camera_fit


def prepared(tmp_path, fault=None):
    root=tmp_path/'trial'; root.mkdir(); scene=root/'construction/scene_run'; scene.mkdir(parents=True)
    result=root/'result.json'; result.write_text(json.dumps({'status':'ACCEPTED'}))
    card=scene/'run_card.json'; card.write_text(json.dumps({'status':'ACCEPTED','remaining_check_ids':[],'candidate_digest':'synthetic'}))
    _,rows=fixture()
    if fault=='identity': rows[-1]['run_id']='wrong'
    if fault=='time': rows[-1]['time']+=.01
    if fault=='frame': rows.pop()
    if fault=='mesh': rows[-1]['native_snapshot']['triangles'].pop()
    raw=scene/'executions/synthetic/observations/observations.jsonl'; raw.parent.mkdir(parents=True)
    raw.write_text('\n'.join(json.dumps(r) for r in rows)+'\n')
    execution={'returncode':0,'inputs_unchanged':True,'artifacts':{'observations/observations.jsonl':
        {'sha256':file_digest(raw),'bytes':raw.stat().st_size}}}
    if fault=='process': execution['returncode']=1
    record=scene/'execution_records/synthetic.json'; record.parent.mkdir()
    record.write_text(json.dumps(execution))
    audit={'schema_version':'s01-autonomous-development-audit-v1','trial_root':str(root),'status':'ACCEPTED',
        'agent_closed_loop_success':True,'formal_ready':False,'agent_authored_files_verified':True,
        'fresh_assets':True,'allowed_asset_ids':[],'manual_fallback_executed':False,'repair_attempts':0,
        'production_recipe_matches_model':True,'source_hashes':{'result.json':file_digest(result),
        'construction/scene_run/run_card.json':file_digest(card)},'generated_files':{},
        'execution_records':[{'stage':'formal','candidate_digest':'synthetic','run_id':'synthetic',
            'execution_record_sha256':file_digest(record)}]}
    if fault=='origin': audit['agent_closed_loop_success']=False
    if fault=='reused': audit['fresh_assets']=False
    if fault=='repaired': audit['repair_attempts']=1
    if fault=='manual': audit['manual_fallback_executed']=True
    if fault=='raw_hash': raw.write_text(raw.read_text()+'\n')
    if fault=='receipt': record.write_text('{}')
    if fault=='result_hash': result.write_text('{"status":"ERROR"}')
    path=tmp_path/'audit.json'; path.write_text(json.dumps(audit))
    return root,path


def test_preview_reads_only_requested_real_state_frames(tmp_path):
    root,audit=prepared(tmp_path)
    frames,provenance=trial_frames(root,audit)
    assert [f[0] for f in frames]==[0,10,20,30]
    assert len(frames[-1][2][0][1])==441 and len(frames[-1][2][0][2])==800
    assert provenance['source_frames']==31 and provenance['audit_sha256']==file_digest(audit)
    view=camera_fit(frames)
    for _,_,groups in frames:
        for _,vertices,_ in groups:
            assert all(math.sqrt(sum((v[k]-view['target'][k])**2 for k in range(3)))<view['ortho_scale']/2 for v in vertices)


def test_camera_fit_requires_nonempty_finite_extent():
    with pytest.raises(ValueError): camera_fit([])
    with pytest.raises(ValueError): camera_fit([(0,0,[('point',[[0,0,0]],[])])])


@pytest.mark.parametrize('fault',['identity','time','frame','mesh','process','origin','raw_hash','receipt','result_hash','reused','repaired','manual'])
def test_preview_rejects_unverified_or_incomplete_native_evidence(tmp_path,fault):
    root,audit=prepared(tmp_path,fault)
    with pytest.raises(ValueError): trial_frames(root,audit)
