"""Synthetic provenance controls for the native-study renderer, no simulation."""
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest,file_digest
from tools.render_material_study import load_series


def fixture(tmp_path):
    root=tmp_path/'study'; folder=root/'s02_baseline'; folder.mkdir(parents=True)
    config={'synthetic':True}; (folder/'config.json').write_text(json.dumps(config))
    plan={'cases':[{'id':'s02_baseline','steps':100,'dt':.02,'config_sha256':digest(config)}]}
    (root/'plan.json').write_text(json.dumps(plan))
    raw=folder/'execution/observations/observations.jsonl'; raw.parent.mkdir(parents=True)
    rows=[{'run_id':'s02_baseline','time':i*.02,'native_snapshot':{
        'nodes':[{'position':[0,0,0]},{'position':[1,0,0]},{'position':[0,1,0]}],
        'triangles':[[0,0,1,2]],'constraints':[[0,0,0,0,0]]}} for i in range(101)]
    raw.write_text('\n'.join(json.dumps(r) for r in rows)+'\n')
    (folder/'metrics.json').write_text(json.dumps({'frames':[]}))
    (folder/'execution/child_result.json').write_text('{}')
    result={'status':'PASS','config_sha256':file_digest(folder/'config.json'),
        'artifacts':{p.relative_to(folder).as_posix():file_digest(p) for p in folder.rglob('*') if p.is_file()}}
    (folder/'result.json').write_text(json.dumps(result))
    summary={'plan_sha256':file_digest(root/'plan.json'),'agent_closed_loop_success':False,
        'results':[{'id':'s02_baseline','result_sha256':file_digest(folder/'result.json')}]}
    (root/'summary.json').write_text(json.dumps(summary))
    return root,folder


def test_preview_selects_exact_samples_without_interpolation(tmp_path):
    root,_=fixture(tmp_path); series=load_series(root,'s02_baseline')
    assert len(series['frames'])==21
    assert [r['time'] for r in series['frames']]==pytest.approx([i*.1 for i in range(21)])
    assert series['frames'][0]['points'].tolist()==[[0,0,0],[1,0,0],[0,0,1]]


@pytest.mark.parametrize('fault',['raw','config','metrics','plan','result','autonomous','failed'])
def test_preview_refuses_changed_or_mislabeled_outputs(tmp_path,fault):
    root,folder=fixture(tmp_path)
    paths={'raw':folder/'execution/observations/observations.jsonl','config':folder/'config.json',
           'metrics':folder/'metrics.json','plan':root/'plan.json','result':folder/'result.json'}
    if fault in paths:
        path=paths[fault]; path.write_text(path.read_text()+'\n')
    else:
        summary=json.loads((root/'summary.json').read_text())
        if fault=='autonomous': summary['agent_closed_loop_success']=True
        else:
            result=json.loads((folder/'result.json').read_text()); result['status']='ERROR'
            (folder/'result.json').write_text(json.dumps(result))
            summary['results'][0]['result_sha256']=file_digest(folder/'result.json')
        (root/'summary.json').write_text(json.dumps(summary))
    with pytest.raises(ValueError): load_series(root,'s02_baseline')
