"""Isolated owner-only native fault injection; never imported by production."""
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def main():
    config_path,repository,build,output,steps,port,fault=sys.argv[1:]
    from clothbenchagent.contracts.strict_io import load
    from clothbenchagent.contracts.scene_package import immutable_json
    from clothbenchagent.native_cipc import CIPCRecorder
    from clothbenchagent.cipc_shell_driver import run
    config=load(config_path);steps=int(steps)
    capture=CIPCRecorder.capture
    def injected(self,sim):
        if sim.t==0 and os.environ['CBA_STAGE']=='formal':
            before=self.backend.CBA_Shell_Input  # actual native readback remains enabled
            if fault=='native_material':
                m=config['cloth'];old_offset=sim.thickness
                sim.initialize(m['density'],m['youngs_modulus']*2,m['poisson_ratio'],m['thickness'],0)
                sim.initialize_OIPC(config['ipc_thickness'],old_offset)
                sim.shell_E=m['youngs_modulus']  # deliberately plausible driver/config declaration
            elif fault=='native_rest':
                from JGSL import Vector3d
                v=sim.edgeInfo[0];sim.edgeInfo[0]=Vector3d(v[0]+.001,v[1],v[2])
            elif fault=='native_ipc_offset':sim.thickness=.0001
            if fault.startswith('native_'):
                immutable_json(Path(output)/'injected_fault.json',dict(fault=fault,scope='actual native input before first export',configuration_unchanged=True))
        return capture(self,sim)
    CIPCRecorder.capture=injected
    run(config,repository,build,output,steps,effective_port=port)

if __name__=='__main__':main()
