"""Engineering protocol fixtures; these tests do not run a native solver."""
from tests.test_scene_package_pipeline import tmp_path
from tools.run_intent_native_probe import layered_meshes,protocol
from clothbenchagent.contracts.scene_package import validate_scene_package,instantiate_task,digest


def test_layered_stress_protocol_has_free_cloth_fixed_obstacles_and_explicit_contact_windows(tmp_path):
    meshes,expected=layered_meshes(tmp_path)
    package=protocol(meshes,expected,'layered_contact',900)
    report=validate_scene_package(package)
    assert report['definition_valid'] and report['execution_ready'],report
    instance=instantiate_task(dict(package=package,package_digest=digest(package),confirmation={'package_digest':digest(package)}),asset_root=tmp_path)
    assert len(instance['roles'])==5 and instance['phases']['formal']['end']==.8
    assert all(expected[oid]==[] and instance['roles'][oid]['mode']=='free_dynamics' for oid in ('left','right','upper'))
    assert all(expected[oid] and instance['roles'][oid]['mode']=='static' for oid in ('obstacle','floor'))
    assert instance['phases']['contact_window']['start']==.02
    assert len([c for c in instance['checks'] if c['predicate_id']=='interaction.contact_occurrence'])==3
    assert instance['budgets']['max_solver_seconds']==2700


def test_timeout_change_does_not_relax_physics_geometry_or_check_requirements(tmp_path):
    meshes,expected=layered_meshes(tmp_path)
    old=protocol(meshes,expected,'layered_contact',180)
    new=protocol(meshes,expected,'layered_contact',900)
    assert old.pop('budgets')['max_solver_seconds']==540
    assert new.pop('budgets')['max_solver_seconds']==2700
    assert old==new
