"""Two fresh NL-only trials: normal, then owner-planted wrong fixed edge.

No old scene, asset, accepted response or owner oracle enters the model.
The wrong-edge trial starts only after post-run audit of the normal trial.
"""
import argparse
import copy
import fcntl
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.stage_token_allocation import planned_policy
from clothbenchagent.text_scene_runtime import PlanConstruction
from tools import run_natural_scene as entry
from tools.natural_scene_study import audit_native

TEXT=ROOT/'docs/development_texts/two_pins_natural_zh_20261106.txt'


def plant_wrong_edge(proposal,instance):
    roles=[r for r,v in instance['roles'].items() if v['mode']=='dynamic_constraint' and v['count']==1]
    if len(roles)!=1: raise ValueError('fault requires one partially fixed singleton')
    role=roles[0];ids=proposal['mapping']['roles'][role]['object_ids']
    altered=copy.deepcopy(proposal);config=json.loads(altered['files']['config'])
    matches=[i for i,o in enumerate(config['objects']) if o['object_id'] in ids]
    if len(matches)!=1: raise ValueError('ambiguous fault target')
    i=matches[0];obj=config['objects'][i]
    if config['schema']!='cipc-world-shell-regions-v7' or obj['mode']!='dynamic_constraint':
        raise ValueError('cannot plant a fault into a different native constraint path')
    before=obj['fixed_selector']['regions']
    if sorted((tuple(b['minimum']),tuple(b['maximum'])) for b in before)!=[((0,0),(0,0)),((1,0),(1,0))]:
        raise ValueError('original model has not proposed the declared edge; do not overwrite its error')
    after=[dict(minimum=[b['minimum'][0],1],maximum=[b['maximum'][0],1]) for b in before]
    obj['fixed_selector']['regions']=after
    altered['files']['config']=json.dumps(config,separators=(',',':'))
    return altered,dict(role=role,object_id=ids[0],pointer='/objects/{}/fixed_selector/regions'.format(i),
        before=before,after=after,original_proposal_digest=digest(proposal),injected_proposal_digest=digest(altered),
        model_authored_fault=False,owner_only=True,checks_changed=False,correct_answer_delivered=False)


class WrongEdgeConstruction(PlanConstruction):
    def _admit(self,proposal,candidate,recovering=False):
        path=self.root.parent/'owner_fault.json'
        if not path.exists() and not recovering and proposal.get('type')=='construction':
            altered,record=plant_wrong_edge(proposal,self.instance)
            immutable_json(self.root.parent/'owner_injected_proposal.json',altered)
            immutable_json(path,record)
            return super()._admit(altered,candidate,recovering)
        if path.exists() and digest(proposal)==load(path)['original_proposal_digest']:
            altered=load(self.root.parent/'owner_injected_proposal.json')
            if digest(altered)!=load(path)['injected_proposal_digest']: raise ValueError('fault evidence changed')
            return super()._admit(altered,candidate,recovering)
        return super()._admit(proposal,candidate,recovering)


def prepare(root,repository,build,prior=None):
    if root!=root.resolve() or root.exists():raise ValueError('new canonical study directory required')
    root.relative_to(ROOT);root.mkdir(parents=True)
    total=dict(schema_version='execution-budget-v1',root=str(root/'execution_budget'),task_id=root.name,
        limits=dict(tokens=600000,production_runs=2,solver_runs=20,proposal_calls=24,tool_calls=68,active_seconds=14000))
    stages=['author_extract','author_review','construction','repair']
    limits={s:dict(max_tokens_per_call=70000,minimum_tokens_per_call=10000,reserved_tokens=10000) for s in stages[:2]}
    limits.update(construction=dict(max_tokens_per_call=250000,minimum_tokens_per_call=80000,reserved_tokens=80000),
        repair=dict(max_tokens_per_call=250000,minimum_tokens_per_call=110000,reserved_tokens=110000))
    sources=entry.manifest(repository,build,TEXT)
    for p in (Path(__file__).resolve(),ROOT/'tools/natural_scene_study.py',ROOT/'tools/render_msc_closed_loop.py',ROOT/'tools/archive_natural_scene_sources.py'):
        sources[str(p)]=file_digest(p)
    protocol=dict(schema_version='natural-pins-study-v1',repository=str(repository),build=str(build),
        text_path=str(TEXT),source_files=sources,execution_budget=total,
        token_allocation=planned_policy(600000,stages,limits),cases=['normal','wrong_edge'],
        scope='user-approved non-MSC NL-only two-corner cloth plus owner-injected wrong-edge repair; fresh assets and actual models',
        expected=dict(object_count=1,size=[1,1],segments=[40,40],center=[0,1.5,0],yaw=0,
            fixed_positions=[[-.5,1.5,-.5],[.5,1.5,-.5]],duration=1.2,gravity=[0,-9.81,0]),
        model='gpt-5.6-sol',reasoning_effort='xhigh',human_takeover=False,skill_mode='off',
        expected_answers_visible_to_models=False,
        accounting='new shared 600000-token engineering stop line, not prior-study balance; all model usage retained; no per-case reset',
        limitations=['development tests, not statistical success rate','no reference wrinkle or calibrated material-accuracy claim'])
    if prior is not None:
        from tools.archive_natural_scene_sources import verify
        archived=verify(prior);old=load(prior/'report.json');old_protocol=load(prior/'protocol.json')
        by_id={r['case_id']:r for r in old['cases']}
        if (old_protocol.get('prior_study') or not old['all_cases_evaluated'] or not old['accounting_reconciled'] or
                not by_id['normal']['passed'] or by_id['wrong_edge']['passed']):
            raise ValueError('one failed-only recovery requires a settled original batch with passing normal case')
        if str(repository)!=old_protocol['repository'] or str(build)!=old_protocol['build'] or file_digest(TEXT)!=old_protocol['source_files'][str(TEXT)]:
            raise ValueError('retry must preserve original text and configured native environment')
        spent=old['budget']['totals']['tokens'];remaining=old_protocol['execution_budget']['limits']['tokens']-spent
        if remaining<220000:raise ValueError('insufficient original token grant for a fresh fault trial')
        for name in ('report.json','protocol.json','source_snapshot/manifest.json'):
            sources[str(prior/name)]=file_digest(prior/name)
        total['limits'].update(tokens=remaining,production_runs=1,solver_runs=12,proposal_calls=12,tool_calls=34)
        protocol.update(schema_version='natural-pins-study-v2',cases=['wrong_edge'],
            token_allocation=planned_policy(remaining,stages,limits),
            prior_study=dict(root=str(prior),report_sha256=archived['report_sha256'],
                snapshot_manifest_sha256=file_digest(prior/'source_snapshot/manifest.json'),tokens=spent,
                original_token_cap=old_protocol['execution_budget']['limits']['tokens']),
            scope='failed wrong-edge case only, fresh autonomous work after diagnostic-format fix; no normal rerun',
            accounting='costs-only carry: original 600000 token cap minus settled first batch; no new token grant; one additional fresh production after checker failure')
    immutable_json(root/'protocol.json',protocol);ExecutionBudget(total)


def evaluate(root,kind):
    result=load(root/'result.json');issues=[]
    row=dict(case_id=kind,status=result['status'],passed=False,source_result_sha256=file_digest(root/'result.json'),
        tokens=result['proposal_budget']['totals']['tokens'],repair_attempts=result.get('repair_attempts',0))
    def require(ok,label):
        if not ok:issues.append(label)
    try:
        plan=load(root/'normalized_plan.json');groups=plan['groups'];require(len(groups)==1,'one cloth only')
        g=groups[0];role=g['role']
        require(g['shape']=='rectangle' and g['count']==1 and g['geometry']==dict(size=[1,1],segments=[40,40]),'geometry intent')
        require(g['placement']==dict(center=[0,1.5,0],step=[0,0,0],yaw=0,yaw_step=0),'placement intent')
        pins=[dict(minimum=[0,0],maximum=[0,0]),dict(minimum=[1,0],maximum=[1,0])]
        require(g['mode']=='dynamic_constraint' and g.get('fixed_regions')==pins,'partial pin intent')
        require(plan['duration']==1.2 and plan['gravity']==[0,-9.81,0] and plan['initial_velocity']==[0,0,0]
            and plan['closed_world'] is True and plan['relations']==[],'global intent')
        package=load(root/'compiled_proposal.json')['scene_package'];checks=package['checks']
        require(all(c['mandatory'] for c in checks),'mandatory declarations')
        for stage,end in (('loaded',0),('probe',.1),('formal',1.2)):
            phase=package['phases'][stage];require(phase['start']==0 and phase['end']==end and phase['max_sample_gap']<=.020000002,'full coverage '+stage)
            found=[c for c in checks if c['predicate_id']=='boundary.rectangular_fixed' and c['stage']==stage]
            require(len(found)==1,'one geometric boundary check '+stage)
            if found:
                p=found[0]['parameters'];ref=p['references'][0]
                require(p['regions']==pins and p['geometry_tolerance']==1e-6 and p['stationary_tolerance']==1e-10 and p['unit']=='m','pin parameters')
                require(ref==dict(selector=dict(role=role,index=0),size=[1,1],segments=[40,40],center=[0,1.5,0],basis_u=[1,0,0],basis_v=[0,0,1],triangulation='backward'),'frozen reference')
                require(set(found[0]['evidence_requirements'])=={'constraint_dofs','vertex_positions'},'pin evidence')
            for pid in ('object.inventory','object.scene_inventory','numerical.finite_state','evidence.coverage'):
                require(any(c['predicate_id']==pid and c['stage']==stage for c in checks),'missing '+pid+' '+stage)
        for pid in ('geometry.rectangular_grid','geometry.mesh_validity','physics.mesh_mass'):
            require(any(c['predicate_id']==pid and c['stage']=='loaded' for c in checks),'missing '+pid)
        native=audit_native(root);row['native']=native;require(native['passed'],'native acceptance')
        # Independent final raw-state witness, not compiler or candidate data.
        records=[(p,load(p)) for p in (root/'construction/scene_run/execution_records').glob('formal-*.json')]
        path,record=next((p,r) for p,r in records if r['returncode']==0 and not r['timed_out'])
        count=0; max_drift=0.; initial=None
        for line in (Path(record['output_dir'])/'observations/observations.jsonl').open():
            r=json.loads(line);snap=r['native_snapshot'];require(abs(r['time']-.02*count)<1e-9,'clock');count+=1
            require(len(snap['nodes'])==1681 and len(snap['triangles'])==3200,'native resolution')
            constraints=snap['constraints'];require(sorted(int(d[1]) for d in constraints)==[0,40],'actual fixed vertices')
            if initial is None:initial={n['id']:n['position'] for n in snap['nodes']}
            nodes={n['id']:n['position'] for n in snap['nodes']}
            for i,target in ((0,[-.5,1.5,-.5]),(40,[.5,1.5,-.5])):
                require(max(abs(a-b) for a,b in zip(initial[i],target))<1e-6,'initial pin position')
                max_drift=max(max_drift,max(abs(a-b) for a,b in zip(nodes[i],initial[i])))
        require(count==61 and max_drift<=1e-10,'full time and fixed drift')
        row.update(formal_execution=str(path),native_samples=count,maximum_pin_drift_m=max_drift,check_count=len(checks))
        originals=[load(p) for p in root.glob('construction_ledger/call_*/response.json')]
        record_c=load(root/'construction/construction_record.json');candidate=record_c['candidate']
        if kind=='normal' and not result.get('repair_attempts'):
            require(any(p.get('mapping')==candidate['mapping'] and p.get('capabilities')==candidate['capabilities'] and
                all(Path(candidate['input_files'][k]['path']).read_text()==v for k,v in p.get('files',{}).items()) for p in originals),'model candidate provenance')
        if kind=='wrong_edge':
            f=load(root/'owner_fault.json');original=next(p for p in originals if digest(p)==f['original_proposal_digest'])
            injected,rebuilt=plant_wrong_edge(original,load(root/'frozen_instance.json'))
            require(f==rebuilt and injected==load(root/'owner_injected_proposal.json'),'fault binding')
            require(any('fixed_loaded' in c for c in native['first_failures']),'wrong edge detected')
            require(bool(native['repair_applied_events']) and result.get('repair_attempts',0)>0,'actual applied repair')
            repaired=json.loads(injected['files']['config']);i=int(f['pointer'].split('/')[2]);repaired['objects'][i]['fixed_selector']['regions']=f['before']
            require(load(candidate['input_files']['config']['path'])==repaired,'only planted field repaired')
            responses=[load(p) for p in root.glob('repair_ledger/call_*/response.json')]
            events=[load(p) for p in (root/'construction/scene_run/events').glob('*.json')]
            attempts=[e['details']['proposal'] for e in events if e['event']=='repair_attempt_started']
            require(bool(responses) and all(p in responses for p in attempts),'actual-model repair provenance')
        receipts=[load(p) for p in root.glob('*_ledger/call_*/receipt.json')]
        row['actual_model_calls']=sum(bool(r.get('usage',{}).get('input_tokens')) for r in receipts)
        require(all(r.get('token_usage_complete') is True for r in receipts),'complete token accounting')
    except (ValueError,KeyError,IndexError,StopIteration,FileNotFoundError) as exc:issues.append(str(exc))
    row.update(issues=issues,passed=result['status']=='ACCEPTED' and not issues)
    return row


def run(root):
    protocol=load(root/'protocol.json');entry.frozen(protocol['source_files'])
    with (root/'study.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        for kind in protocol['cases']:
            entry.frozen(protocol['source_files']);folder=root/'runs'/kind;target=root/'evaluations'/(kind+'.json')
            if target.exists():
                previous=load(target)
                if previous['source_result_sha256']!=file_digest(folder/'result.json'):raise ValueError('evaluated result changed')
                if not previous['passed']:break
                continue
            if folder.exists() and not (folder/'result.json').exists():raise ValueError('interrupted run needs explicit cost reconciliation; no replay')
            if not folder.exists():
                experiment={k:protocol[k] for k in ('execution_budget','token_allocation','source_files','scope')}
                print(json.dumps(dict(case=kind,status='STARTING')),flush=True)
                entry.run(folder,Path(protocol['text_path']),Path(protocol['repository']),Path(protocol['build']),
                    experiment=experiment,construction_class=WrongEdgeConstruction if kind=='wrong_edge' else None)
            entry.frozen(protocol['source_files']);row=evaluate(folder,kind);immutable_json(target,row)
            print(json.dumps({k:row[k] for k in ('case_id','status','passed','tokens','issues')},ensure_ascii=False),flush=True)
            if not row['passed']:break
        rows=[load(root/'evaluations'/(k+'.json')) for k in protocol['cases'] if (root/'evaluations'/(k+'.json')).exists()]
        budget=ExecutionBudget(protocol['execution_budget']).summary()
        report=dict(protocol_sha256=file_digest(root/'protocol.json'),cases=rows,budget=budget,
            all_cases_evaluated=len(rows)==len(protocol['cases']),all_passed=len(rows)==len(protocol['cases']) and all(r['passed'] for r in rows),
            accounting_reconciled=not any(r['status']=='RESERVED' for r in budget['work']))
        if protocol.get('prior_study'):
            report['cumulative_tokens_including_failed_trial']=protocol['prior_study']['tokens']+budget['totals']['tokens']
            report['original_token_cap']=protocol['prior_study']['original_token_cap']
        immutable_json(root/'report.json',report)


def render(root):
    report=load(root/'report.json')
    for row in report['cases']:
        if not row['passed']:continue
        out=root/'runs'/row['case_id']/'preview'
        if out.exists():raise ValueError('new preview folder required')
        with (root/('render_'+row['case_id']+'.log')).open('x') as log:
            subprocess.run(['/usr/local/bin/blender','--background','--factory-startup','--disable-autoexec','--offline-mode',
                '--threads','2','--python-exit-code','19','--python',str(ROOT/'tools/render_msc_closed_loop.py'),'--',
                '--execution',row['formal_execution'],'--output',str(out),'--bright-background','--framing','auto'],
                cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,check=True,timeout=300)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('all','prepare','run','render'))
    p.add_argument('--root',required=True);p.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    p.add_argument('--build',default=str(ROOT/'output/cipc_native_20260924_CQ3UqC/build'))
    p.add_argument('--prior-study',help='Settled archived original batch; retry only its failed wrong-edge trial within remaining token cap')
    a=p.parse_args();root=Path(a.root).absolute()
    if a.prior_study and a.action not in ('all','prepare'):raise ValueError('prior binding is frozen at preparation only')
    if a.action in ('all','prepare'):prepare(root,Path(a.repository).resolve(),Path(a.build).resolve(),Path(a.prior_study).resolve() if a.prior_study else None)
    if a.action in ('all','run'):run(root)
    if a.action in ('all','render'):render(root)


if __name__=='__main__':main()
