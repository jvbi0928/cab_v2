"""Prepare a read-only overlay. Does not register or run an unreviewed binary."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from clothbenchagent.cipc_upstream_observer import prepare
from clothbenchagent.cipc_solver_policy import installation

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True)
    args=p.parse_args()
    print(json.dumps(prepare(installation()['repository'],args.output),indent=2))
