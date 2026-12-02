"""Resume a produced text scene after a model-delivery failure, not regenerate it.

The meshes are the fresh outputs of the SAME text trial. No native result or
candidate configuration is reused. Separate implementation-version journals
deduct all settled work and retain the original failed construction attempt.
"""
import argparse
import copy
import json
import math
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json,instantiate_task
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.scene_production import verified_production_binding
from clothbenchagent.asset_briefing import mesh_briefing
from clothbenchagent.stage_token_allocation import validate
from tools.run_text_e2e import verify
from tools.retry_text_compilation import settled_costs
from tools.run_msc_from_zero import provider
from tools.run_text_native_pipeline import ExactNativeConstruction,native_policy,construction_docs,material_from_facts,NATIVE


def remaining_campaign(target,plan,result):
    c=copy.deepcopy(plan['campaign']);total=c['execution_budget']
    for name,value in result['execution_budget']['totals'].items():total['limits'][name]-=math.ceil(value)
    for name,value in result['proposal_budget']['totals'].items():c['limits']['max_'+name]-=math.ceil(value)
    if (any(v<0 for v in total['limits'].values()) or c['limits']['max_calls']<1 or
            c['limits']['max_seconds']<1 or c['limits']['max_tokens']<12000):
        raise ValueError('no remaining original native construction allowance')
    total.update(root=str(target/'execution_budget'),task_id=target.name)
    c.update(root=str(target/'proposal_budget'),campaign_id=target.name)
    available=c['limits']['max_tokens']
    c['token_allocation']=validate(dict(schema_version='stage-token-allocation-v1',stages={
        'construction':dict(max_tokens_per_call=available,minimum_tokens_per_call=12000,
                           reserve_after_tokens=min(40000,available-12000)),
        'repair':dict(max_tokens_per_call=available,minimum_tokens_per_call=12000,reserve_after_tokens=0)}),available)
    return c


def run(source,target,profile_root):
    if target.exists() or target!=target.resolve():raise ValueError('fresh continuation root required')
    target.relative_to(ROOT)
    if shutil.disk_usage(ROOT).free<5*1024**3:raise ValueError('insufficient disk reserve')
    plan=verify(source,False);old=source/'downstream';previous=load(old/'result.json')
    if (previous['status']!='ERROR' or previous.get('solver_executions')!=0 or previous.get('scene_run_dir') is not None):
        raise ValueError('only failed pre-native construction can resume here')
    changes={name:dict(before=sha,after=file_digest(ROOT/name)) for name,sha in plan['source_files'].items()
             if file_digest(ROOT/name)!=sha}
    if set(changes)-{'clothbenchagent/model_context.py','clothbenchagent/codex_monitor.py'}:
        raise ValueError('this continuation permits model delivery changes only')
    settled_costs(source,previous)
    production=old/'production';instance=load(old/'frozen_instance.json')
    registration=load(production/'registration_receipt.json')
    replay=instantiate_task(registration['registered_package'],{},production)
    if replay!=instance:raise ValueError('produced task differs from retained frozen instance')
    binding=dict(root=str(production),result_sha256=file_digest(production/'production_result.json'),
                 receipt_sha256=file_digest(production/'registration_receipt.json'))
    verified_production_binding(binding,instance)
    campaign=remaining_campaign(target,plan,previous)
    cumulative=copy.deepcopy(plan['continuation']['cumulative_costs'])
    for name in cumulative:
        for key,value in previous[name]['totals'].items():cumulative[name]['totals'][key]+=value
    paths=list((ROOT/'clothbenchagent').rglob('*.py'))+[Path(__file__).resolve(),ROOT/'tools/run_text_native_pipeline.py',
        ROOT/'tools/run_msc_from_zero.py',ROOT/'tools/launch_cipc_native.py',profile_root/'profile.json']
    frozen={str(p):file_digest(p) for p in paths}
    retained={str(p):file_digest(p) for p in (old/'result.json',old/'frozen_instance.json',source/'plan.json',
        source/'reviewed_compilation.json',source/'owner_review.json',source/'authoring/production_proposal.draft.json')}
    authority=dict(schema_version='text-native-stage-continuation-v1',source_root=str(source),source_changes=changes,
        campaign=campaign,prior_cumulative_costs=cumulative,retained_records=retained,source_files=frozen,
        production_binding=binding,reuse='Fresh assets from this same text trial only; no historical mesh or native result.',
        original_construction_status='ERROR',original_result_reclassified=False,scientific_signoff=False,
        user_authorization='Continue the approved complete two-pin text-to-native engineering trial; unchanged total limits.')
    immutable_json(target/'continuation_plan.json',authority)
    downstream=target/'downstream';downstream.mkdir()
    request=load(source/'request.json');intent=load(source/'authoring/canonical_intent.json')
    material=material_from_facts(intent)
    if material!=load(old/'material_contract.json'):raise ValueError('source material changed')
    for name,value in [('request.json',request),('material_contract.json',material),('frozen_instance.json',instance)]:
        immutable_json(downstream/name,value)
    immutable_json(downstream/'public_asset_briefing.json',[mesh_briefing(production/a['path'],a['sha256'],
        a['format_profile'],'m','world') for a in instance['assets'] if a['visibility']=='construction'])
    def check_frozen():
        if any(file_digest(p)!=sha for p,sha in dict(frozen,**retained).items()):
            raise ValueError('continuation source or retained evidence changed')
        verified_production_binding(binding,instance)
        settled_costs(source,previous)
    providers={}
    try:
        policy,access=native_policy(downstream,production,instance,campaign['execution_budget'],material,profile_root)
        immutable_json(downstream/'construction_policy.json',policy)
        docs=construction_docs(downstream)+[ROOT/'clothbenchagent/cipc_shell_driver.py',ROOT/'clothbenchagent/native_cipc.py',
                                         ROOT/'docs/text_native_execution_api.md']
        providers={stage:provider(downstream,stage,instance['instance_digest'],campaign,access,docs)
                   for stage in ('construction','repair')}
        check_frozen()
        result=ExactNativeConstruction(downstream/'construction',instance,NATIVE,policy,'off').run(
            providers['construction'],True,providers['repair'])
        check_frozen()
        summary={k:result.get(k) for k in ('status','reason','agent_calls','agent_seconds','solver_executions',
            'solver_seconds','repair_attempts','scene_run_dir')}
        costs=ExecutionBudget(campaign['execution_budget']).summary()
        summary.update(execution_budget=costs,proposal_budget=providers['construction'].summary(),
            cumulative_accounted_tokens=cumulative['execution_budget']['totals']['tokens']+costs['totals']['tokens'],
            exact_cumulative_tokens=None,production_root=str(production),new_production_runs=costs['totals']['production_runs'],
            model_compiled_scene=True,candidate_takeover=False,scientific_signoff=False)
        immutable_json(target/'result.json',summary)
        print(json.dumps({k:v for k,v in summary.items() if not k.endswith('budget')},ensure_ascii=False),flush=True)
        return summary['status']=='ACCEPTED'
    except Exception as exc:
        immutable_json(target/'pipeline_error.json',dict(status='ERROR',type=type(exc).__name__,error=str(exc),
            execution_budget=ExecutionBudget(campaign['execution_budget']).summary(),
            proposal_budget=providers['construction'].summary() if providers else None,candidate_takeover=False))
        raise


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',required=True);p.add_argument('--root',required=True)
    p.add_argument('--profile-root',required=True);p.add_argument('--execute',action='store_true');a=p.parse_args()
    if not a.execute:p.error('--execute required for real model/native continuation')
    sys.exit(0 if run(Path(a.source).absolute(),Path(a.root).absolute(),Path(a.profile_root).absolute()) else 2)
