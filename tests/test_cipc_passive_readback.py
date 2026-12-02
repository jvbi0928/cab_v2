"""Synthetic structural checks, not solver success evidence."""
import copy
import pytest
from clothbenchagent.cipc_passive_readback import normalize,native_counters,FORMAT,ORIGIN


def sample():
    return dict(schema_version=FORMAT,origin=ORIGIN,
        positions=[[0,[0,0,0]],[1,[1,0,0]],[2,[0,0,1]]],
        nodes=[[i,[0,0,0],[0,0,0],1.] for i in range(3)],triangles=[[0,[0,1,2]]],tetrahedra=[],
        constraints=[[0,[0.,0,0,0]]],constraint_motions=[],shell_rest=[[0,[1,0,0,1]]],volume_rest=[],
        shell_material=[[0,.01,100.,50.]],volume_material=[],hinge_stiffness=1.,
        mass_matrix=[[i,i,1.] for i in range(9)],mass_shape=[9,9],body_force=[0.]*9,
        component_ranges=[0,3],mu_components=[],edges=[],stitches=[],stitch_ratio=[],
        driver_fields=dict(t=0.,dt=.02,PNTol=.001,PNIterCount=0,withCollision=True))


def test_passive_is_not_mislabelled_as_consumed_trace():
    data=sample();saved=copy.deepcopy(data);result=normalize(data)
    assert data==saved
    assert result['consumed_input_witness'] is False
    assert result['native_completion_count'] is None and result['native_contact_pairs'] is None
    assert result['constraints']==[dict(vertex=0,target=[0,0,0],dofs=[0,1,2])]


@pytest.mark.parametrize('field,value',[
    ('origin','trusted_internal_entry'),('positions',[[1,[0,0,0]]]),
    ('triangles',[[0,[0,1,5]]]),('triangles',[[0,[0,1,1]]]),
    ('shell_material',[]),('shell_rest',[]),('mass_shape',[3,3]),
    ('body_force',[0]),('constraints',[[0,[4.,0,0,0]]]),
    ('tetrahedra',[[0,[0,1,2,3]]]),('stitches',[[0,1,2]]),
    ('mass_matrix',[[0,0,1.],[0,0,2.]]),('nodes',[[0,[0,0,0],[0,0,0],0.]]),
])
def test_bad_passive_shapes_are_rejected(field,value):
    data=sample();data[field]=value
    with pytest.raises(ValueError):normalize(data)


def test_native_completion_counter_is_separate_from_driver_and_no_fake_pairs():
    result=native_counters('4 0\n9 12\n',True,2)
    assert result['completed_solve_loops']==2 and result['iterations']==13
    assert result['steps'][-1]['contact_stencil_count']==12
    assert result['native_contact_pairs'] is None
    assert native_counters('4\n',False,1)['steps'][0]['contact_stencil_count'] is None


@pytest.mark.parametrize('text,collision,steps',[
    ('4 2\n',False,1),('4\n',True,1),('0 1\n',True,1),
    ('-2 1\n',True,1),('4.5 0\n',True,1),('4 0\n',True,2),
])
def test_counter_does_not_accept_missing_steps_or_invalid_data(text,collision,steps):
    with pytest.raises(ValueError):native_counters(text,collision,steps)
