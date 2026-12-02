"""Generated engineering garments; no imported cloth or sewing simulation claim."""
import copy
import json
import os

import pytest

from clothbenchagent.garment_patterns import PROFILE, audit_garment, generate_garment
from clothbenchagent.scene_production import SceneProduction, validate_proposal
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.asset_formats import read_mesh
from tests.test_scene_package_pipeline import tmp_path
from tests.test_scene_production import authoring_fixture


def dimensions(kind):
    if kind == 'skirt':
        return dict(waist_radius=.12, hem_radius=.3, length=.5)
    params = dict(body_width=.5, body_length=.65, body_depth=.18,
                  sleeve_length=.2, sleeve_width=.2, neck_width=.24, neck_drop=.08)
    if kind == 'hoodie':
        params.update(hood_width=.3, hood_height=.32, hood_depth=.28)
    return params


@pytest.mark.parametrize('kind', ['skirt', 'tshirt', 'hoodie'])
@pytest.mark.parametrize('resolution', [.03, .07])
def test_from_scratch_paper_assembly_and_json_roundtrip(kind, resolution):
    mesh = generate_garment(kind, dimensions(kind), resolution)
    pattern = json.loads(json.dumps(mesh['garment_pattern'], sort_keys=True))
    result = audit_garment(mesh, pattern)
    assert result['status'] == 'PASS'
    assert result['open_boundary_count'] == (2 if kind == 'skirt' else 4)
    assert pattern['external_asset_inputs'] == []
    assert pattern['nearest_position_welding'] is False
    assert pattern['seams'] and len(mesh['texcoords']) > len(mesh['vertices'])
    assert generate_garment(kind, dimensions(kind), resolution) == mesh


@pytest.mark.parametrize('change', ['omit_seam', 'duplicate_seam', 'reverse_seam', 'uv', 'scale', 'opening', 'paper'])
def test_export_audit_rejects_corrupted_pattern_or_mesh(change):
    mesh = generate_garment('hoodie', dimensions('hoodie'), .07)
    pattern = copy.deepcopy(mesh['garment_pattern'])
    if change == 'omit_seam':
        pattern['seams'].pop()
    elif change == 'duplicate_seam':
        pattern['seams'].append(copy.deepcopy(pattern['seams'][0]))
    elif change == 'reverse_seam':
        pattern['seams'][0]['sides'][0]['material_vertices'].reverse()
    elif change == 'uv':
        mesh['face_uv'][0].reverse()
    elif change == 'scale':
        mesh['vertices'] = [[2*v for v in row] for row in mesh['vertices']]
    elif change == 'opening':
        pattern['open_boundaries'].pop()
    else:
        pattern['panels'][pattern['panel_order'][0]]['triangles'].pop()
    with pytest.raises(ValueError):
        audit_garment(mesh, pattern)


def garment_fixture(kind):
    request, proposal, audit, policy = authoring_fixture()
    op = proposal['recipe'][0]
    op['tool_id'] = 'create_garment'
    op['parameters'] = dict(object_id='cloth', task_role='cloth', mechanical_role='garment',
        representation='shell', motion_mode='free_dynamics', regions={'all': {'kind': 'all'}},
        garment_type=kind, dimensions=dimensions(kind), resolution=.04, mesh_profile=PROFILE)
    # Independent author supplies meter dimensions, not counts copied from generation.
    p = dimensions(kind)
    audit['asset_assertions'] = [dict(object_id='cloth', field='representation', value='shell', tolerance=0)]
    if kind != 'skirt':
        height = p['body_length'] + p.get('hood_height', 0)
        half_x = max(p['body_width']/2+p['sleeve_length'], p.get('hood_width', 0)/2)
        half_z = max(p['body_depth'], p.get('hood_depth', 0))/2
        audit['asset_assertions'].append(dict(object_id='cloth', field='bounds',
            value={'min': [-half_x, 0, -half_z], 'max': [half_x, height, half_z]}, tolerance=1e-10))
    return request, proposal, audit, policy


def test_registered_tool_rejects_external_mesh_and_bad_dimensions():
    request, proposal, audit, policy = garment_fixture('hoodie')
    assert validate_proposal(request, proposal)['registered_requirement_coverage'] == 1
    bad = copy.deepcopy(proposal)
    bad['recipe'][0]['parameters']['asset_ref'] = 'arcsim-tshirt'
    with pytest.raises(ValueError):
        validate_proposal(request, bad)
    for field, value in [('neck_width', 5), ('sleeve_width', .8), ('body_depth', -1)]:
        bad = copy.deepcopy(proposal)
        bad['recipe'][0]['parameters']['dimensions'][field] = value
        with pytest.raises(ValueError):
            validate_proposal(request, bad)


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS') != '1', reason='real Blender requires opt-in')
@pytest.mark.parametrize('kind', ['skirt', 'tshirt', 'hoodie'])
def test_real_blender_generated_garment_export_has_paper_and_uv(tmp_path, kind):
    request, proposal, audit, policy = garment_fixture(kind)
    root = tmp_path/kind
    result = SceneProduction(root, request, policy).run(proposal, audit)
    assert result['status'] == 'PRODUCED', result
    asset = result['assets']['cloth']
    assert asset['source']['mesh_inputs'] == []
    assert asset['pattern']['schema_version'] == PROFILE
    assert asset['generation_audit']['status'] == 'PASS'
    pattern = load(root/asset['pattern']['path'])
    actual = read_mesh(root/'artifacts/cloth.rest.obj', 'obj-tri-v1')
    assert audit_garment(actual, pattern)['pattern_digest'] == asset['pattern']['pattern_digest']
    assert asset['material_coordinate_digest']
    assert result['publication_ready'] is False
