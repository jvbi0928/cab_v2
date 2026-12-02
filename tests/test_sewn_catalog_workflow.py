"""Protocol unit tests, not physical acceptance evidence."""
import copy
from pathlib import Path

import pytest

from clothbenchagent import sewn_catalog_plan as spec
from clothbenchagent import sewn_garment_plan as legacy
from clothbenchagent import sewn_garment_runtime as runtime
from clothbenchagent import natural_workflows


@pytest.fixture
def tmp_path(tmpdir):
    return Path(str(tmpdir))


def fixture():
    text='Synthetic unit-test quote; no actual model or simulated garment.'
    raw=dict(schema_version=spec.SCHEMA,length_unit='mm',time_unit='s',
        items=[dict(style=s,variant=v,overrides={},sources=dict(style=text,variant=text))
            for s,v in [('tshirt','short_sleeve'),('straight_pants','ankle')]],
        body_profile=spec.NO_HAIR_BODY,nominal_spacing=10,static_seconds=5,motion_sequence='Rumba_Dancing',
        motion_frames=80,dt=.04,gravity=[0,-9.81,0],initial_velocity=[0,0,0],allow_registered_defaults=True,
        allow_native_body_motion=True,fresh_paper_only=True,closed_world=True,seam_quality='dynamic-3mm-v1',
        sources={k:text for k in spec.FIELDS},unresolved=[])
    return dict(original_text=text,request_id='unit'),raw


def test_catalog_dispatch_and_proposal_coverage():
    req,raw=fixture();plan,sources=natural_workflows.normalize(req,raw,True)
    assert plan['style']=='outfit' and [i['id'] for i in plan['items']]==['top','bottom']
    assert plan['items'][1]['design_overrides']['pants.length']==.68
    assert plan['items'][0]['design_overrides']['sleeve.length']==.3
    proposal=natural_workflows.compile_plan(req,plan,{})
    audit=natural_workflows.independent_audit(req,proposal,'unit test')
    legacy.validate_compilation(req,plan,proposal,audit,{})
    assert len(proposal['checks'])==len(legacy.CHECKS)+3
    assert 'item.bottom' in sources
    assert proposal['initial_placement_policy']['schema_version']=='rigid-paper-initial-clearance-v8'
    assert proposal['seam_quality_policy']['name']=='dynamic-3mm-v1'
    proposal['checks'].pop()
    with pytest.raises(ValueError,match='coverage'):legacy.validate_compilation(req,plan,proposal,audit,{})
    with pytest.raises(ValueError,match='not configured'):natural_workflows.normalize(req,raw)


def test_item_order_does_not_change_independent_readings():
    req,raw=fixture();a=spec.normalize(req,raw)
    raw['items'].reverse()
    assert spec.normalize(req,raw)==a
    raw.update(length_unit='cm',nominal_spacing=1,time_unit='ms',dt=40,static_seconds=5000)
    assert spec.normalize(req,raw)==a


@pytest.mark.parametrize('style,variant',[(s,v) for s,rows in spec.PROFILES.items() for v in rows])
def test_all_registered_variants_have_source_anchors(style,variant):
    req,raw=fixture();item=raw['items'][0];item.update(style=style,variant=variant);raw['items']=[item]
    plan,_=spec.normalize(req,raw);params=runtime.binding_parameters(plan)
    assert params['garment_style']==style
    assert params['items'][0]['design_overrides']==spec.PROFILES[style][variant]
    if not Path('/home/gts/benchmark/projects/GarmentCode_reference/assets/garment_programs/tee.py').is_file() or not Path('/home/gts/benchmark/projects/Codim-IPC-main/Projects/FEMShell/5_garments.py').is_file():
        pytest.skip('optional local pinned GarmentCode/CIPC source checkouts are unavailable')
    inventory=runtime.binding_sources(Path('/home/gts/benchmark/projects/Codim-IPC-main'),
        dict(garmentcode_repository='/home/gts/benchmark/projects/GarmentCode_reference'),plan)
    for file_id,anchor in runtime.binding_evidence(plan).values():
        assert anchor in Path(inventory[file_id]['path']).read_text()


@pytest.mark.parametrize('field,value',[
    ('body_profile','unregistered'),('nominal_spacing',5),('motion_frames',True),('motion_frames',122),
    ('motion_sequence','generated_motion'),('dt',.02),('static_seconds',.21),('seam_quality','loose'),
    ('allow_native_body_motion',False),('allow_registered_defaults',False),('fresh_paper_only',False),
    ('closed_world',False),('gravity',[0,0,0]),('initial_velocity',[True,0,0]),
    ('items',[]),('unresolved',['unsupported absolute hem guarantee']),
])
def test_rejects_unsupported_and_weakened_intent(field,value):
    req,raw=fixture();raw[field]=value
    with pytest.raises((ValueError,TypeError)):spec.normalize(req,raw)


def test_override_sources_and_no_arbitrary_components():
    req,raw=fixture();item=raw['items'][0];item['overrides']['sleeve.length']=.9
    with pytest.raises(ValueError):spec.normalize(req,raw)
    item['sources']['overrides.sleeve.length']=req['original_text']
    plan,_=spec.normalize(req,raw)
    assert plan['items'][0]['design_overrides']['sleeve.length']==.9
    item['sources']['variant']='invented quote'
    with pytest.raises(ValueError,match='source'):spec.normalize(req,raw)
    req,raw=fixture();raw['items'][0]['overrides']['meta.upper']='Hacked'
    with pytest.raises(ValueError,match='override'):spec.normalize(req,raw)


def test_seam_policy_must_match_executed_policy():
    req,raw=fixture();plan,_=spec.normalize(req,raw);params=runtime.binding_parameters(plan)
    dynamics=dict(stability_window=params['static_acceptance_policy'],
        motion=dict(motion_accuracy_policy=params['motion_accuracy_policy']),seam_quality_policy={})
    # The lower-level validator needs the full motion manifest; test the exact
    # policy comparison with its unrelated manifest validator isolated.
    from unittest.mock import patch
    with patch('clothbenchagent.garment_dynamics.validate_motion_accuracy'):
        with pytest.raises(ValueError,match='seam quality'):runtime.validate_native_acceptance_policies(dynamics,params)
        dynamics['seam_quality_policy']=params['seam_quality_policy']
        runtime.validate_native_acceptance_policies(dynamics,params)


def test_explicit_external_output_base_confinement(tmp_path):
    from tools.run_natural_scene import authorize
    base=tmp_path/'volume';base.mkdir()
    with pytest.raises(ValueError):authorize(tmp_path/'elsewhere',None,None,None,output_base=base)
    with pytest.raises(ValueError):authorize(base,None,None,None,output_base=base)
    link=tmp_path/'link';link.symlink_to(base,target_is_directory=True)
    with pytest.raises(ValueError):authorize(base/'new',None,None,None,output_base=link)


def test_profiles_are_disclosed_as_candidates_not_certified_ranges():
    policy=spec.profile_disclosure()
    assert 'unvalidated' in policy['tested_scope']
    policy['recipes']['tshirt']['short_sleeve']['shirt.width']=99
    assert spec.PROFILES['tshirt']['short_sleeve']['shirt.width']==1.1


@pytest.mark.parametrize('body,sequence,steps,allowed',[
    (spec.NO_HAIR_BODY,'Rumba_Dancing',80,True),
    (spec.NO_HAIR_BODY,'Rumba_Dancing',81,False),
    (spec.NO_HAIR_BODY,'Kick',20,False),
    (legacy.BODY,'Kick',121,True),
    (legacy.BODY,'Rumba_Dancing',121,True),
    (legacy.BODY,'Kick',122,False),
])
def test_capability_is_body_and_sequence_specific(body,sequence,steps,allowed):
    req,raw=fixture();raw.update(body_profile=body,motion_sequence=sequence,motion_frames=steps)
    if allowed:
        assert spec.normalize(req,raw)[0]['motion_frames']==steps
    else:
        with pytest.raises(ValueError):spec.normalize(req,raw)
    assert spec.contract(req)['body_motion_capabilities']==spec.body_motion_capabilities()


def test_native_video_sequence_never_interpolates_missing_steps():
    from tools.make_garment_motion_video import sequence
    rows=[dict(phase='body_motion',motion_frame=dict(source_frame=i),step=200+i,time_s=8.+i*.04) for i in range(80)]
    assert sequence(rows)==list(range(200,280))
    for key in ('step','time_s'):
        bad=copy.deepcopy(rows);bad[20][key]+=1
        with pytest.raises(ValueError):sequence(bad)
    bad=copy.deepcopy(rows);bad[20]['motion_frame']['source_frame']=21
    with pytest.raises(ValueError):sequence(bad)
    with pytest.raises(ValueError):sequence(rows[:1])


def test_campaign_uses_plain_text_not_resolved_candidate_inputs():
    from tools.run_catalog_nl_campaign import CASES,text_for
    assert len(CASES)==6 and len({name for name,_,_ in CASES})==6
    for _,upper,lower in CASES:
        text=text_for(upper,lower)
        assert upper in text and lower in text and '10 毫米' in text and '80 个原生步' in text
        assert 'shirt.width' not in text and '.obj' not in text and '3 毫米' in text


def parent_fixture(tmp_path,schema):
    from clothbenchagent.contracts.scene_package import immutable_json,file_digest
    request=immutable_json(tmp_path/'request.json',dict(binding=dict(parameters=dict(items=[]))))
    stage=immutable_json(tmp_path/'production/mesh/stage.obj',dict(synthetic='not actual geometry'))
    receipt=immutable_json(tmp_path/'production/production_receipt.json',dict(schema_version=schema,
        request_sha256=file_digest(request),newly_generated=True,reused_garment=False,source_garment_assets=[],
        artifacts={'mesh/stage.obj':file_digest(stage)}))
    return dict(production_receipt=str(receipt),production_request=str(request),
        production_receipt_sha256=file_digest(receipt),production_request_sha256=file_digest(request),
        inputs={str(stage):file_digest(stage)})


@pytest.mark.parametrize('schema',['registered-paper-production-v1','registered-paper-production-v2'])
def test_parent_contract_versions_and_catalog_deep_validation(tmp_path,monkeypatch,schema):
    from clothbenchagent.garment_production_contract import validate_parent_production
    calls=[]
    monkeypatch.setattr('clothbenchagent.sewn_catalog_production.verify_production',lambda *args:calls.append(args))
    base=parent_fixture(tmp_path,schema);record,inputs=validate_parent_production(base)
    assert record['generated_in_parent_workflow'] is True and len(inputs)==3
    assert len(calls)==int(schema.endswith('v2'))
    Path(base['production_request']).write_text('{}')
    with pytest.raises(ValueError,match='changed'):validate_parent_production(base)


def test_unknown_production_version_rejected(tmp_path):
    from clothbenchagent.garment_production_contract import validate_parent_production
    with pytest.raises(ValueError,match='unbound'):validate_parent_production(parent_fixture(tmp_path,'invented-v99'))


def test_v2_deep_validation_failure_not_ignored(tmp_path,monkeypatch):
    from clothbenchagent.garment_production_contract import validate_parent_production
    def reject(*args):raise ValueError('synthetic missing composition evidence')
    monkeypatch.setattr('clothbenchagent.sewn_catalog_production.verify_production',reject)
    with pytest.raises(ValueError,match='composition'):
        validate_parent_production(parent_fixture(tmp_path,'registered-paper-production-v2'))
