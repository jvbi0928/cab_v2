"""Explicitly add source-verified references to a frozen snapshot-only library.

No experiment scheduler calls this. Existing entries and origins are preserved,
not relabelled as newly validated. The current-selection pointer is not changed.
"""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest,immutable_json
from clothbenchagent.repository_library import read,snapshot_path,publish
from clothbenchagent.experience.store import read_snapshot,verify_references
from clothbenchagent.experience.records import validate


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--base',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--card',type=Path,action='append',required=True)
    p.add_argument('--datasets',type=Path,required=True)
    a=p.parse_args();base=read(a.base)
    if len(base['entries'])!=1 or base['entries'][0]['kind']!='knowledge_snapshot':
        raise ValueError('snapshot-only extension: preserve other reference kinds explicitly instead of dropping them')
    previous=read_snapshot(snapshot_path(base));cards=dict(previous['cards']);groups=set(previous['allowed_groups'])
    checked=[];datasets=load(a.datasets)
    for path in a.card:
        card=validate(load(path,max_bytes=64*1024));receipt=verify_references(card,datasets)
        key=digest(card)
        if key in cards:raise ValueError('entry already exists in the selected snapshot')
        cards[key]=card;groups.update(card['applicability']['source_groups'])
        checked.append(dict(card_id=key,reference_check=receipt,source=str(path)))
    body=dict(schema_version=previous['schema_version'],allowed_groups=sorted(groups),cards=cards)
    snapshot=dict(body,snapshot_id=digest(body))
    output=a.output.absolute()
    if output.exists() or output!=output.resolve():raise ValueError('fresh canonical library path required')
    snapshot_file=output.with_name(output.name+'_snapshot.json')
    immutable_json(snapshot_file,snapshot);read_snapshot(snapshot_file)
    published=publish(output,snapshot_file,description='Explicit maintenance: preserve selected historical records and add independently source-checked repository facts; no scene programs/assets imported.')
    immutable_json(output/'maintenance.json',dict(base_manifest_sha256=base['manifest_sha256'],
        retained_entries=len(previous['cards']),new_entries=checked,
        existing_evidence_revalidated=False,automatic_learning=False))
    print(json.dumps(dict(manifest=published['origin'],sha256=published['manifest_sha256'],cards=len(cards))))

if __name__=='__main__':main()
