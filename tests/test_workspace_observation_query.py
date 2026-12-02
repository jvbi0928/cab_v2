"""Synthetic scalar-query tests; not independent physical validation."""
import copy
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench, invoke
from tests.test_native_target_composition import stream_fixture
from clothbenchagent.native_target_observation import verified_stream
from clothbenchagent.cipc_diagnostic_adapter import CipcDiagnostics
from clothbenchagent.workspace_observation_query import project, selection, query, reductions


def rows(tmp_path):
    _, root, identity = stream_fixture(tmp_path)
    return verified_stream(root, identity)


def test_original_frames_time_native_scope_and_adjacent_displacement(tmp_path):
    source = list(rows(tmp_path));native = CipcDiagnostics()
    selected = selection(['max_step_displacement', 'native:iterations', 'native:elastic_energy'], frames=[0, 3])
    result = list(project(iter(source), native, 'job_0001', selected))
    assert [r['sequence'] for r in result] == [0, 3]
    assert result[0]['objects'][0]['metrics']['max_step_displacement']['status'] == 'unavailable'
    import numpy as np
    expected = np.linalg.norm(np.array(source[3][0]['positions'])-np.array(source[2][0]['positions']), axis=1).max()
    assert result[1]['objects'][0]['metrics']['max_step_displacement']['value'] == expected
    assert result[1]['native_metrics']['iterations']['value'] == 3
    assert result[1]['native_metrics']['elastic_energy']['value'] is None
    assert not result[1]['objects'][0]['metrics'].get('iterations')


def test_object_ranges_are_actual_and_unknown_objects_rejected(tmp_path):
    source = list(rows(tmp_path));n = len(source[0][0]['positions'])
    for s, _ in source:s['components'] = [dict(object_id='cloth', range=[0,0,n,0])]
    result = list(project(iter(source), CipcDiagnostics(), 'job_0001', selection(['vertex_count'], ['cloth'])))
    assert result[0]['objects'][0]['metrics']['vertex_count']['value'] == n
    with pytest.raises(ValueError, match='absent'):
        list(project(iter(source), CipcDiagnostics(), 'job_0001', selection(object_ids=['invented'])))
    source[-1][0]['components'][0]['object_id'] = 'changed'
    with pytest.raises(ValueError, match='ownership'):
        list(project(iter(source), CipcDiagnostics(), 'job_0001', selection(object_ids=['cloth'])))


def test_missing_quantities_never_become_zero_or_finite_difference_velocity():
    frame = dict(positions=[[0.,0.,0.]],vertex_ids=[0],velocities=None,masses=None,constraints=None)
    data, _ = reductions(frame, [(None,0,1)], ['max_speed','free_kinetic_energy','max_constraint_error'], None)
    assert all(v['status']=='unavailable' and v['value'] is None for v in data[0]['metrics'].values())
    frame.update(velocities=[[2.,3.,4.]],masses=[2.],constraints=[dict(vertex=0,dofs=[0],target=[.5,0.,0.])])
    data, _ = reductions(frame, [(None,0,1)], ['free_kinetic_energy','max_constraint_error'], None)
    assert data[0]['metrics']['free_kinetic_energy']['value'] == 25.
    assert data[0]['metrics']['max_constraint_error']['value'] == .5


@pytest.mark.parametrize('kw',[dict(frames=[3,2]),dict(frames=[True]),dict(time_range=[0,float('nan')]),
    dict(frames=[0],time_range=[0,1]),dict(metrics=['max_speed']*2),dict(limit=17),dict(offset=True)])
def test_invalid_selectors_rejected(kw):
    with pytest.raises(ValueError):selection(**kw)


def fixture(tmp_path, monkeypatch):
    (tmp_path/'bench').mkdir();(tmp_path/'stream').mkdir()
    w=bench(tmp_path/'bench',max_work_bytes=1000000);_,root,identity=stream_fixture(tmp_path/'stream')
    job=w.owner/'jobs/job_0001';job.mkdir();(job/'spec.json').write_text(json.dumps(dict(kind='native')))
    calls=[]
    binding=dict(source_manifest_sha256='a'*64, source_coverage=dict(extent='committed_prefix',whole_task_verified=False))
    def source(workspace,job,diagnostic_prefix):
        calls.append(diagnostic_prefix);return verified_stream(root,identity),binding
    monkeypatch.setattr('clothbenchagent.native_workspace.observation_source',source)
    monkeypatch.setattr('clothbenchagent.repository_execution.diagnostics',lambda workspace:CipcDiagnostics())
    return w,root,calls


def test_query_pagination_reverifies_source_and_preserves_prefix_coverage(tmp_path,monkeypatch):
    w,root,calls=fixture(tmp_path,monkeypatch)
    first=query(w,'job_0001',limit=2,diagnostic_prefix=True)
    def forbidden_projection(*args):raise AssertionError('pagination recomputed geometry reductions')
    monkeypatch.setattr('clothbenchagent.workspace_observation_query.project',forbidden_projection)
    second=query(w,'job_0001',offset=2,limit=2,diagnostic_prefix=True)
    assert first['cache_hit'] is False and second['cache_hit'] is True
    assert first['next_offset']==2 and second['next_offset'] is None and first['total_matching_rows']==4
    assert first['report']==second['report'] and calls==[True,True]
    assert not first['scene_accepted'] and not first['source']['source_coverage']['whole_task_verified']
    assert len((w.root/first['report']).read_text().splitlines())==4
    with (root/'states.jsonl').open('a') as out:out.write('{}\n')
    with pytest.raises(ValueError,match='changed'):query(w,'job_0001',offset=2,limit=2,diagnostic_prefix=True)


def test_sealed_cache_rehashes_every_source_without_reparsing_geometry(tmp_path,monkeypatch):
    import shutil
    from clothbenchagent.contracts.scene_package import file_digest
    from clothbenchagent.contracts.strict_io import load
    w,original,calls=fixture(tmp_path,monkeypatch)
    native=w.owner/'jobs/job_0001/native';native.parent.mkdir(exist_ok=True)
    shutil.copytree(str(original),str(native))
    manifest=load(native/'stream_manifest.json')
    binding=dict(source_identity=manifest['identity'],source_manifest_kind=manifest['schema_version'],
        source_manifest_sha256=file_digest(native/'stream_manifest.json'),source_coverage=dict(extent='sealed_native_stream',whole_task_verified=False))
    accesses=[]
    def source(workspace,job,diagnostic_prefix):
        def observed():
            accesses.append('geometry parsed')
            for row in verified_stream(native,manifest['identity']):yield row
        return observed(),binding
    monkeypatch.setattr('clothbenchagent.native_workspace.observation_source',source)
    first=query(w,'job_0001',limit=1)
    second=query(w,'job_0001',offset=1,limit=2)
    assert not first['cache_hit'] and second['cache_hit'] and accesses==['geometry parsed']
    # Changing even a field outside the queried reduction invalidates reuse.
    with (native/'raw_states.jsonl').open('a') as out:out.write('{}\n')
    with pytest.raises(ValueError,match='changed'):query(w,'job_0001',offset=2)


def test_cache_cannot_be_reauthorized_by_editing_the_export_manifest(tmp_path,monkeypatch):
    from clothbenchagent.contracts.scene_package import file_digest
    from clothbenchagent.contracts.strict_io import load
    w,root,calls=fixture(tmp_path,monkeypatch)
    r=query(w,'job_0001');report=w.root/r['report'];manifest=report.parent/'manifest.json'
    report.write_text('{}\n');saved=load(manifest);saved.update(rows=1,rows_sha256=file_digest(report))
    manifest.write_text(json.dumps(saved))
    with pytest.raises(ValueError,match='changed'):query(w,'job_0001')


def test_query_export_tamper_and_missing_frame_never_published(tmp_path,monkeypatch):
    w,root,calls=fixture(tmp_path,monkeypatch)
    with pytest.raises(ValueError,match='absent'):query(w,'job_0001',frames=[999])
    assert not list((w.root/'evidence').glob('query_*'))
    r=query(w,'job_0001',metrics=['vertex_count'],time_range=[0,0])
    assert r['total_matching_rows']==1 and r['rows'][0]['time_s']==0
    (w.root/r['report']).write_text('{}\n')
    with pytest.raises(ValueError,match='changed'):query(w,'job_0001',metrics=['vertex_count'],time_range=[0,0])


def test_tool_dispatch_and_unknown_metrics(tmp_path,monkeypatch):
    w,root,calls=fixture(tmp_path,monkeypatch)
    ok,r=invoke(w,'query',op='observation_query',job='job_0001',frames=[1],metrics=['native:converged'])
    assert ok['success'] and r['rows'][0]['sequence']==1
    bad,r=invoke(w,'bad',op='observation_query',job='job_0001',metrics=['universal_residual'])
    assert not bad['success'] and 'unknown metric' in r['error']
