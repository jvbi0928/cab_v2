"""Fresh NL-only garment/contact trial; all owner expectations are post-run only.

No candidate injection, old asset, fixture reading or retained model answer.
The underlying natural-scene entry owns all interpretation and native repair.
"""
import argparse
import fcntl
import json
import math
from collections import defaultdict
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.stage_token_allocation import planned_policy
from tools import run_natural_scene as entry
from tools.natural_scene_study import audit_native
from tools.run_natural_pins_study import render

TEXT=ROOT/'docs/development_texts/tshirt_contact_natural_zh_20261107.txt'
# Independent literal interpretation for post-run scoring, never model input.
DIMENSIONS=dict(body_width=.48,body_length=.60,body_depth=.08,sleeve_length=.18,
                sleeve_width=.18,neck_width=.18,neck_drop=.07)
BOXES=[dict(minimum=[-.24,1.16,.58],maximum=[-.18,1.24,.60]),
       dict(minimum=[.18,1.16,.58],maximum=[.24,1.24,.60])]


def boundary_loops(faces,vertex_count):
    """Reread connectivity without template generator, seam labels or compiler."""
    edges=defaultdict(list); graph=defaultdict(set)
    for face in faces:
        if len(face)!=3 or len(set(face))!=3 or any(i<0 or i>=vertex_count for i in face):
            raise ValueError('invalid garment triangle')
        for a,b in zip(face,face[1:]+face[:1]):
            edges[tuple(sorted((a,b)))].append((a,b));graph[a].add(b);graph[b].add(a)
    def connected(g):
        unseen=set(g);count=0
        while unseen:
            count+=1; pending=[unseen.pop()]
            while pending:
                for v in g[pending.pop()]:
                    if v in unseen:unseen.remove(v);pending.append(v)
        return count
    if len(graph)!=vertex_count or connected(graph)!=1:raise ValueError('disconnected garment')
    boundary=defaultdict(set)
    for (a,b),uses in edges.items():
        if len(uses)>2 or len(uses)==2 and uses[0]!=tuple(reversed(uses[1])):
            raise ValueError('nonmanifold/inconsistent garment edge')
        if len(uses)==1:boundary[a].add(b);boundary[b].add(a)
    if not boundary or any(len(v)!=2 for v in boundary.values()):raise ValueError('invalid open garment boundary')
    return connected(boundary)


def audit_plan(plan,package):
    issues=[]
    def need(ok,label):
        if not ok:issues.append(label)
    need(len(plan['groups'])==2,'exactly shirt and obstacle')
    shirt=[g for g in plan['groups'] if g['shape']=='tshirt'];body=[g for g in plan['groups'] if g['shape']=='rounded_box']
    if len(shirt)!=1 or len(body)!=1:raise ValueError('wrong shape inventory')
    shirt,body=shirt[0],body[0]
    need(shirt['geometry']==dict(dimensions=DIMENSIONS,resolution=.02),'garment dimensions/resolution')
    need(shirt['count']==1 and shirt['mode']=='dynamic_constraint' and shirt.get('fixed_boxes')==BOXES,'shoulder supports')
    need(shirt['placement']==dict(center=[0,1.2,0],step=[0,0,0],pitch=90,yaw=0,yaw_step=0),'garment pose')
    need(body['geometry']==dict(size=[.36,.20,.30],rounding_radius=.04,rounding_segments=4),'obstacle geometry')
    need(body['count']==1 and body['mode']=='static' and body['placement']==dict(center=[0,.83,.25],step=[0,0,0],yaw=0,yaw_step=0),'obstacle pose/mode')
    need(plan['duration']==1.2 and plan['gravity']==[0,-9.81,0] and plan['initial_velocity']==[0,0,0]
         and plan['closed_world'] is True and plan['material_policy']=='native_engineering_defaults','global intent')
    need(len(plan['relations'])==1 and plan['relations'][0]['kind']=='contact' and
         set(plan['relations'][0]['groups'])=={shirt['role'],body['role']},'contact intent')
    checks=package['checks'];need(all(c['mandatory'] for c in checks),'mandatory checks')
    for stage,end in [('loaded',0),('probe',.1),('formal',1.2)]:
        phase=package['phases'][stage]
        need(phase['start']==0 and phase['end']==end and phase['max_sample_gap']<=.020000002,'time coverage '+stage)
        for pid in ('boundary.surface_fixed','object.scene_inventory','numerical.finite_state','evidence.coverage'):
            need(any(c['stage']==stage and c['predicate_id']==pid for c in checks),'missing '+pid+' '+stage)
        fixed=[c for c in checks if c['stage']==stage and c['predicate_id']=='boundary.surface_fixed']
        need(len(fixed)==1 and fixed[0]['parameters']['boxes']==BOXES,'fixed declaration '+stage)
    need(len([c for c in checks if c['predicate_id']=='geometry.parametric_surface'])==2,'geometry declarations')
    need(any(c['predicate_id']=='interaction.contact_occurrence' and c['stage']=='formal' for c in checks),'formal contact declaration')
    return issues,shirt,body


def audit_rows(rows,components,shirt_id,body_id):
    if len(components)!=2 or {c['object_id'] for c in components}!={shirt_id,body_id}:raise ValueError('native inventory')
    initial={};faces=[];fixed=set();counts={};loops=None
    for c in components:
        mesh=read_mesh(c['asset'],'obj-tri-v1');start,face_start,end,face_end=c['range']
        if file_digest(c['asset'])!=c['sha256'] or len(mesh['vertices'])!=end-start or len(mesh['faces'])!=face_end-face_start:
            raise ValueError('asset/range mismatch')
        initial.update({start+i:v for i,v in enumerate(mesh['vertices'])})
        faces.extend(tuple(i+start for i in face) for face in mesh['faces'])
        if c['object_id']==body_id:fixed.update(range(start,end))
        else:
            loops=boundary_loops(mesh['faces'],len(mesh['vertices']))
            if loops!=4:raise ValueError('shirt must have four open loops')
            counts.update(garment_vertices=end-start,garment_triangles=face_end-face_start,open_boundary_loops=loops)
            for box in BOXES:
                selected={start+i for i,v in enumerate(mesh['vertices']) if all(box['minimum'][k]-1e-12<=v[k]<=box['maximum'][k]+1e-12 for k in range(3))}
                if not selected or selected&fixed:raise ValueError('invalid shoulder membership')
                fixed.update(selected)
            counts['shoulder_vertices']=sum(start<=i<end for i in fixed)
    expected_faces=sorted(faces);count=0;drift=0.;motion=0.;contact=[];ids={shirt_id,body_id}
    for row in rows:
        if abs(row['time']-.02*count)>1e-9:raise ValueError('native clock mismatch')
        count+=1;snap=row['native_snapshot'];nodes={n['id']:n['position'] for n in snap['nodes']}
        triangles=snap['triangles']
        if (set(nodes)!=set(initial) or len(nodes)!=len(snap['nodes']) or
                any(len(f)!=4 for f in triangles) or [f[0] for f in triangles]!=list(range(len(triangles))) or
                sorted(tuple(f[1:]) for f in triangles)!=expected_faces):
            raise ValueError('native mesh/connectivity changed')
        if any(len(v)!=3 or any(not math.isfinite(x) for x in v) for v in nodes.values()):raise ValueError('nonfinite native state')
        if count==1 and max(abs(nodes[i][k]-v[k]) for i,v in initial.items() for k in range(3))>1e-6:
            raise ValueError('native initial positions differ from generated assets')
        constraints=snap['constraints'];actual=[int(d[1]) for d in constraints]
        if len(actual)!=len(set(actual)) or set(actual)!=fixed:raise ValueError('missing/extra native fixed vertices')
        if max(abs(d[k+2]-initial[int(d[1])][k]) for d in constraints for k in range(3))>1e-10:
            raise ValueError('native position targets differ')
        drift=max(drift,max(abs(nodes[i][k]-initial[i][k]) for i in fixed for k in range(3)))
        motion=max(motion,max(abs(nodes[i][k]-initial[i][k]) for i in set(initial)-fixed for k in range(3)))
        for o in row['observations']:
            if o['kind']=='contact' and o['metric']=='ipc_final_constraint_count' and set(o['subjects'])==ids and o['value']>0:
                contact.append(dict(time=row['time'],constraint_count=o['value']))
    if count!=61 or drift>1e-10 or motion<=1e-6 or not contact:raise ValueError('missing motion/contact, drift or incomplete time')
    return dict(counts,native_samples=count,maximum_fixed_drift_m=drift,maximum_free_coordinate_change_m=motion,
        contact_samples=len(contact),first_contact=contact[0],maximum_pair_constraint_count=max(c['constraint_count'] for c in contact))


def evaluate(root):
    result=load(root/'result.json');issues=[]
    row=dict(case_id='tshirt_contact',status=result['status'],passed=False,source_result_sha256=file_digest(root/'result.json'),
        tokens=result['proposal_budget']['totals']['tokens'],repair_attempts=result.get('repair_attempts',0))
    try:
        plan=load(root/'normalized_plan.json');package=load(root/'compiled_proposal.json')['scene_package']
        findings,shirt,body=audit_plan(plan,package);issues.extend(findings)
        native=audit_native(root);row['native']=native
        if not native['passed']:issues.append('native acceptance incomplete')
        records=sorted((root/'construction/scene_run/execution_records').glob('formal-*.json'),key=lambda p:int(p.stem.split('-')[1]))
        if not records:raise ValueError('no formal execution: autonomous pipeline stopped earlier')
        path=records[-1];record=load(path);out=Path(record['output_dir'])
        if record['returncode']!=0 or record['timed_out']:raise ValueError('last formal execution failed')
        with (out/'observations/observations.jsonl').open() as stream:
            row.update(audit_rows((json.loads(line) for line in stream),load(out/'loaded_components.json'),shirt['role']+'_0',body['role']+'_0'))
        row.update(formal_execution=str(path),check_count=len(package['checks']))
        initial=[load(p) for p in (root/'construction/responses').glob('*.json')]
        actual=[load(p) for p in root.glob('construction_ledger/call_*/response.json')]
        if not initial or any(p not in actual for p in initial):raise ValueError('construction model provenance missing')
        candidate=load(root/'construction/construction_record.json')['candidate']
        if not result.get('repair_attempts') and not any(p.get('mapping')==candidate['mapping'] and p.get('capabilities')==candidate['capabilities']
                and all(Path(candidate['input_files'][k]['path']).read_text()==v for k,v in p.get('files',{}).items()) for p in initial):
            raise ValueError('candidate differs from model response')
        responses=[load(p) for p in root.glob('repair_ledger/call_*/response.json')]
        events=[load(p) for p in (root/'construction/scene_run/events').glob('*.json')]
        if any(e['details']['proposal'] not in responses for e in events if e['event']=='repair_attempt_started'):
            raise ValueError('repair model provenance missing')
        for p in root.glob('*_ledger/call_*/inputs/manifest.json'):
            if set(load(p)['files'])-{'framework_cipc_shell_driver.py','framework_native_cipc.py','config','driver'}:
                raise ValueError('unexpected model source exposure')
        receipts=[load(p) for p in root.glob('*_ledger/call_*/receipt.json')]
        row['actual_model_calls']=sum(bool(r.get('usage',{}).get('input_tokens')) for r in receipts)
        if not receipts or not all(r.get('token_usage_complete') is True for r in receipts):raise ValueError('incomplete token accounting')
    except (ValueError,KeyError,IndexError,FileNotFoundError) as exc:issues.append(str(exc))
    row.update(issues=issues,passed=result['status']=='ACCEPTED' and not issues)
    return row


def prepare(root,repository,build,prior=None):
    if root!=root.resolve() or root.exists():raise ValueError('new canonical batch directory required')
    root.relative_to(ROOT);sources=entry.manifest(repository,build,TEXT)
    for p in [Path(__file__).resolve(),ROOT/'tools/natural_scene_study.py',ROOT/'tools/run_natural_pins_study.py',
              ROOT/'tools/render_msc_closed_loop.py',ROOT/'tools/archive_natural_scene_sources.py',
              repository/'Library/FEM/Shell/DISCRETE_SHELL.h']:
        sources[str(p)]=file_digest(p)
    total=dict(schema_version='execution-budget-v1',root=str(root/'execution_budget'),task_id=root.name,
        limits=dict(tokens=600000,production_runs=1,solver_runs=12,proposal_calls=12,tool_calls=34,active_seconds=14000))
    stages=['author_extract','author_review','construction','repair']
    limits={s:dict(max_tokens_per_call=70000,minimum_tokens_per_call=10000,reserved_tokens=10000) for s in stages[:2]}
    limits.update(construction=dict(max_tokens_per_call=250000,minimum_tokens_per_call=80000,reserved_tokens=80000),
                  repair=dict(max_tokens_per_call=250000,minimum_tokens_per_call=110000,reserved_tokens=110000))
    protocol=dict(schema_version='natural-garment-study-v1',repository=str(repository),build=str(build),
        cases=['tshirt_contact'],text_path=str(TEXT),source_files=sources,execution_budget=total,
        token_allocation=planned_policy(600000,stages,limits),
        scope='User-approved fresh NL-only engineering T-shirt, two shoulder patches and fixed rounded obstacle; no owner candidate takeover.',
        model='gpt-5.6-sol',reasoning_effort='xhigh',skill_mode='off',expected_answers_visible_to_models=False,
        accounting='New shared 600000-token engineering stop line; all attempts retained, no prior assets/answers reused.',
        limitations=['one development case, not statistical reliability','engineering paper template, not arbitrary fashion',
            'assembled 3D native rest geometry, not simulated sewing or UV constitutive reference',
            'template generator shared with geometry reference; independent connectivity/DOF audit is post-run',
            'native contact is sampled final-Newton pair constraints, not a continuous-time collision or wrinkle-quality proof'])
    if prior is not None:
        from tools.archive_natural_scene_sources import verify
        archived=verify(prior);old=load(prior/'report.json');old_protocol=load(prior/'protocol.json')
        if (old_protocol.get('prior_study') or old['all_passed'] or not old['all_cases_evaluated'] or not old['accounting_reconciled']):
            raise ValueError('only a settled original failure may fund one fresh retry')
        if str(repository)!=old_protocol['repository'] or str(build)!=old_protocol['build'] or file_digest(TEXT)!=old_protocol['source_files'][str(TEXT)]:
            raise ValueError('retry must preserve original text and native environment')
        spent=old['budget']['totals'];remaining=old_protocol['execution_budget']['limits']['tokens']-spent['tokens']
        if remaining<250000:raise ValueError('insufficient original token allowance for fresh retry')
        for name in ('report.json','protocol.json','source_snapshot/manifest.json'):
            sources[str(prior/name)]=file_digest(prior/name)
        for key in ('tokens','solver_runs','proposal_calls','active_seconds'):
            total['limits'][key]=old_protocol['execution_budget']['limits'][key]-math.ceil(spent[key])
        protocol.update(schema_version='natural-garment-study-v2',token_allocation=planned_policy(remaining,stages,limits),
            prior_study=dict(root=str(prior),report_sha256=archived['report_sha256'],
                snapshot_manifest_sha256=file_digest(prior/'source_snapshot/manifest.json'),tokens=spent['tokens'],
                original_token_cap=old_protocol['execution_budget']['limits']['tokens']),
            accounting='Costs-only carry from settled framework-observation failure; no new token grant. One additional fresh production/tool allowance; no answer or asset reuse.')
    immutable_json(root/'protocol.json',protocol);ExecutionBudget(total)


def run(root):
    p=load(root/'protocol.json');entry.frozen(p['source_files'])
    with (root/'study.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (root/'report.json').exists():raise ValueError('terminal batch cannot be silently replayed')
        folder=root/'runs/tshirt_contact'
        if folder.exists() and not (folder/'result.json').exists():raise ValueError('interrupted trial needs explicit reconciliation')
        if not folder.exists():
            print(json.dumps(dict(case='tshirt_contact',status='STARTING')),flush=True)
            experiment={k:p[k] for k in ('execution_budget','token_allocation','source_files','scope')}
            entry.run(folder,Path(p['text_path']),Path(p['repository']),Path(p['build']),experiment=experiment)
        entry.frozen(p['source_files']);row=evaluate(folder);immutable_json(root/'evaluation.json',row)
        budget=ExecutionBudget(p['execution_budget']).summary()
        immutable_json(root/'report.json',dict(protocol_sha256=file_digest(root/'protocol.json'),cases=[row],budget=budget,
            all_cases_evaluated=True,all_passed=row['passed'],accounting_reconciled=not any(w['status']=='RESERVED' for w in budget['work'])))
        print(json.dumps({k:row[k] for k in ('status','passed','tokens','issues')}),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('all','prepare','run','render'))
    p.add_argument('--root',required=True);p.add_argument('--prior');p.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    p.add_argument('--build',default=str(ROOT/'output/cipc_native_20260924_CQ3UqC/build'))
    a=p.parse_args();root=Path(a.root).absolute()
    if a.action in ('all','prepare'):prepare(root,Path(a.repository).resolve(),Path(a.build).resolve(),Path(a.prior).resolve() if a.prior else None)
    if a.action in ('all','run'):run(root)
    if a.action in ('all','render'):render(root)
