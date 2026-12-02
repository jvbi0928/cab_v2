"""Synthetic provenance records, not a native or autonomous garment success."""
import pytest
from clothbenchagent.workspace_garments import paper_mesh_origin


def fixtures():
    mesh=dict(component='garment.mesh',request=dict(request=dict(output='work/mesh',parameters={})))
    transformed=dict(component='artifact.apply_transform',request=dict(
        request=dict(output='work/rotated',parameters=dict(artifact=dict(mesh='work/mesh/stage.obj',profile='cipc-unwelded-paper-obj-v1'))),
        inputs={'work/mesh/stage.obj':dict(sha256='mesh-sha')}))
    placed=dict(component='garment.place',request=dict(request=dict(output='work/placed',parameters=dict(stage='work/rotated/mesh.obj')),
        inputs={'work/rotated/mesh.obj':dict(sha256='rotated-sha')}))
    records={('work/mesh/stage.obj','mesh-sha'):mesh,('work/rotated/mesh.obj','rotated-sha'):transformed,
        ('work/placed/stage.obj','placed-sha'):placed}
    def producer(path,sha,allowed):
        if (path,sha) not in records:raise ValueError('unregistered artifact')
        r=records[(path,sha)]
        assert r['component'] in allowed
        return r
    return records,producer


def test_rigid_transform_and_placement_trace_to_generated_paper():
    records,producer=fixtures()
    mesh,chain=paper_mesh_origin('work/placed/stage.obj','placed-sha',producer)
    assert mesh['component']=='garment.mesh'
    assert [r['component'] for r in chain]==['garment.place','artifact.apply_transform']
    assert chain[1]['sha256']=='rotated-sha'
    with pytest.raises(ValueError,match='unregistered'):paper_mesh_origin('work/placed/stage.obj','tampered',producer)


def test_transformed_pose_does_not_become_base_paper_provenance():
    records,producer=fixtures();records[('work/rotated/pose_0000.obj','pose-sha')]=records[('work/rotated/mesh.obj','rotated-sha')]
    with pytest.raises(ValueError,match='not base paper'):paper_mesh_origin('work/rotated/pose_0000.obj','pose-sha',producer)


def test_cyclic_lineage_is_rejected():
    records,producer=fixtures()
    q=records[('work/rotated/mesh.obj','rotated-sha')]['request']
    q['request']['parameters']['artifact']['mesh']='work/placed/stage.obj'
    q['inputs']={'work/placed/stage.obj':dict(sha256='placed-sha')}
    with pytest.raises(ValueError,match='cyclic'):paper_mesh_origin('work/placed/stage.obj','placed-sha',producer)
