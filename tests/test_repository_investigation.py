"""Synthetic enforcement fixtures, not autonomous model/native success tests."""
import copy
import json
from pathlib import Path

import pytest

from clothbenchagent.codex_monitor import BoundedReader, initial_briefing
from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.model_context import compact_context
from clothbenchagent.proposal_access import materialize_source_view
from clothbenchagent.repository_investigation import (catalogue_repository, investigation_context,
    revalidate_catalogue, retained_call_evidence, validate_proposal)
from tests.test_scene_package_pipeline import tmp_path
from tests.test_shared_proposal_budget import shared_fixture, synthetic_child


def fixture(root):
    repo=root/'native'; (repo/'src').mkdir(parents=True)
    (repo/'src/api.py').write_text('def load(path):\n    return path\n\ndef step(dt):\n    return dt\n')
    catalogue=catalogue_repository(repo,['src'])
    context=investigation_context(dict(original_text='Load one mesh and advance the physical state.'),catalogue)
    view,manifest=materialize_source_view(root/'inputs',context,catalogue['access'])
    reader=BoundedReader(compact_context(view),dict(documentation_paths=[]))
    reader._file_payload=lambda path: (root/'inputs'/Path(path).name).read_bytes()
    ref=dict(path='src/api.py',sha256=catalogue['scope']['entries']['src/api.py']['sha256'],
        start_line=1,end_line=2,quote='def load(path):\n    return path')
    proposal=dict(schema_version='repository-investigation-proposal-v1',
        facts=[dict(fact_id='loader',topic='assets',claim='A synthetic loader returns its input.',
            preconditions=['Synthetic fixture only'],source_refs=[ref],unknowns=['No mesh is loaded by this fixture'])],
        requirements=[dict(requirement_id='mesh',description='Load one mesh',fact_ids=['loader'],unresolved=['Actual loader needed'])],
        driver_plan=[dict(step_id='load',depends_on=[],description='Investigate actual loading',fact_ids=['loader'])],
        probes=[dict(probe_id='loaded_mesh',question='Does loading create vertices?',fact_ids=['loader'],
            independent_observation='Read actual solver state',expected_relation='Actual vertex count matches independent input',scope='One synthetic mesh')],
        gaps=[dict(kind='runtime_unverified',description='No native execution',requirement_ids=['mesh'])])
    return repo,catalogue,reader,proposal


def read_fixture(reader):
    reader.call({'requests':[dict(kind='file',path='src/api.py',start=1,count=2)]})
    return reader.source_read_receipt('synthetic-not-a-real-model-call')


def test_source_citations_never_promote_profile_or_accept_scene(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    result=validate_proposal(proposal,catalogue,read_fixture(reader))
    assert result['status']=='CITATIONS_VALIDATED_NOT_RUNTIME_VERIFIED'
    assert not result['profile_registered'] and not result['scene_accepted']
    assert not result['claim_semantics_verified'] and not result['task_coverage_independently_verified']
    assert result['native_runs']==0


def test_search_navigation_is_not_a_delivered_source_citation(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    hits=json.loads(reader.call({'requests':[dict(kind='search',path='',query='load',count=1)]}))[0]
    assert hits['matches'][0]['line']==1
    assert not reader.delivered_lines
    with pytest.raises(ValueError,match='not delivered'):
        validate_proposal(proposal,catalogue,reader.source_read_receipt('synthetic'))


@pytest.mark.parametrize('change',['unread_line','quote','hash','escape','fact','dependency','missing_requirement','duplicate','promote'])
def test_bad_proposals_fail_closed(tmp_path,change):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    reads=read_fixture(reader)
    ref=proposal['facts'][0]['source_refs'][0]
    if change=='unread_line': ref.update(start_line=4,end_line=5,quote='def step(dt):')
    elif change=='quote': ref['quote']='return a nonexistent value'
    elif change=='hash': ref['sha256']='0'*64
    elif change=='escape': ref['path']='../secret.py'
    elif change=='fact': proposal['requirements'][0]['fact_ids']=['made_up']
    elif change=='dependency': proposal['driver_plan'][0]['depends_on']=['load']
    elif change=='missing_requirement': proposal['requirements'][0].update(fact_ids=[],unresolved=[])
    elif change=='duplicate': proposal['facts'].append(copy.deepcopy(proposal['facts'][0]))
    else: proposal['runtime_verified']=True
    import jsonschema
    with pytest.raises((ValueError,jsonschema.ValidationError)):
        validate_proposal(proposal,catalogue,reads)


@pytest.mark.parametrize('change',['edit','addition','deletion'])
def test_source_scope_identity_rejects_changes(tmp_path,change):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    reads=read_fixture(reader)
    if change=='edit': (repo/'src/api.py').write_text('changed\n')
    elif change=='addition': (repo/'src/new.py').write_text('new_api=True\n')
    else: (repo/'src/api.py').unlink()
    with pytest.raises(ValueError): validate_proposal(proposal,catalogue,reads)


def test_scope_is_explicit_and_does_not_claim_whole_build_identity(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    (repo/'secrets.json').write_text('{"secret":"not-readable"}')
    (repo/'assets').mkdir(); (repo/'assets/large.obj').write_text('v 0 0 0\n')
    assert revalidate_catalogue(catalogue)['scope']==catalogue['scope']
    assert catalogue['scope']['identity_coverage']=='approved_text_only'
    assert catalogue['scope']['checkout_authorship']=='unclassified_may_include_external_modifications'
    assert list(catalogue['scope']['entries'])==['src/api.py']
    with pytest.raises(ValueError): catalogue_repository(repo,['../secrets.json'])
    with pytest.raises(ValueError): catalogue_repository(repo,['.git'])
    with pytest.raises(ValueError): retained_call_evidence(object(),{},proposal)


@pytest.mark.parametrize('kind',['file','directory'])
def test_symlinked_sources_are_rejected(tmp_path,kind):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    outside=tmp_path/'outside'; outside.mkdir()
    (outside/'secret.py').write_text('secret=1\n')
    (repo/'src/link').symlink_to(outside if kind=='directory' else outside/'secret.py')
    with pytest.raises(ValueError,match='symlink'): catalogue_repository(repo,['src'])


@pytest.mark.parametrize('limit',['files','file_bytes','total_bytes','binary'])
def test_oversized_or_binary_catalogue_does_not_silently_truncate(tmp_path,limit):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    (repo/'src/other.py').write_text('second_source=2\n')
    kwargs={}
    if limit=='files': kwargs['max_files']=1
    elif limit=='file_bytes': kwargs['max_file_bytes']=5
    elif limit=='total_bytes': kwargs.update(max_file_bytes=60,max_total_bytes=60)
    else: (repo/'src/other.py').write_bytes(b'\x00\x01')
    with pytest.raises(ValueError): catalogue_repository(repo,['src'],**kwargs)


def test_owner_exclusions_are_bound_and_reported(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    (repo/'src/prewritten_target.py').write_text('ANSWER="not delivered"\n')
    scoped=catalogue_repository(repo,['src'],['src/prewritten_target.py'])
    assert list(scoped['scope']['entries'])==['src/api.py']
    assert scoped['enumeration']['skipped']['owner_excluded']==1
    assert scoped['scope']['scope_digest']!=catalogue['scope']['scope_digest']


def test_native_json_and_ini_configs_are_supported_without_importing_them(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    (repo/'src/scene.json').write_text('{"gravity":[0,-9.81,0]}')
    (repo/'src/runtime.ini').write_text('[runtime]\nsteps=100\n')
    (repo/'src/auth.json').write_text('{"token":"never deliver"}')
    scoped=catalogue_repository(repo,['src'])
    assert set(scoped['scope']['entries'])=={'src/api.py','src/scene.json','src/runtime.ini'}
    assert scoped['enumeration']['skipped']['sensitive_name']==1


def test_investigation_has_no_preselected_source_or_mapping(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    brief=json.loads(initial_briefing(reader))
    assert brief['delivery_profile']=='repository-investigation-progressive-v1'
    assert not brief['files'] and not reader.delivered_lines
    assert 'registered_parameters' not in brief['context'] and 'adapter' not in brief['context']
    assert '/source_view' in brief['deferred_context_pointers']


def test_catalogue_is_paged_search_is_literal_and_scope_bounded(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    path=next(iter(reader.files))
    reader.files['/inputs/second']=dict(reader.files[path],path='/inputs/second',repository_relative='elsewhere/other.py')
    original=reader._file_payload
    reader._file_payload=lambda p: original(path)
    first=json.loads(reader.call({'requests':[dict(kind='catalog',path='',count=1)]}))[0]
    assert len(first['files'])==1 and first['next_start']==1 and first['total_files']==2
    matches=json.loads(reader.call({'requests':[dict(kind='search',path='src/',query='return',count=1)]}))[0]
    assert matches['matches'][0]['line']==2 and matches['next_start']==1
    more=json.loads(reader.call({'requests':[dict(kind='search',path='src/',query='return',start=1,count=1)]}))[0]
    assert more['matches'][0]['line']==5 and more['next_start'] is None
    nohit=json.loads(reader.call({'requests':[dict(kind='search',path='',query='.*')]}))[0]
    assert nohit['matches']==[] and nohit['search_complete']
    denied=json.loads(reader.call({'requests':[dict(kind='file',path='/etc/passwd')]}))[0]
    assert denied['delivery_status']=='unavailable'
    assert reader.calls==5 and reader.bytes>0


def test_search_rechecks_snapshot_hash(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    reader._file_payload=lambda p: b'changed'
    result=json.loads(reader.call({'requests':[dict(kind='search',path='',query='changed')]}))[0]
    assert result['delivery_status']=='unavailable' and 'changed' in result['error']


def test_search_accepts_snapshot_and_original_aliases_not_false_empty_results(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    snapshot=next(iter(reader.files))
    for path in (snapshot,str(repo/'src/api.py'),'src/api.py'):
        rows=json.loads(reader.call({'requests':[dict(kind='search',path=path,query='load')]}))
        assert rows[0]['scanned_files']==1 and rows[0]['matches'][0]['line']==1
    row=json.loads(reader.call({'requests':[dict(kind='search',path='/unknown/source',query='load')]}))[0]
    assert row['delivery_status']=='unavailable' and 'no approved file' in row['error']


def test_bulk_manifests_use_catalog_but_exact_entry_remains_accessible(tmp_path):
    repo,catalogue,reader,proposal=fixture(tmp_path)
    for pointer in ('/source_inventory','/source_view','/source_view/files'):
        row=json.loads(reader.call({'requests':[dict(kind='context',path=pointer)]}))[0]
        assert row['delivery_status']=='use_paged_catalog' and 'value' not in row
    key=next(iter(catalogue['source_inventory']))
    row=json.loads(reader.call({'requests':[dict(kind='context',path='/source_inventory/'+key)]}))[0]
    assert row['value']==catalogue['source_inventory'][key]


def test_investigation_and_construction_share_unchanged_budget(tmp_path,monkeypatch):
    owner,_=shared_fixture(tmp_path,'repository_investigation')
    seen=synthetic_child(monkeypatch,owner)
    context=dict(task_type='repository_interface_investigation',owner_task_identity='synthetic-test-task',skill_mode='off',
        agent_call_timeout_seconds=3)
    owner.invoke(context,'source_investigation')
    other,_=shared_fixture(tmp_path,'construction',owner.spec['campaign'])
    synthetic_child(monkeypatch,other)
    other.invoke(dict(context,task_type='initial_scene_construction'),'construct')
    assert other.summary()['totals']['calls']==2 and other.summary()['totals']['tokens']==6
    with pytest.raises(ValueError,match='wrong shared budget stage'):
        owner.invoke(dict(context,task_type='diagnostic_scene_repair'),'disguised_repair')
    assert len(seen)==1


def test_old_natural_entrypoint_does_not_claim_new_autonomy():
    from tools.run_natural_scene import workflow_provenance
    origin=workflow_provenance()
    assert origin['workflow_class']=='preintegrated_capability_workflow'
    assert not origin['internal_repository_investigation']
    assert not origin['agent_composed_unregistered_native_driver']
    assert not origin['general_cross_repository_autonomy_established']


def test_finish_reserve_does_not_grant_tokens_or_invent_evidence():
    from clothbenchagent.codex_monitor import LiveBudget,evidence_close_reason,evidence_close_message
    budget=LiveBudget(200000); budget.start(20000)
    reader=BoundedReader({},dict(documentation_paths=[]))
    assert evidence_close_reason(budget,reader) is None
    budget.input=130000; budget.last_input=25000; budget.settled_rounds=1; budget.pending=[]
    before=copy.deepcopy(budget.__dict__)
    assert evidence_close_reason(budget,reader,10000)=='token_response_reserve'
    assert budget.__dict__==before
    message=evidence_close_message('token_response_reserve')
    row=json.loads(message)[0]
    assert row['requested_evidence_delivered'] is False
    assert row['control']=='EVIDENCE_COLLECTION_CLOSED'
    reader.mark_delivered(message)
    assert not reader.delivered_lines
    assert budget.reason(len(message.encode()),before_tool=True) is None
    budget.input=199000
    assert budget.reason(len(message.encode()),before_tool=True)=='live_token_stop_line'


def test_finish_reserve_respects_observe_only_and_read_time_limits():
    from clothbenchagent.codex_monitor import LiveBudget,evidence_close_reason
    budget=LiveBudget(0,enforce=False)
    reader=BoundedReader({},dict(documentation_paths=[]))
    budget.input=1000000
    assert evidence_close_reason(budget,reader,100000) is None
    assert evidence_close_reason(budget,reader,seconds_remaining=60)=='wall_clock_response_reserve'
    reader.calls=reader.max_calls-1
    assert evidence_close_reason(budget,reader)=='read_call_reserve'
    reader.calls=0;reader.bytes=reader.total-reader.per_call
    assert evidence_close_reason(budget,reader)=='read_byte_reserve'


def test_short_calls_do_not_close_immediately_but_keep_scaled_reserve():
    from clothbenchagent.codex_monitor import LiveBudget,evidence_close_reason,response_time_reserve
    budget=LiveBudget(100000);budget.start(2000)
    reader=BoundedReader({},dict(documentation_paths=[]))
    assert response_time_reserve(10)==1.5
    assert response_time_reserve(880)==90  # Unchanged from the real 900-second development trial.
    assert evidence_close_reason(budget,reader,seconds_remaining=9,seconds_reserve=1.5) is None
    assert evidence_close_reason(budget,reader,seconds_remaining=1,seconds_reserve=1.5)=='wall_clock_response_reserve'
    for bad in (0,-1,float('inf'),float('nan'),True):
        with pytest.raises(ValueError):response_time_reserve(bad)
