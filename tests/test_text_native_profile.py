import copy

import pytest

from clothbenchagent.contracts.scene_package import file_digest
from tools.prepare_text_native_profile import audit_geometry
from tests.test_scene_package_pipeline import tmp_path


def frame(root):
    path = root/'triangle.obj'
    path.write_text('v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n')
    return dict(time=0, coordinate_space='world', length_unit='m',
        components=[dict(object_id='cloth', range=[0,0,3,1], asset=str(path), asset_sha256=file_digest(path))],
        native_snapshot=dict(nodes=[dict(id=i,position=v) for i,v in enumerate([[0,0,0],[1,0,0],[0,0,1]])],
                             triangles=[[0,0,1,2]], tetrahedra=[]))


def test_geometry_reads_all_vertices_and_faces(tmp_path):
    f = frame(tmp_path)
    assert audit_geometry(f)[0]['all_faces_equal']
    changed = copy.deepcopy(f)
    changed['native_snapshot']['nodes'][1]['position'][0] = .9
    with pytest.raises(ValueError, match='geometry'):
        audit_geometry(changed)
    changed = copy.deepcopy(f)
    changed['native_snapshot']['triangles'][0] = [0,0,2,1]
    with pytest.raises(ValueError, match='connectivity'):
        audit_geometry(changed)


def test_geometry_rejects_wrong_ranges_asset_and_hidden_volume(tmp_path):
    f = frame(tmp_path)
    changed = copy.deepcopy(f); changed['components'][0]['range'][0] = 1
    with pytest.raises(ValueError, match='range'):
        audit_geometry(changed)
    changed = copy.deepcopy(f); changed['components'][0]['asset_sha256'] = '0'*64
    with pytest.raises(ValueError, match='hash'):
        audit_geometry(changed)
    changed = copy.deepcopy(f); changed['native_snapshot']['tetrahedra'] = [[0,0,1,2,3]]
    with pytest.raises(ValueError, match='unaccounted'):
        audit_geometry(changed)


def test_nonfinite_and_malformed_geometry_are_not_equal_by_zip(tmp_path):
    f = frame(tmp_path)
    for position in ([float('nan'),0,0], [0,0], [True,0,0]):
        changed = copy.deepcopy(f)
        changed['native_snapshot']['nodes'][0]['position'] = position
        with pytest.raises(ValueError,match='coordinates'):
            audit_geometry(changed)
