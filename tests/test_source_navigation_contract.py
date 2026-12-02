"""Synthetic navigation tests; no model output or physical success is mocked in."""
import hashlib
import json
from pathlib import Path

import pytest

from clothbenchagent.codex_monitor import BoundedReader, initial_briefing
from tests.test_scene_package_pipeline import tmp_path


def snapshot_reader(tmp_path, source_name='module.py'):
    snapshot=tmp_path/'opaque_file_id'
    snapshot.write_text('raise RuntimeError("MUST NOT EXECUTE")\ndef actual_function():\n    pass\n')
    original='/unavailable_repository/'+source_name
    row=dict(view_path=str(snapshot),path=original,repository_relative=source_name,
        sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest())
    return BoundedReader({'source_view':{'files':{'code':row}}}, {'documentation_paths':[]}),snapshot


@pytest.mark.parametrize('alias', ['snapshot','original','relative'])
def test_extensionless_approved_python_snapshot_symbols(tmp_path,alias):
    reader,path=snapshot_reader(tmp_path)
    requested={'snapshot':str(path),'original':'/unavailable_repository/module.py','relative':'module.py'}[alias]
    result=reader.read_one(dict(kind='symbols',path=requested))
    assert result['symbols'][0]['name']=='actual_function'
    assert result['symbols'][0]['start_line']==2
    assert result['path']==str(path)
    assert result['sha256']==hashlib.sha256(path.read_bytes()).hexdigest()


def test_symbols_never_use_unapproved_alias_or_changed_snapshot(tmp_path):
    reader,path=snapshot_reader(tmp_path)
    with pytest.raises(ValueError,match='approved'):
        reader.read_one(dict(kind='symbols',path='/outside/pretend.py'))
    path.write_text('def changed(): pass\n')
    with pytest.raises(ValueError,match='changed'):
        reader.read_one(dict(kind='symbols',path='module.py'))


def test_non_python_provenance_remains_line_only(tmp_path):
    reader,path=snapshot_reader(tmp_path,'native.cpp')
    with pytest.raises(ValueError,match='Python'):
        reader.read_one(dict(kind='symbols',path=str(path)))


def test_newer_python_syntax_can_be_navigated_without_executing(tmp_path):
    from unittest.mock import patch
    reader,path=snapshot_reader(tmp_path)
    path.write_text('raise RuntimeError("MUST NOT EXECUTE")\n# def not_a_symbol\ns="class NotASymbol:"\n'
        'def actual():\n    if (x := 1):\n        return x\nclass Container:\n    pass\n')
    reader.files[str(path)]['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    with patch('clothbenchagent.codex_monitor.ast.parse',side_effect=SyntaxError('newer grammar')):
        result=reader.read_one(dict(kind='symbols',path='module.py'))
    assert result['navigation_parser']=='tokenize-fallback'
    assert [s['name'] for s in result['symbols']]==['actual','Container']
    assert result['symbols'][0]['window_end_line']==6
    assert 'does not validate syntax or scope' in result['notice']


@pytest.mark.parametrize('context',[
    {'response_schema':{'evidence':'quotes'},'registered_parameters':{'x':1},'normalized_plan':{'x':1}},
    {'proposal_contract':{'type':'construction'},'construction_policy':{'plan':{'stages':{}}},
     'capability_contract':{},'construction_view':{}},
    {'proposal_contract':{},'construction_policy':{'plan':{}},'mapping_contract':{'required':[]}},
    {},
])
def test_briefing_navigation_only_advertises_resolvable_context(context):
    context=dict(context,task_type='initial_scene_construction',skill_mode='off')
    reader=BoundedReader(context,{'documentation_paths':[]})
    brief=json.loads(initial_briefing(reader))
    for value in brief['authoring_inputs'].values():
        if value.startswith('/'):
            reader._context_value(value)
    if 'response_schema' in context:
        assert brief['authoring_inputs']['return_fields']=='/response_schema'
        assert 'generated_files_and_limits' not in brief['authoring_inputs']
    if context.get('construction_policy',{}).get('plan')=={}:
        assert 'owner_command_arguments' not in brief['authoring_inputs']
