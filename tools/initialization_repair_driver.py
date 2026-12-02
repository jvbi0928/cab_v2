"""Owner-reviewed native fault-study consumer, not a production scene recipe.

Three task-local literals feed real native state in the formal stage. The
reference values preserve the ordinary bridge initialization. Faults are
planted in the calling task driver, never in the recorder or check results.
"""
import os
from pathlib import Path
import resource
import sys


def run_initialization_driver(formal_E, formal_rest_delta, formal_offset, repository, build):
    from clothbenchagent.contracts.strict_io import load
    from clothbenchagent.contracts.scene_package import immutable_json
    from clothbenchagent.cipc_shell_driver import run
    from clothbenchagent.native_cipc import CIPCRecorder
    from clothbenchagent.cipc_state_port import PORT_ID
    config_path,=sys.argv[1:]
    config=load(config_path); stage=os.environ['CBA_STAGE']; output=Path(os.environ['CBA_OUTPUT_DIR'])
    if os.environ.get('CBA_EFFECTIVE_PORT')!=PORT_ID: raise ValueError('registered fresh-state dispatch required')
    resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    capture=CIPCRecorder.capture
    def initialize_then_capture(self,sim):
        if sim.t==0 and stage=='formal':
            if formal_E!=config['cloth']['youngs_modulus']:
                m=config['cloth']; offset=sim.thickness
                sim.initialize(m['density'],formal_E,m['poisson_ratio'],m['thickness'],0)
                sim.initialize_OIPC(config['ipc_thickness'],offset)
                sim.shell_E=m['youngs_modulus']  # plausible declaration; NOT used as readback
            if formal_rest_delta:
                from JGSL import Vector3d
                v=sim.edgeInfo[0];sim.edgeInfo[0]=Vector3d(v[0]+formal_rest_delta,v[1],v[2])
            sim.thickness=formal_offset
        return capture(self,sim)
    CIPCRecorder.capture=initialize_then_capture
    immutable_json(output/'driver_operands.json',dict(stage=stage,formal_E=formal_E,
        formal_rest_delta=formal_rest_delta,formal_offset=formal_offset,scope='driver declaration, never verification evidence'))
    run(config,repository,build,output,{'loaded':0,'probe':2,'formal':5}[stage],effective_port=PORT_ID)
