"""Synthetic semantics/check contracts; these tests are not autonomous physics evidence."""
import copy
from pathlib import Path
import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent import text_scene_plan as front
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.scene_verifier.predicates import evaluate_predicate, EvidenceUnavailable
from clothbenchagent.scene_verifier.solid_sphere import evaluate
from clothbenchagent.text_scene_runtime import select_profile


def fixture():
    text='Two horizontal free cloths, 0.8 by 0.6 meters, 8 by 6 cells, centers (0,0.2,0) and (0,0.4,0), yaw 10 and 30 degrees. One elastic solid ball of radius 0.1 meters, nominal spacing 0.05 meters, center (0,1,0). Start at rest in gravity (0,-9.81,0), simulate 0.4 seconds. No other objects. Use native/default material parameters. Centers initially aligned.'
    request=dict(schema_version='production-request-v1',request_id='synthetic',original_text=text,
        units='m-s-kg',up_axis='y',handedness='right',source_refs=['original_text'])
    sources={k:text for k in ('shape','count','geometry','placement','mode')}
    groups=[dict(label='fabric',shape='rectangle',count=2,geometry=dict(size=[.8,.6],segments=[8,6]),
        placement=dict(center=[0,.2,0],step=[0,.2,0],yaw=10,yaw_step=20),mode='free_dynamics',sources=sources),
        dict(label='body',shape='solid_sphere',count=1,geometry=dict(radius=.1,nominal_spacing=.05),
        placement=dict(center=[0,1,0],step=[0,0,0],yaw=0,yaw_step=0),mode='free_dynamics',sources=sources)]
    raw=dict(schema_version='text-scene-plan-v1',length_unit='m',time_unit='s',groups=groups,duration=.4,
        gravity=[0,-9.81,0],initial_velocity=[0,0,0],closed_world=True,
        material_policy='native_engineering_defaults',material_source='Use native/default material parameters.',
        global_sources={k:text for k in ('duration','gravity','initial_velocity','closed_world')},
        relations=[dict(kind='initial_alignment',groups=['fabric','body'],source='Centers initially aligned.')],unresolved=[])
    policy=dict(dt=.02,probe_seconds=.1,geometry_tolerance_m=1e-6,stationary_tolerance_m=1e-10)
    policy.update(cloth=dict(density=400,youngs_modulus=10000,poisson_ratio=.2,thickness=.001,bending_multiplier=10),
        volume=dict(density=1000,youngs_modulus=10000,poisson_ratio=.4),mu=.1)
    return request,raw,policy


def test_compiles_registered_outlets_without_package_or_mesh_inputs():
    req,raw,policy=fixture(); plan,_=front.normalize(req,raw)
    proposal=front.compile_plan(req,plan,policy)
    assert len(front.objects(plan))==3
    assert len(proposal['recipe'])==5
    assert proposal['scene_package']['assets']==[]
    assert proposal['scene_package']['references']==[]
    assert select_profile(plan)['name']=='mixed_shell_volume'
    assert any(c['predicate_id']=='object.scene_inventory' for c in proposal['scene_package']['checks'])
    assert any(c['predicate_id']=='geometry.solid_sphere' for c in proposal['scene_package']['checks'])
    assert not any(c['predicate_id']=='motion.displacement' for c in proposal['scene_package']['checks'])
    assert all(c['stage']=='loaded' for c in proposal['scene_package']['checks'] if c['predicate_id'].startswith('geometry.'))


def test_grouping_renaming_order_and_units_are_proven_equivalent():
    req,raw,policy=fixture(); a,_=front.normalize(req,raw)
    altered=copy.deepcopy(raw); g=altered['groups'].pop(0)
    for i in range(2):
        one=copy.deepcopy(g);one.update(label='renamed'+str(i),count=1)
        one['placement'].update(center=[0,.2*(i+1),0],step=[0,0,0],yaw=10+20*i,yaw_step=0)
        altered['groups'].append(one)
    altered['relations'][0]['groups']=['body','renamed1','renamed0']
    altered['length_unit']='cm';altered['time_unit']='ms';altered['duration']=400
    for g in altered['groups']:
        p=g['placement'];p['center']=[v*100 for v in p['center']];p['step']=[v*100 for v in p['step']]
        if g['shape']=='rectangle':g['geometry']['size']=[v*100 for v in g['geometry']['size']]
        else:
            for k in ('radius','nominal_spacing'):g['geometry'][k]*=100
    b,_=front.normalize(req,altered)
    assert a==b
    assert digest(a)==digest(b)
    assert front.compile_plan(req,a,policy)==front.compile_plan(req,b,policy)


def test_open_world_is_not_strengthened():
    req,raw,policy=fixture();raw['closed_world']=False;raw['global_sources'].pop('closed_world')
    plan,_=front.normalize(req,raw);p=front.compile_plan(req,plan,policy)
    assert not any(c['predicate_id']=='object.scene_inventory' for c in p['scene_package']['checks'])


@pytest.mark.parametrize('mutation',['unknown','velocity','source','count','duplicate','material','negative','duration'])
def test_missing_unsupported_conflicting_intent_is_not_silently_filled(mutation):
    req,raw,policy=fixture()
    if mutation=='unknown':raw['unresolved']=['hood and stitching not in this vocabulary']
    elif mutation=='velocity':raw['initial_velocity']=[1,0,0]
    elif mutation=='source':raw['material_source']='not in the request'
    elif mutation=='count':raw['groups'][0]['count']=True
    elif mutation=='duplicate':raw['groups'].append(copy.deepcopy(raw['groups'][0]))
    elif mutation=='material':raw['material_policy']='silently_pick_successful_msc_parameters'
    elif mutation=='negative':raw['groups'][1]['geometry']['radius']=-1
    elif mutation=='duration':raw['duration']=.401
    with pytest.raises((ValueError,KeyError)):
        p,_=front.normalize(req,raw);front.compile_plan(req,p,policy)


def test_complete_inventory_detects_hidden_object_and_missing_census():
    check=dict(check_id='all',predicate_id='object.scene_inventory',predicate_version='1.0',subjects=['cloth'],parameters={'count':1})
    mapping={'cloth':{'object_ids':['native:0']}}
    phase=dict(start=0,end=0,max_sample_gap=.02,time_tolerance=1e-9)
    row=dict(kind='object_state',subjects=['native:0'],time=0,unit='1',value={},scene_inventory={'complete':True,'object_ids':['native:0']})
    assert evaluate_predicate(check,[row],mapping,{},phase)[0]=='PASS'
    row['scene_inventory']['object_ids'].append('hidden_support')
    assert evaluate_predicate(check,[row],mapping,{},phase)[0]=='FAIL'
    row.pop('scene_inventory')
    with pytest.raises(EvidenceUnavailable):evaluate_predicate(check,[row],mapping,{},phase)


def test_solid_sphere_uses_actual_volume_and_geometry():
    from clothbenchagent.tet_sphere import generate_tet_sphere
    mesh=generate_tet_sphere(.1,4)
    p=dict(radius=.1,subdivisions=4,centers=[dict(index=0,center=[0,1,0])],tolerance=1e-6,unit='m')
    vertices={str(i):[x,y+1,z] for i,(x,y,z) in enumerate(mesh['vertices'])}
    rows={'vertex_positions':dict(component_complete=True,value=vertices),
        'mesh_topology':dict(value=dict(complete=True,tets=mesh['tets']))}
    sample=lambda kind,ids:[rows[kind]]
    assert evaluate(p,[['ball']],sample,{'start':0,'end':0})[0]=='PASS'
    vertices['0'][0]+=.01
    assert evaluate(p,[['ball']],sample,{'start':0,'end':0})[0]=='FAIL'
    rows['mesh_topology']['value']['tets']=[]
    with pytest.raises(ValueError):evaluate(p,[['ball']],sample,{'start':0,'end':0})


def test_actual_blender_recipe_compilation_optin(tmp_path):
    import os
    if os.environ.get('CBA_RUN_BLENDER_TESTS')!='1':pytest.skip('real Blender opt-in')
    from clothbenchagent.scene_production import SceneProduction
    req,raw,policy=fixture();plan,_=front.normalize(req,raw);proposal=front.compile_plan(req,plan,policy)
    audit=front.independent_audit(req,proposal,'synthetic test, NOT independent interpretation')
    runtime=dict(blender='/usr/local/bin/blender',blender_version='Blender 4.5.4 LTS',allowed_asset_ids=[],preview_fps=50,
        budgets=dict(max_tool_calls=5,max_wall_seconds=90,max_memory_bytes=8*1024**3,max_disk_bytes=64*1024**2,
            max_outputs=50,max_asset_repairs=0,max_retries=0,max_agent_calls=0,max_agent_tokens=0))
    result=SceneProduction(tmp_path/'assets',req,runtime,{},tmp_path).run(proposal,audit)
    assert result['status']=='PRODUCED',result
    assert len(result['assets'])==3


def test_two_independent_runtime_readings_need_no_manual_labels(tmp_path):
    from tools.run_natural_scene import author
    req,raw,policy=fixture()
    class Reader:
        spec={}
        def __init__(self):self.contexts=[]
        def __call__(self,context):
            self.contexts.append(copy.deepcopy(context));return copy.deepcopy(raw)
    a,b=Reader(),Reader()
    authority=dict(request=req,source_files={},policy=policy,campaign={'limits':{'max_calls':12}})
    plan,proposal,audit=author(tmp_path,authority,a,b)
    assert len(a.contexts)==len(b.contexts)==1
    assert 'feedback' not in b.contexts[0]
    assert all(k not in b.contexts[0] for k in ('owner_package','labels','recipe','scene_package'))
    assert audit['checks']==proposal['scene_package']['checks']
    assert 'NOT independent human ground truth' in audit['reviewer']
    assert (tmp_path/'authoring/terminal_manifest.json').exists()


def test_native_census_contains_unmapped_components():
    from tests.test_native_observations import native_fixture
    from clothbenchagent.native_cipc import snapshot_rows
    raw,components,settings=native_fixture()
    rows=snapshot_rows(raw,components,0,settings,'bbox_center')
    census=[r['scene_inventory'] for r in rows if r['kind']=='object_state']
    assert len(census)==3
    assert all(set(c['object_ids'])=={'shell:0','shell:1','volume:0'} and c['complete'] for c in census)


def test_tagged_geometry_is_a_lossless_registered_encoding_not_answer_repair():
    req,raw,policy=fixture();plain,_=front.normalize(req,raw)
    for g in raw['groups']:g['geometry']={g['shape']:g['geometry']}
    tagged,_=front.normalize(req,raw)
    assert tagged==plain and digest(tagged)==digest(plain)
    assert front.compile_plan(req,tagged,policy)==front.compile_plan(req,plain,policy)
    raw['groups'][0]['geometry']['silently_ignored_extra']='forbidden'
    with pytest.raises(ValueError):front.normalize(req,raw)


def test_wrong_geometry_union_branch_is_not_coerced():
    req,raw,policy=fixture();g=raw['groups'][0];g['geometry']={'solid_sphere':g['geometry']}
    with pytest.raises(ValueError):front.normalize(req,raw)


def test_compiler_observation_dependencies_come_from_predicate_registry():
    req,raw,policy=fixture();plan,_=front.normalize(req,raw);p=front.compile_plan(req,plan,policy)
    from clothbenchagent.scene_verifier.predicates import PREDICATES
    for c in p['scene_package']['checks']:
        assert set(PREDICATES[c['predicate_id']].get('required_evidence_kinds',[])).issubset(c['evidence_requirements'])
    boundaries=[c for c in p['scene_package']['checks'] if c['predicate_id']=='boundary.component_selection']
    assert boundaries and all(set(c['evidence_requirements'])=={'constraint','vertex_positions'} for c in boundaries)
    assert all(c['parameters'].get('parameter')!='total_mass' for c in p['scene_package']['checks'])
    assert sum(c['predicate_id']=='physics.mesh_mass' for c in p['scene_package']['checks'])==3


@pytest.mark.parametrize('representation',['shell','tet'])
def test_mass_uses_loaded_measure_without_tuning_to_observed_error(representation):
    from clothbenchagent.scene_verifier.mesh_mass import evaluate
    points={'0':[0.,0.,0.],'1':[1.00000012,0.,0.],'2':[0.,1.,0.],'3':[0.,0.,1.]}
    cells=[[0,1,2]] if representation=='shell' else [[0,1,2,3]]
    density=1000.;thickness=.001 if representation=='shell' else 0
    expected=1.00000012/2 if representation=='shell' else 1000*1.00000012/6
    mass=dict(value=expected,unit='kg')
    rows={'vertex_positions':dict(value=points,unit='m',component_complete=True),
        'mesh_topology':dict(value=dict(complete=True,faces=cells if representation=='shell' else [],tets=cells if representation=='tet' else [])),
        'effective_parameter':mass}
    p=dict(representation=representation,density=density,thickness=thickness,relative_tolerance=1e-8,absolute_tolerance_kg=1e-12)
    samples=lambda kind,ids,metric=None:[rows[kind]]
    assert evaluate(p,[['component']],samples,dict(start=0,end=0))[0]=='PASS'
    mass['value']*=1.01
    assert evaluate(p,[['component']],samples,dict(start=0,end=0))[0]=='FAIL'
    with pytest.raises(ValueError):evaluate(p,[['component']],samples,dict(start=.1,end=.1))
