"""Tiny owner-authored loader test. Not visible to autonomous candidates."""
import importlib.util
import json
from pathlib import Path
import sys

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
binary,repository,output,loader=sys.argv[1:]
from clothbenchagent.cipc_solver_policy import require_binary
require_binary(binary,repository)
spec=importlib.util.spec_from_file_location('JGSL',binary)
jgsl=importlib.util.module_from_spec(spec);sys.modules['JGSL']=jgsl;spec.loader.exec_module(jgsl)
sys.path.insert(0,str(Path(repository)/'Python'))
import Drivers
from clothbenchagent.cipc_rpc_port import Port

out=Path(output)
mesh=out/'square.obj'
mesh.write_text('v 0 1 0\nv 1 1 0\nv 0 1 1\nv 1 1 1\nf 1 3 4\nf 1 4 2\n')
p=Port(jgsl,Drivers,dict(output=str(out),assets={'work/mesh.obj':dict(path=str(mesh),vertices=4)},limits=dict(max_steps=1)))
p.request(dict(id=1,op='create',name='Drivers.FEMDiscreteShellBase',args=['double',3]))
def v(*values):return dict(vector='JGSL.Vector3d',values=list(values))
args=[{'asset':'work/mesh.obj'},v(0,0,0)]
if loader=='add_shell_with_scale_3D':args.append(v(1,1,1))
args.extend([v(0,0,0),v(0,0,0),0])
p.request(dict(id=2,op='call',handle='sim',name=loader,args=args))
p.request(dict(id=3,op='call',handle='sim',name='initialize',args=[100,10000,.2,.001,0]))
state,_,_=p.normalize(None,0)
assert state['positions']==[[0.,1.,0.],[1.,1.,0.],[0.,1.,1.],[1.,1.,1.]]
assert p.steps==0
(out/'identity_result.json').write_text(json.dumps(dict(vertices_unchanged=True,steps=p.steps,vertices=len(state['positions']))))
