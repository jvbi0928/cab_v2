"""Publish an experimental pristine-solver/passive-reader environment grant.

Does not register an execution adapter, alter the default shell installation,
or claim a native consumed-input witness. Original controls remain unchanged.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.cipc_solver_policy import verify_installation,experimentation_environment
from clothbenchagent.cipc_passive_readback import normalize,native_counters


def prepare(build,parity,output):
    from clothbenchagent.artifact_geometry import read
    from clothbenchagent.repository_adapter_runtime import INITIAL_EXPORT_ATOL_M,INITIAL_EXPORT_RTOL
    base=verify_installation();build=Path(build).resolve();parity=Path(parity).resolve()
    output=Path(output).absolute()
    built=load(build/'build_result.json');plan=load(build/'plan.json');report=load(parity/'report.json')
    if output.exists() or output!=output.resolve():raise ValueError('fresh output required')
    if built['status']!='BUILT_NOT_ADMITTED' or built['solver_sha256']!=base['binary_sha256']:
        raise ValueError('pristine solver paired build required')
    if any(file_digest(p)!=sha for p,sha in plan['files'].items()) or file_digest(built['binary'])!=built['binary_sha256']:
        raise ValueError('passive reader build provenance changed')
    selected=load(parity/'plan.json')
    if selected['reader']!=built or selected['solver']['binary_sha256']!=base['binary_sha256']:
        raise ValueError('parity is for another installation')
    if report['status']!='PASS_NONINTERFERENCE_ONLY' or set(report['cases'])!={'free','fixed_contact','dynamic_contact'}:
        raise ValueError('complete finite parity controls required')
    observed={}
    for name,row in report['cases'].items():
        if row.get('byte_identical') is not True or row.get('coverage_verified') is not True:
            raise ValueError('actual contact coverage and exact parity required')
        for mode,record in row['runs'].items():
            folder=parity/name/mode
            if record['returncode']!=0 or load(folder/'terminal.json')!=record['terminal']:
                raise ValueError('unsuccessful control')
            files={p.name:file_digest(p) for p in (folder/'output/parity').iterdir() if p.suffix in ('.obj','.txt')}
            if files!=record['files'] or files!=row['runs']['pristine']['files']:
                raise ValueError('control native bytes differ')
            if record['terminal']!=row['runs']['pristine']['terminal']:
                raise ValueError('native control terminal differs')
        states=[]
        for i,path in enumerate(sorted((parity/name/'read/readback').glob('*.json'))):
            state=normalize(load(path,max_bytes=32*1024**2));states.append(state)
            mesh=read(parity/name/'pristine/output/parity'/('shell%d.obj'%i),'obj-tri-v1')
            if state['triangles']!=mesh['faces'] or len(state['positions'])!=len(mesh['vertices']):
                raise ValueError('passive/native export topology differs')
            if any(abs(a-b)>INITIAL_EXPORT_ATOL_M+INITIAL_EXPORT_RTOL*abs(b)
                   for p,q in zip(state['positions'],mesh['vertices']) for a,b in zip(p,q)):
                raise ValueError('passive/native export coordinates differ')
        count=selected['cases'][name]['steps']
        if len(states)!=count+1:raise ValueError('incomplete passive states')
        counters=native_counters((parity/name/'read/output/parity/counter.txt').read_text(),
            selected['cases'][name]['collision'],count)
        contact=sum(bool(v['contact_stencil_count']) for v in counters['steps'])
        if selected['cases'][name]['solid'] and not contact:raise ValueError('no actual contact coverage')
        if counters['iterations']!=states[-1]['driver_iterations']:raise ValueError('native/driver counters differ')
        observed[name]=dict(states=len(states),contact_steps=contact,native_export_correspondence=True)
    files={str(p):file_digest(p) for root in (build,parity) for p in root.rglob('*') if p.is_file()}
    output.mkdir()
    # Expose only the reader source/API, never installation fixtures, target
    # assets, parity outcomes, old scene configurations or trajectories.
    source=output/'source';source.mkdir()
    (source/'CBA_READONLY.cpp').write_bytes((ROOT/'native_patches/CBA_READONLY.cpp').read_bytes())
    env=experimentation_environment()
    env['files'][built['binary']]=built['binary_sha256']
    env['module_roots'].append(str(build))
    env['preloads'].append(dict(module='CBAReadOnly',path=built['binary']))
    from clothbenchagent.repository_environment import register
    registered=register(env)
    immutable_json(output/'environment.json',env)
    immutable_json(output/'validation.json',dict(status='PASSIVE_EXPERIMENT_ENVIRONMENT_ONLY',
        original_evidence=files,finite_checks=observed,environment_identity=registered['identity'],
        consumed_input_witness=False,adapter_registered=False,target_admitted=False,
        helper_origin='external maintenance read-only installation',numerical_solver_rebuilt=False))
    print(json.dumps(dict(environment=str(output/'environment.json'),source=str(source),checks=observed)),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--build',type=Path,required=True);p.add_argument('--parity',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();prepare(a.build,a.parity,a.output)
