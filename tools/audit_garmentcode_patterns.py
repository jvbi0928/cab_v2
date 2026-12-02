"""Audit exported data/hashes and compare two independent generation processes."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.garment_library import canonical_pattern,audit_pattern,REVISION


def audit(root, repeat):
    root,repeat=Path(root).resolve(),Path(repeat).resolve()
    receipts=[load(p/'receipt.json') for p in (root,repeat)]
    rows=[]
    if root==repeat or any(r['revision']!=REVISION or r['body_fit_verified'] or r['simulated'] for r in receipts):
        raise ValueError('two distinct pattern-only runs at the reviewed upstream revision required')
    styles=[r['style'] for r in receipts[0]['results']]
    if styles != [r['style'] for r in receipts[1]['results']]:raise ValueError('generation cases differ')
    for folder,receipt in zip((root,repeat),receipts):
        if 'source_archive' in receipt:
            if file_digest(folder/receipt['source_archive']['path'])!=receipt['source_archive']['sha256']:
                raise ValueError('generation source archive changed')
        for result in receipt['results']:
            for name,digest in result['artifacts'].items():
                path=(folder/name).resolve();path.relative_to(folder)
                if file_digest(path)!=digest:raise ValueError('generated artifact changed')
    for style in styles:
        for folder in (root,repeat):
            exported=load(folder/style/'pattern.json')
            if canonical_pattern(load(folder/style/(style+'_specification.json')))!=exported:
                raise ValueError('canonical data differs from upstream exported curves/seams')
        first,second=[p/style/'pattern.json' for p in (root,repeat)]
        rows.append(dict(style=style,audit=audit_pattern(load(first)),sha256=file_digest(first),
                         repeat_sha256=file_digest(second),identical=file_digest(first)==file_digest(second)))
    return dict(schema='garmentcode-generation-audit-v1',
                status='PASS' if all(r['identical'] for r in rows) else 'FAIL',rows=rows,
                scope='Data validity, artifact integrity, upstream export correspondence and repeatability only; NOT native physics or body fit.',
                receipts={str(p/'receipt.json'):file_digest(p/'receipt.json') for p in (root,repeat)})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True)
    p.add_argument('--repeat',required=True);p.add_argument('--output',required=True)
    a=p.parse_args();result=audit(a.root,a.repeat);immutable_json(a.output,result)
    print(json.dumps(result));sys.exit(0 if result['status']=='PASS' else 2)
