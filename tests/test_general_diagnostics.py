"""Synthetic multi-semantics tests; not a second solver integration or physics proof."""
import copy
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_passive_motion_screen import row
from clothbenchagent.diagnostic_contract import comparable, measurement, normalize_measurements, validate_catalog
from clothbenchagent.motion_diagnostics import MotionDiagnostics
from clothbenchagent.cipc_diagnostic_adapter import CipcDiagnostics, CATALOG
from clothbenchagent.diagnostic_adapters import adapter_for, capabilities


def frame(i, speed=1.):
    return dict(run_id='synthetic-other-solver', sequence=i, time=i*.02,
        length_unit='m', time_unit='s', coordinate_space='world', vertex_ids=[17, 91], topology_identity='fixed-example-mesh',
        positions=[[i*.01, 0., 0.], [i*.01, 1., 0.]], velocities=[[speed, 0., 0.]]*2,
        masses=[1., 1.], forces=[[0., -9.81, 0.]]*2, constraints=[], numerical={})


def test_position_based_solver_with_non_residual_metric_and_no_newton_convergence():
    # Deliberately different native quantity, unit, norm and scope from CIPC.
    metric=dict(quantity='constraint_violation', unit='m', norm='maximum absolute distance', normalization='none',
        stage='after projection', scope='distance constraints', definition='max |distance - target|',
        value_type='scalar', source='synthetic PBD fixture, not an installed solver', availability='supported', nonnegative=True)
    catalog=validate_catalog({'distance_error':metric})
    screen=MotionDiagnostics(catalog)
    a=frame(0);a['numerical']['distance_error']=measurement(catalog,'distance_error',.003)
    first,_=screen.consume(a)
    assert first['free_kinetic_energy_J']==1.
    b=frame(1,1e-6);b['numerical']['distance_error']=measurement(catalog,'distance_error',.004)
    second,flags=screen.consume(b)
    assert [f['kind'] for f in flags]==['abrupt_kinetic_collapse']
    assert second['numerical']['distance_error']['value']==.004
    assert not any('newton' in k or 'cipc' in k or 'native_' in k for k in second)
    assert not comparable(metric,CATALOG['stopping_metric'])


def test_semantic_comparison_does_not_compare_names_or_units_only():
    source=copy.deepcopy(CATALOG['stopping_metric'])
    assert comparable(source,copy.deepcopy(source))
    for field in ('norm','normalization','scope','stage','definition','quantity','unit'):
        other=copy.deepcopy(source);other[field]='different'
        assert not comparable(source,other)
    objective=copy.deepcopy(CATALOG['elastic_energy'])
    objective.update(availability='supported')
    incremental=copy.deepcopy(objective);incremental['quantity']='solver_incremental_objective'
    assert not comparable(objective,incremental)


@pytest.mark.parametrize('value',[float('nan'),float('inf'),True,'0.001',-1.])
def test_invalid_native_stopping_values_rejected(value):
    with pytest.raises(ValueError):measurement(CATALOG,'stopping_metric',value)


def test_missing_convergence_not_false_convergence_or_nonconvergence():
    adapter=CipcDiagnostics();screen=MotionDiagnostics(adapter.catalog)
    initial,flags=screen.consume(adapter.snapshot(row(0)))
    assert initial['numerical']['converged']['status']=='not_applicable' and not flags
    r=row(1);del r['native_snapshot']['step']['converged']
    later,flags=screen.consume(adapter.snapshot(r))
    assert later['numerical']['converged']['status']=='unavailable' and not flags
    assert screen.status=='INSUFFICIENT_EVIDENCE'
    assert later['numerical']['elastic_energy']['value'] is None
    assert 'No trusted' in later['numerical']['elastic_energy']['reason']


def test_declared_unsupported_metric_cannot_acquire_an_invented_value():
    with pytest.raises(ValueError):measurement(CATALOG,'elastic_energy',0.)
    with pytest.raises(ValueError):normalize_measurements(CATALOG,{'model_says_pass':{'status':'measured','value':True}})
    with pytest.raises(ValueError):measurement(CATALOG,'converged',False,status='unavailable',reason='missing')


def test_missing_velocity_is_explicit_estimate_never_native():
    screen=MotionDiagnostics()
    a=frame(0);a.pop('velocities');first,_=screen.consume(a)
    assert first['free_kinetic_energy_J'] is None and first['velocity_source']=='unavailable'
    b=frame(1);b.pop('velocities');second,flags=screen.consume(b)
    assert second['velocity_source']=='estimated_position_difference'
    assert second['free_kinetic_energy_J']==pytest.approx(.25)
    assert second['kinetic_ratio_to_previous'] is None and not flags
    c=frame(2,1e-8);third,flags=screen.consume(c)
    assert third['kinetic_ratio_to_previous'] is None and not flags  # native vs estimate incomparable
    assert screen.status=='INSUFFICIENT_EVIDENCE'


@pytest.mark.parametrize('missing',['masses','constraints'])
def test_missing_populations_never_report_zero_kinetic_energy(missing):
    screen=MotionDiagnostics();a=frame(0);a.pop(missing)
    value,flags=screen.consume(a)
    assert value['free_kinetic_energy_J'] is None and not flags
    assert screen.status=='INSUFFICIENT_EVIDENCE'


def test_zero_mass_is_unavailable_and_negative_mass_is_invalid():
    a=frame(0);a['masses']=[0.,1.]
    result,_=MotionDiagnostics().consume(a)
    assert result['free_kinetic_energy_J'] is None
    a['masses']=[-1.,1.]
    with pytest.raises(ValueError):MotionDiagnostics().consume(a)


def test_partial_constraints_use_dofs_not_whole_vertex():
    a=frame(0);a['velocities']=[[3.,4.,0.],[0.,0.,0.]]
    a['constraints']=[dict(vertex=17,dofs=[0],target=[0.,100.,100.])]
    value,_=MotionDiagnostics().consume(a)
    assert value['free_vertex_count']==2 and value['fixed_vertex_count']==0
    assert value['free_kinetic_energy_J']==8. and value['constrained_target_max_error_m']==0.
    a['constraints']*=2
    with pytest.raises(ValueError,match='duplicate'):MotionDiagnostics().consume(a)


def test_all_fixed_is_known_zero_not_missing():
    a=frame(0);a['constraints']=[dict(vertex=v,dofs=[0,1,2],target=p) for v,p in zip(a['vertex_ids'],a['positions'])]
    value,_=MotionDiagnostics().consume(a)
    assert value['free_kinetic_energy_J']==0. and value['free_vertex_count']==0


@pytest.mark.parametrize('change',['time','sequence','topology_identity','vertex_ids','length_unit'])
def test_frame_gaps_correspondence_and_units_rejected(change):
    screen=MotionDiagnostics();screen.consume(frame(0));a=frame(1)
    a[change]={'time':0.,'sequence':2,'topology_identity':'remeshed','vertex_ids':[18,91],'length_unit':'mm'}[change]
    with pytest.raises(ValueError):screen.consume(a)


def test_absent_or_unknown_native_registration_cannot_silently_use_cipc(tmp_path):
    from tests.test_agent_workspace import bench,invoke
    for config in (None,{},dict(port='other-solver',identity={})):
        with pytest.raises(ValueError,match='no reviewed'):adapter_for(config)
    w=bench(tmp_path)
    assert capabilities(w)['status']=='UNAVAILABLE'
    result,value=invoke(w,'capability',op='diagnostic_capabilities')
    assert result['success'] and value['status']=='UNAVAILABLE'


def test_cipc_catalog_has_actual_rolling_stopping_semantics_not_force_residual():
    cap=CipcDiagnostics().capabilities()
    assert cap['binding_status']=='UNVERIFIED_CALLER_INPUT'
    metric=cap['catalog']['stopping_metric']
    assert 'rolling maximum' in metric['definition'] and metric['unit']=='m/s'
    assert 'force-balance' in metric['definition']
    assert cap['catalog']['linear_relative_residual']['availability']=='unsupported'
    assert len(json.dumps(cap))<16000


def test_general_summary_does_not_require_cipc_raw_layout(tmp_path):
    from clothbenchagent.workspace_diagnostics import summarize
    class SyntheticAdapter:
        catalog={}
        def capabilities(self):
            return dict(adapter='synthetic-not-a-real-second-backend',catalog=self.catalog,binding_status='UNVERIFIED_CALLER_INPUT')
        def adapt(self,state,raw,job):return state
        def parameters(self,state,raw):return {'fixture_parameter':raw['synthetic_setting']}
        def decorate(self,row,flags,previous):return row
    dest=tmp_path/'other';dest.mkdir()
    result=summarize([(frame(0),{'synthetic_setting':3}),(frame(1),{'synthetic_setting':4})],dest,'fixture',SyntheticAdapter())
    assert result['states']==2 and result['parameter_change_count']==1
    assert result['adapter']=='synthetic-not-a-real-second-backend'
    assert result['status']=='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS' and not result['scene_accepted']
    assert not any(k.startswith('native_') for k in result['first'] if k!='native_parameters')


def test_intermediate_coverage_gap_is_retained_after_recovery():
    adapter=CipcDiagnostics();screen=MotionDiagnostics(adapter.catalog)
    screen.consume(adapter.snapshot(row(0)))
    missing=row(1);del missing['native_snapshot']['step']['residual']
    screen.consume(adapter.snapshot(missing))
    final,_=screen.consume(adapter.snapshot(row(2)))
    assert final['numerical']['stopping_metric']['status']=='measured'
    assert screen.coverage['native.stopping_metric']==dict(not_applicable=1,unavailable=1,measured=1)
    assert screen.status=='INSUFFICIENT_EVIDENCE'


def test_source_binding_checked_before_capability_trust(monkeypatch):
    from clothbenchagent import native_workspace
    def reject(config):raise ValueError('frozen source changed')
    monkeypatch.setattr(native_workspace,'verify_registration',reject)
    with pytest.raises(ValueError,match='source changed'):
        adapter_for(dict(port='cipc-fresh-shell-rpc-v1',identity={}))


@pytest.mark.parametrize('field',['positions','velocities','masses','forces'])
def test_numeric_strings_do_not_become_measurements(field):
    a=frame(0)
    a[field]=['1','1'] if field=='masses' else [['1','2','3']]*2
    with pytest.raises(ValueError,match='numeric'):MotionDiagnostics().consume(a)


def test_archived_replay_checks_frozen_code_and_refuses_original_output(tmp_path):
    import zipfile
    from tests.test_agent_workspace import bench
    from tools.replay_workspace_diagnostics import ArchivedReadOnlyWorkspace,replay
    w=bench(tmp_path);archived=ArchivedReadOnlyWorkspace(w.root)
    archived.verify()
    with pytest.raises(ValueError,match='outside original'):replay(w.root,'job_0001',w.root/'overwrite')
    with zipfile.ZipFile(str(w.owner/'frozen_implementation.zip'),'a') as archive:
        archive.writestr('not_original.py','print("fake")')
    with pytest.raises(ValueError,match='inventory mismatch'):archived.verify()
