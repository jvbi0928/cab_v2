"""Small read-only status: never send native meshes/snapshots to model context."""
import argparse
import datetime
import json
from pathlib import Path
import time


def read(path):
    return json.loads(path.read_text())


def status(root):
    plan=read(root/'campaign_plan.json');rows=[]
    for name in plan['case_ids']:
        case=root/name;row=dict(case_id=name,status='QUEUED')
        started=root/(name+'.started.json')
        if started.exists():
            timestamp=datetime.datetime.fromisoformat(read(started)['started_at'])
            row['wall_minutes']=round((datetime.datetime.now(datetime.timezone.utc)-timestamp).total_seconds()/60,1)
            row['status']='MODEL_INTERPRETATION'
        if (case/'normalized_plan.json').exists():row['status']='SOURCE_MAPPING'
        if (case/'native_binding.json').exists():row['status']='PRODUCTION_PLACEMENT'
        simulation=case/'simulation'
        if (simulation/'request.json').exists():row['status']='NATIVE_RUNNING'
        samples=sorted(simulation.glob('sample_*.json'))+sorted((simulation/'dynamics').glob('sample_*.json'))
        if samples:
            sample=read(samples[-1]);row.update({k:sample.get(k) for k in ('step','phase','time_s')})
            if row['phase'] is None:
                command=simulation/('command_%04d.json'%sample['step'])
                row['phase']=read(command)['command']['phase'] if command.exists() else 'initial_geometry'
            row['latest_seam_mm']=round(sample['seam_max_m']*1000,4)
            if sample.get('motion_frame'):row['motion_steps']=sample['motion_frame']['source_frame']+1
        log=simulation/'native_stdout.txt'
        if log.exists():row['native_log_age_seconds']=round(time.time()-log.stat().st_mtime,1)
        if (simulation/'execution.json').exists():
            row['status']='INDEPENDENT_AUDIT'
            row.pop('native_log_age_seconds',None)
        if (simulation/'dynamics_audit.json').exists():row['status']='PARENT_VERIFICATION'
        if (case/'result.json').exists():
            terminal=read(case/'result.json');row['status']=terminal['status'];row['error']=terminal.get('error')
            row.pop('native_log_age_seconds',None)
        summary=root/(name+'.summary.json')
        if summary.exists():row['wall_minutes']=round(read(summary)['wall_seconds']/60,1)
        if (case/'delivery/receipt.json').exists():row['video']='DELIVERED'
        elif (case/'delivery').exists():row['video']='RENDERING'
        rows.append(row)
    return dict(campaign=root.name,complete=(root/'campaign_result.json').exists(),cases=rows)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--root',type=Path,required=True)
    print(json.dumps(status(parser.parse_args().root),ensure_ascii=False))
