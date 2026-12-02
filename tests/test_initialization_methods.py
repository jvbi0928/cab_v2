"""Optional method helpers; synthetic predicates are NOT simulation evidence."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess

import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench
from tests.test_garment_initialization import measurement
from clothbenchagent.garment_initialization import policy
from clothbenchagent.initialization_defaults import legacy_policy
from clothbenchagent.initialization_methods import catalog,make,validate_plan,freeze_plan,SCHEMA,CLIENT_FILES
from clothbenchagent.contracts.scene_package import immutable_json


def selection():
    method='progressive-seam-initialization-v1';info=catalog()['methods'][method]
    return dict(schema_version=SCHEMA,methods=[dict(id='prepare',method=method,
        parameters=dict(controller=policy(),maximum_steps=200),
        observation_bindings={k:'SYNTHETIC TEST observation '+k for k in info['observations']},
        control_bindings={k:'SYNTHETIC TEST control '+k for k in info['controls']})])


def test_legacy_numbers_are_unchanged_and_new_method_has_no_implicit_policy():
    assert policy()==legacy_policy()
    with pytest.raises(ValueError):make('progressive-seam-initialization-v1',{})
    p=selection()['methods'][0]['parameters'];c=make('progressive-seam-initialization-v1',p)
    p['controller']['gravity_m_s2'][1]=-1
    assert c.controller.p['gravity_m_s2']==[0,-9.81,0]
    assert 'numerical defaults' in catalog()['parameters']


def test_bounded_initialization_stops_without_fabricating_readiness():
    p=selection()['methods'][0]['parameters'];p['maximum_steps']=2
    c=make('progressive-seam-initialization-v1',p)
    for _ in range(2):r=c.observe(measurement(c.controller,seam_max_m=.1))
    assert r['failure']=='initialization_step_budget_exhausted'
    assert not r['initialization_ready'] and not r['physics_accepted'] and r['next_command'] is None
    with pytest.raises(ValueError):c.command()


def test_complete_optional_controller_and_missing_evidence_are_distinct():
    p=selection()['methods'][0]['parameters'];c=make('progressive-seam-initialization-v1',p)
    while c.controller.phase!='ready':r=c.observe(measurement(c.controller))
    assert r['initialization_ready'] and not r['physics_accepted']
    c=make('progressive-seam-initialization-v1',p);m=measurement(c.controller);m.pop('native_step')
    assert c.observe(m)['failure']=='invalid_or_unsafe_native_state'


def test_stability_method_uses_explicit_predicates_and_never_resets_trajectory():
    p=dict(schema_version='bounded-stability-window-v1',dt=.01,qualification_steps=2,validation_steps=2,maximum_steps=8)
    c=make('continuous-stability-window-v1',p)
    for quiet in (True,True,False,True,True,True,True):r=c.observe(quiet,True)
    assert r['ready'] and r['accepted_window']==[6,7] and r['rejected_windows']==1
    assert catalog()['methods']['continuous-stability-window-v1']['controls']==[]
    with pytest.raises(ValueError):make('continuous-stability-window-v1',p).observe(None,True)


@pytest.mark.parametrize('fault',['defaults','missing_binding','empty_binding','controls','unknown_method','budget','duplicate'])
def test_incomplete_or_unsupported_method_contract_is_not_a_recipe(fault):
    p=selection();row=p['methods'][0]
    if fault=='defaults':row['parameters']={}
    elif fault=='missing_binding':row['observation_bindings'].pop('native_convergence')
    elif fault=='empty_binding':row['observation_bindings']['native_convergence']=''
    elif fault=='controls':row['control_bindings']['reset_physical_velocity']='forbidden'
    elif fault=='unknown_method':row['method']='shirt_preset'
    elif fault=='budget':row['parameters']['maximum_steps']=True
    elif fault=='duplicate':p['methods'].append(copy.deepcopy(row))
    with pytest.raises(ValueError):validate_plan(p)


def test_plan_freeze_binds_explicit_candidate_file_and_method_sources(tmp_path):
    w=bench(tmp_path);p=selection();immutable_json(w.work/'method.json',p)
    r=freeze_plan(w,'work/method.json')
    assert r['plan']==p and set(r['implementation'])==set(CLIENT_FILES)
    assert not r['scene_accepted'] and 'not_verified_execution' in r['origin']
    with pytest.raises(ValueError):freeze_plan(w,'source/pretend.json')
    with pytest.raises(ValueError):w.start_job(['/usr/bin/true'],1,method_plan='work/method.json')
    assert not w.jobs()


def test_candidate_standalone_import_needs_no_owner_package_or_legacy_defaults(tmp_path):
    # Match the three read-only modules mounted by native_workspace, no package.
    import clothbenchagent.initialization_methods as module
    root=Path(module.__file__).parent
    for name in CLIENT_FILES:(tmp_path/name).write_bytes((root/name).read_bytes())
    p=subprocess.run(['/usr/bin/python3','-B','-c',
        'import initialization_methods as m; print(m.catalog()["schema_version"]); '
        'assert "initialization_defaults" not in __import__("sys").modules'],
        cwd=str(tmp_path),env={'PATH':'/usr/bin:/bin'},stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True)
    assert p.returncode==0,p.stderr
    assert p.stdout.strip()==SCHEMA


@pytest.mark.skipif(os.environ.get('CBA_RUN_NATIVE_WORKSPACE_TESTS')!='1',reason='real native transport/helper binding, externally authored fixture, not autonomous')
def test_real_native_candidate_can_import_helpers_with_frozen_method_intent(tmp_path):
    from clothbenchagent.agent_workspace import create
    from clothbenchagent.contracts.strict_io import load
    from tests.test_native_workspace import NATIVE,DRIVER,mesh_text
    import time
    w=create(tmp_path/'native_method','EXTERNAL native helper import and declaration test, not a model task.',native=NATIVE)
    p=dict(schema_version=SCHEMA,methods=[dict(id='optional_window',method='continuous-stability-window-v1',
        parameters=dict(schema_version='bounded-stability-window-v1',dt=.005,qualification_steps=2,validation_steps=1,maximum_steps=3),
        observation_bindings=dict(quiet_predicate='Transport fixture only: not evaluated or used as acceptance.',
            safe_predicate='Transport fixture only: native step evidence retained for separate audit.'),control_bindings={})])
    immutable_json(w.work/'methods.json',p);(w.work/'mesh.obj').write_text(mesh_text())
    (w.work/'driver.py').write_text('import initialization_methods as helper\nimport json\n'
        'selection=json.load(open("methods.json"))["methods"][0]\n'
        'controller=helper.make(selection["method"],selection["parameters"])\n'
        'assert not controller.summary()["ready"]\n'+DRIVER)
    job=w.start_job(['/usr/bin/python3','driver.py'],60,native_assets=['work/mesh.obj'],method_plan='work/methods.json')['job']
    deadline=time.monotonic()+75
    while True:
        row=w.poll(job,0,1)
        if row['status']=='FINISHED':break
        assert time.monotonic()<deadline
    assert row['result']['status']=='COMPLETE',row
    spec=load(w.owner/'jobs'/job/'spec.json')
    assert spec['initialization_methods']['plan']==p
    assert spec['initialization_methods']['origin']=='candidate_declared_optional_method_not_verified_execution'
    assert all((w.root/'source/runtime'/name).exists() for name in CLIENT_FILES)
    assert not (w.root/'source/runtime/initialization_defaults.py').exists()
