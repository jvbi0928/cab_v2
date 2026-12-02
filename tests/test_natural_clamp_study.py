"""Synthetic audit falsification; these tests do not call or impersonate models."""
import copy
import pytest

from clothbenchagent import text_scene_plan as front
from tools.run_natural_clamp_study import cases,reference_points,audit_rows,audit_plan
from tests.test_geometric_fixed import readings


def compiled(case):
    request,raw,policy=readings(); expected=case['expected']; g=raw['groups'][0]
    raw.update(duration=1.2,gravity=[0,-9.81,0],initial_velocity=[0,0,0],closed_world=True)
    g.update(geometry=dict(size=[1,1],segments=[40,40]),fixed_regions=copy.deepcopy(expected['regions']))
    g['placement']=dict(center=[0,1.5,0],step=[0,0,0],yaw=expected['yaw'],yaw_step=0)
    plan,_=front.normalize(request,raw)
    return plan,front.compile_plan(request,plan,policy)['scene_package']


@pytest.mark.parametrize('case',cases(),ids=['edge','strip'])
def test_semantic_and_declaration_oracle_accepts_generic_compiler(case):
    plan,package=compiled(case)
    assert audit_plan(plan,package,case['expected'])==[]
    wrong=copy.deepcopy(plan);wrong['groups'][0]['fixed_regions']=[dict(minimum=[0,0],maximum=[0,0])]
    assert 'clamp intent' in audit_plan(wrong,package,case['expected'])
    wrong=copy.deepcopy(package)
    c=next(c for c in wrong['checks'] if c['predicate_id']=='boundary.rectangular_fixed')
    c['parameters']['stationary_tolerance']=.1
    assert 'clamp tolerances/region' in audit_plan(plan,wrong,case['expected'])


def rows(case,fault=None):
    expected=case['expected']; initial=reference_points(expected); n=41*expected['fixed_rows']
    for frame in range(60 if fault=='truncated' else 61):
        points=copy.deepcopy(initial)
        if fault!='no_motion':
            for p in points[n:]: p[1]-=.01*frame
        fixed=list(range(n))
        if frame==60:
            if fault=='extra':fixed.append(n)
            if fault=='missing':fixed.pop()
            if fault=='wrong_edge':fixed=[1680-i for i in fixed]
            if fault=='drift':points[0][1]-=.001
            if fault=='nan':points[0][1]=float('nan')
        yield dict(time=.02*frame+(.01 if fault=='clock' else 0),native_snapshot=dict(
            nodes=[dict(id=i,position=p) for i,p in enumerate(points)],
            triangles=[None]*3200,constraints=[[None,i] for i in fixed]))


@pytest.mark.parametrize('case',cases(),ids=['edge','strip'])
def test_raw_oracle_counts_actual_fixed_vertices_and_free_motion(case):
    result=audit_rows(rows(case),case['expected'])
    assert result['fixed_vertices']==41*case['expected']['fixed_rows']
    assert result['native_samples']==61 and result['maximum_pin_drift_m']==0
    assert result['maximum_free_coordinate_change_m']>.5


@pytest.mark.parametrize('fault',['extra','missing','wrong_edge','drift','truncated','clock','no_motion','nan'])
@pytest.mark.parametrize('case',cases(),ids=['edge','strip'])
def test_raw_oracle_cannot_pass_incorrect_or_incomplete_run(case,fault):
    with pytest.raises(ValueError): audit_rows(rows(case,fault),case['expected'])
