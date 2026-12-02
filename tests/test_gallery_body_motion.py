import copy
import pytest
from tools.gallery_body_motion import interpolate,indenter_specification,audit_body_frame
from tools.run_cipc_gallery_pilot import material


def test_indenter_is_not_a_free_volume_sphere():
    spec=indenter_specification(80,'S18',material())
    assert spec['objects'][-1]['mode']=='prescribed' and spec['objects'][-1]['kind']=='rigid_surface'
    assert len(spec['contact_pairs'])==4 and all(o['mode']=='free_dynamics' for o in spec['objects'][:3])
    assert interpolate([0,.2,1,1.2],[[0],[0],[-.247],[-.247]],.6)==pytest.approx([-.1235])
    with pytest.raises(ValueError): interpolate([0,1],[[0],[1]],2)


@pytest.mark.parametrize('fault',[None,'wrong_target','stuck','missing_external','wrong_membership'])
def test_prescribed_body_requires_native_target_and_actual_motion(fault):
    spec=indenter_specification(20,'S18',material())
    seq={'objects':[{'object_id':'indenter'}],'frames':[{'positions':{'indenter':[[0,0,0]]}},
        {'positions':{'indenter':[[0,-.1,0]]}}]}
    previous={'nodes':[{'position':[0,0,0]}]}
    raw={'nodes':[{'position':[0,-.1,0]}],'constraints':[[0,0,0,-.1,0]],
        'external_dirichlet_driver':{'constraints':[[0,0,0,-.1,0]]}}
    if fault=='wrong_target': raw['constraints'][0][3]=-.05
    if fault=='stuck': raw['nodes'][0]['position']=[0,0,0]
    if fault=='missing_external': del raw['external_dirichlet_driver']
    if fault=='wrong_membership': raw['external_dirichlet_driver']['constraints'][0][1]=1
    valid,_=audit_body_frame(spec,seq,raw,[{'object_id':'indenter','range':[0,0,1,1]}],1,previous)
    assert valid==(fault is None)
