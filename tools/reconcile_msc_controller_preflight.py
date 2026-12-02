"""Migrate an unused revision reservation across a one-line reopen bug fix.

Owner maintenance, not a model repair or autonomous success. Preserve every old
byte/row and rebind identity only; never alter usage, limits, status or cost.
"""
import hashlib
from pathlib import Path
import shutil
import sqlite3
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load,content_hash
from clothbenchagent.contracts.scene_package import immutable_json,file_digest,digest
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.workflow_budget import WorkflowJournal
from tools.resume_msc_asset_provider import empty_journal,run


def reconcile(trial):
    root=trial/'revision_fixed'; path=root/'authority.json'; old=load(path)
    module=ROOT/'clothbenchagent/asset_revision.py'
    with tarfile.open(str(trial/'pre_reopen_fix.tar'),'r') as archive:
        before=archive.extractfile('clothbenchagent/asset_revision.py').read()
    if hashlib.sha256(before).hexdigest()!=old['implementation_sha256']:
        raise ValueError('frozen controller backup differs')
    removed=b'            from .workflow_budget import WorkflowJournal\n'
    if before.count(removed)!=1 or before.replace(removed,b'')!=module.read_bytes():
        raise ValueError('migration permits only removal of the shadowing local import')
    global_before=ExecutionBudget(old['execution_budget']).summary()
    if global_before!=load(trial/'continuation_error.json')['execution_budget']:
        raise ValueError('leaf work progressed')
    for name in ('production_ledger','proposal_budget'): empty_journal(root/name)
    journal=WorkflowJournal(old['revision_budget_root'],{'execution_budget':old['execution_budget'],
        'implementation_sha256':old['implementation_sha256'],'max_asset_revisions':1},{'revisions':1})
    rows=journal.rows()
    if len(rows)!=1 or rows[0]['status']!='RESERVED' or rows[0]['charged'] is not None:
        raise ValueError('not an unused original revision reservation')
    request={'root':str(root),'authority':digest(old)}
    if rows[0]['request']!=content_hash(request): raise ValueError('reservation binding differs')
    new=dict(old,implementation_sha256=file_digest(module))
    archive=root/'controller_preflight_failure'
    if archive.exists(): raise ValueError('one-off migration already performed')
    with journal.writer():
        archive.mkdir()
        shutil.copy2(str(journal.path),str(archive/'budget.sqlite'))
        shutil.move(str(path),str(archive/'authority.json'))
        immutable_json(path,new)
        with journal.connect() as db:
            db.execute('UPDATE meta SET value=? WHERE key=?',(content_hash({'identity':{
                'execution_budget':new['execution_budget'],'implementation_sha256':new['implementation_sha256'],
                'max_asset_revisions':1},'limits':{'revisions':1}}),'identity'))
            db.execute('UPDATE work SET request=? WHERE id=?',
                (content_hash({'root':str(root),'authority':digest(new)}),rows[0]['id']))
        after=journal.rows()
        if any({k:v for k,v in a.items() if k!='request'}!={k:v for k,v in b.items() if k!='request'}
               for a,b in zip(rows,after)):
            raise RuntimeError('maintenance altered accounting rows')
        immutable_json(trial/'controller_reconciliation.json',{
            'reason':'Fix Python local import shadowing on reopening an existing revision; no native/model work had begun in the revision.',
            'old_authority_sha256':file_digest(archive/'authority.json'),'new_authority_sha256':file_digest(path),
            'old_controller_sha256':old['implementation_sha256'],'new_controller_sha256':new['implementation_sha256'],
            'old_journal_sha256':file_digest(archive/'budget.sqlite'),'rows_before':rows,'rows_after':after,
            'global_before':global_before,'global_after':ExecutionBudget(new['execution_budget']).summary(),
            'budget_or_usage_changed':False,'owner_intervention':True})
    return run(trial)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trial',required=True); parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if not args.execute: parser.error('maintenance and real execution require --execute')
    sys.exit(reconcile(Path(args.trial).resolve()))
