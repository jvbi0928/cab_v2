"""Real internal coding + persistent resume + DECLARED fault-injection trial.

The synthetic library and independent tests are owner-authored fixtures, never
passed off as a solver benchmark. No target driver or repair is prewritten.
"""
import argparse
import json
from pathlib import Path
import shutil
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.agent_workspace import create,Workspace,inventory
from clothbenchagent.workspace_session import configure,Session
from clothbenchagent.contracts.scene_package import immutable_json,file_digest


def settle(workspace,job,seconds=40):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        result=workspace.poll(job,0)
        if result['status']!='RUNNING':return result
        time.sleep(.2)
    raise TimeoutError('independent verification job did not finish; do not start a duplicate')


def verify(workspace,label):
    folder=workspace.owner/'verification'/label;folder.mkdir(parents=True,exist_ok=False)
    cases=[dict(points=[[.25,2.],[-1.5,.125]],scale=[2.5,3.],origin=[.125,-4.]),
        dict(points=[],scale=[.5,7.],origin=[2.,3.]),
        dict(points=[[3,-2]],scale=[-2,.25],origin=[8.,-.5]),
        dict(points=[[None,2]],scale=[1.,1.],origin=[0.,0.])]
    rows=[]
    for i,case in enumerate(cases):
        name='owner_check_'+label+'_'+str(i)+'.json';path=workspace.work/name
        immutable_json(path,case);before=file_digest(path)
        job=workspace.start_job(['/usr/bin/python3','driver.py','--input',name],10)
        observed=settle(workspace,job['job'])
        invalid=i==3
        expected=('nonzero exit for invalid coordinate' if invalid else
            {'points':[[case['origin'][0]+case['scale'][0]*p[0],case['origin'][1]-case['scale'][1]*p[1]] for p in case['points']]})
        try:actual=json.loads(observed['stdout'])
        except ValueError:actual=None
        passed=(observed['status']=='FINISHED' and file_digest(path)==before and
            (observed['result']['status']=='PROCESS_FAILED' and observed['result'].get('process',{}).get('returncode',0)!=0
             and not observed['result'].get('process',{}).get('timed_out') if invalid else
             observed['result']['status']=='COMPLETE' and actual==expected))
        rows.append(dict(case=i,passed=passed,expected=expected,actual=actual,execution=observed))
    result=dict(status='PASS' if all(r['passed'] for r in rows) else 'FAIL',cases=rows,
        scope='synthetic coordinate API behavior only; not native solver or physical correctness',scene_accepted=False)
    immutable_json(folder/'result.json',result)
    return result


def tool_evidence(workspace):
    from clothbenchagent.contracts.strict_io import load
    rows=[load(p/'request.json')['arguments'] for p in (workspace.owner/'tools').iterdir()
          if (p/'result.json').exists() and load(p/'result.json')['success']]
    counts={op:sum(r['op']==op for r in rows) for op in ('read','write','exec','poll','image')}
    return dict(counts=counts,source_read=any(r['op']=='read' and r.get('path','').startswith('source/') for r in rows),
        note_present=(workspace.work/'notes.md').is_file(),
        meaning='successful broker operations and actual image delivery, not proof of semantic understanding or physics')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--seconds',type=int,default=600);a=p.parse_args()
    source=ROOT/'tests/fixtures/workspace_coordinates'
    request=(ROOT/'docs/development_texts/workspace_coding_probe_20261111.txt').read_text()
    workspace=create(a.output,request,{'native':str(source)})
    configure(workspace,max_turns=5,max_tokens=1500000,tokens_per_turn=750000)
    result=dict(status='STARTED',scene_accepted=False,real_simulation=False,
        trial_type='real_model_coding_and_resume_with_declared_owner_fault_injection')
    try:
        first=Session(workspace.root).run_task(seconds=a.seconds);result['initial_task']=first
        if first['status']!='AGENT_TASK_COMPLETE' or workspace.running():raise ValueError('initial model task or jobs not complete')
        result['initial_tool_evidence']=tool_evidence(workspace)
        first_check=verify(workspace,'initial');result['initial_check']=first_check
        if first_check['status']!='PASS':
            repair=Session(workspace.root).run_task('独立测试发现问题，请保持原任务，自己检查并修复驱动，再实际运行你的测试：\n'+json.dumps(first_check,ensure_ascii=False),a.seconds)
            result['initial_repair_task']=repair
            if repair['status']!='AGENT_TASK_COMPLETE' or workspace.running():raise ValueError('initial repair incomplete')
            first_check=verify(workspace,'initial_repair');result['initial_repair_check']=first_check
            if first_check['status']!='PASS':raise ValueError('initial internal repair did not pass independent cases')
        driver=workspace.work/'driver.py';original=driver.read_bytes()
        frozen=workspace.owner/'before_fault';frozen.mkdir()
        for name in inventory(workspace.work,workspace.limits):
            dest=frozen/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(str(workspace.work/name),str(dest))
        fault=b"raise RuntimeError('DECLARED_OWNER_FAULT_INJECTION_FOR_WORKSPACE_RECOVERY_TEST')\n"
        with driver.open('wb') as stream:stream.write(fault+original)
        immutable_json(workspace.owner/'fault_injection.json',dict(origin='owner_controlled_test_fault_not_agent_error',
            original_sha256=file_digest(frozen/'driver.py'),faulty_sha256=file_digest(driver),
            change='prepend explicit RuntimeError to previously agent-authored driver',
            meaning='Tests session recovery and internal repair, not an uninterrupted cloth simulation'))
        job=workspace.start_job(['/usr/bin/python3','driver.py','--input','owner_check_initial_0.json'],10)
        failure=settle(workspace,job['job']);result['injected_failure']=failure
        if failure['status']!='FINISHED' or failure['result']['status']!='PROCESS_FAILED':raise ValueError('declared fault did not fail as expected')
        resumed=Session(workspace.root).run_task('继续同一任务。这是明确的工具链故障注入测试：独立测试已确认你先前的驱动行为正确；测试器现在在驱动中插入了一个故意的运行错误。请读当前文件和运行错误，自主修复，保留原任务功能，重新运行小测试并更新工作笔记。没有外部开发者替你修代码。失败日志：\n'+failure['stderr_tail'],a.seconds)
        result['resumed_task']=resumed
        if resumed['status']!='AGENT_TASK_COMPLETE' or workspace.running():raise ValueError('resumed internal repair incomplete')
        checked=verify(workspace,'repaired');result['repaired_check']=checked
        result['same_thread']=first['thread_id']==resumed['thread_id']
        evidence=tool_evidence(workspace);result['tool_evidence']=evidence
        complete_tools=(evidence['source_read'] and evidence['note_present'] and all(evidence['counts'][op]>0 for op in ('write','exec','poll','image')))
        result['status']=('CODING_RESUME_REPAIR_VERIFIED_NOT_SCENE' if checked['status']=='PASS' and result['same_thread'] and complete_tools else 'CODING_TRIAL_FAILED')
        result['usage']=resumed['usage']
        tasks=[result[k] for k in ('initial_task','initial_repair_task','resumed_task') if k in result]
        result['usage_complete']=all(t['usage_complete'] for t in tasks)
        result['unknown_token_reserve']=sum(t['unknown_token_reserve'] for t in tasks)
    except BaseException as exc:result.update(status='STOPPED',error=type(exc).__name__+': '+str(exc))
    finally:immutable_json(workspace.owner/'coding_trial_result.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in ('initial_task','initial_check','initial_repair_task','initial_repair_check','injected_failure','resumed_task','repaired_check')},ensure_ascii=False),flush=True)
    return 0 if result['status']=='CODING_RESUME_REPAIR_VERIFIED_NOT_SCENE' else 2


if __name__=='__main__':sys.exit(main())
