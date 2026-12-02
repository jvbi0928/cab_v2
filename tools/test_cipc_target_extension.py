"""Real C++ ABI and atomic-target controls; not a scene simulation result."""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load


def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--output',required=True)
    args=parser.parse_args(); output=Path(args.output).absolute(); output.mkdir(parents=True,exist_ok=False)
    build=ROOT/'output/s04_native_release_fix_20261009_001/build'
    extension=ROOT/'output/cipc_target_extension_20261009_001'
    for path in (build,extension):
        r=load(path/'build_result.json')
        if r['status']!='BUILT' or file_digest(r['binary'])!=r['sha256']: raise ValueError('binary provenance changed')
        sys.path.insert(0,str(path))
    os.environ.update(OMP_NUM_THREADS='1',OMP_PROC_BIND='false',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    import JGSL
    import CBA_TARGETS
    from JGSL import Storage,FEM,MeshIO,Vector3d,Vector4i
    JGSL.Kokkos_Initialize()
    mesh=output/'input.obj'; mesh.write_text('v 0 0 0\nv 1 0 0\nv 0 0 1\nv 1 0 1\nf 1 3 2\nf 2 3 4\n')
    x=Storage.V3dStorage(); elements=Storage.V3iStorage(); MeshIO.Read_TriMesh_Obj(str(mesh),x,elements)
    dbc=Storage.V4dStorage(); motions=Storage.V2iV3dV3dV3dSdStorage()
    zero=Vector3d(0,0,0)
    FEM.Init_Dirichlet(x,Vector3d(-.1,-.1,-.1),Vector3d(1.1,1.1,1.1),zero,zero,Vector3d(0,1,0),0.,dbc,motions,Vector4i(0,0,4,2))
    all_targets=CBA_TARGETS.TargetDriver(dbc,[0,1,2,3]); active=CBA_TARGETS.TargetDriver(dbc,[0,2])
    initial=all_targets.snapshot(); active.apply(.02,[[0,.1,0],[0,.2,1]])
    changed=all_targets.snapshot(); current=active.snapshot()
    assert current['sequence']==1 and current['h']==.02
    assert changed['constraints'][0][2:]==(0.,.1,0.) and changed['constraints'][2][2:]==(0.,.2,1.)
    assert changed['constraints'][1]==initial['constraints'][1] and changed['constraints'][3]==initial['constraints'][3]
    rejected=[]
    for name,operation in (
        ('unconstrained_vertex',lambda:CBA_TARGETS.TargetDriver(dbc,[5])),
        ('duplicate_vertex',lambda:CBA_TARGETS.TargetDriver(dbc,[0,0])),
        ('empty_driver',lambda:CBA_TARGETS.TargetDriver(dbc,[])),
        ('wrong_target_count',lambda:active.apply(.02,[[0,0,0]])),
        ('nonfinite_target',lambda:active.apply(.02,[[0,0,0],[float('nan'),0,0]])),
        ('invalid_step',lambda:active.apply(0,[[0,0,0],[0,0,1]]))):
        try: operation()
        except (ValueError,RuntimeError): rejected.append(name)
        else: raise ValueError('invalid native operation accepted: '+name)
        assert active.snapshot()==current and all_targets.snapshot()==changed
    MeshIO.Write_TriMesh_Obj(x,elements,str(output/'nodes_after.obj'))
    from clothbenchagent.asset_formats import read_mesh
    assert read_mesh(mesh,'obj-tri-v1')['vertices']==read_mesh(output/'nodes_after.obj','obj-tri-v1')['vertices']
    result={'status':'PASS','scope':'native boundary ABI and six negative controls, no dynamics acceptance',
        'rejected_operations':rejected,'native_before':initial,'native_after':changed,
        'extension_sha256':file_digest(CBA_TARGETS.__file__),'jgsl_sha256':file_digest(JGSL.__file__),
        'node_geometry_unchanged':True,'code_sha256':file_digest(__file__)}
    immutable_json(output/'result.json',result); print(json.dumps({'status':result['status'],'controls':len(rejected)}))
    # Native storages must be destroyed before Kokkos finalization at process exit.


if __name__=='__main__': main()
