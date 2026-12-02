"""Local MSC entry: preflight, fresh build, evidence report and native preview.

No dependency installation, credentials export, model change or solver rebuild.
The configured local environment is required; this is not a portable installer.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load,confined
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from tools.run_msc_from_zero import run as fresh,CLI
from tools.report_msc_from_zero import audit
from tools.report_msc_reliability import token_usage

BASELINE=ROOT/'output/msc_interface_repair_20260929_r01/fresh_01'
REPOSITORY=Path('/home/gts/benchmark/projects/Codim-IPC-main')
BUILD=ROOT/'output/cipc_native_20260924_CQ3UqC/build'
IPC=Path('/home/gts/anaconda3/envs/IPC/bin/python3.10')
BLENDER=Path('/usr/local/bin/blender')


def preflight():
    required={'IPC Python':IPC,'Blender':BLENDER,'Codex':Path(CLI),
        'CIPC source':REPOSITORY/'Python/Drivers/FEMDiscreteShellBase.py',
        'configured native build':BUILD,'account file (contents never read)':Path('/home/gts/.codex/auth.json')}
    rows={name:{'path':str(path),'exists':path.exists()} for name,path in required.items()}
    for name,path in (('IPC Python',IPC),('Blender',BLENDER),('Codex',Path(CLI))):
        if rows[name]['exists']:
            process=subprocess.run([str(path),'--version'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                timeout=30,universal_newlines=True)
            lines=process.stdout.splitlines()
            versions=[line for line in lines if line.startswith(('Python ','Blender ','codex-cli '))]
            rows[name].update(returncode=process.returncode,version=versions[:1],
                             warnings=[line for line in lines if line.startswith('WARNING:')][:3])
    binaries=sorted(BUILD.glob('JGSL*.so'))
    rows['native module']={'exists':bool(binaries),'files':[{'path':str(p),'sha256':file_digest(p)} for p in binaries]}
    ok=all(r['exists'] and r.get('returncode',0)==0 for r in rows.values())
    return {'status':'READY_FOR_EXECUTION_ATTEMPT' if ok else 'MISSING_DEPENDENCY','checks':rows,
        'boundary':'file/version preflight only; does not prove network authentication, namespace permission or native ABI readiness',
        'environment_policy':'native stages use absolute IPC Python, no dependence on shell conda activation'}


def render(root,output,all_frames=True):
    root=active_version(root)
    card=load(root/'construction/scene_run/run_card.json')
    if card['status']!='ACCEPTED': raise ValueError('accepted native run required for final preview')
    records=[]
    for p in (root/'construction/scene_run/execution_records').glob('*.json'):
        record=load(p)
        if (record['stage']=='formal' and record['returncode']==0 and record['inputs_unchanged'] and
                record['candidate_digest']==card['candidate_digest']):
            records.append(p)
    if len(records)!=1: raise ValueError('ambiguous formal execution; select it explicitly with the renderer')
    command=[str(BLENDER),'--background','--factory-startup','--disable-autoexec','--offline-mode',
        '--threads','2','--python-exit-code','19','--python',str(ROOT/'tools/render_msc_closed_loop.py'),
        '--','--execution',str(records[0]),'--output',str(output)]
    command+=['--all-frames'] if all_frames else ['--frames','0','20','40','60']
    if output.exists(): raise ValueError('new preview directory required')
    with (root/'preview_stdout.log').open('x') as stream:
        result=subprocess.run(command,cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,timeout=900)
    if result.returncode: raise RuntimeError('native render failed; see preview_stdout.log')
    return str(output/'index.html')


def active_version(root):
    pointer=root/'local_asset_revision.json'
    if pointer.exists():
        selected=load(pointer)
        revision=confined(root,selected['relative_root'],must_exist=False)
        if not revision.is_dir(): raise ValueError('selected revision missing')
        if file_digest(revision/'result.json')!=selected['result_sha256']:
            raise ValueError('selected revision result changed')
        if load(revision/'authority.json')['scene_root']!=str(root/'construction/scene_run'):
            raise ValueError('revision belongs to a different predecessor')
        return revision
    return root


def recover_assets(root):
    from tools.msc_asset_revision import recover_existing
    revision=root/'asset_revision'
    result=recover_existing(root,revision,{'author':'local execution owner',
        'scope':'explicit --execute recover-assets or --asset-recovery; one proved source-asset revision using remaining budgets'})
    if result['status']=='ACCEPTED':
        immutable_json(root/'local_asset_revision.json',{'relative_root':'asset_revision',
            'result_sha256':file_digest(revision/'result.json'),'predecessor_preserved':True})
    return result


def summarize(root):
    selected=active_version(root)
    if (selected/'result.json').exists() and load(selected/'result.json').get('status')=='ACCEPTED':
        if load(selected/'result.json').get('schema_version')=='asset-revision-result-v1':
            from tools.report_msc_asset_revision import audit as audit_revision
            result=audit_revision(selected)
        else: result=audit(selected)
    else:
        path=root/'pipeline_error.json' if (root/'pipeline_error.json').exists() else root/'result.json'
        result={'engineering_full_flow_success':False,'terminal':load(path) if path.exists() else None}
        if (root/'asset_revision').exists():
            old,new=token_usage(root),token_usage(root/'asset_revision')
            result['actual_model_usage']={k:old[k]+new[k] for k in ('input_tokens','output_tokens','total_tokens')}
            result['actual_model_usage'].update(calls=old['calls']+new['calls'],complete=old['complete'] and new['complete'])
            terminal=root/'asset_revision/result.json'
            result['asset_revision_terminal']=load(terminal) if terminal.exists() else 'INCOMPLETE'
    result.setdefault('actual_model_usage',token_usage(root))
    if not result['engineering_full_flow_success'] and not result['actual_model_usage']['calls']:
        result['actual_model_usage']['complete']=False
    target=root/('local_report_{:03d}.json'.format(len(list(root.glob('local_report_*.json')))+1))
    immutable_json(target,result)
    return {'report':str(target),'success':result['engineering_full_flow_success'],'usage':result['actual_model_usage']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('preflight','run','recover-assets','report','preview'))
    parser.add_argument('--output')
    parser.add_argument('--skill',choices=('on','off'),default='on')
    parser.add_argument('--token-mode',choices=('enforce','observe_only'),default='enforce')
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--no-preview',action='store_true')
    parser.add_argument('--asset-recovery',action='store_true',help='allow one proved asset-domain failure to return to production; original budgets remain')
    args=parser.parse_args()
    if args.action=='preflight':
        result=preflight(); print(json.dumps(result,ensure_ascii=False,indent=2))
        if args.output: immutable_json(Path(args.output).resolve(),result)
        return 0 if result['status']=='READY_FOR_EXECUTION_ATTEMPT' else 1
    if not args.output: parser.error('--output required')
    root=Path(args.output).resolve()
    if args.action=='report': print(json.dumps(summarize(root),ensure_ascii=False)); return 0
    if args.action=='preview': print(render(root,root/'preview')); return 0
    if not args.execute: parser.error('real model/Blender/solver execution requires --execute')
    if args.action=='recover-assets':
        result=recover_assets(root)
        print(json.dumps(result if result['status']=='NOT_ELIGIBLE' else
            {'status':result['status'],'reason':result['reason']},ensure_ascii=False),flush=True)
        if result['status']=='ACCEPTED': print(json.dumps(summarize(root),ensure_ascii=False),flush=True)
        return 0 if result['status']=='ACCEPTED' else 1
    if root.exists(): raise ValueError('new run directory required; recovery is never implicit')
    check=preflight()
    if check['status']!='READY_FOR_EXECUTION_ATTEMPT':
        print(json.dumps(check,ensure_ascii=False,indent=2)); return 2
    authorization=None
    if args.token_mode=='observe_only':
        authorization=immutable_json(root.parent/(root.name+'.token_authorization.json'),{
            'schema_version':'fresh-replication-authorization-v1','token_mode':'observe_only',
            'user_message':'Owner explicitly selected --execute --token-mode observe_only in the local MSC CLI',
            'skill_mode':args.skill,'baseline_root':str(BASELINE),
            'baseline_result_sha256':file_digest(BASELINE/'result.json'),'output_roots':[str(root)]})
    try:
        code=fresh(root,REPOSITORY,BUILD,args.skill,budget_amendment=authorization,token_mode=args.token_mode)
    except Exception:
        if root.exists():
            immutable_json(root/'local_preflight.json',check)
            print(json.dumps(summarize(root),ensure_ascii=False),flush=True)
        raise
    immutable_json(root/'local_preflight.json',check)
    if code!=0 and args.asset_recovery:
        recovered=recover_assets(root)
        if recovered['status']=='ACCEPTED': code=0
        else: print(json.dumps({'asset_recovery':recovered},ensure_ascii=False),flush=True)
    print(json.dumps(summarize(root),ensure_ascii=False),flush=True)
    if code==0 and not args.no_preview: print(render(root,root/'preview'),flush=True)
    return code


if __name__=='__main__': sys.exit(main())
