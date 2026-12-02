"""Real trusted geometry-worker cache control; no native simulation."""
import os
import pytest
from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.native_geometry import observe_cached


@pytest.mark.skipif(os.environ.get('CBA_RUN_GEOMETRY_TESTS')!='1',reason='explicit installed CGAL environment required')
def test_real_geometry_query_reuses_exact_owner_receipt_and_rejects_tampering(tmp_path):
    cfg=dict(python='/home/gts/garmentcode_env/bin/python',maximum_seconds=120)
    query=dict(surface=dict(vertices=[[0,0,0],[1,0,0],[0,0,1]],triangles=[[0,1,2]]),
        obstacles=dict(vertices=[[0,1,0],[1,1,0],[0,1,1]],triangles=[[0,1,2]]),seams=[],seam_tolerance_m=.002)
    folder=tmp_path/'geometry'
    first=observe_cached(cfg,query,folder,'owner_identity',0,30)
    assert first['status']=='MEASURED'
    sha=file_digest(folder/'process/process_result.json')
    assert observe_cached(cfg,query,folder,'owner_identity',0,30)==first
    assert file_digest(folder/'process/process_result.json')==sha
    with pytest.raises(ValueError,match='inputs'):observe_cached(cfg,query,folder,'different_identity',0,30)
    path=folder/'result.json';value=load(path)
    value['geometry']['body_triangle_intersections']+=1
    import json
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='result differs'):observe_cached(cfg,query,folder,'owner_identity',0,30)
