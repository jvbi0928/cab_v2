"""Run an explicitly unqualified experiment with the internal authoring agent.

Reuses adapter code/source knowledge, never old target assets. Not the formal
public natural-language target admission entry. All prior accounting is retained.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json
from clothbenchagent.workspace_session import Session, validate_turn_seconds


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--request', type=Path)
    p.add_argument('--parent', type=Path)
    p.add_argument('--job')
    p.add_argument('--environment', type=Path)
    p.add_argument('--authorization', type=Path)
    p.add_argument('--validation-authorization', type=Path)
    p.add_argument('--source', action='append', default=[])
    p.add_argument('--blender', default='/usr/local/bin/blender')
    p.add_argument('--seconds', type=int, default=900)
    p.add_argument('--job-seconds', type=int, default=7200)
    p.add_argument('--resume-message', type=Path)
    p.add_argument('--prepare-only', action='store_true')
    a = p.parse_args()
    validate_turn_seconds(a.seconds)
    if a.resume_message:
        if any((a.request,a.parent,a.job,a.environment,a.authorization,a.validation_authorization,a.source,a.prepare_only)):
            p.error('resume only the existing immutable experiment')
        from clothbenchagent.agent_workspace import Workspace
        if not Workspace(a.output).authority.get('experiment_authorization'):
            p.error('not an authorized experiment workspace')
    else:
        if not all((a.request,a.parent,a.job,a.environment,a.authorization)):
            p.error('fresh experiment requires request, parent, job, environment and explicit authorization')
        if not 1 <= a.job_seconds <= 14400:p.error('bounded per-process wall time required')
        sources={}
        for item in a.source:
            alias,path=item.split('=',1)
            if alias in sources:p.error('duplicate source alias')
            sources[alias]=path
        from clothbenchagent.workspace_revision import prepare
        prepare(a.parent,a.job,a.output,a.request.read_text(),sources,load(a.environment),
            dict(max_job_seconds=a.job_seconds,max_address_space_bytes=16*1024**3,
                 max_file_bytes=64*1024**2,max_work_bytes=12*1024**3,max_work_files=24000),
            'engineering',components=dict(blender=a.blender),
            experiment_authorization=load(a.authorization),
            validation_authorization=load(a.validation_authorization) if a.validation_authorization else None)
    if a.prepare_only:
        print(json.dumps(dict(status='EXPERIMENT_PREPARED_NO_MODEL',scene_accepted=False)))
        return
    result=Session(a.output).run_task(a.resume_message.read_text() if a.resume_message else None,a.seconds)
    record=a.output/'owner/experiment_turn_results';record.mkdir(exist_ok=True)
    immutable_json(record/('%04d.json'%(len(list(record.glob('*.json')))+1)),result)
    print(json.dumps(dict(result,scope='UNQUALIFIED_EXPERIMENT_NOT_FORMAL_PIPELINE_ACCEPTANCE'),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
