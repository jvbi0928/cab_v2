"""Native mapping contracts. Synthetic snapshots are not native-run evidence."""
import copy
import pytest
from clothbenchagent.cipc_effective_port import identity
from clothbenchagent.native_cipc import snapshot_rows
from tests.test_native_observations import native_fixture,with_step
from tests.test_scene_package_pipeline import tmp_path


def rows(completed=False):
    raw,components,settings=native_fixture();settings['effective_port']=identity()
    if completed:with_step(raw)
    return raw,components,settings


def test_initial_velocity_is_native_and_only_exported_at_true_initial_state():
    raw,components,settings=rows()
    raw['nodes'][3]['velocity']=[1,2,3]
    observed=snapshot_rows(raw,components,0,settings,'centroid')
    v=next(r for r in observed if r.get('metric')=='motion.initial_velocity' and r['subjects']==['shell:1'])
    assert v['value']['minimum']==[0,0,0] and v['value']['maximum']==[1,2,3]
    with_step(raw)
    assert not any(r.get('metric')=='motion.initial_velocity' for r in snapshot_rows(raw,components,.1,settings,'centroid'))


def test_audited_gravity_uses_each_native_mass_and_force_not_config():
    raw,components,settings=rows();raw['nodes'][3]['body_force']=[5,-9.81,0];raw['nodes'][4]['body_force']=[-5,-9.81,0]
    observed=snapshot_rows(raw,components,0,settings,'centroid')
    v=next(r for r in observed if r.get('metric')=='physics.gravity' and r['subjects']==['shell:1'])
    assert v['value']['minimum']==[-5,-9.81,0] and v['value']['maximum']==[5,-9.81,0]
    assert v['value']['complete'] and v['value']['sample_count']==3


def test_collision_scope_uses_completed_integrator_flag_after_loaded_state():
    raw,components,settings=rows(True);settings['collision_enabled']=True;raw['step']['collision_enabled']=False
    observed=snapshot_rows(raw,components,.1,settings,'centroid')
    policies=[r for r in observed if r.get('metric') in ('collision.self_enabled','collision.external_enabled')]
    assert len(policies)==6 and all(r['value']==0 for r in policies)


@pytest.mark.parametrize('case',['absent','wrong_binary','wrong_source','zero_mass'])
def test_unknown_port_or_incomplete_state_cannot_create_effective_gravity(case):
    raw,components,settings=rows()
    if case=='absent':settings.pop('effective_port')
    if case=='wrong_binary':settings['effective_port']['binary_sha256']='0'*64
    if case=='wrong_source':settings['effective_port']['source_hashes']['Library/FEM/IPC.h']='0'*64
    if case=='zero_mass':raw['nodes'][3]['mass']=0
    if case.startswith('wrong'):
        with pytest.raises(ValueError):snapshot_rows(raw,components,0,settings,'centroid')
    else:
        output=snapshot_rows(raw,components,0,settings,'centroid')
        assert not any(r.get('metric')=='physics.gravity' and r['subjects']==['shell:1'] for r in output)


def test_clock_does_not_invent_complete_restart_state():
    raw,components,settings=rows()
    clock=[r for r in snapshot_rows(raw,components,0,settings,'centroid') if r['kind']=='execution_state']
    assert clock and all(r['value']=={'sequence':0,'step_dt':0} for r in clock)


@pytest.mark.parametrize('representation',['cloth','rigid_surface','kinematic_surface'])
@pytest.mark.parametrize('present',[False,True])
def test_shared_shell_storage_covers_all_surface_roles_without_volume_fallback(representation,present):
    raw,components,settings=rows();components[0]['representation']=representation
    if present:settings.update(shell_thickness=.000318,shell_bending_multiplier=10.)
    observed=snapshot_rows(raw,components,0,settings,'centroid')
    metrics={'shell_thickness':.000318,'shell_bending_multiplier':10.}
    found=[r for r in observed if r.get('metric') in metrics]
    if not present:assert found==[]
    else:
        expected={c['object_id'] for c in components if c['representation']!='deformable'}
        assert len(found)==2*len(expected)
        assert {r['subjects'][0] for r in found}==expected
        assert all(r['value']==metrics[r['metric']] for r in found)


def test_native_vectors_survive_the_full_evidence_extraction_boundary(tmp_path):
    import json
    from tests.test_scene_package_pipeline import instance_fixture,mapping_fixture
    from clothbenchagent.contracts.scene_package import digest,file_digest
    from clothbenchagent.scene_verifier.observations import extract_observations
    from clothbenchagent.scene_verifier.predicates import evaluate_predicate
    raw,components,settings=rows()
    instance=instance_fixture();mapping=mapping_fixture(instance)
    mapping['roles']['cloth']['object_ids']=['shell:1']
    record=dict(schema_version='cipc-native-v1',run_id='native-vector-fixture',time=0,native_snapshot=raw,
        components=components,settings=settings,center_definition='centroid',coordinate_space='world',length_unit='m',
        observations=[dict(kind='effective_vector',state_epoch='integrated',coordinate_space='local',value='forged cached claim')])
    path=tmp_path/'native.jsonl';path.write_text(json.dumps(record)+'\n')
    execution=dict(run_id=record['run_id'],stage='loaded',instance_digest=instance['instance_digest'],
        candidate_digest=mapping['candidate_digest'],combo_id=mapping['combo_id'],mapping_digest=digest(mapping),
        artifacts={'native.jsonl':{'sha256':file_digest(path)}})
    bundle=extract_observations(instance,mapping,execution,tmp_path,
        [dict(path='native.jsonl',origin='runtime_export',adapter_id='cipc-native-jsonl-v1')])
    assert not bundle['errors']
    for parameter,expected,unit in [('physics.gravity',[0,-9.81,0],'m/s2'),('motion.initial_velocity',[0,0,0],'m/s')]:
        check=dict(check_id='native-vector',predicate_id='physics.vector_parameter',predicate_version='1.0',subjects=['cloth'],
            parameters=dict(parameter=parameter,expected=expected,unit=unit,frame='world',tolerance=1e-8))
        status,_,used=evaluate_predicate(check,bundle['observations'],mapping['roles'],{},dict(start=0,end=0,max_sample_gap=.1,time_tolerance=0))
        assert status=='PASS' and all(r['raw_refs'] and r['source_stage']=='loaded' for r in used)
