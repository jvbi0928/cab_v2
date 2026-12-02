#!/usr/bin/env python3
"""Owner validation for an archived internal adapter; never calls a model."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from clothbenchagent.repository_onboarding import advance,policy


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--job',help='Explicit owner selection; otherwise use latest completed probe, never fallback')
    parser.add_argument('--extend-base',type=Path,help='Verified previous base directory. Explicit new owner grant, same candidate/environment; does not rerun the base suite or reset model usage')
    parser.add_argument('--reassess-base',type=Path,help='Explicit supported checker-policy revision over retained data only; preserves original verdict and starts no native/model process')
    parser.add_argument('--validation-seconds',type=int,required=True)
    parser.add_argument('--trial-request',type=Path)
    parser.add_argument('--trial-capability',action='append',default=[])
    a=parser.parse_args()
    grant=policy(a.validation_seconds,a.trial_request.read_text() if a.trial_request else None,a.trial_capability or None)
    result=advance(a.workspace,a.output,grant,a.job,extension_from=a.extend_base,reassessment_from=a.reassess_base)
    # Large retained lineage maps stay on disk, not the agent context.
    print(json.dumps({k:v for k,v in result.items() if k!='inherited_integration_accounting'},ensure_ascii=False),flush=True)
    return 0 if result['status'] in ('BASE_VALIDATED','TRIAL_ADMITTED') else 2


if __name__=='__main__':sys.exit(main())
