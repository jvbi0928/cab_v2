"""Fresh NL-only whole-edge and rotated finite-strip trials; post-run oracle only.

Uses the unchanged generic natural-scene pipeline. No candidate injection,
retained response, old asset or expected vertex list is exposed to the model.
"""
import argparse
import fcntl
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.stage_token_allocation import planned_policy
from tools import run_natural_scene as entry
from tools.natural_scene_study import audit_native
from tools.run_natural_pins_study import render


def cases():
    return [dict(case_id=kind, text_path=str(ROOT / 'docs/development_texts' / (kind + '_clamp_natural_zh_20261107.txt')),
                 expected=dict(yaw=yaw, fixed_rows=rows, regions=[dict(minimum=[0,0],maximum=[1,width])]))
            for kind,yaw,rows,width in [('edge',0,1,0),('strip',30,5,.1)]]


def reference_points(expected):
    """Independent explicit 40x40 test geometry, not runtime selector/compiler."""
    a = math.radians(expected['yaw']); c,s = math.cos(a), math.sin(a)
    return [[(i/40.-.5)*c+(j/40.-.5)*s,1.5,-(i/40.-.5)*s+(j/40.-.5)*c]
            for j in range(41) for i in range(41)]


def audit_plan(plan, package, expected):
    issues = []
    def require(ok, label):
        if not ok: issues.append(label)
    require(len(plan['groups']) == 1, 'one cloth only')
    g = plan['groups'][0]; role = g['role']
    require(g['shape']=='rectangle' and g['count']==1 and g['geometry']==dict(size=[1,1],segments=[40,40]), 'geometry intent')
    require(g['placement']==dict(center=[0,1.5,0],step=[0,0,0],yaw=expected['yaw'],yaw_step=0), 'placement intent')
    require(g['mode']=='dynamic_constraint' and g.get('fixed_regions')==expected['regions'], 'clamp intent')
    require(plan['duration']==1.2 and plan['gravity']==[0,-9.81,0] and plan['initial_velocity']==[0,0,0]
            and plan['closed_world'] is True and plan['relations']==[], 'global intent')
    require(plan['material_policy']=='native_engineering_defaults', 'material policy')
    checks = package['checks']; require(all(c['mandatory'] for c in checks), 'mandatory declarations')
    a = math.radians(expected['yaw'])
    ref = dict(selector=dict(role=role,index=0),size=[1,1],segments=[40,40],center=[0,1.5,0],
               basis_u=[math.cos(a),0,-math.sin(a)],basis_v=[math.sin(a),0,math.cos(a)],triangulation='backward')
    for stage,end in [('loaded',0),('probe',.1),('formal',1.2)]:
        phase = package['phases'][stage]
        require(phase['start']==0 and phase['end']==end and phase['max_sample_gap']<=.020000002, 'full time '+stage)
        found = [c for c in checks if c['predicate_id']=='boundary.rectangular_fixed' and c['stage']==stage]
        require(len(found)==1, 'unique clamp declaration '+stage)
        if found:
            check=found[0]; p=check['parameters']
            require(check['subjects']==[role] and check['phase_ref']==stage, 'clamp role/phase')
            require(p['regions']==expected['regions'] and p['geometry_tolerance']==1e-6
                    and p['stationary_tolerance']==1e-10 and p['unit']=='m', 'clamp tolerances/region')
            require(p['references']==[ref], 'clamp geometric reference')
            require(set(check['evidence_requirements'])=={'constraint_dofs','vertex_positions'}, 'clamp evidence')
        for pid in ('object.inventory','object.scene_inventory','numerical.finite_state','evidence.coverage'):
            require(any(c['predicate_id']==pid and c['stage']==stage for c in checks), 'missing '+pid+' '+stage)
    for pid in ('geometry.rectangular_grid','geometry.mesh_validity','physics.mesh_mass'):
        require(any(c['predicate_id']==pid and c['stage']=='loaded' for c in checks), 'missing '+pid)
    return issues


def audit_rows(rows, expected):
    initial = reference_points(expected)
    fixed = list(range(41*expected['fixed_rows']))
    count=0; drift=0.; free_motion=0.; measured=None
    for row in rows:
        if abs(row['time']-.02*count)>1e-9: raise ValueError('native clock mismatch')
        count+=1; snap=row['native_snapshot']; nodes={n['id']:n['position'] for n in snap['nodes']}
        if set(nodes)!=set(range(1681)) or len(snap['triangles'])!=3200: raise ValueError('native resolution mismatch')
        if len(snap['nodes'])!=1681 or any(len(v)!=3 or any(not math.isfinite(x) for x in v) for v in nodes.values()):
            raise ValueError('invalid native positions')
        if sorted(int(d[1]) for d in snap['constraints'])!=fixed: raise ValueError('actual fixed vertices differ')
        if measured is None:
            measured=nodes
            if max(abs(nodes[i][k]-p[k]) for i,p in enumerate(initial) for k in range(3))>1e-6:
                raise ValueError('actual initial geometry mismatch')
        drift=max(drift,max(abs(nodes[i][k]-measured[i][k]) for i in fixed for k in range(3)))
        free_motion=max(free_motion,max(abs(nodes[i][k]-measured[i][k]) for i in range(len(fixed),1681) for k in range(3)))
    if count!=61 or drift>1e-10: raise ValueError('incomplete simulation or fixed vertex drift')
    if free_motion<=1e-6: raise ValueError('no measured free-cloth motion')
    return dict(native_samples=count,fixed_vertices=len(fixed),maximum_pin_drift_m=drift,
                maximum_free_coordinate_change_m=free_motion)


def evaluate(root, case):
    result=load(root/'result.json'); issues=[]
    row=dict(case_id=case['case_id'],status=result['status'],passed=False,
        source_result_sha256=file_digest(root/'result.json'),tokens=result['proposal_budget']['totals']['tokens'],
        repair_attempts=result.get('repair_attempts',0))
    try:
        plan=load(root/'normalized_plan.json'); package=load(root/'compiled_proposal.json')['scene_package']
        issues.extend(audit_plan(plan,package,case['expected']))
        native=audit_native(root); row['native']=native
        if not native['passed']: issues.append('native acceptance incomplete')
        # Inspect the last formal attempt, never a cherry-picked earlier success.
        records=sorted((root/'construction/scene_run/execution_records').glob('formal-*.json'),
                       key=lambda p:int(p.stem.split('-')[1]))
        path=records[-1]; record=load(path)
        if record['returncode']!=0 or record['timed_out']: raise ValueError('final formal execution failed')
        with (Path(record['output_dir'])/'observations/observations.jsonl').open() as stream:
            row.update(audit_rows((json.loads(line) for line in stream),case['expected']))
        row.update(formal_execution=str(path),check_count=len(package['checks']))
        initial=[load(p) for p in (root/'construction/responses').glob('*.json')]
        actual=[load(p) for p in root.glob('construction_ledger/call_*/response.json')]
        if not initial or any(p not in actual for p in initial): raise ValueError('construction model provenance missing')
        candidate=load(root/'construction/construction_record.json')['candidate']
        if not result.get('repair_attempts') and not any(p.get('mapping')==candidate['mapping']
                and p.get('capabilities')==candidate['capabilities'] and all(
                Path(candidate['input_files'][k]['path']).read_text()==v for k,v in p.get('files',{}).items()) for p in initial):
            raise ValueError('candidate differs from model')
        responses=[load(p) for p in root.glob('repair_ledger/call_*/response.json')]
        events=[load(p) for p in (root/'construction/scene_run/events').glob('*.json')]
        if any(e['details']['proposal'] not in responses for e in events if e['event']=='repair_attempt_started'):
            raise ValueError('repair model provenance missing')
        for p in root.glob('*_ledger/call_*/inputs/manifest.json'):
            if set(load(p)['files'])-{'framework_cipc_shell_driver.py','framework_native_cipc.py','config','driver'}:
                raise ValueError('unexpected model source exposure')
        receipts=[load(p) for p in root.glob('*_ledger/call_*/receipt.json')]
        row['actual_model_calls']=sum(bool(r.get('usage',{}).get('input_tokens')) for r in receipts)
        if not receipts or not all(r.get('token_usage_complete') is True for r in receipts):
            raise ValueError('incomplete usage accounting')
    except (ValueError,KeyError,IndexError,FileNotFoundError) as exc:
        issues.append(str(exc))
    row.update(issues=issues,passed=result['status']=='ACCEPTED' and not issues)
    return row


def prepare(root, repository, build):
    if root!=root.resolve() or root.exists(): raise ValueError('new canonical batch directory required')
    root.relative_to(ROOT)
    batch=cases(); sources=entry.manifest(repository,build)
    for p in [Path(c['text_path']) for c in batch]+[Path(__file__).resolve(),ROOT/'tools/natural_scene_study.py',
            ROOT/'tools/run_natural_pins_study.py',ROOT/'tools/render_msc_closed_loop.py',ROOT/'tools/archive_natural_scene_sources.py']:
        sources[str(p)]=file_digest(p)
    total=dict(schema_version='execution-budget-v1',root=str(root/'execution_budget'),task_id=root.name,
        limits=dict(tokens=600000,production_runs=2,solver_runs=20,proposal_calls=24,tool_calls=68,active_seconds=14000))
    stages=['author_extract','author_review','construction','repair']
    limits={s:dict(max_tokens_per_call=70000,minimum_tokens_per_call=10000,reserved_tokens=10000) for s in stages[:2]}
    limits.update(construction=dict(max_tokens_per_call=250000,minimum_tokens_per_call=80000,reserved_tokens=80000),
        repair=dict(max_tokens_per_call=250000,minimum_tokens_per_call=110000,reserved_tokens=110000))
    protocol=dict(schema_version='natural-clamp-study-v1',repository=str(repository),build=str(build),
        cases=batch,source_files=sources,execution_budget=total,token_allocation=planned_policy(600000,stages,limits),
        scope='User-approved fresh NL-only stationary edge/finite-strip extension, with no manual candidate takeover.',
        model='gpt-5.6-sol',reasoning_effort='xhigh',skill_mode='off',expected_answers_visible_to_models=False,
        accounting='New shared 600000-token engineering stop line for both cases; no reuse of prior-study balance or assets.',
        limitations=['development cases, not statistical success rate','no material-calibration or wrinkle-reference claim',
                     'stationary clamps only; moving/releasing/sewing still outside this entry'])
    immutable_json(root/'protocol.json',protocol); ExecutionBudget(total)


def run(root):
    p=load(root/'protocol.json'); entry.frozen(p['source_files'])
    with (root/'study.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (root/'report.json').exists(): raise ValueError('terminal batch must not be silently replayed')
        for case in p['cases']:
            kind=case['case_id']; folder=root/'runs'/kind; target=root/'evaluations'/(kind+'.json')
            entry.frozen(p['source_files'])
            if target.exists():
                row=load(target)
                if row['source_result_sha256']!=file_digest(folder/'result.json'): raise ValueError('evaluated result changed')
                if not row['passed']: break
                continue
            if folder.exists() and not (folder/'result.json').exists(): raise ValueError('interrupted run needs explicit reconciliation')
            if not folder.exists():
                print(json.dumps(dict(case=kind,status='STARTING')),flush=True)
                experiment={k:p[k] for k in ('execution_budget','token_allocation','source_files','scope')}
                entry.run(folder,Path(case['text_path']),Path(p['repository']),Path(p['build']),experiment=experiment)
            entry.frozen(p['source_files']); row=evaluate(folder,case); immutable_json(target,row)
            print(json.dumps({k:row[k] for k in ('case_id','status','passed','tokens','issues')}),flush=True)
            if not row['passed']: break
        rows=[load(root/'evaluations'/(c['case_id']+'.json')) for c in p['cases'] if (root/'evaluations'/(c['case_id']+'.json')).exists()]
        budget=ExecutionBudget(p['execution_budget']).summary()
        immutable_json(root/'report.json',dict(protocol_sha256=file_digest(root/'protocol.json'),cases=rows,budget=budget,
            all_cases_evaluated=len(rows)==len(p['cases']),all_passed=len(rows)==len(p['cases']) and all(r['passed'] for r in rows),
            accounting_reconciled=not any(w['status']=='RESERVED' for w in budget['work'])))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=('all','prepare','run','render'))
    p.add_argument('--root',required=True); p.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    p.add_argument('--build',default=str(ROOT/'output/cipc_native_20260924_CQ3UqC/build'))
    a=p.parse_args(); root=Path(a.root).absolute()
    if a.action in ('all','prepare'): prepare(root,Path(a.repository).resolve(),Path(a.build).resolve())
    if a.action in ('all','run'): run(root)
    if a.action in ('all','render'): render(root)
