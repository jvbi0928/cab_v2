"""Isolated actual CIPC sewing experiment with native storage readback.

This is a separate engineering profile. It does not relax the established
fresh-shell observer's deliberate exclusion of stitches or moving mannequins.
"""
import json
import math
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.contracts.scene_package import immutable_json, file_digest


def run(request):
    cfg=json.loads(Path(request).read_text()); output=Path(cfg['output'])
    sys.path.insert(0,cfg['build'])
    import JGSL
    if Path(JGSL.__file__).resolve().parent!=Path(cfg['build']): raise ValueError('wrong native binary')
    from JGSL import FEM, Vector3d, Vector2d, Set_Parameter, Get_Parameter
    sys.path.insert(0,str(Path(cfg['repository'])/'Python'))
    import Drivers
    Set_Parameter('CBA.observe',True)
    sim=Drivers.FEMDiscreteShellBase('double',3)
    sim.dt=sim.frame_dt=cfg['dt']; sim.withCollision=True
    sim.mu=.2; sim.k_stitch=cfg['seam_stiffness']
    sim.gravity=Vector3d(0,0,0)  # Explicit sewing initialization, not final gravity draping.
    sim.add_garment_3D(cfg['stage'],Vector3d(0,0,0),Vector3d(1,1,1),Vector3d(0,0,0),Vector3d(1,0,0),0)
    n=int(sim.compNodeRange[-1])
    sim.add_mannequin(cfg['body'],Vector3d(0,0,0),Vector3d(1,1,1),Vector3d(0,0,0),Vector3d(1,0,0),-90)
    sim.initialize(sim.cloth_density_iso[2],sim.cloth_Ebase_iso[2]*.01,sim.cloth_nubase_iso[2],sim.cloth_thickness_iso[2],0)
    sim.bendingStiffMult=10; sim.kappa_s=Vector2d(1000,0); sim.s=Vector2d(sim.cloth_SL_iso[2],0)
    sim.initialize_garment(); sim.initialize_OIPC(1e-3,0)
    backend=FEM.DiscreteShell
    raw=backend.CBA_Shell_Input(sim.X,sim.nodeAttr,sim.Elem,sim.DBC,sim.elemAttr,sim.elasticity,
        sim.massMatrix,sim.bodyForce,sim.edge2tri,sim.edgeStencil,sim.edgeInfo,sim.thickness,sim.bendingStiffMult,
        sim.fiberStiffMult,sim.inextLimit,sim.s,sim.sHat,sim.kappa_s,sim.dt,sim.PNTol,sim.withCollision,
        sim.dHat2,sim.kappa,sim.mu,sim.epsv2,sim.fricIterAmt,sim.compNodeRange,sim.muComp,sim.staticSolve)
    extension=Path(cfg['seam_reader']); result=json.loads((extension/'build_result.json').read_text())
    if result['status']!='BUILT' or file_digest(result['binary'])!=result['sha256']:raise ValueError('seam reader binary changed')
    sys.path.insert(0,str(extension)); import CBA_SEAMS
    if Path(CBA_SEAMS.__file__).resolve()!=Path(result['binary']).resolve():raise ValueError('wrong seam reader')
    stitches=[list(row) for row in CBA_SEAMS.snapshot(sim.stitchInfo,sim.stitchRatio)]
    immutable_json(output/'native_initial_input.json',dict(shell_input=raw,stitches=stitches,
        stitch_stiffness=sim.k_stitch,scope='separate initial engineering readback, NOT complete integration-entry witness'))
    stage=read_native_obj(cfg['stage'],True)
    if n!=len(stage['vertices']) or stitches!=[[*ids,t] for ids,t in stage['stitches']]:
        raise ValueError('native garment/seam identity mismatch')
    fixed={int(c[1][0]) for c in raw['constraints']}
    if fixed!=set(range(n,len(raw['positions']))): raise ValueError('only the whole mannequin may be fixed')
    metric_error=0.
    for i,f in enumerate(stage['faces']):
        a,b,c=[stage['uv'][v] for v in f];u=[b[j]-a[j] for j in range(2)];v=[c[j]-a[j] for j in range(2)]
        uv=sum(x*y for x,y in zip(u,v));g=[sum(x*x for x in u),uv,uv,sum(x*x for x in v)]
        metric_error=max(metric_error,max(abs(x-y) for x,y in zip(g,raw['rest_metric'][i][1])))
    placed_error=max(abs(p[j]-stage['vertices'][i][j]) for i,(_,p) in enumerate(raw['positions'][:n]) for j in range(3))
    if metric_error>1e-12 or placed_error>1e-12: raise ValueError('2D rest / 3D placement native mismatch')
    immutable_json(output/'initial_binding.json',dict(material_rest_max_error_m2=metric_error,
        initial_placement_max_error_m=placed_error,native_seam_count=len(stitches),fixed_body_nodes=len(fixed),
        fixed_cloth_nodes=0,cloth_vertices=n,cloth_triangles=len(stage['faces']),passed=True))
    def capture(step):
        snap=backend.CBA_Runtime_Snapshot(sim.X,sim.nodeAttr,sim.DBC,sim.DBCMotion,sim.Elem,sim.tet,sim.elasticity,sim.tetElasticity,sim.bodyForce)
        positions=[node['position'] for node in snap['nodes']]
        if len(positions)!=len(raw['positions']):raise ValueError('native identity changed')
        errors=[math.sqrt(sum((positions[a][j]-(1-t)*positions[b][j]-t*positions[c][j])**2 for j in range(3))) for a,b,c,t in stitches]
        targets={int(c[1]):c[2:] for c in snap['constraints']}
        body_error=max(abs(positions[i][j]-targets[i][j]) for i in fixed for j in range(3))
        maximum_speed=max(math.sqrt(sum(x*x for x in node['velocity'])) for node in snap['nodes'][:n])
        step_data=dict(snap['step']); step_data.pop('stencils',None)
        row=dict(step=step,time_s=sim.t,seam_max_m=max(errors),seam_rms_m=math.sqrt(sum(x*x for x in errors)/len(errors)),
            body_max_error_m=body_error,cloth_max_speed_m_s=maximum_speed,native_step=step_data,
            wall_seconds=time.monotonic()-started)
        immutable_json(output/('sample_%04d.json'%step),row)
        sim.write(step)
        if step in (0,cfg['steps']): immutable_json(output/('snapshot_%04d.json'%step),snap)
        print('CBA_SEWING '+json.dumps(row),flush=True)
    started=time.monotonic(); capture(0)
    for step in range(1,cfg['steps']+1):
        sim.current_frame=step;sim.advance_one_time_step(sim.dt);capture(step)
        if Get_Parameter('Terminate',False): raise RuntimeError('native termination before requested completion')


if __name__=='__main__': run(sys.argv[1])
