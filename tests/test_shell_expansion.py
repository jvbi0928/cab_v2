"""Synthetic protocol/geometry guards; not evidence of real model success."""
import copy
import math
import os
from pathlib import Path

import pytest

from clothbenchagent.scene_verifier.analytic_surface import errors,validate_parameters,evaluate
from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
from clothbenchagent.rounded_box import generate_rounded_box
from tools.shell_expansion_protocol import CASES,protocol,specification,analytic_parameters,cloth_reference


@pytest.mark.parametrize('case',CASES)
def test_frozen_protocol_has_fine_geometry_actual_physics_and_horizon(case):
    spec,request,package,intent=protocol(case,'synthetic_'+case)
    assert spec['steps']=={'loaded':0,'probe':5,'formal':60}
    assert package['phases']['formal']['end']==1.2
    assert '80×80' in request['original_text']
    assert package['checks']==intent['checks']
    ref=cloth_reference(spec['objects'][0])
    assert len(ref['vertices'])==6561 and len(ref['faces'])==12800
    checks={c['check_id']:c for c in package['checks']}
    assert checks['formal_integrator_uniform_friction_mu']['parameters']['minimum']==spec['material']['mu']-1e-8
    assert package['budgets']['max_repair_attempts']==3
    assert package['definition_status']=='draft'
    if case=='two_pins':
        assert checks['loaded_cloth_constraints']['parameters']['vertex_ids']==[0,80]
        assert ref['vertices'][0]==[-.5,1.5,0]
        assert ref['vertices'][80]==[.5,1.5,0]
    else:
        assert checks['loaded_cloth_constraints']['parameters']['selection']=='none'
        assert len([c for c in checks.values() if c['predicate_id']=='interaction.contact_occurrence'])==1
        assert len([c for c in checks.values() if c['predicate_id']=='geometry.analytic_surface'])==1


def rounded():
    obj=specification('incline_slide')['objects'][1]
    p=analytic_parameters(obj)
    points,_=generate_rounded_box(obj['size'],obj['rounding_radius'],obj['rounding_segments'])
    r=p['rotation']; c=p['center']
    return p,[[sum(r[k][j]*v[j] for j in range(3))+c[k] for k in range(3)] for v in points]


def test_independent_analytic_equation_accepts_rotated_rounded_box():
    p,points=rounded(); validate_parameters(p)
    result=errors(points,p)
    assert result['vertex_count_matches']
    assert result['maximum_surface_vertex_error']<1e-14
    assert result['maximum_local_extent_error']<1e-14


@pytest.mark.parametrize('fault',['position','size','radius','orientation','count'])
def test_analytic_obstacle_does_not_accept_wrong_loaded_shape(fault):
    p,points=rounded()
    if fault=='position': points=[[x,y+.01,z] for x,y,z in points]
    if fault=='size': p['size'][0]+=.01
    if fault=='radius': p['radius']+=.005
    if fault=='orientation': p['rotation']=[[1,0,0],[0,1,0],[0,0,1]]
    if fault=='count': points.pop()
    r=errors(points,p)
    assert not r['vertex_count_matches'] or max(r['maximum_surface_vertex_error'],r['maximum_local_extent_error'])>1e-6


@pytest.mark.parametrize('fault',['reflection','nonorthogonal','negative_tolerance','unknown_shape','nan','bad_count'])
def test_malformed_analytic_contract_rejected(fault):
    p,_=rounded()
    if fault=='reflection': p['rotation']=[[-1,0,0],[0,1,0],[0,0,1]]
    if fault=='nonorthogonal': p['rotation'][0][0]=2
    if fault=='negative_tolerance': p['tolerance']=-1
    if fault=='unknown_shape': p['shape']='garment'
    if fault=='nan': p['center'][0]=float('nan')
    if fault=='bad_count': p['vertex_count']=True
    with pytest.raises(ValueError): validate_parameters(p)


def test_sphere_cannot_accept_only_one_patch_of_surface():
    p={'shape':'sphere','center':[0,0,0],'rotation':[[1,0,0],[0,1,0],[0,0,1]],
       'size':[2,2,2],'radius':1,'vertex_count':6,'tolerance':1e-6,'unit':'m'}
    good=[[s if i==j else 0 for i in range(3)] for j in range(3) for s in (-1,1)]
    assert errors(good,p)['maximum_local_extent_error']==0
    assert errors([[abs(x),y,z] for x,y,z in good],p)['maximum_local_extent_error']==1


def test_runtime_analytic_requires_complete_instantaneous_geometry():
    p,points=rounded()
    row={'component_complete':False,'value':{str(i):v for i,v in enumerate(points)}}
    with pytest.raises(EvidenceUnavailable): evaluate(p,[['incline']],lambda *a:[row],{'start':0,'end':0})
    with pytest.raises(ValueError): evaluate(p,[['incline']],lambda *a:[row],{'start':0,'end':1})


def test_shell_cli_preserves_legacy_and_accepts_owner_horizon(monkeypatch,tmpdir):
    from clothbenchagent import cipc_shell_driver as driver
    from clothbenchagent.contracts.scene_package import immutable_json
    tmp_path=Path(str(tmpdir))
    path=immutable_json(tmp_path/'config.json',{'test':'not executed'})
    calls=[]
    monkeypatch.setattr(driver,'run',lambda *a,**k:calls.append((a,k)))
    monkeypatch.setattr(driver.resource,'setrlimit',lambda *a:None)
    monkeypatch.setenv('CBA_STAGE','formal'); monkeypatch.setenv('CBA_OUTPUT_DIR',str(tmp_path))
    argv=['bridge','--config',str(path),'--repository','/repo','--build-directory','/build']
    monkeypatch.setattr(driver.sys,'argv',argv); driver.main()
    assert calls[-1][0][4]==30 and calls[-1][1]['owner_output_limit_bytes']==256*1024**2
    monkeypatch.setattr(driver.sys,'argv',argv+['--formal-steps','60','--output-limit-mib','1024']); driver.main()
    assert calls[-1][0][4]==60 and calls[-1][1]['owner_output_limit_bytes']==1024**3
    monkeypatch.setenv('CBA_STAGE','probe'); driver.main()
    assert calls[-1][0][4]==5


def test_case_inventory_and_production_cannot_silently_reuse_assets(tmpdir):
    from tools.run_shell_expansion import audit_generated
    with pytest.raises(ValueError): audit_generated(specification('two_pins'),Path(str(tmpdir)),{'assets':{}})


@pytest.mark.parametrize('case',CASES)
def test_production_outlets_can_be_assembled_without_candidate_checks(case):
    from tools.study_cipc_gallery import recipe_for
    from clothbenchagent.production_planner import assemble_initial_recipe
    from clothbenchagent.scene_production import validate_proposal
    spec,request,package,intent=protocol(case,'synthetic')
    response=recipe_for(spec,request)
    for op in response['recipe']:
        op['requirement_refs']=[r['requirement_id'] for r in intent['requirements']]
    result=assemble_initial_recipe(request,package,intent,response)
    assert result['recipe']==response['recipe']
    validate_proposal(request,result)


@pytest.mark.skipif(os.environ.get('CBA_RUN_BLENDER_TESTS')!='1',reason='opt-in real Blender backend, not an autonomous model trial')
@pytest.mark.parametrize('case',CASES)
def test_real_fine_asset_backend_with_synthetic_recipe(tmpdir,case):
    from tools.study_cipc_gallery import recipe_for
    from tools.run_shell_expansion import audit_generated
    from clothbenchagent.production_planner import assemble_initial_recipe
    from clothbenchagent.scene_production import SceneProduction
    spec,request,package,intent=protocol(case,'backend_'+case)
    response=recipe_for(spec,request)
    for op in response['recipe']: op['requirement_refs']=[r['requirement_id'] for r in intent['requirements']]
    proposal=assemble_initial_recipe(request,package,intent,response)
    policy={'blender':'/usr/local/bin/blender','blender_version':'Blender 4.5.4 LTS','preview_fps':50,
        'allowed_asset_ids':[],'budgets':{'max_tool_calls':6,'max_wall_seconds':180,'max_memory_bytes':8*1024**3,
        'max_disk_bytes':128*1024**2,'max_outputs':40,'max_asset_repairs':0,'max_retries':0,'max_agent_calls':0,'max_agent_tokens':0}}
    root=Path(str(tmpdir))/'production'
    result=SceneProduction(root,request,policy,{},root.parent).run(proposal,intent)
    assert result['status']=='PRODUCED', result
    assert len(audit_generated(spec,root,result))==len(spec['objects'])
