"""Re-evaluate immutable native artifacts with the current reader, no solver/model.

Original protocol, mapping, receipts and results stay untouched. The new audit
has a separate source identity and cannot be reported as a new native run.
"""
import argparse
from pathlib import Path
import sys
import json

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.scene_verifier.observations import extract_observations
from clothbenchagent.scene_verifier.checks import evaluate_checks

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);p.add_argument('--output',required=True)
    a=p.parse_args();root=Path(a.root).absolute();out=Path(a.output).absolute()
    if out.exists() or out!=out.resolve():raise ValueError('fresh separate audit destination required')
    out.mkdir(parents=True)
    frozen={str(path):file_digest(path) for path in list((ROOT/'clothbenchagent').rglob('*.py'))+[Path(__file__).resolve()]}
    plan=load(root/'probe_plan.json');instance=load(root/'instance.json');mapping=load(root/'mapping.json')
    for name,sha in plan['source_files'].items():
        if file_digest(root/'source_snapshot'/name)!=sha:raise ValueError('original source snapshot changed')
    original={str(root/name):file_digest(root/name) for name in ('probe_plan.json','instance.json','mapping.json','evaluation.json')}
    immutable_json(out/'recheck_plan.json',dict(sources=frozen,original_documents=original,native_starts=0,model_calls=0))
    bundles=[]
    for stage in ('loaded','probe','formal'):
        execution=load(root/stage/'execution.json')
        if execution['returncode']!=0 or execution.get('timed_out'):raise ValueError('completed original execution required')
        bundle=extract_observations(instance,mapping,execution,root/stage,
            [dict(path='observations/observations.jsonl',origin='runtime_export',adapter_id='cipc-native-jsonl-v1')])
        immutable_json(out/(stage+'_bundle.json'),bundle);bundles.append(bundle)
        if bundle['errors']:raise RuntimeError('recheck evidence errors; retained audit')
    result=evaluate_checks(instance,dict(bundles[-1],observations=[r for b in bundles for r in b['observations']]),mapping,'formal')
    immutable_json(out/'evaluation.json',result)
    if any(file_digest(path)!=sha for path,sha in dict(frozen,**original).items()):raise ValueError('recheck inputs/code changed')
    print(json.dumps(result['summary']),flush=True)

if __name__=='__main__':main()
