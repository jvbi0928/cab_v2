from copy import deepcopy
import pytest
from clothbenchagent.garment_outfit import compose_patterns,validate_composition,mesh_garment_owners,validate_items
from tools.run_garment_catalog_trial import outfit_parameters,validate_parameters,preliminary_translations
from tests.test_garment_library import pattern


def items():
    return [dict(id='top',style='tshirt',design_overrides={}),
            dict(id='bottom',style='straight_pants',design_overrides={'pants.length':.9})]


def test_combination_preserves_identical_named_panels_curves_and_seams():
    a=pattern();a['pattern']['panels']['a']['edges'][0]['curvature']={'type':'quadratic','params':[[.5,.2]]}
    original=deepcopy(a);combined=compose_patterns(items(),dict(top=a,bottom=deepcopy(a)))
    assert a==original
    assert combined['pattern']['panels']['top__a']==a['pattern']['panels']['a']
    assert combined['pattern']['panels']['bottom__a']==a['pattern']['panels']['a']
    assert len(combined['pattern']['stitches'])==2
    assert validate_composition(combined)['inter_garment_stitches']==0
    for seam in combined['pattern']['stitches']:
        assert seam[0]['panel'].split('__')[0]==seam[1]['panel'].split('__')[0]


@pytest.mark.parametrize('fault',['cross_seam','missing_owner','wrong_count','unknown_owner','duplicate_component'])
def test_reject_composition_ownership_or_seam_tampering(fault):
    c=compose_patterns(items(),dict(top=pattern(),bottom=pattern()))
    if fault=='cross_seam':c['pattern']['stitches'][0][1]['panel']='top__b'
    if fault=='missing_owner':c['garment_composition']['panel_sources'].pop('top__a')
    if fault=='wrong_count':c['garment_composition']['components'][0]['seam_pairs']+=1
    if fault=='unknown_owner':c['garment_composition']['panel_sources']['top__a']['garment_id']='other'
    if fault=='duplicate_component':c['garment_composition']['components'][1]['id']='top'
    with pytest.raises(ValueError):validate_composition(c)


@pytest.mark.parametrize('fault',['same_id','path_id','unknown_style','style_type','single','extra_field'])
def test_items_are_explicit_bounded_and_safe(fault):
    q=items()
    if fault=='same_id':q[1]['id']='top'
    if fault=='path_id':q[1]['id']='../bottom'
    if fault=='unknown_style':q[1]['style']='ArbitraryClass'
    if fault=='style_type':q[1]['style']=[]
    if fault=='single':q=q[:1]
    if fault=='extra_field':q[0]['cross_stitch']='bottom'
    with pytest.raises(ValueError):validate_items(q)


def mesh():
    return dict(rest=[[0,0]]*6,faces=[[0,1,2],[3,4,5]],constraints=[[0,1,2,0],[3,4,5,0]],
        garment_composition=dict(components=[dict(id='top'),dict(id='bottom')],
            panel_sources={'top__a':dict(garment_id='top'),'bottom__a':dict(garment_id='bottom')}),
        panels=[dict(name='top__a',garment_id='top',vertex_start=0,vertex_count=3,face_start=0,face_count=1),
                dict(name='bottom__a',garment_id='bottom',vertex_start=3,vertex_count=3,face_start=1,face_count=1)])


def test_native_mesh_ownership_and_no_cross_garment_stitches():
    m=mesh();owners=mesh_garment_owners(m)
    assert owners['vertex_owners']==['top']*3+['bottom']*3
    assert owners['face_owners']==['top','bottom']
    m['constraints'][0]=[0,3,4,0]
    with pytest.raises(ValueError,match='cross-garment'):mesh_garment_owners(m)


@pytest.mark.parametrize('fault',['vertices','faces','owner','incomplete'])
def test_mesh_partition_is_not_an_unchecked_annotation(fault):
    m=mesh()
    if fault=='vertices':m['panels'][1]['vertex_start']=2
    if fault=='faces':m['faces'][1]=[0,3,4]
    if fault=='owner':m['panels'][1]['garment_id']='top'
    if fault=='incomplete':m['rest'].append([0,0])
    with pytest.raises(ValueError):mesh_garment_owners(m)


def test_request_and_pinned_pants_placement_convention():
    p=outfit_parameters(items(),.01);assert validate_parameters(p)==p
    q=deepcopy(p);q['items'][0]['design_overrides']['shirt.width']=float('nan')
    with pytest.raises(ValueError):validate_parameters(q)
    shifts=preliminary_translations(['pant_f_l','pant_b_l','pant_f_r','pant_b_r','wb_front'])
    assert shifts['pant_f_l'][0]>0 and shifts['pant_b_l'][0]>0
    assert shifts['pant_f_r'][0]<0 and shifts['pant_b_r'][0]<0
    assert shifts['wb_front'][0]==0


def test_outfit_colors_bind_to_exact_material_mesh():
    from tools.render_cipc_sewing import outfit_display
    m=mesh();m['placed']=[[0,0,0]]*6
    stage=dict(vertices=m['placed'],uv=m['rest'],faces=m['faces'],stitches=[(c[:3],c[3]) for c in m['constraints']])
    display=outfit_display(stage,m)
    assert display['garments']==['top','bottom']
    assert display['face_material_indices']==[0,1]
    assert display['colors'][0]!=display['colors'][1]
    for key in ('placed','rest','faces','constraints'):
        wrong=deepcopy(m);wrong[key]=[]
        with pytest.raises(ValueError,match='differs'):outfit_display(stage,wrong)
