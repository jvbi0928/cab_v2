"""Install a local default human package without changing historical evidence."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.body_asset_package import install

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-bundle',type=Path,required=True)
    parser.add_argument('--repository',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=ROOT/'local_assets/humans/default_adult_v1')
    args=parser.parse_args()
    print(json.dumps(install(args.source_bundle,args.repository,args.output),ensure_ascii=False))
