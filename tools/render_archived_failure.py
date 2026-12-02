"""Read-only archived failure -> separate diagnostic media, never resume a trial.

Use after a display-code revision. The archived implementation/source/evidence
remain verified and unchanged; current renderer identity is separately bound.
No model, candidate driver or solver is launched. All outputs and process costs
belong to a new diagnostic directory, not the original target's success record.
"""
import argparse
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.workspace_archive import ArchivedReadOnlyWorkspace
from clothbenchagent import workspace_postprocess as service
from clothbenchagent.workspace_failure_playback import requirements
from clothbenchagent.process_receipt import run_process


def prepare(workspace,job,output,seconds):
    if type(seconds) is not int or not 1<=seconds<=service.POLICY['diagnostic_seconds']:
        raise ValueError('bounded diagnostic render seconds required')
    w=ArchivedReadOnlyWorkspace(Path(workspace));out=Path(output).resolve()
    if out.exists() or out==w.root or w.root in out.parents or out in w.root.parents:
        raise ValueError('new diagnostic directory outside original workspace required')
    w.verify()
    if w.running() or service.active(w):raise ValueError('archive must have no unresolved execution or postprocessing')
    spec=service.definition(w,'diagnostic',job,requirements(w))
    for path in (w.owner/'frozen_implementation.zip',Path(__file__)):
        spec['bindings'][str(path)]=file_digest(path)
    out.mkdir(parents=True,exist_ok=False)
    immutable_json(out/'spec.json',spec)
    attempt=out/'attempt_0001';attempt.mkdir()
    immutable_json(attempt/'request.json',dict(seconds=seconds,spec_sha256=file_digest(out/'spec.json')))
    return w,out,attempt,spec


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--job',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--seconds',type=int,default=600)
    args=parser.parse_args()
    print('Verifying archived evidence; no new simulation or model call.',flush=True)
    w,out,attempt,spec=prepare(args.workspace,args.job,args.output,args.seconds)
    result=dict(status='ARCHIVED_DIAGNOSTIC_RENDER_FAILED',job=args.job,diagnostic_only=True,
        scene_accepted=False,physics_certified=False,whole_task_verified=False,
        model_calls=0,simulation_restarted=False,original_records_modified=False,
        workspace=str(w.root),spec_sha256=file_digest(out/'spec.json'),
        scope='Current display-code reconstruction from verified archived failed states; not original autonomous delivery or target acceptance.')
    process=attempt/'process';process.mkdir()
    try:
        print('Rendering retained samples with persistent failure labels.',flush=True)
        receipt=run_process(service.command(w,out,attempt,spec),service.ROOT,service.ENV,args.seconds,process,
            monitor=lambda:service.inventory(out))
        result['process']=receipt
        result['process_receipt_sha256']=file_digest(process/'process_result.json')
        if receipt['returncode']!=0 or receipt['timed_out'] or receipt.get('monitor_error'):
            raise ValueError('renderer failed; retained process logs describe the error')
        result['files']=service.verify_payload(w,spec,attempt)
        from tools.deliver_natural_scene import verify_playback
        view=verify_playback(attempt/'payload')
        result.update(status='ARCHIVED_DIAGNOSTIC_PREFIX_RENDERED',frames=view['native_frames'],
            source_coverage=view['source']['diagnostic_report']['source_coverage'],
            html=str(attempt/'payload/index.html'),video=str(attempt/'payload/original.mp4'))
    except Exception as exc:
        result['error']=type(exc).__name__+': '+str(exc)[:2000]
    immutable_json(out/'result.json',result)
    print(result['status']+'; report: '+str(out/'result.json'),flush=True)
    return 0 if result['status']=='ARCHIVED_DIAGNOSTIC_PREFIX_RENDERED' else 2


if __name__=='__main__':sys.exit(main())
