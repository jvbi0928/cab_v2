from copy import deepcopy
import math
from pathlib import Path
import pytest

from clothbenchagent.garment_seam_quality import (
    seam_quality_policy,validate_seam_quality,geometry_tolerance,quality_evidence,
    diagnostics,seam_groups,quality_history)
from clothbenchagent.garment_initialization import policy
from clothbenchagent.garment_dynamics import dynamics_checks
from tests.test_garment_dynamics import sample,MANIFEST


@pytest.mark.parametrize('phase',['settling','static_validation','body_motion'])
@pytest.mark.parametrize('gap',[0.,.001999,.002,.002001,.003,.003001])
def test_phase_boundaries_do_not_weaken_geometry_or_static(phase,gap):
    q=seam_quality_policy('dynamic-3mm-v1');p=policy()
    row=sample();row.update(seam_max_m=gap,geometry_seam_tolerance_m=.002)
    motion=dict(MANIFEST,dt=.04)
    checks=dynamics_checks(row,phase,p,motion,True,True,q)
    expected=gap<=(.003 if phase=='body_motion' else .002)
    assert checks['seam_closed'] is expected
    assert checks['unchanged_collision_closure'] is True
    evidence=quality_evidence(gap,phase,p,q)
    assert (evidence['state']=='warning') is (phase=='body_motion' and .002<gap<=.003)
    row['geometry_seam_tolerance_m']=.003
    assert dynamics_checks(row,phase,p,motion,True,True,q)['unchanged_collision_closure'] is False
    row['geometry_seam_tolerance_m']=.002;row['geometry']['nonadjacent_cloth_intersections']=1
    assert dynamics_checks(row,phase,p,motion,True,True,q)['geometry_clear'] is False


def test_legacy_request_keeps_its_recorded_threshold():
    p=policy();p['seam_max_m']=.0015
    assert geometry_tolerance(dict(policy=p))==.0015
    row=sample();row['seam_max_m']=.0016
    assert not dynamics_checks(row,'body_motion',p,MANIFEST,True)['seam_closed']
    with pytest.raises(ValueError):validate_seam_quality(seam_quality_policy(),p)


@pytest.mark.parametrize('change',['maximum','geometry','initialization','name','nan'])
def test_unregistered_threshold_changes_fail_closed(change):
    q=seam_quality_policy('dynamic-3mm-v1')
    if change=='maximum':q['motion_max_m']=.005
    elif change=='geometry':q['geometry_closure_m']=.003
    elif change=='initialization':q['initialization_max_m']=.003
    elif change=='name':q['name']='unchecked'
    else:q['motion_max_m']=float('nan')
    with pytest.raises(ValueError):validate_seam_quality(q)


def test_collision_tolerance_cannot_follow_motion_limit():
    r=dict(policy=policy(),dynamics=dict(seam_quality_policy=seam_quality_policy('dynamic-3mm-v1')),
           geometry_seam_tolerance_m=.003)
    with pytest.raises(ValueError):geometry_tolerance(r)
    r['geometry_seam_tolerance_m']=.002
    assert geometry_tolerance(r)==.002
    from clothbenchagent.garment_geometry import sewn_vertex_classes
    points=[[0.,0.,0.],[.0025,0.,0.],[1.,0.,0.]]
    classes,_=sewn_vertex_classes(points,[([0,1,2],0.)],geometry_tolerance(r))
    assert classes[0]!=classes[1]  # A motion-quality warning is NOT a collision exemption.


def test_constraint_distribution_keeps_duplicates_and_short_seam_locality():
    points=[[0.,0.,0.],[.001,0.,0.],[.004,0.,0.]]
    stitches=[([0,1,2],0.),([0,1,2],.5),([0,1,2],1.),([0,1,2],0.)]
    mesh=dict(constraints=[[a,b,c,t] for (a,b,c),t in stitches],seams=[
        dict(id=0,panels=['a','b'],edges=[0,1],constraint_start=0,constraint_count=2),
        dict(id=1,panels=['c','d'],edges=[2,3],constraint_start=2,constraint_count=2)])
    groups=seam_groups(mesh,stitches)
    result=diagnostics(points,stitches,groups)
    assert result['gaps_m']==[.001,.0025,.004,.001]
    assert result['count']==4 and result['above_2mm']==2 and result['above_3mm']==1
    assert result['p50_m']==pytest.approx(.00175)
    assert result['p95_m']==pytest.approx(.003775)
    assert result['maximum_constraint_index']==2 and result['maximum_target_position_m']==points[2]
    assert result['groups'][1]['statistics']['above_3mm']==1
    assert result['groups'][0]['statistics']['maximum_m']==.0025
    broken=deepcopy(mesh);broken['seams'][1]['constraint_start']=1
    with pytest.raises(ValueError):seam_groups(broken,stitches)
    broken=deepcopy(mesh);broken['constraints'][1][-1]=0.
    with pytest.raises(ValueError):seam_groups(broken,stitches)


def test_warning_duration_preserves_separate_streaks_and_failure():
    q=seam_quality_policy('dynamic-3mm-v1');rows=[]
    for i,gap in enumerate([.0021,.0022,.001,.0028,.0031],1):
        rows.append(dict(step=i,seam_max_m=gap,seam_quality=quality_evidence(gap,'body_motion',policy(),q)))
    result=quality_history(rows,.04)
    assert result['warning_steps']==[1,2,4]
    assert result['warning_duration_s']==.12 and result['longest_warning_streak_s']==.08
    assert result['failed_steps']==[5]


@pytest.mark.parametrize('value',[float('nan'),float('inf'),-.001,True,None])
def test_invalid_gap_never_becomes_warning(value):
    assert quality_evidence(value,'body_motion',policy(),seam_quality_policy('dynamic-3mm-v1'))['state']=='invalid'


def test_catalog_candidate_is_explicit_and_mesh_scoped(tmpdir):
    from tools.run_garment_catalog_trial import native_command,argument_parser,main,parameters
    default=argument_parser().parse_args(['--style','tshirt','--output','unused'])
    assert default.seam_quality_policy=='strict-2mm-v1'
    cmd=native_command('reference','output',seam_quality='dynamic-3mm-v1')
    assert cmd[cmd.index('--seam-quality-policy')+1]=='dynamic-3mm-v1'
    out=Path(str(tmpdir))/'not-created'
    with pytest.raises(ValueError,match='10 mm'):
        main(str(out),parameters('tshirt',.005,{}),seam_quality='dynamic-3mm-v1')
    assert not out.exists()
