"""Owner-only pre-native revision retaining exact preparation, never a budget reset."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.repository_target_recovery import run,retained_parser_settlement

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--output',type=Path)
    p.add_argument('--inspect',action='store_true',help='Verify settled parser evidence only; no new workspace or model')
    p.add_argument('--seconds',type=int,default=900)
    p.add_argument('--render',action='store_true')
    p.add_argument('--validation-authorization',type=Path,help='Explicit owner JSON for metered validation; never resets historical charges or repairs')
    p.add_argument('--component-installation',type=Path,help='Exact original component installation; required for garment preparation, no silent backend change')
    a=p.parse_args()
    from clothbenchagent.workspace_session import validate_turn_seconds
    try:validate_turn_seconds(a.seconds)
    except ValueError as exc:p.error(str(exc))
    if a.inspect:
        row=retained_parser_settlement(a.root)
        print(json.dumps({k:row[k] for k in ('schema_version','charged_tokens','previous_reservation','released_reservation','scope')},ensure_ascii=False))
        sys.exit(0)
    if a.output is None:p.error('--output is required for recovery')
    from clothbenchagent.contracts.strict_io import load
    result=run(a.root,a.output,seconds=a.seconds,render=a.render,
        authorization=load(a.validation_authorization) if a.validation_authorization else None,component_installation=a.component_installation)
    print(json.dumps(result,ensure_ascii=False),flush=True)
    sys.exit(0 if result['status']=='TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED' else 2)
