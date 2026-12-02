"""Synthetic mechanism tests; these fixtures are never sent to model providers."""
import copy
import json
from pathlib import Path
import pytest
from clothbenchagent import text_scene_plan as front
from clothbenchagent.text_scene_runtime import select_profile
from clothbenchagent.surface_regions import select_vertices,boxes
from clothbenchagent.scene_verifier.parametric_surface import reference_mesh,expected_fixed,evaluate
from clothbenchagent.contracts.strict_io import validate_data
from tests.test_text_scene_plan import fixture

ROOT=Path(__file__).resolve().parents[1]
TEXT=ROOT/'docs/development_texts/tshirt_contact_natural_zh_20261107.txt'
DIMENSIONS=dict(body_width=.48,body_length=.60,body_depth=.08,sleeve_length=.18,sleeve_width=.18,neck_width=.18,neck_drop=.07)
BOXES=[dict(minimum=[-.24,1.16,.58],maximum=[-.18,1.24,.60]),dict(minimum=[.18,1.16,.58],maximum=[.24,1.24,.60])]


def garment_reading(resolution=.02):
    request,raw,policy=fixture(); text=TEXT.read_text().strip(); request['original_text']=text
    raw=copy.deepcopy(raw); raw.update(schema_version='text-scene-plan-v3',length_unit='m',time_unit='s',
        duration=1.2,gravity=[0,-9.81,0],initial_velocity=[0,0,0],closed_world=True,
        material_source=text,global_sources={k:text for k in ('duration','gravity','initial_velocity','closed_world')})
    source={k:text for k in ('shape','count','geometry','placement','mode','fixed_regions','fixed_boxes')}
    raw['groups']=[dict(label='shirt',shape='tshirt',count=1,geometry=dict(dimensions=copy.deepcopy(DIMENSIONS),resolution=resolution),
        placement=dict(center=[0,1.2,0],step=[0,0,0],yaw=0,yaw_step=0,pitch=90),mode='dynamic_constraint',fixed_regions=[],fixed_boxes=copy.deepcopy(BOXES),sources=source),
        dict(label='obstacle',shape='rounded_box',count=1,geometry=dict(size=[.36,.20,.30],rounding_radius=.04,rounding_segments=4),
        placement=dict(center=[0,.83,.25],step=[0,0,0],yaw=0,yaw_step=0,pitch=0),mode='static',fixed_regions=[],fixed_boxes=[],sources=source)]
    raw['relations']=[dict(kind='contact',groups=['shirt','obstacle'],source=text)]
    return request,raw,policy


def prepared(resolution=.02):
    request,raw,policy=garment_reading(resolution); plan,_=front.normalize(request,raw)
    return request,plan,front.compile_plan(request,plan,policy),policy


def test_v3_compiles_compact_garment_and_obstacle_checks():
    request,plan,proposal,policy=prepared()
    assert select_profile(plan)['schema']=='cipc-world-shell-regions-v8'
    assert [o['tool_id'] for o in proposal['recipe']].count('create_garment')==1
    checks=proposal['scene_package']['checks']
    assert len([c for c in checks if c['predicate_id']=='geometry.parametric_surface'])==2
    assert len([c for c in checks if c['predicate_id']=='boundary.surface_fixed'])==3
    assert any(c['predicate_id']=='interaction.contact_occurrence' for c in checks)
    assert all(c['mandatory'] for c in checks)
    assert '"vertices"' not in json.dumps(proposal) and len(json.dumps(proposal))<70000


@pytest.mark.parametrize('resolution',[.02,.03,.04])
def test_world_support_selects_nonplanar_mesh_independent_of_vertex_order(resolution):
    _,_,p,_=prepared(resolution)
    check=next(c for c in p['scene_package']['checks'] if c['predicate_id']=='boundary.surface_fixed')
    ref=check['parameters']['references'][0]; mesh=reference_mesh(ref); expected,count=expected_fixed(ref,BOXES)
    selector=dict(coordinate_space='world_initial_meters',boxes=BOXES,tolerance_m=1e-6)
    selected=select_vertices(mesh['vertices'],selector)
    assert selected==sorted(expected) and 0<len(selected)<count
    assert select_vertices(list(reversed(mesh['vertices'])),selector)==sorted(count-1-i for i in selected)


@pytest.mark.parametrize('fault',['overlap','empty','sphere','rigid_free','missing_pitch','missing_dimension'])
def test_missing_or_contradictory_garment_input_stops(fault):
    req,raw,p=garment_reading()
    if fault=='overlap':raw['groups'][0]['fixed_boxes']*=2
    if fault=='empty':raw['groups'][0]['fixed_boxes']=[]
    if fault=='sphere':raw['groups'][0]['shape']='solid_sphere'
    if fault=='rigid_free':raw['groups'][1]['mode']='free_dynamics'
    if fault=='missing_pitch':raw['groups'][0]['placement'].pop('pitch')
    if fault=='missing_dimension':raw['groups'][0]['geometry']['dimensions'].pop('neck_width')
    with pytest.raises((ValueError,KeyError)):
        plan,_=front.normalize(req,raw); front.compile_plan(req,plan,p)


@pytest.mark.parametrize('fault',['none','extra','missing','wrong_target','drift','free_motion','incomplete'])
def test_nonplanar_fixed_check_uses_actual_dofs_not_counts_only(fault):
    from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
    _,_,p,_=prepared(.04); c=next(c for c in p['scene_package']['checks'] if c['predicate_id']=='boundary.surface_fixed')
    params=c['parameters']; ref=params['references'][0]; mesh=reference_mesh(ref); expected,count=expected_fixed(ref,BOXES)
    verts={str(i):v for i,v in enumerate(mesh['vertices'])}; ds=[dict(vertex_id=i,axis=axis,kind='position',target=v[k]) for i,v in expected.items() for k,axis in enumerate('xyz')]
    rows={'vertex_positions':[], 'constraint_dofs':[]}
    for time in (0,.02):
        rows['vertex_positions'].append(dict(time=time,unit='m',value=copy.deepcopy(verts),component_complete=True,
            vertex_identity='stable_material_vertex_ids',identity_source_ref='synthetic-test',error_bound=0))
        rows['constraint_dofs'].append(dict(time=time,unit='m',error_bound=0,value=dict(complete=True,dofs=copy.deepcopy(ds))))
    actual=rows['constraint_dofs'][-1]['value']; first=next(iter(expected)); free=next(i for i in range(count) if i not in expected)
    if fault=='extra':actual['dofs'].append(dict(vertex_id=free,axis='x',kind='position',target=0))
    if fault=='missing':actual['dofs'].pop()
    if fault=='wrong_target':actual['dofs'][0]['target']+=.01
    if fault=='drift':rows['vertex_positions'][-1]['value'][str(first)][1]-=.01
    if fault=='free_motion':rows['vertex_positions'][-1]['value'][str(free)][1]-=.01
    if fault=='incomplete':actual['complete']=False
    fn=lambda:evaluate(params,[['shirt']],{ref['selector']['role']:{'object_ids':['shirt']}},lambda kind,ids:rows[kind],dict(start=0,end=.02,time_tolerance=1e-9),True)
    if fault=='incomplete':
        with pytest.raises(EvidenceUnavailable):fn()
    else:
        status,observed=fn();validate_data(observed)
        assert status==('PASS' if fault in ('none','free_motion') else 'FAIL')


@pytest.mark.parametrize('fault',['none','wrong_position','missing_face','missing_vertex','incomplete'])
def test_compact_surface_checks_actual_geometry(fault):
    from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
    _,_,p,_=prepared(.04)
    c=next(c for c in p['scene_package']['checks'] if c['predicate_id']=='geometry.parametric_surface')
    ref=c['parameters']['references'][0];mesh=reference_mesh(ref)
    rows={'vertex_positions':[dict(time=0,unit='m',error_bound=0,component_complete=True,
        vertex_identity='stable_material_vertex_ids',identity_source_ref='synthetic-test',
        value={str(i):v for i,v in enumerate(mesh['vertices'])})],
        'mesh_topology':[dict(time=0,value=dict(complete=True,faces=mesh['faces'],tets=[]))]}
    if fault=='wrong_position':rows['vertex_positions'][0]['value']['0'][1]+=.01
    if fault=='missing_face':rows['mesh_topology'][0]['value']['faces'].pop()
    if fault=='missing_vertex':rows['vertex_positions'][0]['value'].pop('0')
    if fault=='incomplete':rows['mesh_topology'][0]['value']['complete']=False
    fn=lambda:evaluate(c['parameters'],[['surface']],{ref['selector']['role']:{'object_ids':['surface']}},
        lambda kind,ids:rows[kind],dict(start=0,end=0,time_tolerance=1e-9))
    if fault=='incomplete':
        with pytest.raises(EvidenceUnavailable):fn()
    else:
        status,observed=fn();validate_data(observed)
        assert status==('PASS' if fault=='none' else 'FAIL')


def test_owner_garment_audit_rejects_changed_intent_and_broken_seams():
    from tools.run_natural_garment_study import audit_plan,boundary_loops
    _,plan,p,_=prepared(.04)
    assert 'garment dimensions/resolution' in audit_plan(plan,p['scene_package'])[0]
    ref=next(c for c in p['scene_package']['checks'] if c['predicate_id']=='boundary.surface_fixed')['parameters']['references'][0]
    mesh=reference_mesh(ref)
    assert boundary_loops(mesh['faces'],len(mesh['vertices']))==4
    with pytest.raises(ValueError):boundary_loops(mesh['faces']+mesh['faces'][:1],len(mesh['vertices']))
    broken=copy.deepcopy(mesh['faces']);broken[0].reverse()
    with pytest.raises(ValueError):boundary_loops(broken,len(mesh['vertices']))
