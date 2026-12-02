import copy

import pytest

from clothbenchagent.body_mesh_projection import component_vertices, retained_vertices, project_mesh, verify_pose_topology


def mesh():
    return dict(vertices=[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.],
                          [0., 0., 2.], [1., 0., 2.], [0., 1., 2.]],
                faces=[[0, 1, 2], [3, 4, 5]])


def test_only_explicit_component_is_removed():
    m = mesh()
    assert component_vertices(6, m['faces'], 4) == [3, 4, 5]
    keep = retained_vertices(6, m['faces'], [4])
    assert keep == [0, 1, 2]
    assert project_mesh(m, keep) == dict(vertices=m['vertices'][:3], faces=[[0, 1, 2]])


def test_same_identity_mapping_preserves_actual_deformation():
    m = mesh(); pose = copy.deepcopy(m)
    for i, p in enumerate(pose['vertices']):
        p[0] += i * .13; p[1] -= i * .17
    verify_pose_topology(m, pose)
    keep = retained_vertices(6, m['faces'], [0])
    p = project_mesh(pose, keep)
    assert p['vertices'] == pose['vertices'][3:] and p['faces'] == [[0, 1, 2]]
    assert project_mesh(m, keep)['faces'] == p['faces']


@pytest.mark.parametrize('seeds', [[], [0, 1], [0, 0], [0, 3], [-1], [6], [True]])
def test_invalid_or_whole_body_removal_rejected(seeds):
    with pytest.raises(ValueError):
        retained_vertices(6, mesh()['faces'], seeds)


@pytest.mark.parametrize('keep', [[0, 1], [0, 2, 1], [0, 1, 1], [True, 1, 2], [-1, 0, 1], [0, 1, 6], []])
def test_partial_surface_and_bad_mapping_rejected(keep):
    with pytest.raises(ValueError):
        project_mesh(mesh(), keep)


def test_changed_motion_indices_cannot_be_treated_as_same_body():
    m = mesh(); pose = copy.deepcopy(m); pose['faces'][0] = [1, 0, 2]
    with pytest.raises(ValueError, match='identity'):
        verify_pose_topology(m, pose)
    pose = copy.deepcopy(m); pose['vertices'].pop()
    with pytest.raises(ValueError, match='identity'):
        verify_pose_topology(m, pose)


def test_unused_source_vertices_are_not_silently_kept():
    with pytest.raises(ValueError, match='unused'):
        component_vertices(7, mesh()['faces'], 0)
