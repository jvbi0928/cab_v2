#!/usr/bin/env python3
"""Independent retained-probe audit (not a target run or registration)."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clothbenchagent.cipc_adapter_audit import audit, case_plan, run_reference, replay_candidate, main

if __name__ == '__main__':
    main()
