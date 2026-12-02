"""Type feedback must identify a correction, never choose physical values."""
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench,invoke
from tests.test_workspace_investigation import parameter_workspace,candidate
from clothbenchagent.workspace_decisions import validate_values,parameter_schema
from clothbenchagent.workspace_tool_contract import help_for


@pytest.mark.parametrize('name,value,code',[
    ('strain_limit',[1.01,0],'INVALID_NUMERIC_TYPE'),('kappa_s',1000,'INVALID_SHAPE'),
    ('kappa_s',[1000],'INVALID_SHAPE'),('kappa_s',[1000,True],'INVALID_NUMERIC_TYPE'),
    ('thickness',True,'INVALID_NUMERIC_TYPE'),('youngs_modulus',float('nan'),'INVALID_NUMERIC_TYPE'),
    ('density',0,'OUT_OF_BOUNDS'),('poisson_ratio',.5,'OUT_OF_BOUNDS'),('kappa_s',[1e6,0],'OUT_OF_BOUNDS')])
def test_field_specific_errors_preserve_envelopes(name,value,code):
    with pytest.raises(ValueError) as error:validate_values({name:value},complete=False)
    assert error.value.tool_help['field']=='parameters.'+name
    assert error.value.tool_help['code']==code
    assert error.value.tool_help['expected']==parameter_schema()['properties'][name]


def test_help_and_validator_share_parameter_shapes_without_default_answers(tmp_path):
    doc=help_for(bench(tmp_path),'commit_parameters')['parameters']
    assert doc==parameter_schema()
    assert doc['properties']['strain_limit']['type']=='number'
    assert doc['properties']['kappa_s']['minItems']==doc['properties']['kappa_s']['maxItems']==2
    assert all('default' not in field for field in doc['properties'].values())
    validate_values(dict(strain_limit=1.01,kappa_s=[1000,0]),complete=False)


def test_parameter_help_covers_full_envelope_and_structured_references(tmp_path):
    from clothbenchagent.workspace_decisions import parameter_document_fields,PARAMETERS
    from clothbenchagent.parameter_transfer import FACTORS
    w=parameter_workspace(tmp_path)
    w.authority['parameter_contract']['transfer_review_required']=True
    w.authority['adapter_target']={'synthetic':True}
    help=help_for(w,'commit_parameters');doc=help['document']
    assert set(doc['required'])==parameter_document_fields(w.authority['parameter_contract'])
    refs=doc['properties']['sources']
    assert refs['type']=='object' and set(refs['required'])==set(PARAMETERS)
    assert refs['properties']['density']['items']['required']==['path','sha256','start','end','quote']
    applicability=doc['properties']['applicability']
    assert applicability['type']=='object'
    assert set(applicability['properties']['comparison']['required'])==set(FACTORS)
    assert 'No source/runtime directory is installed' in help['document_source']
    assert '82100' not in str(doc)


def test_adapter_mapping_and_short_help_do_not_require_missing_runtime_document(tmp_path):
    from clothbenchagent.contracts.scene_package import immutable_json
    w=parameter_workspace(tmp_path);w.authority['adapter_target']={'synthetic':True}
    immutable_json(w.root/'source/task/requirements.json',dict(steps=100))
    mapping=help_for(w,'record_decision')['document']['properties']['mapping']['properties']
    assert set(mapping['assets']['items']['required'])=={'asset','loader','coordinates','constraints'}
    short=help_for(w,'plan_short_run')['document']['properties']
    assert short['axis']['enum']==['integration_steps'] and short['count']==dict(type='integer',minimum=2,maximum=100)


def test_dispatch_returns_parameter_field_without_recording_invalid_choice(tmp_path):
    w=parameter_workspace(tmp_path);doc=candidate(w);doc['parameters']['strain_limit']=[1.01,0]
    result,error=invoke(w,'bad-param',op='commit_parameters',document=doc)
    assert not result['success'] and error['help']['field']=='document.parameters.strain_limit'
    assert not list((w.owner/'engineering').glob('choice_*.json'))


@pytest.mark.parametrize('query,offset,field',[(['word'],0,'query'),('',0,'query'),('x'*257,0,'query'),('word',True,'offset'),('word',-1,'offset')])
def test_search_type_is_checked_before_accessing_missing_path(tmp_path,query,offset,field):
    w=bench(tmp_path)
    result,error=invoke(w,'bad-query',op='search',path='source/missing',query=query,offset=offset)
    assert not result['success'] and error['help']['field']==field
    assert not w.jobs()
