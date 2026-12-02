import copy
import json

import pytest

from clothbenchagent.asset_conversion import convert_geometry, verify_receipt, audit_conversion, validate_session_conversions
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.contracts.scene_package import file_digest
from tests.test_scene_package_pipeline import tmp_path, instance_fixture


def fixture(tmp_path):
    source=tmp_path/'original.obj'
    # Two independent, coincident but separately numbered asymmetrical panels.
    source.write_text('v 0 0 0\nv 200 0 0\nv 0 100 0\nv 0 0 0\nv 200 0 0\nv 0 100 0\n'
                      'vt 0 0\nvt 2 0\nvt 0 1\nf 1/1 2/2 3/3\nf 4/1 5/2 6/3\n')
    policy={'operation':'encoding_units_axes_reindex','source_profile':'obj-tri-v1','target_profile':'obj-tri-v1',
        'representation':'shell','source_unit':'cm','target_unit':'m',
        'axis_matrix':[[1,0,0],[0,0,1],[0,1,0]],'translation':[1,2,3],
        'old_to_new':[5,4,3,2,1,0],'material_coordinates':'dimensionless','position_tolerance':0}
    region={'fixed':{'asset_sha256':file_digest(source),'indices':[0,3],'entity_kind':'vertex'}}
    return source,policy,region


def test_independently_known_axes_scale_numbering_winding_and_regions(tmp_path):
    source,policy,region=fixture(tmp_path)
    receipt=convert_geometry(source,tmp_path/'target.obj',policy,region,
                             {'gravity':{'quantity':'acceleration','before':[0,-981,0]}})
    actual=read_mesh(tmp_path/'target.obj','obj-tri-v1')
    # Author-known result, not expected values generated with converter helpers.
    assert actual['vertices']==[[1,2,4],[3,2,3],[1,2,3],[1,2,4],[3,2,3],[1,2,3]]
    assert actual['faces']==[[4,5,3],[1,2,0]]
    assert actual['texcoords']==[[0,0],[2,0],[0,1]]
    assert receipt['regions_after']['fixed']['indices']==[2,5]
    assert receipt['world_vector_updates']['gravity']['after']==[0,0,-9.81]
    assert receipt['audit']['components_preserved']
    assert receipt['native_load_status']=='UNAVAILABLE'
    assert verify_receipt(receipt,policy)['status']=='PASS'


@pytest.mark.parametrize('change',['source','target','tool','policy','regions','velocity'])
def test_stale_conversion_or_missing_companion_transform_is_rejected(tmp_path,change):
    source,policy,region=fixture(tmp_path)
    receipt=convert_geometry(source,tmp_path/'target.obj',policy,region,
                             {'velocity':{'quantity':'velocity','before':[0,100,0]}})
    if change=='source': source.write_text(source.read_text()+'# changed\n')
    elif change=='target': (tmp_path/'target.obj').write_text((tmp_path/'target.obj').read_text()+'# changed\n')
    elif change=='tool': receipt['identity']['conversion_code_digest']='0'*64
    elif change=='policy': policy['translation'][0]=2
    elif change=='regions': receipt['regions_after']['fixed']['indices']=[0,3]
    else: receipt['world_vector_updates']['velocity']['after']=[0,100,0]
    with pytest.raises(ValueError): verify_receipt(receipt,policy)


@pytest.mark.parametrize('change',['weld','remesh','volume','unknown_format','drop_uv','drop_normals','arbitrary_scale'])
def test_discretization_and_field_loss_cannot_masquerade_as_encoding(tmp_path,change):
    source,policy,region=fixture(tmp_path)
    if change=='weld': policy['old_to_new']=[0,1,2,0,1,2]
    elif change=='remesh': policy['operation']='remesh'
    elif change=='volume': policy['target_profile']='vtk-legacy-ascii-tet4-v1'
    elif change=='unknown_format': policy['target_profile']='gmsh-2-ascii-tet4-v1'
    elif change=='drop_uv': policy['material_coordinates']='none'
    elif change=='drop_normals': source.write_text(source.read_text()+'vn 0 0 1\n')
    else: policy['axis_matrix'][0][0]=2
    with pytest.raises(ValueError): convert_geometry(source,tmp_path/'target.obj',policy,region)


def test_wrong_actual_winding_or_double_scale_fails_independent_reread(tmp_path):
    source,policy,_=fixture(tmp_path)
    target=tmp_path/'target.obj'
    convert_geometry(source,target,policy)
    text=target.read_text()
    target.write_text(text.replace('f 5/2 6/1 4/3','f 6/1 5/2 4/3'))
    with pytest.raises(ValueError): audit_conversion(source,target,policy)
    target.write_text(text.replace('v 3 2 3','v 300 2 3'))
    with pytest.raises(ValueError): audit_conversion(source,target,policy)


def test_session_requires_loaded_reference_obligation_not_only_file_reread(tmp_path):
    source,policy,_=fixture(tmp_path)
    target=tmp_path/'target.obj'
    convert_geometry(source,target,policy)
    files={'source':{'path':str(source),'category':'asset'},'target':{'path':str(target),'category':'asset'},
           'receipt':{'path':str(tmp_path/'target.obj.conversion.json'),'category':'conversion_receipt'}}
    plan={'asset_conversions':[{'source_file_id':'source','target_file_id':'target','receipt_file_id':'receipt',
                                'policy':policy,'loaded_check_ids':['objects']}]}
    with pytest.raises(ValueError,match='reference geometry'): validate_session_conversions(plan,files,instance_fixture())


def test_auditor_does_not_repeat_the_producers_indexing_bug(tmp_path,monkeypatch):
    from clothbenchagent import asset_conversion
    source,policy,_=fixture(tmp_path)
    original=asset_conversion.transformed_mesh
    def faulty(mesh,config):
        result=original(mesh,config)
        result['vertices'][0][2] += .01
        return result
    monkeypatch.setattr(asset_conversion,'transformed_mesh',faulty)
    with pytest.raises(ValueError,match='geometry differs'):
        convert_geometry(source,tmp_path/'target.obj',policy)
