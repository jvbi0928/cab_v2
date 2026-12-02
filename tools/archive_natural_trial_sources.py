"""Preserve exact implementation evidence of a settled natural-language trial."""
import argparse
from pathlib import Path
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load


def archive(root):
    root=Path(root).resolve();authority=load(root/'authority.json');result=load(root/'result.json')
    budgets=[('execution_budget','work'),('proposal_budget','calls'),('model_budget','calls')]
    present=[(name,field) for name,field in budgets if name in result]
    if not present:raise ValueError('settled task budget evidence required')
    for name,field in present:
        if any(r['status']=='RESERVED' for r in result[name][field]): raise ValueError('unsettled trial cannot be archived')
    # Verify actual durable journals too, rather than trusting a terminal label
    # or a copied summary after a process interruption.
    import sqlite3
    for journal in root.rglob('budget.sqlite'):
        db=sqlite3.connect(journal.as_uri()+'?mode=ro',uri=True)
        try:
            if db.execute("SELECT COUNT(*) FROM work WHERE status='RESERVED'").fetchone()[0]:
                raise ValueError('unsettled journal cannot be archived: '+str(journal))
        finally:db.close()
    hashes=authority['source_files']
    if any(file_digest(p)!=sha for p,sha in hashes.items()): raise ValueError('source already changed before snapshot')
    path=root/'frozen_sources.zip'
    with zipfile.ZipFile(str(path),'x',zipfile.ZIP_DEFLATED) as z:
        for p,sha in sorted(hashes.items()):
            if file_digest(p)!=sha: raise ValueError('source changed while snapshotting')
            z.write(p,p.lstrip('/'))
    import hashlib
    with zipfile.ZipFile(str(path)) as z:
        if any(hashlib.sha256(z.read(p.lstrip('/'))).hexdigest()!=sha for p,sha in hashes.items()):
            raise ValueError('archived source verification failed')
    immutable_json(root/'frozen_sources.json',dict(source_files=hashes,archive_sha256=file_digest(path),
        authority_sha256=file_digest(root/'authority.json'),result_sha256=file_digest(root/'result.json'),
        scope='exact authority-listed code, native build and inputs; no credentials or model-private environment'))
    return dict(verified_sources=len(hashes),archive=str(path))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True)
    print(archive(p.parse_args().root))
