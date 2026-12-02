"""Synthetic contract/regression tests, NOT evidence of native garment success."""
import copy
import sys
from pathlib import Path

import pytest

from tests.test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import digest,immutable_json,file_digest
from clothbenchagent import sewn_garment_plan as plan
from clothbenchagent import natural_workflows
from clothbenchagent import sewn_garment_runtime as runtime
from clothbenchagent.intent_authoring_v3 import Journal
from tools import run_natural_scene as entry


def fixture(style='tshirt'):
    text='Synthetic test-only source quote. Explicit engineering defaults, native body/motion reuse and no other objects.'
    request=dict(original_text=text,request_id='unit')
    raw=dict(schema_version='sewn-garment-plan-v1',length_unit='cm',time_unit='s',style='tshirt',
        body_profile=plan.BODY,nominal_spacing=1.,shirt_width_factor=1.15,shirt_length_factor=1.2,
        sleeve_length_factor=.35,static_seconds=5.,motion_sequence='Kick',motion_frames=20,dt=.04,
        gravity=[0,-9.81,0],initial_velocity=[0,0,0],allow_registered_defaults=True,
        allow_native_body_motion=True,fresh_paper_only=True,closed_world=True,
        sources={k:text for k in plan.FIELDS},unresolved=[])
    if style!='tshirt':
        raw.update(schema_version='sewn-garment-plan-v2',style=style,hood_length_factor=1.15,hood_depth_factor=1.30,
            motion_frames=80,motion_sequence='Rumba_Dancing')
        raw['sources'].update({k:text for k in plan.STYLE_FIELDS[style]})
    return request,raw


def test_disabled_does_not_silently_use_old_shell():
    request,raw=fixture()
    with pytest.raises(ValueError,match='not configured'):natural_workflows.normalize(request,raw)
    assert 'alternative_registered_workflows' not in natural_workflows.contract(request)
    assert len(natural_workflows.contract(request,True)['alternative_registered_workflows'])==1


def test_units_and_exact_coverage():
    request,raw=fixture();p,provenance=natural_workflows.normalize(request,raw,True)
    assert p['nominal_spacing']==.01 and set(provenance)==plan.FIELDS
    other=copy.deepcopy(raw);other.update(length_unit='mm',nominal_spacing=10,time_unit='ms',dt=40,static_seconds=5000)
    assert plan.normalize(request,other)[0]==p
    proposal=natural_workflows.compile_plan(request,p,{})
    audit=natural_workflows.independent_audit(request,proposal,'unit only')
    plan.validate_compilation(request,p,proposal,audit,{})
    proposal['checks'].pop()
    with pytest.raises(ValueError,match='coverage'):plan.validate_compilation(request,p,proposal,audit,{})


@pytest.mark.parametrize('key,value',[
    ('style','hoodie'),('body_profile','arbitrary_body'),('nominal_spacing',0),('nominal_spacing',2),
    ('shirt_width_factor',1.5),('shirt_length_factor',0),('sleeve_length_factor',True),
    ('static_seconds',.21),('motion_frames',0),('motion_frames',True),('motion_frames',122),
    ('motion_sequence','invented'),('dt',.02),('gravity',[0,0,0]),('initial_velocity',[1,0,0]),
    ('allow_registered_defaults',False),('allow_native_body_motion',False),('fresh_paper_only',False),
    ('closed_world',False),('length_unit','inch'),('time_unit','hour'),('unresolved',['missing color requirement']),
])
def test_rejects_unsupported_or_weakened_intent(key,value):
    request,raw=fixture();raw[key]=value
    with pytest.raises(ValueError):plan.normalize(request,raw)


def test_source_cannot_be_invented_or_omitted():
    request,raw=fixture();raw['sources']['dt']='not in input'
    with pytest.raises(ValueError,match='source'):plan.normalize(request,raw)
    request,raw=fixture();del raw['sources']['style']
    with pytest.raises(ValueError):plan.normalize(request,raw)


def test_unit_sources_are_validated_not_treated_as_scene_changes():
    request,raw=fixture();expected=plan.normalize(request,raw)[0]
    raw['sources'].update(length_unit=request['original_text'],time_unit=request['original_text'])
    normalized,provenance=plan.normalize(request,raw)
    assert normalized==expected and 'length_unit' in provenance
    raw['sources']['time_unit']='fabricated source'
    with pytest.raises(ValueError,match='source'):plan.normalize(request,raw)
    raw['sources']['time_unit']=request['original_text'];raw['sources']['unregistered_field']=request['original_text']
    with pytest.raises(ValueError):plan.normalize(request,raw)


@pytest.mark.parametrize('style',['tshirt','hooded_shirt'])
def test_binding_is_source_grounded_and_consumable(tmp_path,style):
    request,raw=fixture(style);p,_=plan.normalize(request,raw);inv={};evidence={}
    contents={}
    for file_id,needle in runtime.binding_evidence(p).values():
        contents.setdefault(file_id,[]).append('prefix '+needle+' suffix')
    for file_id,lines in contents.items():
        (tmp_path/(file_id+'.py')).write_text('\n'.join(lines))
    for key,(file_id,needle) in runtime.binding_evidence(p).items():
        f=tmp_path/(file_id+'.py')
        inv[file_id]=dict(path=str(f),sha256=file_digest(f),bytes=f.stat().st_size,category='source')
        evidence[key]=dict(file_id=file_id,sha256=file_digest(f),quote=needle)
    binding=dict(schema_version='paper-native-binding-v1',adapter=runtime.ADAPTER,
        parameters=runtime.binding_parameters(p),evidence=evidence,unresolved=[])
    assert runtime.validate_binding(binding,p,inv)==binding
    bad=copy.deepcopy(binding);bad['parameters']['motion_frames']=10
    with pytest.raises(ValueError,match='intent'):runtime.validate_binding(bad,p,inv)
    bad=copy.deepcopy(binding);bad['evidence']['paper_rest_seams']['quote']='prefix'
    with pytest.raises(ValueError,match='anchor'):runtime.validate_binding(bad,p,inv)
    bad=copy.deepcopy(binding);bad['adapter']='assembled_shell'
    with pytest.raises(ValueError):runtime.validate_binding(bad,p,inv)


def test_journal_keeps_authoring_empty_and_binding_sources_frozen(tmp_path):
    f=tmp_path/'native.py';f.write_text('native source')
    inventory=dict(native=dict(path=str(f),sha256=file_digest(f),bytes=f.stat().st_size,category='source'))
    class Provider:
        spec=dict(candidate_access=dict(repository_root=str(tmp_path)))
        def __call__(self,context):
            assert context['task_type']=='initial_scene_construction'
            assert context['source_inventory']==inventory
            return dict(unit_test=True)
    authority=dict(source_files={str(f):file_digest(f)},limits=dict(max_calls=1,max_seconds=10),
        delivery=dict(task_type='initial_scene_construction',source_inventory=inventory))
    journal=Journal(tmp_path/'binding',authority);journal.call('unit',Provider(),{})
    bad=copy.deepcopy(authority);bad['delivery']['task_type']='repository_independent_text_authoring'
    journal=Journal(tmp_path/'author',bad)
    with pytest.raises(ValueError,match='must not read'):journal.call('unit',Provider(),{})
    bad=copy.deepcopy(authority);bad['source_files']={}
    journal=Journal(tmp_path/'unfrozen',bad)
    with pytest.raises(ValueError,match='not frozen'):journal.call('unit',Provider(),{})


def test_two_readings_use_registered_frontend(tmp_path):
    request,raw=fixture();authority=dict(request=request,source_files={},policy={},garment_runtime={},
        campaign=dict(limits=dict(max_calls=12)))
    p,proposal,audit=entry.author(tmp_path,authority,lambda _:copy.deepcopy(raw),lambda _:copy.deepcopy(raw))
    assert p['workflow']==plan.WORKFLOW
    plan.validate_compilation(request,p,proposal,audit,{})
    assert (tmp_path/'authoring/terminal_manifest.json').is_file()


def test_native_entry_dispatches_registered_workflow_without_legacy_assets(tmp_path,monkeypatch):
    """Isolated dispatch unit test; simulated executor explicitly returns STOPPED."""
    request,raw=fixture();p,_=plan.normalize(request,raw)
    authority=dict(request=request,source_files={},policy={},garment_runtime={},
        campaign=dict(execution_budget={},limits=dict(max_calls=12)))
    class Budget:
        def __init__(self,*args):pass
        def summary(self):return dict(totals=dict(tokens=0))
    class Provider:
        def summary(self):return dict(totals=dict(tokens=0))
    monkeypatch.setattr(entry,'authorize',lambda *a,**kw:authority)
    monkeypatch.setattr(entry,'ExecutionBudget',Budget)
    monkeypatch.setattr(entry,'provider',lambda *a,**kw:Provider())
    monkeypatch.setattr(entry,'author',lambda *a:(p,{},{}))
    def execute(*a):
        assert a[2]==p
        return dict(status='STOPPED',reason='synthetic dispatch unit test, no native simulation')
    monkeypatch.setattr(runtime,'execute',execute)
    def forbidden(*args):raise AssertionError('legacy assembled-shell path must not run')
    monkeypatch.setattr(entry.runtime,'select_profile',forbidden)
    assert entry.run(tmp_path,Path('unused'),Path('unused'),Path('unused'),garment_runtime=Path('unused'))==1


def test_failed_subprocess_is_recorded_not_accepted(tmp_path):
    with pytest.raises(ValueError,match='failed'):
        runtime.command([sys.executable,'-c','raise SystemExit(7)'],tmp_path,tmp_path/'failed.log',10)
    import json
    receipt=json.loads((tmp_path/'failed.log.receipt.json').read_text())
    assert receipt['returncode']==7 and not receipt['timed_out']


def production_metadata(tmp_path,style='tshirt'):
    """Synthetic receipt-only fixture; no geometry/physical-success claim."""
    request,raw=fixture(style);p,_=plan.normalize(request,raw)
    binding=dict(parameters=runtime.binding_parameters(p));out=tmp_path/'production'
    req=immutable_json(tmp_path/'request.json',dict(synthetic_receipt_test=True))
    from clothbenchagent.garment_library import CATALOG
    design={};values=dict(CATALOG[style]);values.update(binding['parameters']['design_overrides'])
    for path,value in values.items():
        leaf=design
        for key in path.split('.'):leaf=leaf.setdefault(key,{})
        leaf['v']=value
    files={
        'mesh/stage.obj':dict(synthetic=True),'mesh/panel_mesh.json':dict(synthetic=True),
        'mesh/receipt.json':dict(inputs={},target_spacing_m=.01,constraints=1),
        'body_measurements.yaml':dict(synthetic=True),
        'body_profile_receipt.json':dict(profile=plan.BODY_PROFILE,body_sha256=plan.BODY_SHA,
            measurements=dict(height=1),provenance=dict(height='synthetic test')),
        'patterns/'+style+'/pattern.json':dict(synthetic=True),
        'patterns/'+style+'/resolved_design.json':design,
        'patterns/receipt.json':dict(sources={},results=[dict(style=style)]), 'initial_placement.json':dict(synthetic=True)}
    for name,value in files.items():immutable_json(out/name,value)
    receipt=dict(request_sha256=file_digest(req),parameters=binding['parameters'],newly_generated=True,
        reused_garment=False,source_garment_assets=[],artifacts={name:file_digest(out/name) for name in files})
    immutable_json(out/'production_receipt.json',receipt)
    return out,req,binding,receipt


@pytest.mark.parametrize('style',['tshirt','hooded_shirt'])
def test_production_requires_complete_unchanged_inventory(tmp_path,style):
    out,request,binding,receipt=production_metadata(tmp_path,style)
    assert runtime.verify_production(out,request,binding)==receipt
    (out/'mesh/stage.obj').write_text('tampered synthetic artifact')
    with pytest.raises(ValueError,match='artifact changed'):runtime.verify_production(out,request,binding)


def test_production_empty_inventory_cannot_pass(tmp_path):
    import json
    out,request,binding,receipt=production_metadata(tmp_path);receipt['artifacts']={}
    (out/'production_receipt.json').write_text(json.dumps(receipt))
    with pytest.raises(ValueError,match='incomplete'):runtime.verify_production(out,request,binding)


def test_production_changed_resolution_cannot_pass_even_with_new_hash(tmp_path):
    import json
    out,request,binding,receipt=production_metadata(tmp_path)
    (out/'mesh/receipt.json').write_text(json.dumps(dict(inputs={},target_spacing_m=.02,constraints=1)))
    receipt['artifacts']['mesh/receipt.json']=file_digest(out/'mesh/receipt.json')
    (out/'production_receipt.json').write_text(json.dumps(receipt))
    with pytest.raises(ValueError,match='resolution'):runtime.verify_production(out,request,binding)


def test_old_garment_claim_never_passes_fresh_gate(tmp_path):
    import json
    out,request,binding,receipt=production_metadata(tmp_path);receipt['reused_garment']=True
    (out/'production_receipt.json').write_text(json.dumps(receipt))
    with pytest.raises(ValueError,match='fresh production'):runtime.verify_production(out,request,binding)


def test_hood_requires_v2_parameters_sources_and_80_frames():
    request,raw=fixture('hooded_shirt');p,sources=natural_workflows.normalize(request,raw,True)
    assert p['motion_frames']==80 and p['hood_length_factor']==1.15
    assert set(sources)==plan.fields_for('hooded_shirt')
    binding=runtime.binding_parameters(p)
    assert binding['garment_style']=='hooded_shirt'
    assert binding['design_overrides']['collar.component.hood_depth']==1.30
    bad=copy.deepcopy(raw);bad['schema_version']='sewn-garment-plan-v1'
    with pytest.raises(ValueError,match='v2'):plan.normalize(request,bad)
    for field in plan.STYLE_FIELDS['hooded_shirt']:
        bad=copy.deepcopy(raw);del bad[field]
        with pytest.raises(ValueError):plan.normalize(request,bad)
        bad=copy.deepcopy(raw);del bad['sources'][field]
        with pytest.raises(ValueError):plan.normalize(request,bad)
        bad=copy.deepcopy(raw);bad[field]=.5
        with pytest.raises(ValueError):plan.normalize(request,bad)
    raw['style']='tshirt'
    with pytest.raises(ValueError):plan.normalize(request,raw)


def test_stability_wait_is_disclosed_bound_and_preserves_requested_window():
    request,raw=fixture('hooded_shirt');p,_=plan.normalize(request,raw)
    declared=plan.static_acceptance(p)
    assert declared['validation_steps']*declared['dt']==p['static_seconds']
    assert (declared['maximum_steps']-declared['validation_steps'])*declared['dt']==10.
    assert plan.contract(request)['static_acceptance_defaults']['policy']=='bounded-v1'
    assert runtime.binding_parameters(p)['static_acceptance_policy']==declared
    assert plan.compile_plan(request,p,{})['static_acceptance_policy']==declared


def test_motion_accuracy_is_disclosed_bound_and_checked_against_execution():
    from clothbenchagent.garment_dynamics import motion_accuracy_policy,motion_accuracy_limit
    request,raw=fixture('hooded_shirt');p,_=plan.normalize(request,raw)
    declared=motion_accuracy_policy();params=runtime.binding_parameters(p)
    assert plan.contract(request)['motion_accuracy_defaults']==declared
    assert plan.compile_plan(request,p,{})['motion_accuracy_policy']==declared
    assert params['motion_accuracy_policy']==declared
    motion=dict(motion_accuracy_policy=declared,body_median_edge_m=.0097,
        body_max_error_m=motion_accuracy_limit(.0097,declared),body_relative_l2_error=.01)
    dynamics=dict(stability_window=params['static_acceptance_policy'],motion=motion)
    runtime.validate_native_acceptance_policies(dynamics,params)
    for field in ('stability_window','motion_accuracy_policy','body_max_error_m'):
        bad=copy.deepcopy(dynamics)
        if field=='stability_window':bad[field]=None
        elif field=='motion_accuracy_policy':bad['motion'][field]=motion_accuracy_policy('strict-v1')
        else:bad['motion'][field]=.006
        with pytest.raises(ValueError):runtime.validate_native_acceptance_policies(bad,params)


@pytest.mark.parametrize('defect',['wrong_style','missing_hood','changed_hood_depth'])
def test_hood_cannot_be_silently_substituted(tmp_path,defect):
    import json
    out,request,binding,receipt=production_metadata(tmp_path,'hooded_shirt')
    name='patterns/receipt.json' if defect=='wrong_style' else 'patterns/hooded_shirt/resolved_design.json'
    data=json.loads((out/name).read_text())
    if defect=='wrong_style':data['results'][0]['style']='tshirt'
    elif defect=='missing_hood':data['collar']['component']['style']['v']=None
    else:data['collar']['component']['hood_depth']['v']=1.
    (out/name).write_text(json.dumps(data));receipt['artifacts'][name]=file_digest(out/name)
    (out/'production_receipt.json').write_text(json.dumps(receipt))
    with pytest.raises(ValueError,match='differs'):runtime.verify_production(out,request,binding)
