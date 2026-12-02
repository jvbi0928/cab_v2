"""Real internal-model, fresh-mesh, complete-program native interface trial.

NOT B01 or a scene/physics certificate. Owner supplies only an explicit tiny
task and independent checks. No candidate generator/driver/repair is supplied.
"""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.agent_workspace import create
from clothbenchagent.workspace_session import configure,Session
from clothbenchagent.contracts.scene_package import immutable_json,digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.native_workspace import observations
from clothbenchagent.native_target_observation import evaluate
from clothbenchagent.repository_probe_fixtures import _permutation


REQUEST='''请根据提供的原生代码库，自行生成网格、编写完整驱动并实际运行一个小规模接口实验，不复用已有场景或网格。
采用米、千克、秒。生成一块初始水平、静止的矩形布，平行于 XZ 平面；中心为 (0.13, 0.8, -0.21) 米，沿 X 长 0.30 米、沿 Z 宽 0.20 米。沿 X 均匀放置 5 个顶点、沿 Z 均匀放置 4 个顶点，共 20 个顶点；每个网格小格剖成两个三角形，共 24 个三角形，法线朝正 Y。只固定 X 最小的一整条边，4 个固定顶点的位置保持不变，其余顶点自由。材料密度为每立方米 500 千克，杨氏模量 20000 帕，泊松比 0.25，厚度 0.001 米。重力为 (0, -3, 0) 米每二次方秒。不添加物体，不启用碰撞，不施加其他运动。每步 0.005 秒，实际积分 3 步，共 0.015 秒。
先调查原生代码中与本任务有关的接口、坐标含义和初始化顺序，再自己编程并执行。自行选择小测试和排错方式，保留有源码依据的映射说明及工作笔记。完成后报告实际执行的 job 和仍然不确定的内容。此任务只验证接口调用与有效状态，不要求也不代表完整场景或物理质量认证。'''


def expected_vertices():
    return [[.13+.3*(x/4-.5),.8,-.21+.2*(z/3-.5)] for z in range(4) for x in range(5)]


def checked_grid_faces(vertices,faces):
    """Independent fixture oracle accepts either valid diagonal of each cell.

    Does not trust a candidate's topology declaration or force one indexing.
    Positive orientation and two non-overlapping triangles per cell are tested.
    """
    mapping=_permutation(expected_vertices(),vertices)
    if len(faces)!=24:raise ValueError('expected 24 actual triangles')
    cells={};mapped=[]
    for face in faces:
        if len(face)!=3 or len(set(face))!=3 or any(type(v)is not int or v not in mapping for v in face):
            raise ValueError('invalid triangle')
        t=[mapping[v] for v in face];coords=[(v%5,v//5) for v in t]
        xs=[p[0] for p in coords];zs=[p[1] for p in coords]
        if max(xs)-min(xs)!=1 or max(zs)-min(zs)!=1:raise ValueError('triangle does not cover half a regular grid cell')
        a,b,c=coords
        if (b[1]-a[1])*(c[0]-a[0])-(b[0]-a[0])*(c[1]-a[1])!=1:raise ValueError('triangle orientation is not positive Y')
        cells.setdefault((min(xs),min(zs)),[]).append(set(t));mapped.append(t)
    if len(cells)!=12:raise ValueError('missing grid cell')
    for (x,z),tri in cells.items():
        corners={z*5+x,z*5+x+1,(z+1)*5+x,(z+1)*5+x+1}
        if len(tri)!=2 or tri[0]|tri[1]!=corners or len(tri[0]&tri[1])!=2:
            raise ValueError('overlapping or missing cell triangle')
        edge=list(tri[0]&tri[1])
        if abs(edge[0]%5-edge[1]%5)!=1 or abs(edge[0]//5-edge[1]//5)!=1:
            raise ValueError('cell split is not a diagonal')
    return mapped


def check(workspace,job,label):
    folder=workspace.owner/'checks'/label;folder.parent.mkdir(exist_ok=True)
    try:
        # Exhaust the generator to validate trailing coverage/hash checks.
        rows=list(observations(workspace,job))
        if not rows:raise ValueError('no observed native states')
        initial=rows[0][0];triangles=checked_grid_faces(initial['positions'],initial['triangles'])
        fixture=dict(case_id='tiny_native_interface',dt=.005,steps=3,gravity=[0.,-3.,0.],collision=False,
            material=dict(density=500.,youngs_modulus=20000.,poisson_ratio=.25,thickness=.001),
            stationary_tolerance_m=1e-8,native_parameters={})
        case=dict(fixture=fixture,expected=dict(vertices=expected_vertices(),triangles=triangles,fixed_ids=[0,5,10,15]))
        identity=load(workspace.owner/'jobs'/job/'native/native_result.json')['identity']
        result=evaluate(case,workspace.owner/'jobs'/job/'native',identity,folder)
        # This loaded fixture has gravity and free vertices; require observed
        # change, not a particular bounce/energy curve or a candidate printout.
        moved=max(abs(a-b) for p,q in zip(rows[0][0]['positions'],rows[-1][0]['positions']) for a,b in zip(p,q))
        result=dict(result,observed_maximum_displacement_m=moved)
        if moved<=1e-10:result=dict(result,status='BINDING_REJECTED',issues=result['issues']+[dict(error='no observed motion under this non-equilibrium fixture load')])
    except (ValueError,OSError,KeyError,TypeError,IndexError) as exc:
        result=dict(status='EVIDENCE_UNAVAILABLE_OR_REJECTED',issues=[dict(error=type(exc).__name__+': '+str(exc))],scene_accepted=False)
        folder.mkdir(exist_ok=True)
    immutable_json(folder/'trial_check.json',result)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--seconds',type=int,default=600)
    p.add_argument('--repository',type=Path,help='Verified upstream installation by default')
    p.add_argument('--build',type=Path,help='Verified upstream installation by default')
    p.add_argument('--python',default='/home/gts/anaconda3/envs/IPC/bin/python')
    p.add_argument('--tokens',type=int,default=6000000,help='Development ceiling, not expected cost or a paper default')
    p.add_argument('--tokens-per-turn',type=int,default=3000000,help='Used only by conservative token policy')
    p.add_argument('--token-policy',choices=('observed_session','conservative'),default='observed_session')
    p.add_argument('--prepare-only',action='store_true');a=p.parse_args()
    from clothbenchagent.cipc_solver_policy import runtime_installation,require_runtime
    installed=runtime_installation()
    a.repository=a.repository or Path(installed['repository'])
    a.build=a.build or Path(installed['build'])
    require_runtime(a.repository,a.build,'full_state')
    native=dict(port='cipc-fresh-shell-rpc-v1',repository=str(a.repository.resolve()),build=str(a.build.resolve()),python=a.python,
        limits={'max_steps':10,'max_vertices':100,'max_triangles':200})
    w=create(a.output.resolve(),REQUEST,{'drivers':str(a.repository.resolve()/'Python/Drivers'),
        'fem':str(a.repository.resolve()/'Library/FEM')},native=native)
    configure(w,max_turns=6,max_tokens=a.tokens,tokens_per_turn=a.tokens_per_turn,token_policy=a.token_policy)
    result=dict(status='STARTED',trial_type='real_internal_model_full_program_native_interface',
        external_candidate_edits=0,scene_accepted=False,physics_certified=False,
        task_digest=digest(REQUEST),attempts=[],resource_scope=w.authority['native']['resource_scope'],token_policy=a.token_policy)
    if a.prepare_only:
        immutable_json(w.owner/'prepared.json',dict(status='PREPARED_NO_MODEL_OR_NATIVE_EXECUTION'))
        print(json.dumps(dict(status='PREPARED_NO_MODEL_OR_NATIVE_EXECUTION',root=str(w.root))));return 0
    message=None
    try:
        for attempt in range(3):
            task=Session(w.root).run_task(message,seconds=a.seconds)
            print(json.dumps(dict(event='MODEL_TASK_SETTLED',attempt=attempt+1,status=task['status'],usage=task['usage']),ensure_ascii=False),flush=True)
            row=dict(task=task);result['attempts'].append(row)
            # A budget stop may leave a durable job still running. Observe its
            # existing receipt; never rerun it or abandon its final evidence.
            deadline=time.monotonic()+w.limits['max_job_seconds']+15
            while w.running() and time.monotonic()<deadline:
                if any(w.poll(j,0)['status']=='UNRESOLVED_SUPERVISOR_EXIT' for j in w.running()):break
                time.sleep(.2)
            if w.running():raise ValueError('active or unresolved job; no duplicate launch')
            jobs=[f.name for f in w.jobs() if load(f/'spec.json').get('kind')=='native']
            if jobs:
                job=jobs[-1];row['native_job']=job;row['check']=check(w,job,'attempt_'+str(attempt+1))
                if row['check']['status']=='TARGET_BINDING_VERIFIED' and row['check']['diagnostic_status']!='REVIEW_REQUIRED':
                    result['status']='INTERNAL_PROGRAM_NATIVE_BINDING_VERIFIED_NOT_SCENE';break
                diagnosis=row['check']
            else:diagnosis=dict(error='no actual native job was executed; generation or a proposal alone is not execution')
            if task['status']!='AGENT_TASK_COMPLETE':raise ValueError('model task incomplete; preserve evidence and stop')
            # Feedback only. No native call sequence, replacement code, task
            # relaxation or external candidate edits are introduced here.
            message='保持原任务和同一工作区。独立检查尚未通过，请结合实际失败记录自行调查和修复并重新执行，不能改验收要求。检查摘要：'+json.dumps(diagnosis,ensure_ascii=False)[:12000]
        else:result['status']='INTERNAL_PROGRAM_NATIVE_TRIAL_NOT_VERIFIED'
    except BaseException as exc:result.update(status='STOPPED',error=type(exc).__name__+': '+str(exc))
    tasks=[r['task'] for r in result['attempts']]
    result['usage']=tasks[-1]['usage'] if tasks else None
    result['usage_complete']=bool(tasks) and all(t['usage_complete'] for t in tasks)
    result['unknown_token_reserve']=sum(t['unknown_token_reserve'] for t in tasks)
    result['same_thread']=len({t['thread_id'] for t in tasks})==1 if tasks else False
    immutable_json(w.owner/'native_trial_result.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='attempts'},ensure_ascii=False),flush=True)
    return 0 if result['status']=='INTERNAL_PROGRAM_NATIVE_BINDING_VERIFIED_NOT_SCENE' else 2


if __name__=='__main__':sys.exit(main())
