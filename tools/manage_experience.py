"""Maintain engineering references outside a running autonomous task."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from clothbenchagent.experience import store,ingest
from clothbenchagent.contracts.strict_io import load


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--store',type=Path,required=True)
    commands=parser.add_subparsers(dest='command');commands.required=True
    p=commands.add_parser('import-run')
    for name in ('dataset-id','dataset-root','run','author','group'):p.add_argument('--'+name,required=True)
    p.add_argument('--module',action='append',required=True);p.add_argument('--tag',action='append',required=True)
    p=commands.add_parser('add-card');p.add_argument('--card',type=Path,required=True)
    p.add_argument('--datasets',type=Path,required=True,help='JSON map of authorized dataset IDs to local roots')
    p=commands.add_parser('freeze');p.add_argument('--group',action='append',required=True)
    p=commands.add_parser('inspect');p.add_argument('--snapshot',type=Path,required=True)
    p=commands.add_parser('import-snapshot');p.add_argument('--snapshot',type=Path,required=True)
    p.add_argument('--datasets',type=Path,required=True);p.add_argument('--kind',action='append',choices=['case','method','repository_fact','operation'],required=True)
    p=commands.add_parser('inventory');p.add_argument('--datasets',type=Path,required=True)
    p.add_argument('--dataset-id',action='append',required=True);p.add_argument('--depth',type=int,default=2)
    p.add_argument('--archive-manifests',type=Path,help='Read existing archive manifests first; requires exactly one selected dataset/root')
    p=commands.add_parser('import-inventory');p.add_argument('--inventory',type=Path,required=True)
    for name in ('author','group'):p.add_argument('--'+name,required=True)
    p.add_argument('--module',action='append',required=True);p.add_argument('--tag',action='append',required=True)
    commands.add_parser('rebuild-index')
    p=commands.add_parser('migrate-guidance');p.add_argument('--dataset-id',default='framework_development_docs');p.add_argument('--group',default='engineering_guidance')
    p=commands.add_parser('audit');p.add_argument('--snapshot',type=Path,required=True);p.add_argument('--datasets',type=Path,required=True)
    args=parser.parse_args(argv)
    if args.command=='import-run':
        card=ingest.import_run(args.dataset_id,args.dataset_root,args.run,args.author,args.group,args.module,args.tag)
        result=dict(card_id=store.put(args.store,card),status='RECORDED_NOT_REVALIDATED')
    elif args.command=='add-card':
        card=load(args.card,max_bytes=64*1024)
        from clothbenchagent.experience.records import validate
        validate(card);checked=store.verify_references(card,load(args.datasets))
        result=dict(card_id=store.put(args.store,card),**checked)
    elif args.command=='freeze':
        row=store.snapshot(args.store,args.group)
        result=dict(snapshot_id=row['snapshot_id'],cards=len(row['cards']),path=str(args.store/'snapshots'/(row['snapshot_id']+'.json')))
    elif args.command=='import-snapshot':
        row=store.read_snapshot(args.snapshot)
        result=store.import_snapshot(args.store,row,load(args.datasets),args.kind)
    elif args.command=='inventory':
        mounts=load(args.datasets);selected={k:mounts[k] for k in args.dataset_id}
        if args.archive_manifests:
            if len(selected)!=1 or not isinstance(next(iter(selected.values())),str):raise ValueError('archive inventory requires one explicit root')
            key=next(iter(selected));row=ingest.discover_archives(args.archive_manifests,key,selected[key])
        else:row=ingest.discover(selected,args.depth)
        from clothbenchagent.contracts.scene_package import digest
        path=args.store/'inventories'/(digest(row)+'.json');store.atomic_json(path,row)
        result=dict(path=str(path),distinct_entities=row['distinct_entities'],physical_aliases=row['physical_aliases'],
            missing_roots=row['missing_roots'],unreadable_records=len(row['unreadable_records']),truncated=row['truncated'])
    elif args.command=='import-inventory':
        report=ingest.import_inventory(args.store,load(args.inventory,max_bytes=8*1024**2),args.author,args.group,args.module,args.tag)
        from clothbenchagent.contracts.scene_package import digest
        result=dict(path=str(args.store/'imports'/(digest(report)+'.json')),imported=report['imported'],
            readable_entities=report['readable_entities'],review_required=report['readable_entities']-report['imported'])
    elif args.command=='rebuild-index':
        row=store.rebuild_index(args.store);result=dict(index_id=row['index_id'],cards=len(row['cards']))
    elif args.command=='migrate-guidance':
        from clothbenchagent.experience.guidance import cards
        result=dict(card_ids=[store.put(args.store,c) for c in cards(args.dataset_id,args.group)],
            source='existing_general_engineering_guidance',existing_delivery_or_switches_changed=False)
    elif args.command=='audit':
        row=store.read_snapshot(args.snapshot);datasets=load(args.datasets);result={}
        for key,card in row['cards'].items():
            try:result[key]=store.verify_references(card,datasets)
            except (ValueError,OSError) as exc:result[key]=dict(status='SOURCE_UNAVAILABLE_OR_CHANGED',reason=str(exc))
        from clothbenchagent.contracts.scene_package import digest
        report=dict(snapshot_id=row['snapshot_id'],cards=result,scope='Reference-file byte verification only, not full trajectory or semantic revalidation.')
        path=args.store/'audits'/(digest(report)+'.json');store.atomic_json(path,report)
        missing=sum(v.get('status')=='SOURCE_UNAVAILABLE_OR_CHANGED' for v in result.values())
        result=dict(path=str(path),cards=len(result),references_available=len(result)-missing,unavailable_or_changed=missing)
    else:
        row=store.read_snapshot(args.snapshot)
        result=dict(snapshot_id=row['snapshot_id'],cards=len(row['cards']),allowed_groups=row['allowed_groups'])
    print(json.dumps(result,ensure_ascii=False))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
