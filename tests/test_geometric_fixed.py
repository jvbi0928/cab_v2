"""Synthetic contract/adversarial tests, not autonomous-model evidence."""
import copy
import math
import pytest

from clothbenchagent.geometric_regions import select_vertices, regions
from clothbenchagent.scene_verifier.rectangular_fixed import evaluate, expected_vertices
from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
from clothbenchagent import text_scene_plan as front
from clothbenchagent.text_scene_runtime import select_profile
from tests.test_text_scene_plan import fixture


def reference(n=4,yaw=0):
    a=math.radians(yaw)
    return dict(selector=dict(role='cloth',index=0),size=[1.,1.],segments=[n,n],center=[0,1,0],
        basis_u=[math.cos(a),0,-math.sin(a)],basis_v=[math.sin(a),0,math.cos(a)],triangulation='backward')


PINS=[dict(minimum=[0,0],maximum=[0,0]),dict(minimum=[1,0],maximum=[1,0])]


def points(ref):
    n,m=ref['segments']
    return [[ref['center'][k]+(c/n-.5)*ref['size'][0]*ref['basis_u'][k]+(r/m-.5)*ref['size'][1]*ref['basis_v'][k]
        for k in range(3)] for r in range(m+1) for c in range(n+1)]


@pytest.mark.parametrize('n',[3,8,40])
@pytest.mark.parametrize('yaw',[0,37,90,213])
@pytest.mark.parametrize('boxes',[PINS,[dict(minimum=[0,0],maximum=[1,0])],[dict(minimum=[0,0],maximum=[.4,.4])]])
def test_points_edges_regions_resolve_geometry_after_rotation_and_remeshing(n,yaw,boxes):
    ref=reference(n,yaw); vertices=points(ref)
    selector=dict(frame={k:ref[k] for k in ('center','basis_u','basis_v','size')},regions=boxes,tolerance_m=1e-6)
    selected=select_vertices(vertices,selector)
    expected=expected_vertices(ref,boxes)
    assert selected==sorted(expected)
    # Runtime selection is independent of the input mesh vertex order.
    reverse=select_vertices(list(reversed(vertices)),selector)
    assert reverse==sorted(len(vertices)-1-i for i in selected)


@pytest.mark.parametrize('boxes',[
    [],PINS+PINS[:1],[dict(minimum=[-.1,0],maximum=[0,0])],
    [dict(minimum=[True,0],maximum=[1,0])],[dict(minimum=[.4,0],maximum=[.2,0])]])
def test_invalid_region_contracts_are_not_normalized_away(boxes):
    with pytest.raises(ValueError): regions(boxes)


def readings():
    req,raw,policy=fixture();raw=copy.deepcopy(raw)
    raw.update(schema_version='text-scene-plan-v2',relations=[])
    raw['groups']=raw['groups'][:1];g=raw['groups'][0]
    g.update(count=1,mode='dynamic_constraint',fixed_regions=PINS)
    g['placement'].update(step=[0,0,0],yaw_step=0)
    g['sources']['fixed_regions']=req['original_text']
    return req,raw,policy


def test_v2_partial_semantics_generate_compact_mandatory_full_window_checks():
    req,raw,policy=readings();plan,_=front.normalize(req,raw)
    p=front.compile_plan(req,plan,policy)
    checks=[c for c in p['scene_package']['checks'] if c['predicate_id']=='boundary.rectangular_fixed']
    assert {c['stage'] for c in checks}=={'loaded','probe','formal'}
    assert all(c['mandatory'] and set(c['evidence_requirements'])=={'constraint_dofs','vertex_positions'} for c in checks)
    assert not any(c['predicate_id']=='boundary.component_selection' for c in p['scene_package']['checks'])
    assert select_profile(plan)['schema']=='cipc-world-shell-regions-v7'
    assert p['recipe'][0]['parameters']['motion_mode']=='dynamic_constraint'
    altered=copy.deepcopy(raw);altered['groups'][0]['fixed_regions']=list(reversed(PINS))
    assert front.normalize(req,altered)[0]==plan


@pytest.mark.parametrize('fault',['missing','free_with_pins','empty','all','no_node','sphere'])
def test_unsupported_or_contradictory_partial_intent_stops(fault):
    req,raw,policy=readings();g=raw['groups'][0]
    if fault=='missing':del g['fixed_regions']
    elif fault=='free_with_pins':g['mode']='free_dynamics'
    elif fault=='empty':g['fixed_regions']=[]
    elif fault=='all':g['fixed_regions']=[dict(minimum=[0,0],maximum=[1,1])]
    elif fault=='no_node':g['fixed_regions']=[dict(minimum=[.01,.01],maximum=[.01,.01])]
    else:g.update(shape='solid_sphere',geometry=dict(radius=.1,nominal_spacing=.05));g['placement']['yaw']=0
    with pytest.raises(ValueError):
        plan,_=front.normalize(req,raw);front.compile_plan(req,plan,policy)


def observation_fixture():
    ref=reference();verts=points(ref);expected=expected_vertices(ref,PINS)
    p=dict(references=[ref],regions=PINS,geometry_tolerance=1e-6,stationary_tolerance=1e-10,unit='m')
    rows={'vertex_positions':[], 'constraint_dofs':[]}
    for t in (0,.02):
        row=dict(time=t,unit='m',value={str(i):v[:] for i,v in enumerate(verts)},component_complete=True,
            vertex_identity='stable_material_vertex_ids',identity_source_ref='synthetic',error_bound=0)
        dofs=dict(time=t,unit='m',error_bound=0,value=dict(complete=True,dofs=[dict(vertex_id=i,axis=axis,kind='position',target=target[k])
            for i,target in expected.items() for k,axis in enumerate('xyz')]))
        rows['vertex_positions'].append(row);rows['constraint_dofs'].append(dofs)
    return p,rows,dict(start=0,end=.02,time_tolerance=1e-9)


@pytest.mark.parametrize('fault',['none','wrong_edge','extra','missing','wrong_target','drift','free_motion','duplicate','incomplete','desync','identity'])
def test_independent_native_dof_and_trajectory_checks(fault):
    p,rows,phase=observation_fixture()
    ds=rows['constraint_dofs'][-1]['value']['dofs'];points2=rows['vertex_positions'][-1]['value']
    if fault=='wrong_edge':
        for d in ds:d['vertex_id']+=20
    elif fault=='extra':ds.append(dict(vertex_id=1,axis='x',kind='position',target=0))
    elif fault=='missing':ds.pop()
    elif fault=='wrong_target':ds[0]['target']+=.01
    elif fault=='drift':points2['0'][1]-=.01
    elif fault=='free_motion':points2['10'][1]-=.7
    elif fault=='duplicate':ds.append(copy.deepcopy(ds[0]))
    elif fault=='incomplete':rows['constraint_dofs'][-1]['value']['complete']=False
    elif fault=='desync':rows['constraint_dofs'][-1]['time']=.03
    elif fault=='identity':rows['vertex_positions'][-1].pop('identity_source_ref')
    fn=lambda:evaluate(p,[['native']],{'cloth':{'object_ids':['native']}},lambda kind,ids:rows[kind],phase)
    if fault=='duplicate':
        with pytest.raises(ValueError):fn()
    elif fault in ('incomplete','desync','identity'):
        with pytest.raises(EvidenceUnavailable):fn()
    else:
        from clothbenchagent.contracts.strict_io import validate_data
        from clothbenchagent.contracts.scene_package import digest
        result=fn()
        assert result[0]==('PASS' if fault in ('none','free_motion') else 'FAIL')
        validate_data(result[1]);assert digest(result[1])
