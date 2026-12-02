"""Synthetic negative controls, never presented as native simulation results."""
import copy
import io
import json

import pytest

from tools.run_cipc_gallery_pilot import s01_protocol
from tools.check_cipc_shell_bridge import measure
from tools.render_cipc_shell_integration import shell_groups


def fixture():
    _, instance, _ = s01_protocol('synthetic')
    geometry = next(c for c in instance['checks'] if c['check_id'] == 'loaded_geometry')['parameters']['references'][0]
    vertices, faces = geometry['vertices'], geometry['faces']
    fixed = list(range(0,441,21)); mass = 472.641509*.000318/441
    rows, clock = [], 0.
    for step in range(31):
        if step: clock += .02
        nodes = [{'id':i,'position':[v[0],v[1]-(step*.01 if i not in fixed else 0),v[2]],
                  'velocity':[0,0,0],'mass':mass,'body_force':[0,-9.81*mass,0]} for i,v in enumerate(vertices)]
        rows.append({'schema_version':'cipc-native-v1','run_id':'synthetic','time':clock,
            'coordinate_space':'world','length_unit':'m',
            'components':[{'object_id':'cloth','representation':'cloth','asset_sha256':'synthetic','range':[0,0,441,800]}],
            'native_snapshot':{'step':{'available':bool(step),'sequence':step,'h':.02},'node_count':441,'node_attribute_count':441,
                'nodes':nodes,'triangles':[[i]+f for i,f in enumerate(faces)],'tetrahedra':[],
                'constraints':[[j,i]+vertices[i] for j,i in enumerate(fixed)],'constraint_motions':[[0,21,0,0,0,0]]}})
    return instance, rows


def evaluate(instance, rows):
    return measure(io.StringIO('\n'.join(json.dumps(r) for r in rows)), instance, 'synthetic', 'synthetic')


def test_measurement_recomputes_raw_fields_not_online_pass():
    instance, rows = fixture()
    for r in rows: r['observations'] = [{'fake_online_status':'FAIL'}]
    result = evaluate(instance, rows)
    assert result['passed'] and result['actual_frames'] == 31 and result['fixed_vertex_count'] == 21
    rows[-1]['native_snapshot']['nodes'][0]['position'][1] -= .1
    assert not evaluate(instance, rows)['passed']


@pytest.mark.parametrize('fault',['run','time','missing_frame','step','asset','node','topology','constraint','motion','nan','mass'])
def test_raw_evidence_gaps_cannot_be_a_pass(fault):
    instance, rows = fixture(); row = rows[-1]; raw = row['native_snapshot']
    if fault == 'run': row['run_id'] = 'different'
    if fault == 'time': row['time'] += .001
    if fault == 'missing_frame': rows.pop(10)
    if fault == 'step': raw['step']['sequence'] -= 1
    if fault == 'asset': row['components'][0]['asset_sha256'] = 'different'
    if fault == 'node': raw['nodes'].pop()
    if fault == 'topology': raw['triangles'][0][1] = 400
    if fault == 'constraint': raw['constraints'].pop()
    if fault == 'motion': raw['constraint_motions'][0][2] = 1.
    if fault == 'nan': raw['nodes'][1]['velocity'][1] = float('nan')
    if fault == 'mass': raw['nodes'][1]['mass'] = -1.
    with pytest.raises(ValueError): evaluate(instance, rows)


def test_shell_renderer_has_no_msc_component_count_assumption():
    _, rows = fixture(); groups = shell_groups(rows[0])
    assert len(groups) == 1 and len(groups[0][1]) == 441 and len(groups[0][2]) == 800


@pytest.mark.parametrize('fault',['volume','duplicate','range','extra_face','node','nan'])
def test_renderer_rejects_ambiguous_or_nonfinite_geometry(fault):
    _, rows = fixture(); row = rows[0]; raw = row['native_snapshot']
    if fault == 'volume': raw['tetrahedra'] = [[0,0,1,2,3]]
    if fault == 'duplicate': row['components'].append(copy.deepcopy(row['components'][0]))
    if fault == 'range': row['components'][0]['range'][2] = 440
    if fault == 'extra_face': raw['triangles'].append([800,0,1,2])
    if fault == 'node': raw['nodes'][0]['id'] = 1
    if fault == 'nan': raw['nodes'][0]['position'][1] = float('inf')
    with pytest.raises(ValueError): shell_groups(row)
