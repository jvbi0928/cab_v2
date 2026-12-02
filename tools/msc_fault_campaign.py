"""Three declared fault domains; real providers, owner-known interventions.

Reuses a verified baseline's assets. Never claims faults are model-authored or
these are fresh-asset replications. All corrections must come from the model.
"""
import argparse
import copy
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.scene_verifier.session import SceneSession
from clothbenchagent.scene_verifier.versioning import checker_code_digest
from tools.run_msc_from_zero import provider
from tools.test_msc_real_model_reliability import inventory, relocate, plant
from tools.report_msc_from_zero import audit as audit_fresh

CASES = ('construction_admission', 'constraint_mapping', 'execution_input')


def code_identity():
    return {p.relative_to(ROOT).as_posix(): file_digest(p)
            for p in sorted((ROOT/'clothbenchagent').rglob('*.py'))}


def total_policy(folder, previous=None):
    limits = dict(production_runs=0, solver_runs=6, proposal_calls=4,
                  tool_calls=0, tokens=600000, active_seconds=6600)
    if previous:
        # The previous authority already carries earlier revisions' costs.
        # Starting again from the original limits would refund older work.
        limits = dict(previous['execution_budget']['authority']['limits'])
        for key, value in previous['execution_budget']['totals'].items():
            if key != 'tokens':
                limits[key] -= math.ceil(value) if key == 'active_seconds' else value
    if any(v < 0 for v in limits.values()):
        raise ValueError('previous work exhausted original allocation')
    return dict(schema_version='execution-budget-v1', root=str(folder/'execution_budget'),
                task_id=folder.parent.name, token_mode='observe_only', limits=limits)


def materialize_case(root, name, revision, previous=None):
    authority = load(root/'protocol.json')
    baseline = Path(authority['baseline_root'])
    original = load(baseline/'construction/construction_record.json')['candidate']
    folder = root/name/revision
    folder.mkdir(parents=True, exist_ok=False)
    total = total_policy(folder, previous)
    proposal_limits = previous['proposal_budget']['limits'] if previous else dict(calls=4,seconds=1800,tokens=600000)
    campaign = dict(root=str(folder/'proposal_budget'), campaign_id=name, skill_mode='off',
        token_mode='observe_only', execution_budget=total,
        limits=dict(max_calls=proposal_limits['calls']-(previous['proposal_budget']['totals']['calls'] if previous else 0),
                    max_seconds=proposal_limits['seconds']-(math.ceil(previous['proposal_budget']['totals']['seconds']) if previous else 0),
                    max_tokens=proposal_limits['tokens']))
    if min(campaign['limits'].values()) <= 0:
        raise ValueError('previous work exhausted model allocation')
    instance = load(baseline/'frozen_instance.json')
    immutable_json(folder/'instance.json', instance)
    immutable_json(folder/'campaign.json', campaign)
    if name == 'construction_admission':
        policy = copy.deepcopy(load(baseline/'autonomous_construction_policy.json'))
        policy['candidate_namespace'] = folder.relative_to(ROOT).as_posix()+'/candidates'
        policy['plan']['execution_budget'] = total
        immutable_json(folder/'policy.json', policy)
        immutable_json(folder/'material_contract.json', load(baseline/'material_contract.json'))
        fault = dict(kind='mapping_field_corruption_before_first_admission',
                     pointer='/mapping/roles/loading_body/field_path', after='objects[].unknown_motion_mode',
                     original_model_response_retained=True)
    else:
        candidate = folder/'candidate'
        candidate.mkdir()
        config = load(original['input_files']['config']['path'])
        if name == 'constraint_mapping':
            faulty, fault = plant(config, 'base', 'free_dynamics')
        else:
            faulty = copy.deepcopy(config)
            i = next(i for i,o in enumerate(config['objects']) if o['object_id']=='ball')
            # Same nonexistent path in every revision, not a changed fault.
            missing = root/name/'missing_input/ball.vtk'
            if missing.exists(): raise ValueError('fault requires an absent input path')
            faulty['objects'][i]['path'] = str(missing)
            fault = dict(pointer='/objects/{}/path'.format(i), original_value=config['objects'][i]['path'],
                         planted_value=str(missing), object_id='ball')
        immutable_json(candidate/'config.json', faulty)
        immutable_json(folder/'initial_config.json', faulty)
        (candidate/'driver.py').write_bytes(Path(original['input_files']['driver']['path']).read_bytes())
        files = copy.deepcopy(original['input_files'])
        files['config'] = dict(category='config', path=str(candidate/'config.json'))
        files['driver'] = dict(category='source', path=str(candidate/'driver.py'), sha256=file_digest(candidate/'driver.py'))
        old = Path(original['input_files']['driver']['path']).relative_to(ROOT).as_posix()
        new = (candidate/'driver.py').relative_to(ROOT).as_posix()
        mapping, capabilities = [relocate(original[k], old, new) for k in ('mapping','capabilities')]
        plan = copy.deepcopy(original['plan'])
        plan['execution_budget'] = total
        if name == 'execution_input':
            # Permission binds every path to its already-frozen asset. No
            # correct replacement string or faulty object is labelled here.
            plan['repair_policy'] = {'allowed_json_fields':{}, 'asset_path_repairs':[
                {'file_id':'config', 'pointer':'/objects/{}/path'.format(i),
                 'asset_file_id':obj['object_id'], 'asset_id':obj['object_id']}
                for i,obj in enumerate(config['objects'])]}
        for stage in plan['stages'].values():
            stage['argv'] = [files['driver']['path'] if v==original['input_files']['driver']['path'] else
                             files['config']['path'] if v==original['input_files']['config']['path'] else v
                             for v in stage['argv']]
            stage['cwd'] = str(candidate)
        for key,value in (('input_inventory',files),('mapping',mapping),('capabilities',capabilities),('plan',plan)):
            immutable_json(folder/(key+'.json'),value)
        fault.update(initial_config_digest=digest(faulty), correct_config_digest=digest(config))
    immutable_json(folder/'fault_manifest.json', dict(fault, owner_only=True,
        model_authored_fault=False, reused_assets=True, checks_and_thresholds_changed=False,
        correct_answer_delivered=False))
    immutable_json(folder/'revision.json', dict(code=code_identity(), checker_digest=checker_code_digest(),
        harness_sha256=file_digest(Path(__file__)), previous_result=previous,
        scope='bounded engineering fault recovery, not blind benchmark'))
    return folder


def prepare(root, baseline):
    if root.exists(): raise ValueError('new campaign root required')
    proof = audit_fresh(baseline)
    if not proof['engineering_full_flow_success']: raise ValueError('verified real baseline required')
    root.mkdir(parents=True)
    immutable_json(root/'protocol.json', dict(schema_version='msc-three-domain-fault-study-v1',
        user_message='可以，做吧', approval_context='先做构建不合法、约束不符、执行失败三种故障注入，修复公共缺陷后单独复测，再扩场景。',
        cases=list(CASES), fixed_denominator=3, baseline_root=str(baseline),
        baseline_inventory=inventory(baseline), skill_mode='off', token_mode='observe_only',
        model='gpt-5.6-sol', reasoning_effort='xhigh', physical_window_seconds=1.2,
        revision_policy='retain failures; only explicit code-fix revisions with prior costs subtracted; never overwrite results',
        interpretation='each fault domain has one initial trial; post-fix retests are separately labelled, not extra successes',
        no_candidate_takeover=True, token_scope='all model calls, excluding outer coding conversation and prior baseline'))
    for name in CASES: materialize_case(root,name,'v1')
    print(json.dumps({'prepared':str(root),'cases':list(CASES)}),flush=True)


class AdmissionInjection(SceneConstruction):
    """Mutate only the admission input; keep actual model response intact."""
    def _admit(self, proposal, candidate, recovering=False):
        manifest_path = self.root.parent/'admission_intervention.json'
        if not manifest_path.exists() and isinstance(proposal,dict) and proposal.get('type')=='construction':
            injected = copy.deepcopy(proposal)
            before = injected['mapping']['roles']['loading_body']['field_path']
            injected['mapping']['roles']['loading_body']['field_path'] = 'objects[].unknown_motion_mode'
            immutable_json(manifest_path, dict(original_digest=digest(proposal), injected_digest=digest(injected),
                before=before, after='objects[].unknown_motion_mode', candidate=str(candidate),
                scope='owner intervention before normal admission, not a model-generated mistake'))
            immutable_json(self.root.parent/'injected_proposal.json',injected)
            return super()._admit(injected,candidate,recovering)
        return super()._admit(proposal,candidate,recovering)


def verify_revision(root,folder):
    authority = load(root/'protocol.json')
    if inventory(Path(authority['baseline_root'])) != authority['baseline_inventory']:
        raise ValueError('baseline evidence changed')
    frozen = load(folder/'revision.json')
    if frozen['code'] != code_identity() or frozen['harness_sha256'] != file_digest(Path(__file__)):
        raise ValueError('implementation changed: preserve trial and explicitly prepare a new revision')
    if (folder/'result.json').exists() or (folder/'pipeline_error.json').exists():
        raise ValueError('trial is terminal; cannot overwrite or silently repeat')


def revise(root,name,revision,previous_revision):
    previous_folder = root/name/previous_revision
    path = previous_folder/'result.json'
    previous = load(path)
    if previous.get('status') == 'ACCEPTED': raise ValueError('successful trials cannot be replaced')
    folder = materialize_case(root,name,revision,previous)
    immutable_json(folder/'amendment.json',dict(previous_root=str(previous_folder),
        previous_result_sha256=file_digest(path), previous_inventory=inventory(previous_folder),
        reason='explicit framework repair after retained real failure; no added allowance'))
    print(json.dumps({'revision':str(folder),'costs_carried':True}),flush=True)


def refresh_unstarted(root,name,revision,previous_revision):
    previous_folder=root/name/previous_revision
    expected={'instance.json','campaign.json','policy.json','material_contract.json','fault_manifest.json','revision.json'} if name=='construction_admission' else {
        'instance.json','campaign.json','input_inventory.json','mapping.json','capabilities.json','plan.json',
        'initial_config.json','fault_manifest.json','revision.json','candidate/config.json','candidate/driver.py'}
    existing=inventory(previous_folder)
    if set(existing)!=expected:
        raise ValueError('unstarted revision has runtime activity; preserve and carry actual costs instead')
    folder=materialize_case(root,name,revision)
    immutable_json(folder/'amendment.json',dict(previous_root=str(previous_folder),previous_inventory=existing,
        reason='framework fix before this domain was started; old preparation preserved, no model/solver work discarded',
        previous_started=False))
    print(json.dumps({'prepared_new_revision':str(folder),'previous_started':False}),flush=True)


def run(root,name,revision):
    folder = root/name/revision
    verify_revision(root,folder)
    instance, campaign = load(folder/'instance.json'), load(folder/'campaign.json')
    access = dict(repository_root=str(ROOT), file_ids={k:v for k,v in (
        ('bridge_cipc_scene_driver.py','source'),('bridge_native_cipc.py','source'),('config','config'),('driver','source'))},
        max_file_bytes=256*1024,max_total_bytes=768*1024)
    docs = [ROOT/'clothbenchagent/capability_graph/adapter_check.py',ROOT/'clothbenchagent/capability_graph/operations.py']
    if name=='construction_admission': docs.append(folder/'material_contract.json')
    models = {stage:provider(folder,stage,instance['instance_digest'],campaign,access,docs) for stage in
              (('construction','repair') if name=='construction_admission' else ('repair',))}
    first = next(iter(models.values()))
    try:
        if name=='construction_admission':
            owner = AdmissionInjection(folder/'construction',instance,ROOT,load(folder/'policy.json'),'off')
            result = owner.run(models['construction'],True,models['repair'])
            scene = folder/'construction/scene_run'
        else:
            owner = SceneSession(folder/'session',instance,load(folder/'input_inventory.json'),
                load(folder/'mapping.json'),load(folder/'capabilities.json'),load(folder/'plan.json'),ROOT,skill_mode='off')
            result = owner.run(models['repair'])
            scene = owner.root
        summary = {k:result.get(k) for k in ('status','reason','agent_calls','agent_seconds',
            'solver_executions','solver_seconds','repair_attempts')}
        summary.update(scene_run_dir=str(scene), proposal_budget=first.summary(),
            execution_budget=ExecutionBudget(campaign['execution_budget']).summary(),
            skill_mode='off',token_mode='observe_only', experiment_type='owner_injected_fault_real_model_recovery')
        immutable_json(folder/'result.json',summary)
        print(json.dumps({k:v for k,v in summary.items() if k not in ('proposal_budget','execution_budget')},ensure_ascii=False),flush=True)
        return 0 if result['status']=='ACCEPTED' else 1
    except Exception as exc:
        immutable_json(folder/'pipeline_error.json',dict(error=str(exc),type=type(exc).__name__,
            proposal_budget=first.summary(),execution_budget=ExecutionBudget(campaign['execution_budget']).summary()))
        raise


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('prepare','run','run-all','revise','refresh-unstarted'))
    p.add_argument('--root',required=True); p.add_argument('--baseline')
    p.add_argument('--case',choices=CASES); p.add_argument('--revision',default='v1')
    p.add_argument('--previous-revision')
    a=p.parse_args(); root=Path(a.root).resolve()
    if a.action=='prepare':
        if not a.baseline:p.error('--baseline required')
        prepare(root,Path(a.baseline).resolve())
    elif a.action in ('revise','refresh-unstarted'):
        if not a.case or not a.previous_revision:p.error('--case and --previous-revision required')
        (revise if a.action=='revise' else refresh_unstarted)(root,a.case,a.revision,a.previous_revision)
    elif a.action=='run-all':
        for name in CASES:
            folder=root/name/a.revision
            if any((folder/part).exists() for part in ('session','construction','result.json','pipeline_error.json')):
                p.error('run-all requires three unstarted revisions; no silent rerun')
        failures=[]
        for name in CASES:
            print(json.dumps({'case_started':name,'revision':a.revision}),flush=True)
            try:
                if run(root,name,a.revision)!=0:failures.append(name)
            except Exception as exc:
                failures.append(name)
                immutable_json(root/(name+'_'+a.revision+'_batch_exception.json'),
                               {'error':str(exc),'type':type(exc).__name__})
                print(json.dumps({'case_error':name,'error':str(exc)}),flush=True)
        print(json.dumps({'batch_finished':True,'failed_cases':failures}),flush=True)
        sys.exit(1 if failures else 0)
    else:
        if not a.case:p.error('--case required')
        sys.exit(run(root,a.case,a.revision))
