"""Publish an explicit immutable engineering library; not automatic learning."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from clothbenchagent.repository_library import publish,read


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command');commands.required=True
    p=commands.add_parser('publish')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--snapshot',type=Path)
    p.add_argument('--workspace',type=Path,action='append',default=[],help='Explicit completed workspace; copies only source-linked repository notes')
    p.add_argument('--description',required=True)
    p=commands.add_parser('inspect');p.add_argument('--manifest',type=Path,required=True)
    args=parser.parse_args(argv)
    if args.command=='publish':row=publish(args.output,args.snapshot,args.workspace,description=args.description)
    else:row=read(args.manifest)
    print(json.dumps(dict(manifest=row['origin'],sha256=row['manifest_sha256'],entries=len(row['entries']),
        target_programs_imported=False,scope='Reference selection only, not target-scene readiness or physics validation.'),ensure_ascii=False))
    return 0


if __name__=='__main__':raise SystemExit(main())
