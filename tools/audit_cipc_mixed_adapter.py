"""Compare an internally authored mixed adapter with independent upstream calls."""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_mixed_audit import audit,repeat_reference

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True);p.add_argument('--job',required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--installation',type=Path)
    p.add_argument('--repeat-reference',action='store_true',help='Two fixed repeats of identical independent native calls; no tuning or promotion')
    p.add_argument('--constraint-order',choices=('interleaved','after_all_loads'),default='interleaved',help='Owner repeat-only control of native initialization order; never changes candidate')
    a=p.parse_args()
    if a.repeat_reference:
        repeat_reference(a.workspace,a.job,a.output,a.constraint_order);sys.exit(0)
    if a.constraint_order!='interleaved':p.error('initialization order control is repeat-only')
    if not a.installation:p.error('--installation is required for finite adapter audit')
    r=audit(a.workspace,a.job,a.output,a.installation)
    sys.exit(0 if r['status']=='FINITE_REFERENCE_CHECKS_PASSED' else 2)
