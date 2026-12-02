"""Synthetic parser/dispatch tests; not evidence of model or simulation success."""
import copy
import json
from pathlib import Path

import pytest

from clothbenchagent import garment_public_entry as public
from clothbenchagent import natural_workflows as workflows
from clothbenchagent import sewn_catalog_plan as catalog
from clothbenchagent import sewn_garment_plan as legacy
from clothbenchagent import sewn_garment_runtime as runtime
from tests.test_scene_package_pipeline import tmp_path


def fixture():
    text=('生成一套短袖和齐踝直筒裤，10毫米纸样网格，静置连续稳定5秒后跳伦巴舞80步，'
          '每步0.04秒，向下重力9.81米每二次方秒，初速度为零。场景只有这两件衣服和人体。'
          '静置接缝最多2毫米，动作最多3毫米。')
    request=dict(original_text=text,request_id='synthetic-contract-test')
    raw=dict(schema_version=public.SCHEMA,length_unit='mm',time_unit='s',
        items=[dict(style='tshirt',variant='short_sleeve',overrides={},sources=dict(style='短袖',variant='短袖')),
               dict(style='straight_pants',variant='ankle',overrides={},sources=dict(style='直筒裤',variant='齐踝直筒裤'))],
        nominal_spacing=10,static_seconds=5,motion_sequence='dance_v1',motion_frames=80,dt=.04,
        gravity=[0,-9.81,0],initial_velocity=[0,0,0],closed_world=True,seam_quality='dynamic-3mm-v1',
        sources=dict(items='一套短袖和齐踝直筒裤',nominal_spacing='10毫米纸样网格',static_seconds='静置连续稳定5秒',
            motion_sequence='伦巴舞',motion_frames='80步',dt='每步0.04秒',gravity='向下重力9.81米每二次方秒',
            initial_velocity='初速度为零',closed_world='场景只有这两件衣服和人体',
            seam_quality='静置接缝最多2毫米，动作最多3毫米'),unresolved=[])
    return request,raw


def test_component_routing_needs_no_implementation_names():
    request,raw=fixture();original=copy.deepcopy(request)
    contract=workflows.contract(request,True,True)
    disclosed=json.dumps(contract['alternative_registered_workflows'],ensure_ascii=False).lower()
    assert all(name not in disclosed for name in ('garmentcode','cipc','wm2'))
    plan,sources=workflows.normalize(request,raw,True,True)
    assert request==original
    assert plan['workflow']==legacy.WORKFLOW and catalog.is_catalog(plan)
    assert plan['component_selection']['body']=='default_adult_v1'
    assert plan['body_profile']==catalog.NO_HAIR_BODY
    assert plan['motion_sequence']=='Rumba_Dancing'
    for key in public.DEFAULTS:
        assert sources[key]['origin']=='framework_default' and 'quote' not in sources[key]
    assert sources['motion_sequence']['quote']=='伦巴舞'
    proposal=workflows.compile_plan(request,plan,{})
    assert len(proposal['checks'])==17
    assert proposal['motion_accuracy_policy']['maximum_error_m']==.005
    audit=workflows.independent_audit(request,proposal,'unit test')
    legacy.validate_compilation(request,plan,proposal,audit,{})


def test_public_entry_keeps_all_existing_native_parameters():
    request,raw=fixture();plan,_=public.normalize(request,raw)
    old=copy.deepcopy(raw);old.update(schema_version=catalog.SCHEMA,**public.DEFAULTS)
    old.update(body_profile=catalog.NO_HAIR_BODY,motion_sequence='Rumba_Dancing')
    old['sources'].update({k:request['original_text'] for k in public.DEFAULTS})
    previous,_=catalog.normalize(request,old)
    assert runtime.binding_parameters(plan)==runtime.binding_parameters(previous)


@pytest.mark.parametrize('field,value',[
    ('body_profile','child_body'),('body_profile',None),('allow_registered_defaults',False),
    ('allow_native_body_motion',False),('fresh_paper_only',False),('motion_sequence','walk'),
    ('motion_frames',81),('nominal_spacing',5),('closed_world',False),('dt',.01),
    ('unresolved',['explicit request for a different body'])])
def test_explicit_constraints_are_not_overridden(field,value):
    request,raw=fixture();raw[field]=value
    if field in public.DEFAULTS:raw['sources'][field]=request['original_text']
    with pytest.raises((ValueError,TypeError)):public.normalize(request,raw)


def test_default_sources_cannot_be_disguised_as_user_quotes():
    request,raw=fixture();raw['sources']['body_profile']='短袖'
    with pytest.raises(ValueError):public.normalize(request,raw)
    request,raw=fixture();raw['body_profile']=public.DEFAULT_BODY
    with pytest.raises(ValueError):public.normalize(request,raw)
    raw['sources']['body_profile']='not in original text'
    with pytest.raises(ValueError):public.normalize(request,raw)


@pytest.mark.parametrize('field',sorted(public.REQUIRED))
def test_no_missing_physical_condition_is_silently_defaulted(field):
    request,raw=fixture();del raw[field]
    with pytest.raises(ValueError):public.normalize(request,raw)


def test_public_schema_cannot_bypass_unconfigured_component():
    request,raw=fixture()
    for enabled,defaults in ((False,False),(True,False),(False,True)):
        with pytest.raises(ValueError,match='not configured'):
            workflows.normalize(request,raw,enabled,defaults)


def test_new_installation_has_no_assembled_garment_fallback(monkeypatch):
    request,_=fixture();contract=workflows.contract(request,True,True)
    assert not set(contract['capabilities'])&{'tshirt','skirt','hoodie'}
    for shape in ('tshirt','skirt','hoodie'):
        monkeypatch.setattr(workflows.shell,'normalize',lambda *args:({'groups':[{'shape':shape}]},{}))
        with pytest.raises(ValueError,match='not an assembled-shell fallback'):
            workflows.normalize(request,{},True,True)
    monkeypatch.setattr(workflows.shell,'normalize',lambda *args:({'groups':[{'shape':'rectangle'}]},{}))
    assert workflows.normalize(request,{},True,True)[0]['groups'][0]['shape']=='rectangle'


def test_new_campaign_prompts_hide_internal_names():
    from tools.run_catalog_nl_campaign import CASES,text_for
    for _,upper,lower in CASES:
        text=text_for(upper,lower)
        assert upper in text and lower in text and '伦巴舞' in text
        assert all(x not in text.lower() for x in ('garmentcode','cipc','wm2','rumba_dancing','.obj'))


def test_installed_configuration_is_independent_of_user_keywords(tmp_path,monkeypatch):
    from tools.run_natural_scene import installed_garment_runtime,cli_dependencies
    from clothbenchagent import cipc_solver_policy
    monkeypatch.setattr(cipc_solver_policy,'runtime_installation',lambda:dict(
        repository=str(tmp_path/'official_source'),build=str(tmp_path/'official_build')))
    assert installed_garment_runtime(tmp_path) is None
    cfg=tmp_path/'config/local/garment_runtime.json';cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps(dict(native_repository=str(tmp_path/'solver'),native_build=str(tmp_path/'build'))))
    assert installed_garment_runtime(tmp_path)==cfg
    assert cli_dependencies(None,None,cfg)==(tmp_path/'official_source',tmp_path/'official_build')
    assert cli_dependencies(str(tmp_path/'explicit'),None,cfg)[0]==tmp_path/'explicit'
    alias=tmp_path/'alias';alias.symlink_to(tmp_path,target_is_directory=True)
    with pytest.raises(ValueError,match='redirected'):installed_garment_runtime(alias)


def test_historical_retry_does_not_regenerate_a_new_prompt(tmp_path,monkeypatch):
    from tests.test_catalog_campaign_retry import prior
    from tools import run_catalog_nl_campaign as campaign
    root=prior(tmp_path)
    monkeypatch.setattr(campaign,'text_for',lambda *args:'new template must not replace old evidence')
    assert campaign.retry_lineage(root,['short_skirt'])['previous_campaign']==str(root)


def test_installed_component_does_not_override_generic_backend_choice(tmp_path):
    cfg=dict(schema_version='paper-garment-runtime-v3',native_repository=str(tmp_path/'garment_solver'),
             native_build=str(tmp_path/'garment_build'))
    selected=(tmp_path/'generic_solver',tmp_path/'generic_build')
    assert runtime.dependency_locations(cfg,*selected)==(tmp_path/'garment_solver',tmp_path/'garment_build')
    with pytest.raises(ValueError,match='no implicit solver replacement'):
        runtime.validate_selected_backend(cfg,*selected)
    runtime.validate_selected_backend(cfg,tmp_path/'garment_solver',tmp_path/'garment_build')
    assert runtime.dependency_locations(dict(schema_version='paper-garment-runtime-v2'),*selected)==selected


def test_incompatible_garment_backend_stops_before_any_generation(tmp_path,monkeypatch):
    request,raw=fixture();plan,_=public.normalize(request,raw)
    proposal=workflows.compile_plan(request,plan,{})
    audit=workflows.independent_audit(request,proposal,'synthetic test')
    authority=dict(request=request,policy={},native_repository=str(tmp_path/'other_solver'),native_build=str(tmp_path/'other_build'),
        garment_runtime=dict(schema_version='paper-garment-runtime-v3',native_repository=str(tmp_path/'installed_solver'),
                             native_build=str(tmp_path/'installed_build')))
    with pytest.raises(ValueError,match='no implicit solver replacement'):
        runtime.execute(tmp_path/'never_created',authority,plan,proposal,audit,None)
    assert not (tmp_path/'never_created').exists()
