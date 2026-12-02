"""Synthetic diagnostic tests, not native physical validation."""
import copy
import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tools.observe_natural_scene import MotionScreen,StreamReader


def row(i,speed=1.,position=0.):
    return dict(run_id='r',length_unit='m',coordinate_space='world',components=[],time=i*.02,
        native_snapshot=dict(nodes=[dict(id=0,position=[position,0.,0.],velocity=[speed,0.,0.],mass=1.,body_force=[0.,-9.81,0.])],
            constraints=[],triangles=[],tetrahedra=[],step=dict(available=False,sequence=0) if i==0 else
            dict(available=True,sequence=i,h=.02,converged=True,iterations=3,residual=1e-5,tolerance=1e-3,stencils=[])))


def test_flags_collapse_without_rewriting_input():
    screen=MotionScreen();first=row(0);screen.consume(first)
    second=row(1,1e-5,1e-6);saved=copy.deepcopy(second)
    state,flags=screen.consume(second)
    assert len(flags)==1 and flags[0]['kind']=='abrupt_kinetic_collapse'
    assert flags[0]['context_changes']==[] and second==saved
    assert state['native_converged'] is True  # solver self-report is not physics truth


def test_quiet_initial_state_not_false_collapse():
    screen=MotionScreen();screen.consume(row(0,1e-6))
    assert screen.consume(row(1,0.))[1]==[]


def test_contact_change_remains_visible_not_suppressed():
    screen=MotionScreen();screen.consume(row(0))
    r=row(1,1e-6);r['native_snapshot']['step']['stencils']=[[1,2,3,4]]
    flags=screen.consume(r)[1]
    assert flags[0]['contact_stencils']==1
    assert 'REVIEW_REQUIRED' in flags[0]['disposition']


def test_membership_change_not_compared_as_same_population():
    screen=MotionScreen();screen.consume(row(0))
    r=row(1,0.);r['native_snapshot']['constraints']=[[0,0.,0.,0.,0.]]
    state,flags=screen.consume(r)
    assert not flags and 'constraint_membership_sha256' in state['context_changes']


def test_missing_clock_rejected():
    screen=MotionScreen();screen.consume(row(0))
    with pytest.raises(ValueError):screen.consume(row(2))


def test_partial_live_line_is_not_consumed(tmp_path):
    raw=tmp_path/'raw.jsonl';raw.write_text(json.dumps(row(0))+'\n'+json.dumps(row(1))[:30])
    reader=StreamReader(raw,tmp_path/'diag');reader.drain()
    assert reader.screen.count==1
    with raw.open('a') as f:f.write(json.dumps(row(1))[30:]+'\n')
    reader.drain();summary=reader.finish()
    assert summary['sampled_frames']==2


def test_terminal_truncation_rejected(tmp_path):
    raw=tmp_path/'raw.jsonl';raw.write_text(json.dumps(row(0)))
    reader=StreamReader(raw,tmp_path/'diag')
    with pytest.raises(ValueError):reader.drain(final=True)
    reader.stream.close();reader.metrics.close();reader.events.close()


def test_modified_native_bytes_fail_integrity(tmp_path):
    raw=tmp_path/'raw.jsonl';raw.write_text(json.dumps(row(0))+'\n')
    reader=StreamReader(raw,tmp_path/'diag');reader.drain()
    raw.write_text(json.dumps(row(0,2.))+'\n')
    with pytest.raises(ValueError):reader.finish()


def test_native_display_ids_come_from_bound_mapping():
    from tools.deliver_natural_scene import display_specs
    plan=dict(groups=[dict(role='semantic_role',shape='rectangle',mode='dynamic_constraint',count=1)])
    mapping=dict(roles={'semantic_role':dict(object_ids=['arbitrary_native_name'])})
    assert display_specs(plan,mapping)=={'arbitrary_native_name':dict(shape='rectangle',mode='dynamic_constraint')}


def test_unknown_or_ambiguous_display_ids_rejected():
    from tools.deliver_natural_scene import display_specs
    plan=dict(groups=[dict(role='r',shape='rectangle',mode='free',count=2)])
    with pytest.raises(ValueError):display_specs(plan,dict(roles={'r':dict(object_ids=['same','same'])}))
    with pytest.raises(ValueError):display_specs(plan,dict(roles={'other':dict(object_ids=['a','b'])}))


def test_no_manifest_is_not_success_even_if_blender_exits_zero(tmp_path):
    from tools.deliver_natural_scene import verify_delivery,delivery_path
    (tmp_path/'delivery').mkdir()
    with pytest.raises((ValueError,OSError)):verify_delivery(tmp_path)
    with pytest.raises(ValueError):delivery_path(tmp_path,'../outside')
