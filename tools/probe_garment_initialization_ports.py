"""Real native force-update smoke test, no integration or garment-fit claim."""
import argparse
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.garment_initialization import policy
from clothbenchagent.cipc_garment_initialization import CIPCInitializationAdapter


def run(reference,output):
    cfg=json.loads(Path(reference).read_text());out=Path(output).absolute()
    if out.exists() or out!=out.resolve():raise ValueError('fresh port smoke output required')
    cfg.update(output=str(out),policy=policy());out.mkdir(parents=True)
    os.environ['CIPC_OUTPUT_FOLDER']=str(out/'native')
    adapter=CIPCInitializationAdapter(cfg);initial=adapter.snapshot();rows=[]
    for fraction in (0.,.25,.5,1.,0.):
        cmd=dict(dt=.02,seam_stiffness=10.,gravity=[0.,-9.81*fraction,0.])
        readback=adapter.apply(cmd);snap=adapter.snapshot()
        if any(a[k]!=b[k] for a,b in zip(initial['nodes'],snap['nodes']) for k in ('id','position','velocity','mass')):
            raise ValueError('force update mutated state')
        if any(initial[k]!=snap[k] for k in ('triangles','constraints','shell_material','step')):
            raise ValueError('force update mutated topology/material/clock')
        rows.append(dict(fraction=fraction,readback=readback,cloth_node_force=list(snap['nodes'][0]['body_force']),
                         cloth_node_mass=snap['nodes'][0]['mass']))
    result=dict(passed=True,actual_native_checks=rows,no_integration=True,physics_accepted=False,
        state_except_force_unchanged=True,binary=file_digest(next(Path(cfg['build']).glob('JGSL*.so'))),
        adapter_sha256=file_digest(ROOT/'clothbenchagent/cipc_garment_initialization.py'))
    immutable_json(out/'port_test.json',result)
    print('CBA_PORT_TEST '+json.dumps(result))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--reference-request',required=True);p.add_argument('--output',required=True)
    a=p.parse_args();run(a.reference_request,a.output)
