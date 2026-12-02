"""Resume settled pre-plan parsing using the original task's remaining allowance."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.repository_interpretation_recovery import run,inspect

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True,type=Path)
    p.add_argument('--output',type=Path)
    p.add_argument('--inspect',action='store_true',help='Verify prior receipts and remaining allowance; no new model or successor')
    p.add_argument('--seconds',type=int,default=900)
    p.add_argument('--native-seconds',type=int,default=7200)
    p.add_argument('--component-installation',type=Path)
    p.add_argument('--render',action='store_true')
    a=p.parse_args()
    if a.inspect:
        print(json.dumps(inspect(a.root),ensure_ascii=False),flush=True)
        sys.exit(0)
    if a.output is None:p.error('--output is required for recovery')
    result=run(a.root,a.output,seconds=a.seconds,native_seconds=a.native_seconds,
        component_installation=a.component_installation,render=a.render)
    print(json.dumps({k:v for k,v in result.items() if k!='interpretation_budget'},ensure_ascii=False),flush=True)
    sys.exit(0 if result['status']=='TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED' else 2)
