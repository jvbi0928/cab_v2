"""Audit reused native garment and body motion assets without copying geometry."""
import argparse
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.cipc_garment_assets import inspect_bundle
from clothbenchagent.contracts.scene_package import immutable_json

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repository', required=True)
    p.add_argument('--garment', choices=['dress_knife','multilayer'], required=True)
    p.add_argument('--sequence', choices=['Kick','Rumba_Dancing'], default='Kick')
    p.add_argument('--steps', type=int, default=121); p.add_argument('--output', required=True)
    a=p.parse_args(); report=inspect_bundle(a.repository,a.garment,a.sequence,a.steps)
    immutable_json(a.output,report)
    print(json.dumps({k:v for k,v in report.items() if k not in ('inputs','frames')}))
