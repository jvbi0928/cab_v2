"""Synthetic negative controls for passive mixed-object checks, NOT simulations."""
import copy
import pytest

from clothbenchagent.cipc_passive_readback import FORMAT, ORIGIN


def case():
    c = dict(configuration_version='cipc-mixed-passive-v1', units='m_kg_s',
        coordinate_system='right_handed_y_up', nominal_time_step_s=.01,
        gravity_m_per_s2=[0., -10., 0.], initial_velocity_m_per_s=[0., 0., 0.],
        objects=[dict(object_id='cloth', fixed_vertex_ids=[0])],
        shell_material=dict(mass_density_kg_per_m3=6., young_modulus_pa=120.,
            poisson_ratio=0., thickness_m=.1, bending_stiffness_multiplier=1.),
        contact=dict(enabled=True, barrier_activation_distance_m=.01,
            surface_offset_m=0., barrier_stiffness_multiplier=1., friction_coefficient=0.,
            friction_velocity_epsilon_squared_m2_per_s2=1e-6, friction_iterations=1),
        solver=dict(newton_residual_tolerance=.001))
    mesh = dict(vertices=[[0., 0., 0.], [1., 0., 0.], [0., 0., 1.]], faces=[[0, 2, 1]], tets=[])
    task = dict(schema_version='adapter-task-v1', configuration=c,
        assets={'mesh': dict(format='obj-tri-v1')},
        objects=[dict(id='cloth', asset='mesh', role='deformable_shell')])
    driver = dict(t=0., dt=.01, PNIterCount=0, PNTol=.001, withCollision=True,
        staticSolve=False, elasticIPC=False, flow=False, split=False, zeroVel=False,
        bendingStiffMult=1., thickness=0., dHat2=.0001, mu=0., epsv2=1e-6,
        fricIterAmt=1, k_stitch=10., withVol=False, gravity=[0., -10., 0.],
        strain_limit=[1., 0.], strain_threshold=[1., 1.], strain_stiffness=[0., 0.],
        barrier_stiffness=[1., 100., 0.])
    raw = dict(schema_version=FORMAT, origin=ORIGIN,
        positions=[[i, p] for i, p in enumerate(mesh['vertices'])],
        nodes=[[i, list(p), [0., 0., 0.], .1] for i, p in enumerate(mesh['vertices'])],
        triangles=[[0, [0, 2, 1]]], tetrahedra=[], constraints=[[0, [0., 0., 0., 0.]]],
        constraint_motions=[], shell_rest=[[0, [1., 0., 0., 1.]]], volume_rest=[],
        shell_material=[[0, .05, 0., 60.]], volume_material=[], hinge_stiffness=.005,
        mass_matrix=[[i, i, .1] for i in range(9)], mass_shape=[9, 9],
        body_force=[0., -1., 0.] * 3, component_ranges=[0, 3], mu_components=[],
        edges=[], stitches=[], stitch_ratio=[], driver_fields=driver)
    envelope = dict(schema_version='cipc-passive-readback-v1', before=None, after=copy.deepcopy(raw),
        counter_text='', components=[dict(object_id='cloth', vertex_range=[0, 3],
            triangle_range=[0, 1], tetrahedron_range=[0, 0])])
    return task, {'cloth': mesh}, envelope


def next_state(initial):
    value = copy.deepcopy(initial)
    value['before'] = copy.deepcopy(initial['after'])
    value['after']['driver_fields'].update(t=.01, PNIterCount=2)
    value['counter_text'] = '2 0\n'
    for i in (1, 2):
        value['after']['positions'][i][1][1] = -.001
        value['after']['nodes'][i][2][1] = -.1
    return value


def test_passive_sequence_does_not_invent_consumed_inputs_or_contact_pairs():
    from clothbenchagent.cipc_mixed_observation import StreamInspector
    task, meshes, initial = case()
    inspector = StreamInspector(task, meshes, [.01])
    inspector.consume(initial, 0)
    result = inspector.consume(next_state(initial), 1)
    assert result['completed_solve_loops'] == 1
    assert result['native_contact_pairs'] is None
    assert result['consumed_input_witness'] is False
    assert inspector.summary()['states'] == 2


@pytest.mark.parametrize('mutation', [
    lambda v: v['components'][0].update(vertex_range=[0, 2]),
    lambda v: v['components'][0].update(object_id='invented'),
    lambda v: v['after']['shell_rest'][0][1].__setitem__(0, 2.),
    lambda v: v['after']['shell_material'][0].__setitem__(2, 10.),
    lambda v: v['after']['nodes'][1].__setitem__(3, .2),
    lambda v: v['after']['body_force'].__setitem__(4, 0.),
    lambda v: v['after']['mass_matrix'][4].__setitem__(2, .2),
    lambda v: v['after']['constraints'][0][1].__setitem__(0, 1.),
    lambda v: v['after']['driver_fields'].update(staticSolve=True),
    lambda v: v.update(counter_text='1 0\n'),
])
def test_wrong_initial_mapping_or_physical_state_is_rejected(mutation):
    from clothbenchagent.cipc_mixed_observation import StreamInspector
    task, meshes, initial = case()
    mutation(initial)
    with pytest.raises(ValueError):
        StreamInspector(task, meshes, [.01]).consume(initial, 0)


@pytest.mark.parametrize('mutation', [
    lambda v: v.update(before=None),
    lambda v: v['before']['positions'][1][1].__setitem__(1, .2),
    lambda v: v['before']['nodes'][1][2].__setitem__(1, 1.),
    lambda v: v['after']['nodes'][1][2].__setitem__(1, 0.),
    lambda v: v['after']['positions'][0][1].__setitem__(1, -.1),
    lambda v: v['after']['driver_fields'].update(t=.02),
    lambda v: v['after']['driver_fields'].update(PNIterCount=3),
    lambda v: v.update(counter_text=''),
    lambda v: v['after']['shell_rest'][0][1].__setitem__(0, 2.),
])
def test_restart_dropped_solve_and_changed_configuration_are_rejected(mutation):
    from clothbenchagent.cipc_mixed_observation import StreamInspector
    task, meshes, initial = case()
    inspector = StreamInspector(task, meshes, [.01])
    inspector.consume(initial, 0)
    advanced = next_state(initial)
    mutation(advanced)
    with pytest.raises(ValueError):
        inspector.consume(advanced, 1)


def strain_case():
    task,meshes,initial=case()
    task['configuration']['configuration_version']='cipc-mixed-passive-v2'
    task['configuration']['shell_material']['strain_limiting']=dict(
        limit=[1.2,.8],threshold=[1.000001,.999999],stiffness=[20000.,10000.])
    initial['after']['driver_fields'].update(strain_limit=[1.2,.8],
        strain_threshold=[1.000001,.999999],strain_stiffness=[20000.,10000.])
    return task,meshes,initial


def test_v2_requires_explicit_strain_configuration():
    from clothbenchagent.cipc_mixed_observation import StreamInspector
    task,meshes,initial=case()
    task['configuration']['configuration_version']='cipc-mixed-passive-v2'
    with pytest.raises(ValueError,match='strain'):
        StreamInspector(task,meshes,[.01])


def test_native_strain_adaptation_is_not_misclassified_as_driver_edit():
    from clothbenchagent.cipc_mixed_observation import StreamInspector
    task,meshes,initial=strain_case()
    inspector=StreamInspector(task,meshes,[.01]);inspector.consume(initial,0)
    advanced=next_state(initial)
    advanced['after']['driver_fields']['strain_stiffness'][0]=160000.
    inspector.consume(advanced,1)
    updates=inspector.summary()['strain_stiffness_updates']
    assert updates[0]['before']==[20000.,10000.]
    assert updates[0]['after']==[160000.,10000.]
    assert updates[0]['trigger_observed'] is False


@pytest.mark.parametrize('stiffness',[[10000,10000],[30000,10000],[320000,10000],[40000,20000],[float('inf'),10000]])
def test_strain_adaptation_does_not_accept_arbitrary_parameter_changes(stiffness):
    from clothbenchagent.cipc_mixed_observation import StreamInspector
    task,meshes,initial=strain_case()
    inspector=StreamInspector(task,meshes,[.01]);inspector.consume(initial,0)
    advanced=next_state(initial);advanced['after']['driver_fields']['strain_stiffness']=stiffness
    with pytest.raises(ValueError):inspector.consume(advanced,1)


def test_initial_stiffness_must_match_even_if_value_could_be_adapted_later():
    from clothbenchagent.cipc_mixed_observation import StreamInspector
    task,meshes,initial=strain_case()
    initial['after']['driver_fields']['strain_stiffness'][0]=40000.
    with pytest.raises(ValueError,match='strain'):
        StreamInspector(task,meshes,[.01]).consume(initial,0)
