"""Create a local-only source/evidence handoff, without credentials or binaries.

Not a public release or clean-machine installer. Existing solver/environment
and raw evidence paths remain explicit external dependencies. No overwrites.
"""
import argparse
import json
from pathlib import Path
import sys
import tarfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from tools.build_handoff_evidence import code_lock


def select_files(study,report,boundaries,recovery,extension=None):
    plan=load(study/'study_plan.json')
    result=load(report)
    if not result['all_trials_concluded']: raise ValueError('finish every planned trial before handoff')
    if result['code_lock_digest']!=plan['code_lock']['digest']: raise ValueError('report/study lock mismatch')
    lock=code_lock(ROOT)
    acceptance=load(study/'acceptance_evidence.json')
    if acceptance['code_lock']['digest']!=lock['digest']:
        raise ValueError('source changed after final acceptance tests')
    if any(suite['summary'].get('FAIL',0) for suite in acceptance['suites'].values()):
        raise ValueError('final acceptance suite contains failing tests')
    selected={name:ROOT/name for name in lock['files']}
    for name in ('README.md','docs/MSC本机使用说明.md','docs/production_recipe_api.md',
                 'docs/implementation/msc_completion_pilot_20260930.md'):
        selected[name]=ROOT/name
    for name in ('study_plan.json','local_environment.json','acceptance_bindings.json',
                 'acceptance_evidence.json','acceptance_evidence.md','交付与剩余工作.md'):
        selected['evidence/'+name]=study/name
    selected['evidence/study_report.json']=Path(report)
    selected['evidence/boundaries_report.json']=boundaries/'report.json'
    selected['evidence/boundaries_protocol.json']=boundaries/'protocol.json'
    selected['evidence/recovery_report.json']=recovery/'report.json'
    selected['evidence/recovery_protocol.json']=recovery/'protocol.json'
    if extension is not None:
        extended=load(extension/'report.json')
        if set(extended['cases'])!={'on','off'} or any(
                row['status'] in ('NOT_RUN','STARTED_UNRESOLVED') for row in extended['cases'].values()):
            raise ValueError('translation extension has unfinished arms')
        selected['evidence/translation_report.json']=extension/'report.json'
        selected['evidence/translation_protocol.json']=extension/'protocol.json'
    for p in sorted(study.glob('*tests*.xml')): selected['evidence/'+p.name]=p
    for name,path in selected.items():
        if path.is_symlink() or not path.is_file(): raise ValueError('missing/redirected handoff file: '+name)
        if '.codex' in path.parts or path.name=='auth.json' or path.suffix in ('.so','.obj','.vtk','.blend'):
            raise ValueError('credential/binary/mesh not permitted in local source handoff')
    return selected,lock,result


def package(study,report,boundaries,recovery,output,extension=None):
    if output.exists() or Path(str(output)+'.manifest.json').exists(): raise ValueError('new package path required')
    selected,lock,result=select_files(study,report,boundaries,recovery,extension)
    manifest={'schema_version':'msc-local-handoff-v1','scope':'local research snapshot, not redistribution/portable installation',
        'code_lock':lock,'files':{name:file_digest(path) for name,path in sorted(selected.items())},
        'external_dependencies':['configured CIPC source/binary and IPC environment','Blender','Codex account',
            'raw experimental outputs at recorded original local paths'],
        'study_summary':result['summary'],'source_study_report':str(report),
        'exclusions':['account contents','model credentials','native binaries','third-party mesh assets','raw model/solver output duplication']}
    output.parent.mkdir(parents=True,exist_ok=True)
    with tarfile.open(str(output),'x:gz') as archive:
        for name,path in sorted(selected.items()): archive.add(str(path),arcname=name,recursive=False)
    # Independently re-read archive members, not merely trust tar exit status.
    import hashlib
    with tarfile.open(str(output),'r:gz') as archive:
        members=archive.getmembers()
        if len(members)!=len(selected) or any(not member.isfile() for member in members):
            raise ValueError('unexpected archive member')
        for member in members:
            actual=hashlib.sha256(archive.extractfile(member).read()).hexdigest()
            if actual!=manifest['files'][member.name]: raise ValueError('archive content mismatch')
    manifest['archive_sha256']=file_digest(output)
    immutable_json(str(output)+'.manifest.json',manifest)
    print(json.dumps({'archive':str(output),'files':len(selected),'sha256':manifest['archive_sha256']},ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('study','report','boundaries','recovery','output'): parser.add_argument('--'+name,required=True)
    parser.add_argument('--extension',help='optional separately registered translation pilot evidence')
    args=parser.parse_args()
    package(*(Path(getattr(args,name)).resolve() for name in ('study','report','boundaries','recovery','output')),
            extension=Path(args.extension).resolve() if args.extension else None)
