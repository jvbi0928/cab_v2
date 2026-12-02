"""Real zero-step known-asset conversion -> C-IPC load -> independent audit.

No arbitrary loader certification, model call, MSC run or dynamics claim.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.asset_conversion import convert_geometry,verify_receipt
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,loads
from tools.prepare_msc_closed_loop import physics


def audit(root):
    root = Path(root).resolve()
    receipt = load(root/'target.obj.conversion.json')
    verify_receipt(receipt,receipt['policy'])
    execution = load(root/'native_load/execution.json')
    if execution['returncode'] or execution['timed_out']:
        raise ValueError('native loader did not complete')
    for relative,expected in execution['artifacts'].items():
        if file_digest(root/'native_load'/relative)!=expected:
            raise ValueError('native probe output changed')
    identity = load(root/'input_identity.json')
    if any(file_digest(path)!=sha for path,sha in identity['files'].items()):
        raise ValueError('native code, build or input changed')
    child = load(root/'native_load/child_result.json')
    if child['binary_sha256']!=identity['binary_sha256']:
        raise ValueError('wrong actual native binary')
    raw_path = root/'native_load/observations/observations.jsonl'
    with raw_path.open() as stream:
        raw = loads(stream.readline())
        if stream.readline(): raise ValueError('only the initial snapshot is authorized')
    # Independent numeric oracle for the authored cm XY triangle, y/z swap,
    # reverse numbering, translation [1,2,3], native translation [3,1,0].
    # It never calls the converter or row normalizer for expected coordinates.
    expected = [[4.,3.,4.],[6.,3.,3.],[4.,3.,3.]]
    component = next(c for c in raw['components'] if c['object_id']=='shell:1')
    start,elem_start,end,elem_end = component['range']
    nodes = raw['native_snapshot']['nodes'][start:end]
    body = next(c for c in raw['components'] if c['object_id']=='volume:0')
    body_nodes = raw['native_snapshot']['nodes'][body['range'][0]:body['range'][2]]
    checks = {
        'initial_snapshot_identity':raw['run_id']=='native_load' and raw['time']==0 and child['actual_time']==0,
        'target_asset_hash':component['asset_sha256']==receipt['target']['sha256'],
        'node_identity':(end-start)==3 and [n['id'] for n in nodes]==list(range(start,end)),
        'known_world_coordinates':[n['position'] for n in nodes]==expected,
        'known_winding_and_permutation':raw['native_snapshot']['triangles'][elem_start:elem_end]==[[elem_start,start+1,start+2,start]],
        'region_permutation':receipt['regions_after']['selected']['indices']==[0,2],
        'effective_gravity':all(n['mass']>0 and all(abs(f/n['mass']-g)<1e-12
            for f,g in zip(n['body_force'],[0.,-9.81,0.])) for n in nodes+body_nodes),
        'effective_body_initial_velocity':bool(body_nodes) and all(n['velocity']==[1.,0.,0.] for n in body_nodes),
        'no_unintended_layer_constraints':not any(start<=c[1]<end for c in raw['native_snapshot']['constraints']),
    }
    return {'schema_version':'known-converted-asset-native-audit-v1',
        'status':'PASS' if all(checks.values()) else 'FAIL','checks':checks,
        'conversion_receipt_sha256':file_digest(root/'target.obj.conversion.json'),
        'native_execution_sha256':file_digest(root/'native_load/execution.json'),
        'native_raw_sha256':file_digest(raw_path),'audit_code_sha256':file_digest(__file__),
        'scope':'Only this exact converted shell asset, separate existing base/tet, initial state and companion vectors. '
                'Region permutation checked, not used as a DBC here. No motion sequence/remesh/UV constitutive/dynamic certification.'}


def run(args):
    root = Path(args.output).resolve(); root.mkdir(parents=True,exist_ok=False)
    source = root/'source_cm.obj'
    source.write_text('v 0 0 0\nv 200 0 0\nv 0 100 0\nf 1 2 3\n')
    policy = {'operation':'encoding_units_axes_reindex','source_profile':'obj-tri-v1','target_profile':'obj-tri-v1',
        'representation':'shell','source_unit':'cm','target_unit':'m','axis_matrix':[[1,0,0],[0,0,1],[0,1,0]],
        'translation':[1,2,3],'old_to_new':[2,1,0],'material_coordinates':'none','position_tolerance':0}
    receipt = convert_geometry(source,root/'target.obj',policy,
        {'selected':{'asset_sha256':file_digest(source),'indices':[0,2],'entity_kind':'vertex'}},
        {'gravity':{'quantity':'acceleration','before':[0,0,-981]},
         'body_velocity':{'quantity':'velocity','before':[100,0,0]}})
    p = physics()
    assets = Path(args.asset_root).resolve()
    config = dict(p, purpose='Known conversion/native load audit; zero solver steps; not MSC.',
        assets={'base':str(assets/'contact_floor.obj'),'layer':str(root/'target.obj'),'sphere':str(assets/'contact_tet.vtk')},
        free_layer_angles_deg=[0],free_layer_translations=[[3,1,0]],layer_spacing=1,
        sphere_translate=[0,.005,0],sphere_scale=[1,1,1],frame_dt=.02,
        sphere_initial_velocity=receipt['world_vector_updates']['body_velocity']['after'],
        gravity=receipt['world_vector_updates']['gravity']['after'])
    config.pop('initial_velocity')
    immutable_json(root/'config.json',config)
    build,repo = Path(args.build_directory).resolve(),Path(args.repository).resolve()
    binaries = list(build.glob('JGSL*.so'))
    if len(binaries)!=1: raise ValueError('one exact native module required')
    probe = ROOT/'tools/run_cipc_observation_probe.py'
    dependencies = [binaries[0],probe,root/'config.json',Path(args.python).resolve()]
    dependencies += sorted((repo/'Python').rglob('*.py'))
    dependencies += [Path(p) for p in config['assets'].values()]
    immutable_json(root/'input_identity.json',{'binary_sha256':file_digest(binaries[0]),
        'files':{str(path):file_digest(path) for path in dependencies}})
    command = [str(Path(args.python).resolve()),str(probe),'--repository',str(repo),'--build-directory',str(build),
        '--config',str(root/'config.json'),'--output',str(root/'native_load'),'--steps','0','--observe','on',
        '--constraints','base_range','--timeout-seconds','60','--memory-mib','4096']
    completed = subprocess.run(command,cwd=str(ROOT),timeout=75)
    if completed.returncode: return completed.returncode
    result = audit(root)
    immutable_json(root/'independent_audit.json',result)
    print(json.dumps(result))
    return 0 if result['status']=='PASS' else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('repository','build-directory','python','asset-root','output'):
        parser.add_argument('--'+name,required=True)
    return run(parser.parse_args())


if __name__=='__main__': sys.exit(main())
