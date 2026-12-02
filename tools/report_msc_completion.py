"""Separate reporting view; does not change the frozen experimental runner.

Distinguishes not started from a launched process without a terminal receipt.
Both remain in the predeclared denominator. Never infer liveness from a PID.
"""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,digest
from tools.msc_completion_study import report as source_report


def classify_dispatch(root,result):
    import copy
    result=copy.deepcopy(result)
    original_digest=digest(result)
    for row in result['trials']:
        if row['status']=='NOT_RUN' and (root/'dispatch'/row['id']/'launch.json').exists():
            row['status']='STARTED_UNRESOLVED'
            row['reason']='dispatch launched; no completed pipeline record in this snapshot; liveness not inferred'
    for name,group in result['summary'].items():
        kind,arm=name.split('_')
        selected=[r for r in result['trials'] if r['kind']==kind and r['skill']==arm]
        group['not_run']=group['not_started']=sum(r['status']=='NOT_RUN' for r in selected)
        group['started_unresolved']=sum(r['status']=='STARTED_UNRESOLVED' for r in selected)
    result['schema_version']='msc-completion-pilot-report-v2'
    result['source_report_digest']=original_digest
    result['status_semantics']={'NOT_RUN':'no launch in this snapshot','STARTED_UNRESOLVED':'launched without pipeline terminal record; not a success or presumed zero-cost failure',
        'DISPATCH_FAILED':'child exited without pipeline terminal record; missing usage remains unknown'}
    return result


def report(root):
    result=classify_dispatch(root,source_report(root))
    path=root/('completion_report_{:03d}.json'.format(len(list(root.glob('completion_report_*.json')))+1))
    immutable_json(path,result)
    print(json.dumps({'report':str(path),'all_trials_concluded':result['all_trials_concluded'],
        'summary':result['summary'],'total_tokens':result['total_tokens']},ensure_ascii=False))
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',required=True)
    args=parser.parse_args()
    report(Path(args.root).resolve())
