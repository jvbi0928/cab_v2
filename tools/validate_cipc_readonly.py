"""Finite non-interference controls for an external passive storage reader.

Every mode uses the exact pristine solver binary. Loading/reading must retain
byte-identical native exports, iteration counters and terminal time. This is
not autonomous adaptation or a full-physics certificate; no automatic admission.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_solver_policy import verify_installation
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from validate_upstream_observer import CASES

CASES_READONLY=dict(
    free=dict(CASES['free']),
    fixed_contact=dict(CASES['contact']),
    dynamic_contact=dict(CASES['contact'],height=0.,pins=True,four_corners=True,steps=40,
                         fixed_solid=False,solid_center=[0.,.35,0.]))


def validate(build,output):
    from clothbenchagent.production_blender import cloth,write_obj,write_vtk
    from clothbenchagent.tet_sphere import generate_tet_sphere
    base=verify_installation();build=Path(build).resolve();output=Path(output).absolute()
    result=load(build/'build_result.json');plan=load(build/'plan.json')
    if result['status']!='BUILT_NOT_ADMITTED' or file_digest(result['binary'])!=result['binary_sha256']:
        raise ValueError('unbuilt or changed reader')
    if any(file_digest(p)!=sha for p,sha in plan['files'].items()):
        raise ValueError('reader sources/dependencies changed')
    if result['solver_sha256']!=base['binary_sha256'] or output.exists() or output!=output.resolve():
        raise ValueError('pristine paired solver and fresh output required')
    output.mkdir()
    immutable_json(output/'plan.json',dict(reader=result,solver=base,cases=CASES_READONLY,
        validator_sha256=file_digest(__file__),child_sha256=file_digest(ROOT/'tools/validate_upstream_observer.py'),
        admission=False,policy='All exported native bytes and terminal exact; no tolerance adjustment'))
    report=dict(status='RUNNING',cases={},model_calls=0,
        scope='external installation validation; not an autonomous target scene')
    env=dict(os.environ,OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    for name,case in CASES_READONLY.items():
        folder=output/name;folder.mkdir()
        vertices,faces=cloth(dict(shape='rectangle',size=[1.,1.],segments=case['cells']))
        write_obj(folder/'cloth.obj',vertices,faces)
        if case['solid']:
            sphere=generate_tet_sphere(.16,4)
            write_vtk(folder/'solid.vtk',sphere['vertices'],sphere['tets'])
        modes={}
        for mode in ('pristine','import_only','read'):
            out=folder/mode;out.mkdir()
            cfg=dict(case=case,mode='pristine',repository=base['repository'],build=base['build'],
                binary_sha256=base['binary_sha256'],cloth=str(folder/'cloth.obj'),
                solid=str(folder/'solid.vtk'),output=str(out))
            if mode!='pristine':cfg['passive_reader']=dict(binary=result['binary'],
                sha256=result['binary_sha256'],enabled=mode=='read')
            immutable_json(out/'config.json',cfg)
            started=time.monotonic()
            with (out/'stdout.txt').open('x') as log:
                proc=subprocess.run([base['python'],'-B',str(ROOT/'tools/validate_upstream_observer.py'),
                    '--child',str(out/'config.json')],cwd=str(out),env=env,
                    stdout=log,stderr=subprocess.STDOUT,timeout=900)
            row=dict(returncode=proc.returncode,seconds=time.monotonic()-started)
            if proc.returncode==0:
                row['terminal']=load(out/'terminal.json')
                row['files']={p.name:file_digest(p) for p in (out/'output/parity').iterdir()
                              if p.suffix in ('.obj','.txt')}
            else:
                report.update(status='FAILED',failed_case=name,failed_mode=mode)
            modes[mode]=row
            immutable_json(out/'execution.json',row)
            print(json.dumps(dict(case=name,mode=mode,**{k:v for k,v in row.items() if k!='files'})),flush=True)
            if proc.returncode:
                report['cases'][name]=modes;immutable_json(output/'report.json',report);return 2
        equal=all(modes[m]['files']==modes['pristine']['files'] and
            modes[m]['terminal']==modes['pristine']['terminal'] for m in ('import_only','read'))
        from clothbenchagent.cipc_passive_readback import normalize,native_counters
        snapshots=[normalize(load(path,max_bytes=32*1024**2))
                   for path in sorted((folder/'read/readback').glob('*.json'))]
        counters=native_counters((folder/'read/output/parity/counter.txt').read_text(),
            case['collision'],case['steps'])
        contact_steps=sum(bool(s['contact_stencil_count']) for s in counters['steps'])
        coverage=(len(snapshots)==case['steps']+1 and
            counters['iterations']==snapshots[-1]['driver_iterations'] and
            (not case['solid'] or contact_steps>0))
        report['cases'][name]=dict(byte_identical=equal,runs=modes,
            storage_states=len(snapshots),native_contact_steps=contact_steps,coverage_verified=coverage)
        if not equal or not coverage:report['status']='FAILED'
    if report['status']!='FAILED':report['status']='PASS_NONINTERFERENCE_ONLY'
    if any(file_digest(p)!=sha for p,sha in plan['files'].items()):raise ValueError('protected source changed')
    immutable_json(output/'report.json',report)
    print(json.dumps(dict(status=report['status'],report=str(output/'report.json'))),flush=True)
    return 0 if report['status']=='PASS_NONINTERFERENCE_ONLY' else 2


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--build',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();sys.exit(validate(a.build,a.output))
