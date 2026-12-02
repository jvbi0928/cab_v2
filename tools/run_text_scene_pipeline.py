"""Versioned real text authoring under the same finite downstream budget.

This entry never substitutes an owner-authored package for a failed compiler.
Unresolved authoring stops before assets or native work, with all costs saved.
"""
import argparse
import copy
import datetime
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json,number
from clothbenchagent.contracts.strict_io import exact_fields,load
from clothbenchagent.intent_authoring import author_from_text
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.stage_token_allocation import development_policy,validate
from tools.run_msc_from_zero import provider


def sources(extra=()):
    paths=list((ROOT/'clothbenchagent').rglob('*.py'))+list((ROOT/'clothbenchagent').rglob('*.json'))
    paths += [ROOT/'tools/run_text_scene_pipeline.py',ROOT/'tools/run_msc_from_zero.py',
              ROOT/'docs/production_recipe_api.md',ROOT/'docs/cipc_shell_bridge_api.md',
              ROOT/'docs/development_texts/two_pins_complete_zh.txt']
    paths += [ROOT/name for name in extra]
    return {p.relative_to(ROOT).as_posix():file_digest(p) for p in sorted(paths)}


def amended_request(previous, amendment, request_id):
    """Operator-supplied, append-only clarification; not scientific approval.

    The record documents a conversational acknowledgement. It is not an
    authenticated user signature and cannot approve a model's own output.
    """
    exact_fields(amendment,{'schema_version','parent_request_digest','user_message','append_text'})
    if (amendment['schema_version']!='text-input-amendment-v1' or
            amendment['parent_request_digest']!=digest(previous)):
        raise ValueError('amendment belongs to a different input revision')
    for key in ('user_message','append_text'):
        if not isinstance(amendment[key],str) or not amendment[key].strip() or len(amendment[key])>20000:
            raise ValueError('bounded nonempty amendment text required')
    if not isinstance(request_id,str) or not request_id or request_id==previous['request_id']:
        raise ValueError('amended input requires a new request identity')
    request=copy.deepcopy(previous)
    request['request_id']=request_id
    request['original_text']+='\n\n'+amendment['append_text'].strip()+'\n'
    return request


def retained_costs(root):
    """Read settled prior work without reopening or changing its code identity."""
    plan=verify(root)
    result=load(root/'authoring_summary.json')
    if result['status']!='UNRESOLVED' or result['asset_generation_calls'] or result['solver_executions']:
        raise ValueError('only retained unresolved pre-production authoring may be revised here')
    for name,key in (('execution_budget','work'),('proposal_budget','calls')):
        path=root/name/'budget.sqlite'
        if path.is_symlink() or not path.is_file():raise ValueError('retained journal missing or redirected')
        db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
        try:
            rows=[{'id':r[0],'key':r[1],'request':r[2],'reserved':json.loads(r[3]),
                   'charged':json.loads(r[4]) if r[4] else None,'status':r[5],
                   'receipt':json.loads(r[6]) if r[6] else None} for r in db.execute('SELECT * FROM work ORDER BY id')]
        finally:db.close()
        if (any(r['status']=='RESERVED' or r['charged'] is None for r in rows) or rows!=result[name][key] or
            result[name]['totals']!={k:sum(r['charged'][k] for r in rows) for k in result[name]['totals']}):
            raise ValueError('retained authoring receipts do not match settled durable work')
    hashes={p.relative_to(root).as_posix():file_digest(p) for p in sorted(root.rglob('*'))
            if p.is_file() and not p.name.endswith(('.lock','-shm','-wal'))}
    if any(p.is_symlink() for p in root.rglob('*')):raise ValueError('retained evidence cannot be redirected')
    return plan,result,hashes


def remaining_allocation(total):
    """Explicit new engineering allocation, not a revision of an old baseline."""
    policy=development_policy(total)
    policy['stages']['production']['reserve_after_tokens']=total*2//5
    policy['stages']['construction']['reserve_after_tokens']=total//10
    for stage in ('author_extract','author_review','author_compile'):
        policy['stages'][stage]={'max_tokens_per_call':min(50000,total//5),
            'minimum_tokens_per_call':min(12000,total//10),'reserve_after_tokens':total*3//5}
    return validate(policy,total)


def revision_budgets(root,old,result,allocation_revision=None):
    """New implementation version, unchanged input, cumulative finite grant."""
    campaign=copy.deepcopy(old['campaign']);total=copy.deepcopy(campaign['execution_budget'])
    for k in total['limits']:
        spent=number(result['execution_budget']['totals'][k])
        if spent<0 or k!='active_seconds' and type(spent) is not int:
            raise ValueError('invalid retained execution cost')
        total['limits'][k]-=math.ceil(spent)
    for k,field in (('max_calls','calls'),('max_seconds','seconds'),('max_tokens','tokens')):
        spent=number(result['proposal_budget']['totals'][field])
        if spent<0 or field!='seconds' and type(spent) is not int:
            raise ValueError('invalid retained proposal cost')
        campaign['limits'][k]-=math.ceil(spent)
    if (any(v<0 for v in total['limits'].values()) or campaign['limits']['max_calls']<3 or
            campaign['limits']['max_seconds']<=0 or campaign['limits']['max_tokens']<100000):
        raise ValueError('no cumulative budget for another bounded authoring revision')
    total.update(root=str(root/'execution_budget'),task_id=root.name)
    campaign.update(root=str(root/'proposal_budget'),campaign_id=root.name,execution_budget=total)
    if allocation_revision is not None:
        if allocation_revision!='remaining-cap-v2':raise ValueError('unknown allocation revision')
        campaign['token_allocation']=remaining_allocation(campaign['limits']['max_tokens'])
    for rule in campaign['token_allocation']['stages'].values():
        rule['max_tokens_per_call']=min(rule['max_tokens_per_call'],campaign['limits']['max_tokens'])
    validate(campaign['token_allocation'],campaign['limits']['max_tokens'])
    return campaign


def prepare(root,previous=None,amendment=None):
    if root.exists() or root!=root.resolve():raise ValueError('new canonical output root required')
    root.relative_to(ROOT)
    if shutil.disk_usage(ROOT).free < 5*1024**3:raise ValueError('insufficient disk reserve')
    text=(ROOT/'docs/development_texts/two_pins_complete_zh.txt').read_text()
    request={'schema_version':'production-request-v1','request_id':root.name,'original_text':text,
             'units':'m-s-kg','up_axis':'y','handedness':'right','source_refs':['original_text']}
    total={'schema_version':'execution-budget-v1','root':str(root/'execution_budget'),'task_id':root.name,
           'limits':{'tokens':600000,'production_runs':2,'solver_runs':9,'proposal_calls':12,'tool_calls':24,'active_seconds':12000}}
    allocation=remaining_allocation(600000)
    campaign={'root':str(root/'proposal_budget'),'campaign_id':root.name,'skill_mode':'off',
              'limits':{'max_calls':12,'max_seconds':4500,'max_tokens':600000},
              'execution_budget':total,'token_allocation':validate(allocation,600000)}
    amendment_record=None
    if amendment is not None:
        if previous is None:raise ValueError('amendment requires retained prior work; no fresh grant')
        if amendment!=amendment.resolve() or not amendment.is_file():raise ValueError('canonical amendment file required')
        name=amendment.relative_to(ROOT).as_posix()
        amendment_record={'source':name,'sha256':file_digest(amendment),'value':load(amendment)}
    manifest=sources([amendment_record['source']] if amendment_record else [])
    plan={'schema_version':'text-scene-development-v1','root':str(root),'request':request,'campaign':campaign,
          'source_files':manifest,'user_message':'可以，继续做','token_mode':'enforce','skill_mode':'off',
          'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
          'scope':'Exposed engineering text entry, no existing scene package or answers supplied to readers/compiler.',
          'max_authoring_calls':4,'authoring_seconds':1800,'formal_ready':False,
          'authoring_protocol':'v2','allocation_revision':'remaining-cap-v2',
          'allocation_note':'Repartition only the unspent grant for this new implementation version; old attempts and source snapshots are unchanged. Not a same-policy baseline comparison.',
          'approval_rule':'Compilation remains a draft. No owner approval inferred from two readers agreeing.'}
    if previous is not None:
        if previous!=previous.resolve():raise ValueError('canonical prior revision required')
        previous.relative_to(ROOT)
        old,result,hashes=retained_costs(previous)
        base='docs/development_texts/two_pins_complete_zh.txt'
        if old['source_files'].get(base)!=manifest[base]:
            raise ValueError('base input file changed; retain it and use an explicit append-only amendment')
        plan['request']=copy.deepcopy(old['request'])
        if amendment_record is not None:
            plan['request']=amended_request(old['request'],amendment_record['value'],root.name)
            plan['input_amendment']=amendment_record
            plan['user_message']=amendment_record['value']['user_message']
        plan['campaign']=revision_budgets(root,old,result,plan['allocation_revision'])
        plan['max_authoring_calls']=min(4,plan['campaign']['limits']['max_calls'])
        before=old.get('history',{}).get('cumulative_totals',{})
        cumulative={name:{k:before.get(name,{}).get(k,0)+v for k,v in result[name]['totals'].items()}
                    for name in ('execution_budget','proposal_budget')}
        plan['history']={'root':str(previous),'files':hashes,'cumulative_totals':cumulative,
            'token_usage_complete':result['execution_budget']['token_accounting']['complete'] and
                                   old.get('history',{}).get('token_usage_complete',True),
            'scope':'New implementation/input revision, not a repaired frozen-baseline success. All prior calls/time/tokens deducted; no new total grant.'}
    immutable_json(root/'pipeline_plan.json',plan)
    for name,sha in manifest.items():
        path=root/'source_snapshot'/name;path.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(str(ROOT/name),str(path))
        if file_digest(path)!=sha:raise ValueError('source changed during freeze')
    verify(root,True)
    return plan


def verify(root,executing=False):
    plan=load(root/'pipeline_plan.json')
    if plan['root']!=str(root) or plan['schema_version']!='text-scene-development-v1':raise ValueError('wrong pipeline identity')
    amendment=plan.get('input_amendment')
    if amendment is not None:
        exact_fields(amendment,{'source','sha256','value'})
        name=amendment['source']
        if not isinstance(name,str) or Path(name).is_absolute() or '..' in Path(name).parts:
            raise ValueError('amendment source must remain within the snapshot')
        if not plan.get('history') or plan['source_files'].get(name)!=amendment['sha256']:
            raise ValueError('amendment must bind retained history and frozen source')
        if load(root/'source_snapshot'/name)!=amendment['value']:
            raise ValueError('amendment record differs from frozen source')
    if executing and sources([amendment['source']] if amendment else [])!=plan['source_files']:
        raise ValueError('code changed after freeze; retain and version attempt')
    for name,sha in plan['source_files'].items():
        if file_digest(root/'source_snapshot'/name)!=sha:raise ValueError('retained source changed')
    if plan.get('history'):
        previous=Path(plan['history']['root']);old,result,hashes=retained_costs(previous)
        if hashes!=plan['history']['files'] or revision_budgets(root,old,result,plan.get('allocation_revision'))!=plan['campaign']:
            raise ValueError('retained history or cumulative budget changed')
        expected=(amended_request(old['request'],amendment['value'],root.name) if amendment else old['request'])
        if expected!=plan['request']:raise ValueError('revision changed original input outside the explicit amendment')
    return plan


def author(root):
    plan=verify(root,True)
    if (root/'authoring').exists():raise ValueError('authoring already attempted; no implicit retry')
    access={'repository_root':str(ROOT),'file_ids':{'unused':'source'},'max_file_bytes':1024,'max_total_bytes':1024}
    providers={}
    for stage in ('author_extract','author_review','author_compile'):
        docs=([ROOT/'docs/production_recipe_api.md',ROOT/'clothbenchagent/schemas/scene_package.schema.json',
               ROOT/'clothbenchagent/scene_production.py'] if stage=='author_compile' else [])
        providers[stage]=provider(root,stage,digest(plan['request']),plan['campaign'],access,docs)
    result=author_from_text(plan['request']['original_text'],plan['request']['request_id'],
        providers['author_extract'],providers['author_compile'],providers['author_review'],root/'authoring',
        max_calls=plan['max_authoring_calls'],max_seconds=plan['authoring_seconds'],protocol_version=plan.get('authoring_protocol','v1'))
    verify(root,True)
    shared=providers['author_extract'].summary();total=ExecutionBudget(plan['campaign']['execution_budget']).summary()
    summary={k:result[k] for k in ('status','agent_calls','agent_seconds','agent_tokens','issues','execution_ready','protocol_version','canonical_intent_ready')}
    summary.update(proposal_budget=shared,execution_budget=total,source_snapshot_verified=True,
                   model_authored_compilation=(root/'authoring/production_proposal.draft.json').exists(),
                   approval_generated=False,asset_generation_calls=0,solver_executions=0)
    before=plan.get('history',{}).get('cumulative_totals',{})
    summary['cumulative_totals']={name:{k:before.get(name,{}).get(k,0)+v for k,v in summary[name]['totals'].items()}
                                  for name in ('execution_budget','proposal_budget')}
    summary['cumulative_token_usage_complete']=total['token_accounting']['complete'] and plan.get('history',{}).get('token_usage_complete',True)
    immutable_json(root/'authoring_summary.json',summary)
    print(json.dumps({k:v for k,v in summary.items() if k not in ('proposal_budget','execution_budget','issues')},ensure_ascii=False),flush=True)
    print(json.dumps({'issue_count':len(summary['issues']),'issue_codes':sorted({i['code'] for i in summary['issues']})},ensure_ascii=False),flush=True)
    return result['status']=='DRAFT_REQUIRES_OWNER_REVIEW'


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('prepare','author','validate'))
    p.add_argument('--root');p.add_argument('--previous');p.add_argument('--amendment',help='Append-only clarification JSON; requires --previous')
    p.add_argument('--execute',action='store_true');a=p.parse_args()
    if a.amendment and a.action!='prepare':p.error('--amendment is only accepted by prepare')
    if a.action=='validate':
        folder=ROOT/'output/text_pipeline_validation_20261104';index=len(list(folder.glob('optin_*.xml')))+1
        return subprocess.call([sys.executable,'-B','-m','pytest','-q','tests/test_stage_token_allocation.py',
            'tests/test_shared_proposal_budget.py','tests/test_execution_budget.py','tests/test_intent_authoring.py',
            'tests/test_production_output_races.py','tests/test_codex_monitor.py','tests/test_rectangular_grid.py',
            'tests/test_text_pipeline_revision.py','--tb=short','--junitxml='+str(folder/('optin_%03d.xml'%index))],
            cwd=str(ROOT),env=dict(os.environ,CBA_RUN_BLENDER_TESTS='1',CBA_RUN_ISOLATION_TESTS='1'))
    if not a.root:p.error('--root required')
    root=Path(a.root).absolute()
    if a.action=='prepare':
        prepare(root,Path(a.previous).absolute() if a.previous else None,Path(a.amendment).absolute() if a.amendment else None)
        return 0
    if not a.execute:p.error('--execute required for real model authoring')
    return 0 if author(root) else 2


if __name__=='__main__':sys.exit(main())
