"""Synthetic discretization/support controls; no native or model claims."""
import copy
import json
import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.cipc_shell_driver import selected_regions
from tools.run_cipc_gallery_pilot import s03_protocol
from tools.study_cipc_materials import refined_mesh
from tools.study_s03_resolution import resolution_cases,freeze
from clothbenchagent.contracts.scene_package import digest,file_digest
from tools.render_s03_resolution import native_frames,verify_comparison


def test_density_controls_preserve_physical_support_extent_and_free_outer_edges(tmp_path):
    _,package,_=s03_protocol('synthetic')
    rest=next(c for c in package['checks'] if c['check_id']=='loaded_geometry')['parameters']['references'][0]
    cases=resolution_cases()
    assert [c['triangle_count'] for c in cases]==[800,3200,12800]
    assert [c['vertex_count'] for c in cases]==[441,1681,6561]
    for case,count in zip(cases,(9,25,81)):
        path=tmp_path/(case['id']+'.obj'); refined_mesh(rest,path,case['segments'])
        mesh=read_mesh(path,'obj-tri-v1')
        fixed=selected_regions(mesh['vertices'],[case['constraint_box']])
        assert fixed==case['expected_fixed_regions'] and len(fixed[0])==count
        assert len(mesh['faces'])==case['triangle_count'] and len(mesh['vertices'])==case['vertex_count']
        for axis in (0,2):
            assert min(mesh['vertices'][i][axis] for i in fixed[0])==pytest.approx(-.05)
            assert max(mesh['vertices'][i][axis] for i in fixed[0])==pytest.approx(.05)
        assert not any(abs(mesh['vertices'][i][0])==.5 or abs(mesh['vertices'][i][2])==.5 for i in fixed[0])
        assert all(v[1]==1. for v in mesh['vertices'])


def test_resolution_definition_changes_only_density_and_corresponding_selector():
    cases=copy.deepcopy(resolution_cases())
    varying={'id','segments','vertex_count','triangle_count','constraint_box','expected_fixed_regions'}
    shared=[{k:v for k,v in c.items() if k not in varying} for c in cases]
    assert shared[0]==shared[1]==shared[2]
    assert shared[0]['steps']*shared[0]['dt']==shared[0]['duration']==.6
    cases[0]['constraint_box']['minimum'][0]=.1
    assert resolution_cases()[0]['constraint_box']['minimum'][0]==.425


@pytest.mark.parametrize('resolutions,seconds',[([],180),([40,40],180),([60],180),([80],0),([80],601),([80],True)])
def test_refinement_bounds_fail_before_creating_output(tmp_path,resolutions,seconds):
    root=tmp_path/'absent'
    with pytest.raises(ValueError): freeze(root,'unused','unused','unused',resolutions,seconds)
    assert not root.exists()


def preview_fixture(tmp_path,fault=None):
    from tests.test_shell_pilot_evidence import fixture
    root=tmp_path/'study'; folder=root/'s03_mesh_20'; folder.mkdir(parents=True)
    _,rows=fixture(); case=resolution_cases()[0]; case['fixed_regions']=case['expected_fixed_regions']
    mesh=folder/'cloth.obj'; mesh.write_text('# synthetic provenance stub, never simulated\n')
    config={'objects':[{'path':str(mesh),'sha256':file_digest(mesh)}]}
    (folder/'config.json').write_text(json.dumps(config)); case['config_sha256']=digest(config)
    if fault=='label': case['segments']=40
    plan={'study_family':'s03_resolution','cases':[case]}; (root/'plan.json').write_text(json.dumps(plan))
    for row in rows:
        row['run_id']=case['id']; row['components'][0]['asset_sha256']=file_digest(mesh)
        row['native_snapshot']['constraints']=[[j,i,0,1,0] for j,i in enumerate(case['fixed_regions'][0])]
    if fault=='time': rows[-1]['time']+=.01
    if fault=='missing': rows.pop()
    if fault=='support': rows[-1]['native_snapshot']['constraints'].pop()
    raw=folder/'execution/observations/observations.jsonl'; raw.parent.mkdir(parents=True)
    raw.write_text('\n'.join(json.dumps(row) for row in rows)+'\n')
    (folder/'metrics.json').write_text('{}'); (folder/'execution/child_result.json').write_text('{}')
    result={'status':'PASS','config_sha256':file_digest(folder/'config.json'),
        'artifacts':{p.relative_to(folder).as_posix():file_digest(p) for p in folder.rglob('*') if p.is_file()}}
    (folder/'result.json').write_text(json.dumps(result))
    summary={'plan_sha256':file_digest(root/'plan.json'),'agent_closed_loop_success':False,'model_calls':0,
        'results':[{'id':case['id'],'status':'PASS','result_sha256':file_digest(folder/'result.json')}]}
    if fault=='autonomous': summary['agent_closed_loop_success']=True
    if fault=='raw_hash': raw.write_text(raw.read_text()+'\n')
    if fault=='asset': mesh.write_text('changed')
    (root/'summary.json').write_text(json.dumps(summary))
    return root


def test_resolution_preview_uses_complete_native_frames(tmp_path):
    frames,source=native_frames(preview_fixture(tmp_path),'s03_mesh_20')
    assert len(frames)==31 and [r[0] for r in frames]==list(range(31))
    assert len(frames[-1][2][0][1])==441 and len(frames[-1][2][0][2])==800
    assert source['case']['segments']==20


@pytest.mark.parametrize('fault',['label','time','missing','support','autonomous','raw_hash','asset'])
def test_resolution_preview_rejects_false_or_changed_evidence(tmp_path,fault):
    with pytest.raises(ValueError): native_frames(preview_fixture(tmp_path,fault),'s03_mesh_20')


@pytest.mark.parametrize('fault',[None,'gravity','support','order'])
def test_comparison_cannot_silently_change_physics_or_support(fault):
    groups=[([] ,{'case':c,'comparison_physics':{'gravity':[0,-9.81,0]}}) for c in resolution_cases()]
    if fault=='gravity': groups[-1][1]['comparison_physics']['gravity'][1]=-1
    if fault=='support': groups[-1][1]['case']['support_bounds_m']['min'][0]=-.075
    if fault=='order': groups.reverse()
    if fault:
        with pytest.raises(ValueError): verify_comparison(groups)
    else: verify_comparison(groups)
