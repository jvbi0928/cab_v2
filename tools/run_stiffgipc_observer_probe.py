"""Bounded real GPU observer on/off development comparison (not MSC).

Uses only native scene 3 at its existing resolution/physics. Never substitutes
CPU, lowers resolution or changes solver precision following a failure.
"""
import argparse
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.scene_verifier.backend_contract import verify_build


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('build-manifest','build-result','output'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--frames',type=int,default=2)
    parser.add_argument('--timeout-seconds',type=int,default=120)
    args = parser.parse_args()
    if not 1 <= args.frames <= 10 or not 1 <= args.timeout_seconds <= 600:
        raise ValueError('bounded native development frames and timeout required')
    manifest_path,result_path = Path(args.build_manifest).resolve(),Path(args.build_result).resolve()
    binary = Path(load(result_path)['binary']).resolve()
    files = {'manifest':{'path':str(manifest_path),'category':'build_receipt'},
             'result':{'path':str(result_path),'category':'build_receipt'}}
    reference = {'kind':'stiffgipc-fresh-build-v1','manifest_file_id':'manifest','result_file_id':'result','command_file_ids':[]}
    identity = verify_build(reference,files,binary)
    root = Path(args.output).absolute()
    if any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        raise ValueError('nonredirected fresh output required')
    root.mkdir(parents=True,exist_ok=False)
    immutable_json(root/'build_identity.json',identity)
    results = []
    for observe in ('off','on'):
        output = root/observe
        output.mkdir()
        env = dict(os.environ, CAB_SCENE_NO='3',CAB_FRAME_LIMIT=str(args.frames),CAB_AUTOSTART='1',CAB_SAVE_SURFACE='1',
            CAB_OUTPUT_DIR=str(output)+'/',CBA_OUTPUT_DIR=str(output),CBA_RUN_ID=output.name,
            CBA_STIFFGIPC_OBSERVE='1' if observe=='on' else '0',DISPLAY=':1',XAUTHORITY='/run/user/1000/gdm/Xauthority',
            LD_LIBRARY_PATH='/home/gts/.local/cuda-12.2/lib64',OMP_NUM_THREADS='1')
        env.pop('LD_PRELOAD',None)
        start = time.monotonic()
        with (output/'stdout.txt').open('xb') as out, (output/'stderr.txt').open('xb') as err:
            def no_core_dump():
                resource.setrlimit(resource.RLIMIT_CORE,(0,0))
            child = subprocess.Popen([str(binary)],cwd=str(output),env=env,stdout=out,stderr=err,
                                     start_new_session=True,preexec_fn=no_core_dump)
            timeout = False
            try:
                child.wait(timeout=args.timeout_seconds)
            except subprocess.TimeoutExpired:
                timeout = True
            finally:
                try: os.killpg(child.pid,signal.SIGKILL)
                except ProcessLookupError: pass
                child.wait()
        unchanged = verify_build(reference,files,binary)==identity
        record = {'schema_version':'stiffgipc-observer-probe-v1','observe':observe,'frames':args.frames,
            'native_scene':3,'returncode':child.returncode,'timed_out':timeout,'wall_seconds':time.monotonic()-start,
            'build_identity':identity,'inputs_unchanged':unchanged,
            'artifacts':{p.relative_to(output).as_posix():file_digest(p) for p in sorted(output.rglob('*')) if p.is_file()},
            'scope':'native development observer noninterference; not task/model/MSC performance'}
        immutable_json(output/'execution.json',record)
        results.append(record)
    surfaces = [r['artifacts'] for r in results]
    names = [name for name in surfaces[0] if name.startswith('saveSurface/') and name.endswith('.obj')]
    complete = all(r['returncode']==0 and not r['timed_out'] and r['inputs_unchanged'] for r in results)
    matching = bool(names) and set(names)=={n for n in surfaces[1] if n.startswith('saveSurface/') and n.endswith('.obj')} and all(surfaces[0][n]==surfaces[1][n] for n in names)
    snapshots = None
    if complete:
        from clothbenchagent.native_stiffgipc import read_snapshots
        snapshots = sum(1 for _ in read_snapshots(root/'on/device_snapshots.jsonl','on'))
    report = {'schema_version':'stiffgipc-observer-noninterference-v1',
        'status':'PASS' if complete and matching and snapshots==args.frames+1 else 'FAIL',
        'native_executions':2,'same_exported_surface_bytes':matching,'surface_files':names,'snapshot_count':snapshots,
        'wall_seconds_off_on':[r['wall_seconds'] for r in results],
        'limitations':['One paired sample, not a statistical performance estimate.',
                       'Native surface exporter has finite decimal precision; byte equality is only its observed precision.',
                       'No hidden-state or long-horizon equivalence, contact correctness or task acceptance claimed.']}
    immutable_json(root/'comparison.json',report)
    print(report)
    return 0 if report['status']=='PASS' else 2


if __name__ == '__main__':
    sys.exit(main())
