"""Freeze one changed-NL trial admission; no model or solver execution."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.repository_task_reuse import publish

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--selection',type=Path,required=True);p.add_argument('--previous-review',type=Path,required=True)
    p.add_argument('--text',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--repeat-validation',action='store_true',help='Explicit same-NL fresh validation; keeps all prior costs/failures, no task assets reused')
    a=p.parse_args();print(json.dumps(publish(load(a.selection),a.previous_review,a.text.read_text(),a.output,
        repeat_validation=a.repeat_validation),ensure_ascii=False))
