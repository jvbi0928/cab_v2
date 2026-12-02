"""Actual broker contracts and data readers; not autonomous success claims."""
import json
import os

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import bench,invoke
from clothbenchagent.agent_workspace import create,Workspace
from clothbenchagent import workflow_state as flow
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.surface_geometry import audit_surfaces


def test_native_plain_conversion_handles_dict_and_vectors_without_probing_methods():
    from clothbenchagent.native_client import Client,Vector,to_plain,Remote
    data=dict(vector=Vector('JGSL.Vector3d',[1.,2.,3.]),geometry=dict(count=2),items=(True,None))
    result=to_plain(data)
    assert json.loads(json.dumps(result))==dict(vector=dict(vector='JGSL.Vector3d',values=[1.,2.,3.]),geometry=dict(count=2),items=[True,None])
    assert Client.to_plain(data)==result
    class Forbidden:
        def __getattr__(self,name):raise AssertionError('conversion must not inspect arbitrary objects')
    with pytest.raises(TypeError):to_plain(Forbidden())
    with pytest.raises(TypeError):to_plain(Remote(Forbidden(),1))
    with pytest.raises(ValueError):to_plain(float('nan'))
    with pytest.raises(ValueError):to_plain([1,2],max_items=1)
    cycle=[];cycle.append(cycle)
    with pytest.raises(ValueError):to_plain(cycle)
    with pytest.raises(TypeError):to_plain({1:'wrong key'})


def test_text_pages_return_all_long_lines_without_retrying_smaller_counts(tmp_path):
    w=bench(tmp_path)
    lines=['原生接口说明 '+str(i)+'x'*160 for i in range(200)]
    (w.work/'long.md').write_text('\n'.join(lines))
    args=dict(op='read',path='work/long.md',count=200);seen=[];i=0
    while args:
        result,row=invoke(w,'page-%d'%i,**args)
        assert result['success'],row
        assert len(json.dumps(row,ensure_ascii=False).encode())<16384
        seen.extend(line.split(': ',1)[1] for line in row['text'].splitlines())
        args=row['next'];i+=1
    assert seen==lines and i>1
    assert not w.jobs()


def test_single_long_unicode_line_has_lossless_bound_continuation(tmp_path):
    w=bench(tmp_path);original='中文\\"\t'*18000
    (w.work/'line.txt').write_text(original)
    args=dict(op='read',path='work/line.txt');parts=[];i=0
    while args:
        result,row=invoke(w,'line-%d'%i,**args)
        assert result['success'],row
        parts.append(row['text'].split(': ',1)[1])
        assert row['start']==1
        args=row['next'];i+=1
    assert ''.join(parts)==original and i>1


def test_text_continuation_rejects_changed_input_and_invalid_cursor(tmp_path):
    w=bench(tmp_path);p=w.work/'line.txt';p.write_text('x'*30000)
    _,page=invoke(w,'first',op='read',path='work/line.txt')
    p.write_text('y'*30000)
    result,error=invoke(w,'changed',**page['next'])
    assert not result['success'] and 'changed between pages' in error['error']
    for i,change in enumerate((dict(column=True),dict(column=30000),dict(start=2,column=1))):
        assert not invoke(w,'invalid-%d'%i,op='read',path='work/line.txt',**change)[0]['success']


def test_inline_plan_and_return_need_no_candidate_control_files(tmp_path):
    w=create(tmp_path/'w','same original task',mainline=True)
    result,row=invoke(w,'plan',op='workflow_plan',document=dict(role='component',purpose='Measure initial units'))
    assert result['success'],row
    intent=row['active_intent']
    assert intent['operation_budget']==1 and intent['obligation_ids']==['task:goal']
    assert intent['question']=='Measure initial units'
    assert not list(w.work.iterdir())
    result,row=invoke(w,'return',op='workflow_return',document=dict(outcome='Measurement not needed',next_action='Inspect native loader'))
    assert result['success'] and row['active_intent'] is None
    restored=flow.state(Workspace(w.root))
    assert 'No execution evidence' in restored['closed_intents'][0]['evidence']
    assert not restored['control_files'] and not w.jobs()


@pytest.mark.parametrize('transfer_review',[False,True])
def test_inline_parameter_submission_reaches_retained_choice_not_only_shape_validation(tmp_path,transfer_review):
    from clothbenchagent.workspace_decisions import selected_choice
    from clothbenchagent.contracts.scene_package import digest
    if transfer_review:
        from tests.test_parameter_transfer import workspace,selection
        w,_=workspace(tmp_path);document=selection(w)
    else:
        from tests.test_workspace_investigation import parameter_workspace,candidate
        w=parameter_workspace(tmp_path);document=candidate(w)
    (w.work/'selection.json').unlink()
    reply,result=invoke(w,'inline-choice',op='commit_parameters',document=document)
    assert reply['success'],result
    selected=selected_choice(w)
    assert selected['origin_kind']=='inline-canonical-json-v1'
    assert selected['origin_file_sha256'] is None and selected['origin_document_digest']==digest(document)
    assert selected['parameters']==document['parameters'] and not w.jobs()
    assert not list(w.work.iterdir())
    # Same transport ID replays its receipt, not a second parameter choice.
    assert w.dispatch('inline-choice',dict(op='commit_parameters',document=document))==reply
    assert len(list((w.owner/'engineering').glob('choice_*.json')))==1


def test_next_inline_plan_atomically_closes_only_actual_settled_execution(tmp_path):
    from clothbenchagent.contracts.scene_package import immutable_json
    w=create(tmp_path/'w','same task',mainline=True)
    flow.plan(w,dict(role='component',purpose='Measure geometry'))
    old=flow.state(w)
    binding=flow.authorize_execution(w,'component','a'*64)
    folder=w.owner/'jobs/job_0001';folder.mkdir()
    immutable_json(folder/'spec.json',dict(kind='component',mainline=binding))
    flow.execution_started(w,'job_0001',binding)
    with pytest.raises(ValueError,match='await'):flow.plan(w,dict(role='component',purpose='Build mesh'))
    immutable_json(folder/'job_result.json',dict(status='PROCESS_FAILED'))
    flow.execution_settled(w,'job_0001')
    before=flow.state(w)
    with pytest.raises(ValueError):flow.plan(w,dict(role='target',purpose='bad plan',stage='PREPARING'))
    assert flow.state(w)==before  # Invalid next plan cannot silently close the old intent.
    flow.plan(w,dict(role='component',purpose='Fix the measured geometry issue'))
    after=flow.state(w);closed=after['closed_intents'][-1]
    assert closed['automatic'] and 'PROCESS_FAILED' in closed['evidence']
    assert closed['intent_id']==old['active_intent']['intent_id']
    assert after['active_intent']['intent_id']!=closed['intent_id'] and after['active_intent']['executions']==0
    assert after['request']==before['request'] and after['job_roles']==before['job_roles']
    assert after['active_intent']['operation_budget']==1


@pytest.mark.parametrize('change',[
    dict(obligation_ids=['other:goal']),dict(operation_budget=9),dict(stage='CLOSED'),
    dict(role='target',stage='PREPARING'),dict(related_job='job_9999'),dict(unrecognized=True),
])
def test_inline_defaults_do_not_relax_mainline_validation(tmp_path,change):
    w=create(tmp_path/'w','same task',mainline=True)
    doc=dict(role='component',purpose='Measure initial units');doc.update(change)
    result,_=invoke(w,'invalid',op='workflow_plan',document=doc)
    assert not result['success'] and flow.state(w)['active_intent'] is None


def test_inline_input_is_exclusive_bounded_and_still_blocked_while_running(tmp_path,monkeypatch):
    w=create(tmp_path/'w','same task',mainline=True);doc=dict(role='component',purpose='measure')
    for i,args in enumerate((dict(document=doc,path='work/plan.json'),{},dict(document=[]),dict(document=dict(role='component',purpose='x'*70000)))):
        result,_=invoke(w,'invalid-%d'%i,op='workflow_plan',**args)
        assert not result['success']
    monkeypatch.setattr(w,'running',lambda:['job_0001'])
    assert not invoke(w,'active',op='workflow_plan',document=doc)[0]['success']


PAPER='v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\nf 1/1 2/2 3/3\nstitch 0 1 2 0.5\n'


def test_surface_reader_uses_declared_paper_profile_without_stripping_seams(tmp_path,monkeypatch):
    from tools import audit_cipc_sewing
    p=tmp_path/'stage.obj';p.write_text(PAPER);before=file_digest(p);calls=[]
    def inspect(v,f,bv,bf,seams,tolerance):
        calls.append((v,f,seams));return dict(kernel_stub=True)
    monkeypatch.setattr(audit_cipc_sewing,'intersections',inspect)
    row=audit_surfaces(p,[],seam_reference=p)
    assert calls[0][1]==[[0,1,2]] and calls[0][2]==[([0,1,2],.5)]
    assert row['inputs'][0]['profile']=='cipc-unwelded-paper-obj-v1'
    assert file_digest(p)==before and not row['native_provenance_verified']
    with pytest.raises(ValueError):audit_surfaces(p,[])
    with pytest.raises(ValueError):audit_surfaces(p,[],surface_profile='unknown')
    with pytest.raises(ValueError):audit_surfaces(p,[],obstacle_profiles=['obj-tri-v1'])
    p.write_text(PAPER.replace('0.5','NaN'))
    with pytest.raises(ValueError):audit_surfaces(p,[],seam_reference=p)
    assert len(calls)==1


@pytest.mark.skipif(os.environ.get('CBA_RUN_COMPONENT_TESTS')!='1',reason='actual isolated CGAL reader/component, not a model or simulation')
@pytest.mark.parametrize('request_form',['file','inline'])
def test_real_component_accepts_paper_surface_and_preserves_source(tmp_path,request_form):
    from tests.test_workspace_components import call
    from clothbenchagent.contracts.strict_io import load
    w=create(tmp_path/'real_paper','Synthetic paper-format interoperability, not native dynamics.',
        components=dict(blender='/usr/local/bin/blender',
            garment_runtime='/home/gts/ClothBenchAgent/config/local/garment_runtime.json'))
    p=w.work/'paper.obj';p.write_text(PAPER);before=file_digest(p)
    q=dict(output='work/audit',parameters=dict(surface='work/paper.obj',obstacles=[],
        seam_reference='work/paper.obj',seam_tolerance_m=.002))
    if request_form=='file':call(w,'paper-audit','mesh.surface_audit',q,60)
    else:
        from clothbenchagent.workflow_scheduler import await_job
        reply,result=invoke(w,'paper-audit',op='component_exec',component='mesh.surface_audit',request=q,seconds=60)
        assert reply['success'],result
        await_job(w,result['job'])
        folder=w.owner/'jobs'/result['job']
        assert load(folder/'job_result.json')['status']=='COMPLETE'
        assert load(folder/'spec.json')['component_call']['request_path'] is None
        assert not list(w.work.glob('*.json'))
    report=load(w.work/'audit/geometry.json')
    assert report['geometry']['nonadjacent_cloth_intersections']==0
    assert report['inputs'][0]['profile']=='cipc-unwelded-paper-obj-v1'
    assert file_digest(p)==before and report['seam_reference_sha256']==before
    assert not report['native_provenance_verified']
