"""Executable interface coordination; synthetic fixtures, not native success."""
import copy
import json

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import invoke
from clothbenchagent.agent_workspace import create
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.workspace_proposal_contract import document_schema,validate_value,VALIDATOR
from clothbenchagent.workspace_tool_contract import DOCUMENT_OPS,FIELDS,argument_schema,help_for,validate
from clothbenchagent.workflow_state import state


@pytest.mark.parametrize('operation',sorted(DOCUMENT_OPS))
def test_every_submission_exposes_the_actual_executable_structure(tmp_path,operation):
    from tests.test_parameter_transfer import workspace
    w,_=workspace(tmp_path,mainline=True)
    schema=help_for(w,operation)['document']
    assert schema==document_schema(w,operation)
    VALIDATOR.check_schema(schema)
    assert schema['additionalProperties'] is False
    if operation in ('workflow_plan','workflow_return'):
        assert help_for(w,operation)['inline_document']==document_schema(w,operation,inline=True)


def test_outer_argument_types_and_presence_share_public_contract(tmp_path):
    w=create(tmp_path/'w','Synthetic interface inventory')
    for operation in FIELDS:
        help=help_for(w,operation);schema=argument_schema(operation)
        VALIDATOR.check_schema(schema)
        assert help['argument_schema']==schema
        assert help['arguments']=={k:v for k,v in schema['properties'].items() if k!='op'}
    validate(dict(op='workflow_plan',document=dict(role='component',purpose='Inspect initial units')))
    with pytest.raises(ValueError):
        validate_value(dict(op='workflow_plan',path='work/p.json',document={}),argument_schema('workflow_plan'),'workflow_plan')


def test_json_page_limit_is_one_contract_for_help_dispatch_and_reader(tmp_path):
    from clothbenchagent.workspace_json import MAX_COUNT,read
    w=create(tmp_path/'w','Synthetic JSON contract, no solver')
    (w.work/'array.json').write_text(json.dumps(list(range(MAX_COUNT+1))))
    help=help_for(w,'json_read')
    assert help['limits']['count_max']==help['arguments']['count']['maximum']==MAX_COUNT
    result,error=invoke(w,'too_many',op='json_read',path='work/array.json',count=MAX_COUNT+1)
    assert not result['success'] and error['help']['field']=='arguments.count'
    assert error['help']['attempted_operation_executed'] is False
    with pytest.raises(ValueError):read(w,'work/array.json',count=MAX_COUNT+1)
    result,page=invoke(w,'corrected',op='json_read',path='work/array.json',count=MAX_COUNT)
    assert result['success'] and len(page['entries'])==MAX_COUNT and page['next_offset']==MAX_COUNT
    assert not w.jobs()


def test_mapping_path_feedback_does_not_treat_hash_annotation_as_filename(tmp_path):
    from clothbenchagent.workspace_admission import mapping_record
    from clothbenchagent.contracts.tool_feedback import ToolContractError
    w=create(tmp_path/'w','Synthetic mapping path fixture')
    (w.work/'mesh.obj').write_text('v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n')
    row=dict(time_and_phases='One clock',assets=[dict(asset='work/mesh.obj (sha256 annotation)',
        loader='Fixture loader',coordinates='Identity',constraints='None')])
    with pytest.raises(ToolContractError) as captured:mapping_record(w,row)
    assert captured.value.tool_help['field']=='document.mapping.assets[0].asset'
    assert captured.value.tool_help['attempted_operation_executed'] is False
    row['assets'][0]['asset']='work/mesh.obj'
    assert mapping_record(w,row)['assets'][0]['sha256']==file_digest(w.work/'mesh.obj')
    assert not w.jobs()


@pytest.mark.parametrize('arguments,field',[
    (dict(op='exec',argv=['python3','driver.py'],seconds='10'),'arguments.seconds'),
    (dict(op='checks',job='job_0001',retry='true'),'arguments.retry'),
    (dict(op='await_job',job=['job_0001']),'arguments.job'),
    (dict(op='native_exec',argv=['python3','driver.py'],assets=['work/a.obj'],objects=[]),'arguments.objects'),
])
def test_invalid_outer_types_have_same_feedback_in_wait_and_normal_dispatch(tmp_path,arguments,field):
    w=create(tmp_path/'w','Synthetic no-execution check',mainline=True);before=state(w)
    result,error=invoke(w,'bad',**arguments)
    assert not result['success']
    assert error['help']['field']==field
    assert error['help']['code']=='INVALID_TOOL_ARGUMENT_STRUCTURE'
    assert error['help']['failure_scope']=='interface_input'
    assert error['help']['attempted_operation_executed'] is False
    assert 'argument_schema' in error['help']['next_action']
    assert state(w)==before and not w.jobs()
    assert w.dispatch('bad',arguments)==result


def test_workflow_file_and_inline_forms_keep_their_distinct_documented_defaults(tmp_path):
    w=create(tmp_path/'w','Synthetic workflow bookkeeping',mainline=True);before=state(w)
    row=dict(role='component',purpose='Inspect initial units')
    (w.work/'p.json').write_text(json.dumps(row))
    result,error=invoke(w,'incomplete-file',op='workflow_plan',path='work/p.json')
    assert not result['success'] and error['help']['failure_scope']=='interface_input'
    assert state(w)==before
    result,planned=invoke(w,'inline',op='workflow_plan',document=row)
    assert result['success'] and planned['active_intent']['operation_budget']==1
    planned=state(w)
    result,error=invoke(w,'bad-return',op='workflow_return',document=dict(outcome='No execution',next_action='Inspect source',evidence={}))
    assert not result['success'] and error['help']['field']=='document.evidence'
    assert state(w)==planned
    result,returned=invoke(w,'return',op='workflow_return',document=dict(outcome='No execution',next_action='Inspect source'))
    assert result['success'] and returned['active_intent'] is None
    assert 'No execution evidence' in state(w)['closed_intents'][-1]['evidence']
    assert not w.jobs()


@pytest.mark.parametrize('operation',['adapter_probe','adapter_exec'])
def test_nested_adapter_configuration_reports_multiple_fields_and_preserves_inputs(tmp_path,operation):
    from tests.test_repository_environment import workspace
    from tests.test_repository_adapter_protocol import probe
    from clothbenchagent.repository_adapter_protocol import validate_probe
    w=workspace(tmp_path,mainline=True);value=probe(w);before=state(w)
    saved={p.name:file_digest(p) for p in w.work.iterdir()}
    bad=copy.deepcopy(value);bad['task']['configuration'].update(gain='one',pins=['zero'])
    with pytest.raises(ValueError) as exc:validate_probe(w,bad,operation=operation)
    help=exc.value.tool_help
    assert help['operation']==operation and help['failure_scope']=='interface_input'
    assert help['configuration_contract']['path']=='work/config.json'
    assert help['configuration_contract']['sha256']==file_digest(w.work/'config.json')
    assert help['configuration_contract']['bundle_digest']==value['bundle_digest']
    assert help['configuration_contract']['complete']
    assert help['configuration_contract']['schema']==json.loads((w.work/'config.json').read_text())
    assert {e['field'] for e in help['errors']}=={'document.task.configuration.gain','document.task.configuration.pins[0]'}
    assert validate_probe(w,value,operation=operation)==value
    assert not w.jobs() and state(w)==before
    assert {p.name:file_digest(p) for p in w.work.iterdir()}==saved
    assert len([p for p in (w.owner/'adapter_candidates').iterdir() if p.is_dir()])==1


def test_bundle_correction_does_not_recreate_assets_or_certify_the_candidate(tmp_path):
    from tests.test_repository_environment import workspace
    from tests.test_repository_adapter_protocol import executable
    w=workspace(tmp_path,mainline=True);row=executable(w);before=state(w)
    saved={p.name:file_digest(p) for p in w.work.iterdir()}
    bad=copy.deepcopy(row);bad.update(passed=True);bad['execution']['protocol']='invented'
    result,error=invoke(w,'bad',op='adapter_submit',document=bad)
    assert not result['success'] and len(error['help']['errors'])==2
    assert not (w.owner/'adapter_candidates').exists()
    result,retained=invoke(w,'fixed',op='adapter_submit',document=row)
    assert result['success'] and retained['state']=='DRAFT'
    assert state(w)==before and not w.jobs()
    assert {p.name:file_digest(p) for p in w.work.iterdir()}==saved
    assert len(list((w.owner/'tools').iterdir()))==2  # The failed call is retained, not refunded.


def test_capability_dependencies_are_documented_identifiers_with_field_feedback(tmp_path):
    from tests.test_repository_environment import workspace
    from tests.test_repository_adapter_protocol import executable
    w=workspace(tmp_path,mainline=True);row=executable(w);before=state(w)
    row['capabilities'][0]['prerequisites']=['Human-readable explanation, not a capability id.']
    result,error=invoke(w,'bad-dependency',op='adapter_submit',document=row)
    assert not result['success']
    assert error['help']['field']=='document.capabilities[0].prerequisites[0]'
    assert error['help']['failure_scope']=='interface_input'
    assert error['help']['attempted_operation_executed'] is False
    schema=help_for(w,'adapter_submit')['document']
    dependency=schema['properties']['capabilities']['items']['properties']['prerequisites']['items']
    assert dependency['pattern']=='^[a-z][a-z0-9_.-]{0,99}$'
    row['capabilities'][0]['prerequisites']=['external_environment_capability']
    result,retained=invoke(w,'fixed-dependency',op='adapter_submit',document=row)
    assert result['success'] and retained['state']=='DRAFT'
    assert state(w)==before and not w.jobs()


@pytest.mark.parametrize('operation,document,field',[
    ('knowledge_use',dict(card_id='card',decision='adopted',parts=[],rationale='Useful',jobs=[]),'document.parts'),
    ('plan_parameter_probe',dict(baseline_job='job_0001',question='Inspect tolerance',parameters={},
        numerics={'tolerance':'small'},dt=None,coupling_reason='One control',expected_observation='Retained comparison',sources=[]),
        'document.numerics.tolerance'),
])
def test_remaining_metadata_tools_reject_shape_before_evidence_or_job_work(tmp_path,operation,document,field):
    w=create(tmp_path/'w','Synthetic no-execution check',mainline=True);before=state(w)
    result,error=invoke(w,'bad',op=operation,document=document)
    assert not result['success'] and error['help']['failure_scope']=='interface_input'
    assert field in {e['field'] for e in error['help']['errors']}
    assert state(w)==before and not w.jobs()
    assert not (w.owner/'knowledge_uses').exists()


def test_format_failure_does_not_retrieve_physics_repair_advice(tmp_path,monkeypatch):
    from tests.test_workspace_reference_feedback import workspace
    from clothbenchagent import workspace_knowledge
    w,_,_=workspace(tmp_path);before=state(w)
    def forbidden(*a,**k):raise AssertionError('format is not a physical symptom')
    monkeypatch.setattr(workspace_knowledge,'context',forbidden)
    for i,args in enumerate([
        dict(op='workflow_plan',document=dict(role='component',purpose=[])),
        dict(op='exec',argv=['python3'],seconds='10'),
        dict(op='workflow_plan',document={},path='work/unused.json'),
        dict(op='await_job'),
    ]):
        result,error=invoke(w,'format-%d'%i,**args)
        assert not result['success'] and len(result['contentItems'])==1
        assert error['help']['failure_scope']=='interface_input'
    assert state(w)==before and not w.jobs()
    assert not (w.owner/'knowledge_queries').exists()


def test_inherited_only_repository_notes_reach_decision_feedback(tmp_path):
    from tests.test_workspace_investigation import parameter_workspace
    from tests.test_repository_knowledge_transfer import note,child
    from tests.test_workspace_reference_feedback import advisory
    from clothbenchagent.workspace_reference_feedback import configured
    parent=parameter_workspace(tmp_path);note(parent)
    w=child(parent,tmp_path/'child')
    assert configured(w) and not (w.owner/'repository_notes').exists()
    result,_=invoke(w,'plan',op='workflow_plan',document=dict(role='component',purpose='Inspect source-linked units'))
    assert result['success'] and len(result['contentItems'])==2
    assert advisory(result)['engineering_reference_feedback']['matches']
    assert not w.jobs()


def test_large_schema_errors_are_bounded_without_echoing_geometry_or_full_schema():
    schema=dict(type='object',properties=dict(choice=dict(enum=['value_%d'%i for i in range(10000)])),additionalProperties=False)
    with pytest.raises(ValueError) as exc:
        validate_value({'choice':'missing','x'*20000:0},schema,'adapter_probe',root='document.task.configuration')
    help=exc.value.tool_help
    assert len(json.dumps(help,ensure_ascii=False).encode())<8192
    assert help['errors'][0]['expected']['truncated']
    assert len(help['errors'])==2 and help['errors'][1]['unexpected']['truncated']


def test_time_grant_rejection_supplies_actual_bound_and_never_launches(tmp_path):
    w=create(tmp_path/'w','Synthetic execution grant',limits={'max_job_seconds':17})
    result,error=invoke(w,'bad-time',op='exec',argv=['python3','nothing.py'],seconds=18)
    assert not result['success'] and not w.jobs()
    assert error['help']['expected']['maximum']==17
    assert error['help']['attempted_operation_executed'] is False
    assert error['help']['failure_scope']=='interface_input'
    for op in ('exec','native_exec','adapter_exec','adapter_probe','component_exec','analysis_exec'):
        assert help_for(w,op)['execution_time_contract']['per_job_maximum']==17
