"""Read-only verification of the upstream-only C-IPC installation and scope."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_solver_policy import verify_installation, verify_observer, SolverPolicyError


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--observed',action='store_true',help='Verify the separately admitted read-only observation build')
    args=parser.parse_args()
    try:
        result = dict(status='UPSTREAM_OBSERVATION_RUNTIME_VERIFIED_NOT_SCENE_ACCEPTANCE' if args.observed
            else 'UPSTREAM_NUMERICS_VERIFIED_NOT_FULL_PIPELINE_READY', **(verify_observer() if args.observed else verify_installation()))
    except (SolverPolicyError, OSError, KeyError, ValueError) as exc:
        print(json.dumps(dict(status='BLOCKED_BEFORE_EXECUTION',reason=str(exc)),ensure_ascii=False))
        return 2
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
