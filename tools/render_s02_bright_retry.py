"""Explicit source-adapter composition for the independently frozen S02 retry.

Uses the unchanged bright renderer; substitutes only its native reader with
the retry's actual, freshly measured raw stream. Does not bypass render checks.
"""
import argparse
import copy
import json
from pathlib import Path
import subprocess
import sys
import time
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,loads,confined
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools import render_gallery_bright as renderer
from tools.render_cipc_gallery import surface_groups,clamp_geometry


def freeze(collection,study,base):
    collection=Path(collection).absolute(); collection.relative_to(ROOT); study=Path(study).absolute(); base=Path(base).absolute()
    if collection.exists() or any(p.is_symlink() for p in (collection,)+tuple(collection.parents)): raise ValueError('new retry image collection required')
    plan=copy.deepcopy(load(base/'collection_plan.json'))
    entry=next(e for e in plan['entries'] if e['candidate_id']=='S02')
    entry.update(adapter='s02_native_dbc_retry',study=str(study),native_plan_sha256=file_digest(study/'plan.json'))
    entry.pop('case',None); entry.pop('static_case',None)
    plan['source_hashes'][str(Path(__file__).resolve())]=file_digest(__file__)
    plan['source_hashes'][str(ROOT/'tools/study_s02_fine_retry.py')]=file_digest(ROOT/'tools/study_s02_fine_retry.py')
    plan['edition_scope']='Only S02 is rendered here; unchanged reviewed images from the base collection will be assembled separately.'
    collection.mkdir(parents=True); immutable_json(collection/'collection_plan.json',plan)
    for path,sha in plan['source_hashes'].items():
        if file_digest(path)!=sha: raise ValueError('base presentation source changed')
        dest=collection/'implementation_snapshot'/Path(path).relative_to(ROOT); dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb') as stream: stream.write(Path(path).read_bytes())
    return plan


def retry_native(entry,static=False):
    if static or entry['candidate_id']!='S02' or entry['adapter']!='s02_native_dbc_retry': raise ValueError('only declared S02 retry source')
    root=Path(entry['study']); plan=load(root/'plan.json'); result=load(root/'result.json')
    if (plan['schema']!='s02-fine-native-dbc-retry-v1' or result['status']!='PASS' or result['plan_sha256']!=entry['native_plan_sha256']
            or file_digest(root/'plan.json')!=entry['native_plan_sha256'] or result['model_calls']!=0 or result['formal_ready'] is not False):
        raise ValueError('complete source-bound retry required')
    for path,sha in result['artifacts'].items():
        if file_digest(confined(root,path))!=sha: raise ValueError('retry artifact changed')
    started=time.monotonic()
    proc=subprocess.run(['/home/gts/anaconda3/bin/python3','-B',str(ROOT/'tools/study_s02_fine_retry.py'),'--root',str(root),'--audit'],
        cwd=str(ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True,timeout=900)
    if proc.returncode or loads(proc.stdout)['status']!='PASS': raise ValueError('independent retry remeasurement failed: '+proc.stderr[-2000:])
    audit_seconds=time.monotonic()-started
    raw=root/'execution/observations/observations.jsonl'; frames=[]; overlays=[]; previous=None; seq=0
    with raw.open() as stream:
        for i,line in enumerate(stream):
            row=loads(line)
            if row['run_id']!=plan['case']['id'] or abs(row['time']-i*.01)>1e-12: raise ValueError('retry native clock changed')
            seq=validate_snapshot_clock(row['native_snapshot']['step'],row['time'],previous,seq); previous=row['time']
            frames.append((i,row['time'],surface_groups(row))); overlays.append(clamp_geometry(row))
    if len(frames)!=201: raise ValueError('retry native stream incomplete')
    return frames,{'source':str(raw),'source_sha256':file_digest(raw),'study_root':str(root),'plan_sha256':file_digest(root/'plan.json'),
        'result_path':str(root/'result.json'),'result_sha256':file_digest(root/'result.json'),'native_clamp_overlays':overlays,
        'object_display_colors':{'cloth':[.045,.35,.48,1]},'source_adapter_sha256':file_digest(__file__),
        'independent_remeasurement':{'status':'PASS','wall_seconds':audit_seconds,'wall_limit_seconds':900,'entry_sha256':file_digest(ROOT/'tools/study_s02_fine_retry.py')},
        'spec':{'candidate_id':'S02','name':entry['name'],'segments':80,'steps':200,'duration':2.,
            'objects':[{'object_id':'cloth','kind':'cloth','shape':'rectangle'}]}}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--collection',required=True); p.add_argument('--freeze',action='store_true'); p.add_argument('--study'); p.add_argument('--base')
    args=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:]; a=p.parse_args(args)
    if a.freeze: freeze(a.collection,a.study,a.base)
    else:
        # Explicit dependency composition, recorded in the frozen source list.
        renderer.load_native=retry_native
        renderer.render(a.collection,'S02')
