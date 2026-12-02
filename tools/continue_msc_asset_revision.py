"""Explicit one-off continuation after a pre-production controller format fix.

Does not rerun or overwrite the original failure, and does not refresh budgets.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.asset_revision import tree_hashes,revised_package,remaining_budgets,check_rebuild_authority
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from tools.msc_asset_revision import recover_existing,next_version
from tools.report_msc_reliability import token_usage


def run(trial):
    initial=trial/'initial'; target=trial/'revision_fixed'
    if target.exists() or (trial/'continuation_amendment.json').exists():
        raise ValueError('one-off continuation already exists; use explicit receipt reconciliation')
    protocol=load(trial/'protocol.json'); error=load(trial/'pipeline_error.json')
    if load(initial/'result.json')['status']!='FAIL': raise ValueError('retained failed initial construction required')
    if set(p.name for p in (trial/'revision_1').iterdir())!={'PAUSED_BEFORE_START.md'}:
        raise ValueError('paused revision contains unaccounted work')
    total=ExecutionBudget(protocol['execution_budget'])
    before=total.summary()
    if before!=error['execution_budget'] or any(w['status']=='RESERVED' for w in before['work']):
        raise ValueError('initial budget changed or work is unknown')
    if (total.root/'asset_revision_budget').exists(): raise ValueError('revision already reserved')
    snapshot=trial/'initial_controller_snapshot.tar'
    with tarfile.open(str(snapshot),'r') as archive:
        for name,key in (('clothbenchagent/asset_revision.py','controller_sha256'),
                         ('tools/msc_asset_revision.py','harness_sha256')):
            if hashlib.sha256(archive.extractfile(name).read()).hexdigest()!=protocol[key]:
                raise ValueError('original controller snapshot does not match initial protocol')
    instance=load(initial/'frozen_instance.json'); card=load(initial/'construction/scene_run/run_card.json')
    version=next_version(instance['package_version'])
    revised_package(load(initial/'production/proposal.json'),version,remaining_budgets(instance,card))
    check_rebuild_authority(load(initial/'construction/scene_run/execution_plan.json'),
        load(initial/'construction/scene_run/input_inventory.json'),load(initial/'autonomous_construction_policy.json'))
    immutable_json(trial/'continuation_amendment.json',{
        'schema_version':'msc-asset-revision-continuation-v1','initial_protocol_sha256':file_digest(trial/'protocol.json'),
        'old_controller_snapshot_sha256':file_digest(snapshot),'initial_error_sha256':file_digest(trial/'pipeline_error.json'),
        'reason':'Owner paused before upstream work: initial suffix package version was incompatible with existing numeric-semver registration. Fixed version preflight and authority guards; no candidate or tolerance edits.',
        'intervention':'owner code repair between completed initial native failure and first asset revision; not an uninterrupted autonomous trial',
        'initial_result_sha256':file_digest(initial/'result.json'),'initial_files':tree_hashes(initial),
        'paused_revision_files':tree_hashes(trial/'revision_1'),'new_package_version':version,
        'target':str(target),'execution_budget_before':before,
        'code':{p:file_digest(ROOT/p) for p in ('clothbenchagent/asset_revision.py','tools/msc_asset_revision.py',
            'tools/continue_msc_asset_revision.py')},'budget_reset':False,'initial_recipe_authorship':'owner-planted retained variant'})
    try:
        result=recover_existing(initial,target,{'author':'execution owner under user-approved continuation',
            'scope':'one asset revision with unchanged physics/checks, new numeric version and original remaining budgets',
            'amendment_sha256':file_digest(trial/'continuation_amendment.json')})
        immutable_json(trial/'continuation_result.json',{'revision_result':result,
            'actual_usage':{'initial':token_usage(initial),'revision':token_usage(target)},
            'execution_budget':total.summary(),'initial_failure_preserved':True,'owner_intervention_disclosed':True})
        print(json.dumps({'status':result['status'],'reason':result['reason'],'usage':total.summary()['totals']},ensure_ascii=False),flush=True)
        return 0 if result['status']=='ACCEPTED' else 1
    except Exception as exc:
        immutable_json(trial/'continuation_error.json',{'type':type(exc).__name__,'error':str(exc),
            'execution_budget':total.summary(),'actual_usage':{'initial':token_usage(initial),'revision':token_usage(target)}})
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trial',required=True); parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if not args.execute: parser.error('actual model/Blender/native continuation requires --execute')
    sys.exit(run(Path(args.trial).resolve()))
