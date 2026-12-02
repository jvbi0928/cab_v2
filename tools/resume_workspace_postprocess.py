"""Owner-only recovery of checks/playback, never starts the model or simulation."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.agent_workspace import Workspace
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.workspace_postprocess import run,deliver


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--kind',choices=['check','delivery','scene','diagnostic'],required=True)
    p.add_argument('--job',help='Required for check or diagnostic playback recovery')
    p.add_argument('--retry',action='store_true',help='New service attempt only after a known failed attempt')
    p.add_argument('--no-wait',action='store_true')
    p.add_argument('--seconds',type=int,help='Per-attempt cap inside the retained total service allowance')
    a=p.parse_args();w=Workspace(a.workspace)
    if a.kind not in ('check','diagnostic') and a.job:p.error('--job is only valid for check/diagnostic; scene selection is evidence-bound')
    if a.kind in ('scene','delivery') and w.root.name!='workspace':
        p.error('scene/delivery recovery requires the exact <trial>/workspace directory; no sibling workspace substitution')
    if a.kind=='scene':
        from clothbenchagent.workspace_scene_recovery import continue_scene
        result=continue_scene(w.root.parent,retry=a.retry,wait=not a.no_wait,seconds=a.seconds)
    elif a.kind=='delivery':result=deliver(w.root.parent,retry=a.retry,wait=not a.no_wait,seconds=a.seconds)
    elif a.kind=='diagnostic':
        if not a.job:p.error('--job is required for diagnostic playback')
        from clothbenchagent.workspace_postprocess import failure_playback
        result=failure_playback(w,a.job,retry=a.retry,wait=not a.no_wait,seconds=a.seconds)
    else:
        if not a.job:p.error('--job is required for check recovery')
        req=load(w.root/'source/task/requirements.json')
        result=run(w,'check',a.job,req,retry=a.retry,wait=not a.no_wait,seconds=a.seconds)
        if result['status']=='SERVICE_COMPLETE':
            from clothbenchagent.workflow_scheduler import consume_terminal
            consume_terminal(w,a.job)
    print(json.dumps(result,ensure_ascii=False),flush=True)
    return 0 if result['status'] in ('SERVICE_COMPLETE','SCENE_RECOVERY_COMPLETE') else 2


if __name__=='__main__':sys.exit(main())
