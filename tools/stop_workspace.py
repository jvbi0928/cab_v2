#!/usr/bin/env python3
"""Owner-only stop request; no model operation and no process-name matching."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clothbenchagent.agent_workspace import Workspace
from clothbenchagent.workspace_stop import request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--reason', required=True)
    args = parser.parse_args()
    row = request(Workspace(args.workspace), args.reason)
    print(json.dumps(dict(row, cancellation_requested=True, all_processes_exited=False,
                         instruction='Supervisors settle their original jobs; inspect terminal receipts before claiming all processes exited.'), ensure_ascii=False))


if __name__ == '__main__':
    main()
