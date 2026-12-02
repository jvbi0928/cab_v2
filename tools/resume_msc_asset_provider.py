"""Reconcile a proved zero-call provider preflight failure, preserving all bytes."""
import argparse
import json
from pathlib import Path
import shutil
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.asset_revision import AssetRevisionWorkflow,tree_hashes
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from tools.msc_asset_revision import recover_existing
from tools.report_msc_reliability import token_usage


def empty_journal(root):
    path=root/'budget.sqlite'
    if path.exists():
        with sqlite3.connect(str(path)) as db:
            if db.execute('SELECT count(*) FROM work').fetchone()[0]:
                raise ValueError('journal contains work; never reset an attempted call')
    if any(root.glob('call_*')) or any(root.glob('work_*')):
        raise ValueError('unaccounted invocation artifacts')


def run(trial):
    root=trial/'revision_fixed'; archive=root/'provider_preflight_failure'
    if archive.exists(): raise ValueError('one-off reconciliation already performed')
    workflow=AssetRevisionWorkflow(root)
    error=load(trial/'continuation_error.json')
    if error['error']!='explicit source IDs and categories required': raise ValueError('unexpected failure')
    if workflow.total.summary()!=error['execution_budget']: raise ValueError('leaf work progressed')
    command=load(root/'production_command.json')
    if command['campaign']!=workflow.authority['campaign']: raise ValueError('foreign campaign')
    spec=load(command['provider']['command_file'])
    if spec['candidate_access']['file_ids']!={}: raise ValueError('not the declared empty source policy')
    for name in ('production_ledger','proposal_budget'): empty_journal(root/name)
    immutable_json(trial/'provider_reconciliation.json',{'schema_version':'zero-call-provider-reconciliation-v1',
        'reason':'Provider validation refused empty source ID policy before any invocation. Declare production_api as source; approved API document is still delivered through the original read-only doc mount.',
        'continuation_error_sha256':file_digest(trial/'continuation_error.json'),
        'unchanged_controller_sha256':file_digest(ROOT/'clothbenchagent/asset_revision.py'),
        'new_harness_sha256':file_digest(ROOT/'tools/msc_asset_revision.py'),
        'old_harness_sha256':load(trial/'continuation_amendment.json')['code']['tools/msc_asset_revision.py'],
        'execution_budget_before':workflow.total.summary(),'revision_rows':workflow.journal.rows(),
        'old_files':{name:tree_hashes(root/name) if (root/name).is_dir() else {str(root/name):file_digest(root/name)}
            for name in ('production_command.json','production_provider','production_ledger','proposal_budget')},
        'scope':'exact zero-call adapter artifacts archived; original global and revision ledgers untouched; not an autonomous no-intervention success'})
    archive.mkdir()
    for name in ('production_command.json','production_provider','production_ledger','proposal_budget'):
        shutil.move(str(root/name),str(archive/name))
    try:
        result=recover_existing(trial/'initial',root,{'unused':'existing authority retained'})
        report={'revision_result':result,'execution_budget':workflow.total.summary(),
            'actual_usage':{'initial':token_usage(trial/'initial'),'revision':token_usage(root)},
            'owner_interventions':['version preflight fix','zero-call provider declaration fix']}
        immutable_json(trial/'reconciled_result.json',report)
        print(json.dumps({'status':result['status'],'reason':result['reason'],'totals':report['execution_budget']['totals']},ensure_ascii=False),flush=True)
        return 0 if result['status']=='ACCEPTED' else 1
    except Exception as exc:
        immutable_json(trial/'reconciliation_error.json',{'type':type(exc).__name__,'error':str(exc),
            'execution_budget':workflow.total.summary(),'usage':token_usage(root)})
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trial',required=True); parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if not args.execute: parser.error('actual execution requires --execute')
    sys.exit(run(Path(args.trial).resolve()))
