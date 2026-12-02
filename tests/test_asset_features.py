"""Geometric feature tests; caller labels never become anatomical evidence."""
import copy
import os
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_artifact_geometry import desc,write_mesh
from clothbenchagent.asset_features import measure
from clothbenchagent.workspace_components import validate_request
from clothbenchagent.contracts.strict_io import load

CUBE=[[0,0,0],[2,0,0],[2,3,0],[0,3,0],[0,0,4],[2,0,4],[2,3,4],[0,3,4]]
FACES=[[0,2,1],[0,3,2],[4,5,6],[4,6,7],[0,1,5],[0,5,4],[3,7,6],[3,6,2],[0,4,7],[0,7,3],[1,2,6],[1,6,5]]


def request(unit='m'):
    return dict(artifact=desc(unit=unit),sections=[dict(id='declared_plane',axis=1,level_m=1.3,tolerance_m=1e-8)],
        vertex_groups=[dict(id='explicit_anchors',vertex_ids=[0,1,3])])


@pytest.mark.parametrize('unit,scale,shift',[('m',1,0),('cm',100,0),('mm',1000,2)])
def test_section_and_vertex_measurements_respect_units_and_origin(tmp_path,unit,scale,shift):
    points=[[x*scale,(y+shift)*scale,z*scale] for x,y,z in CUBE]
    write_mesh(tmp_path/'mesh.obj',points,faces=FACES);p=request(unit);p['sections'][0]['level_m']+=shift
    validate_request('asset.measure_features',dict(output='work/features',parameters=p))
    result=measure(p,lambda x:tmp_path/x[5:],tmp_path/'features')
    data=load(tmp_path/'features/features.json');s=data['sections'][0]
    assert s['status']=='MEASURED' and s['full_contour_count']==1
    assert s['contours'][0]['perimeter_m']==pytest.approx(12.)
    assert data['vertex_groups'][0]['positions_m'][2]==[0,3+shift,0]
    assert not data['scene_accepted'] and not data['native_state_verified'] and result['unavailable_sections']==0
    assert 'caller' in s['semantic_authority']


def test_open_or_empty_sections_are_unavailable_not_zero_circumference(tmp_path):
    write_mesh(tmp_path/'mesh.obj');p=request();p['sections'][0]['level_m']=.4
    measure(p,lambda x:tmp_path/x[5:],tmp_path/'out')
    s=load(tmp_path/'out/features.json')['sections'][0]
    assert s['status']=='UNAVAILABLE' and not s['contours'] and s['full_contour_count'] is None


@pytest.mark.parametrize('fault',['unknown_units','index','axis','empty','duplicate','nonfinite','too_many'])
def test_feature_inputs_do_not_guess_or_accept_invalid_geometry(tmp_path,fault):
    write_mesh(tmp_path/'mesh.obj',CUBE,faces=FACES);p=request()
    if fault=='unknown_units':p['artifact']['coordinates']['length_unit']=None
    elif fault=='index':p['vertex_groups'][0]['vertex_ids']=[100]
    elif fault=='axis':p['sections'][0]['axis']=True
    elif fault=='empty':p['sections']=[];p['vertex_groups']=[]
    elif fault=='duplicate':p['vertex_groups'][0]['id']='declared_plane'
    elif fault=='nonfinite':p['sections'][0]['level_m']=float('nan')
    elif fault=='too_many':p['sections']*=9
    with pytest.raises(ValueError):measure(p,lambda x:tmp_path/x[5:],tmp_path/'out')


@pytest.mark.skipif(os.environ.get('CBA_RUN_COMPONENT_TESTS')!='1',reason='real isolated section tool, not a model or solver trial')
def test_real_section_tool_uses_existing_geometry_runtime(tmp_path):
    from clothbenchagent.agent_workspace import create
    from tests.test_workspace_components import call
    w=create(tmp_path/'features','External section component fixture; not autonomous.',
        components=dict(blender='/usr/local/bin/blender',garment_runtime='/home/gts/ClothBenchAgent/config/local/garment_runtime.json'))
    write_mesh(w.work/'mesh.obj',CUBE,faces=FACES)
    r=call(w,'features_request','asset.measure_features',dict(output='work/features',parameters=request()))
    assert r['component_result']['summary']['unavailable_sections']==0
    assert load(w.work/'features/features.json')['sections'][0]['contours'][0]['perimeter_m']==pytest.approx(12)
