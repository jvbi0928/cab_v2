"""CIPC-specific actuator/observer for the separate garment initialization pilot.

The established fresh-shell observer remains unchanged. An optional separate
sewn-shell trace is checked by the engineering dynamics runner, not treated as
formal scene approval or registered autonomous capability.
"""
import json
import math
from pathlib import Path
import sys
from .cipc_garment_assets import read_native_obj
from .contracts.scene_package import immutable_json, file_digest


def norm(vector):
    return math.sqrt(sum(x*x for x in vector))


class CIPCInitializationAdapter:
    def __init__(self, cfg):
        sys.path.insert(0,cfg['build'])
        import JGSL
        if Path(JGSL.__file__).resolve().parent!=Path(cfg['build']):
            raise ValueError('wrong native binary')
        self.jgsl=JGSL
        sys.path.insert(0,str(Path(cfg['repository'])/'Python'))
        import Drivers
        JGSL.Set_Parameter('CBA.observe',True)
        JGSL.Set_Parameter('CBA.garment_trace',bool(cfg.get('dynamics')))
        sim=self.sim=Drivers.FEMDiscreteShellBase('double',3)
        self.backend=JGSL.FEM.DiscreteShell
        V=JGSL.Vector3d
        sim.dt=sim.frame_dt=cfg['policy']['dt'];sim.withCollision=True
        sim.zeroVel=False  # Reset only AFTER the independent pre-reset readback.
        sim.mu=.2;sim.k_stitch=cfg['policy']['initial_stiffness'];sim.gravity=V(0,0,0)
        sim.add_garment_3D(cfg['stage'],V(0,0,0),V(1,1,1),V(0,0,0),V(1,0,0),0)
        self.n=int(sim.compNodeRange[-1])
        sim.add_mannequin(cfg['body'],V(0,0,0),V(1,1,1),V(0,0,0),V(1,0,0),-90)
        sim.initialize(sim.cloth_density_iso[2],sim.cloth_Ebase_iso[2]*.01,sim.cloth_nubase_iso[2],sim.cloth_thickness_iso[2],0)
        sim.bendingStiffMult=10;sim.kappa_s=JGSL.Vector2d(1000,0);sim.s=JGSL.Vector2d(sim.cloth_SL_iso[2],0)
        sim.initialize_garment();sim.initialize_OIPC(1e-3,0)
        raw=self.backend.CBA_Shell_Input(sim.X,sim.nodeAttr,sim.Elem,sim.DBC,sim.elemAttr,sim.elasticity,
            sim.massMatrix,sim.bodyForce,sim.edge2tri,sim.edgeStencil,sim.edgeInfo,sim.thickness,sim.bendingStiffMult,
            sim.fiberStiffMult,sim.inextLimit,sim.s,sim.sHat,sim.kappa_s,sim.dt,sim.PNTol,sim.withCollision,
            sim.dHat2,sim.kappa,sim.mu,sim.epsv2,sim.fricIterAmt,sim.compNodeRange,sim.muComp,sim.staticSolve)
        extension=Path(cfg['seam_reader']);result=json.loads((extension/'build_result.json').read_text())
        if result['status']!='BUILT' or file_digest(result['binary'])!=result['sha256']:
            raise ValueError('seam reader binary changed')
        sys.path.insert(0,str(extension));import CBA_SEAMS
        if Path(CBA_SEAMS.__file__).resolve()!=Path(result['binary']).resolve():raise ValueError('wrong seam reader')
        self.stitches=[list(row) for row in CBA_SEAMS.snapshot(sim.stitchInfo,sim.stitchRatio)]
        self.stage=read_native_obj(cfg['stage'],True)
        if self.n!=len(self.stage['vertices']) or self.stitches!=[[*ids,t] for ids,t in self.stage['stitches']]:
            raise ValueError('native garment/seam identity mismatch')
        self.fixed={int(c[1][0]) for c in raw['constraints']}
        if self.fixed!=set(range(self.n,len(raw['positions']))):raise ValueError('only the whole static body may be fixed')
        metric_error=0.
        for i,f in enumerate(self.stage['faces']):
            a,b,c=[self.stage['uv'][v] for v in f]
            u=[b[j]-a[j] for j in range(2)];v=[c[j]-a[j] for j in range(2)]
            uv=sum(x*y for x,y in zip(u,v));g=[sum(x*x for x in u),uv,uv,sum(x*x for x in v)]
            metric_error=max(metric_error,max(abs(x-y) for x,y in zip(g,raw['rest_metric'][i][1])))
        placed_error=max(abs(p[j]-self.stage['vertices'][i][j]) for i,(_,p) in enumerate(raw['positions'][:self.n]) for j in range(3))
        if metric_error>1e-12 or placed_error>1e-12:raise ValueError('native rest/placement mismatch')
        self.masses=[node[3] for node in raw['nodes']]
        self.initial_input=raw
        if any(not math.isfinite(m) or m<=0 for m in self.masses):raise ValueError('invalid mass')
        self.targets={int(c[1][0]):list(c[1][1:]) for c in raw['constraints']}
        self.initial_snapshot=self.snapshot()
        self.previous=[list(node['position']) for node in self.initial_snapshot['nodes']]
        self.gravity=[0.,0.,0.]
        output=Path(cfg['output'])
        immutable_json(output/'native_initial_input.json',dict(shell_input=raw,stitches=self.stitches,
            scope='actual native initial readback; not complete stitch-aware integration-entry witness'))
        immutable_json(output/'initial_binding.json',dict(passed=True,material_rest_max_error_m2=metric_error,
            initial_placement_max_error_m=placed_error,native_seam_count=len(self.stitches),
            fixed_body_nodes=len(self.fixed),fixed_cloth_nodes=0,cloth_vertices=self.n,
            cloth_triangles=len(self.stage['faces'])))

    def snapshot(self):
        s=self.sim
        snap=self.backend.CBA_Runtime_Snapshot(s.X,s.nodeAttr,s.DBC,s.DBCMotion,s.Elem,s.tet,s.elasticity,s.tetElasticity,s.bodyForce)
        snap['step'].pop('stencils',None)
        return snap

    def apply(self, command):
        s=self.sim
        if s.zeroVel or not s.withCollision or s.seqDBC!=-1 or s.normalFlowMag!=0 or s.staticSolve:
            raise ValueError('unsupported mutation of initialization solver path')
        s.dt=s.frame_dt=command['dt'];s.k_stitch=command['seam_stiffness']
        self.gravity=list(command['gravity']);s.gravity=self.jgsl.Vector3d(*self.gravity)
        # gravity is consumed during initialize(), not reread by each timestep.
        # Set the actual lumped nodal force; never rebuild material/rest geometry.
        if len(s.bodyForce)!=3*len(self.masses):raise ValueError('native force vector changed shape')
        for i,m in enumerate(self.masses):
            for j,g in enumerate(self.gravity):s.bodyForce[3*i+j]=m*g
        snap=self.snapshot()
        error=self.force_error(snap)
        if error>1e-12:raise ValueError('native effective gravity update failed')
        return dict(force_readback_max_error_n=error,native_force_nodes=len(self.masses),
                    dt=s.dt,seam_stiffness=s.k_stitch,gravity=self.gravity)

    def force_error(self,snap):
        if len(snap['nodes'])!=len(self.masses):raise ValueError('native node identity changed')
        if [node['id'] for node in snap['nodes']]!=list(range(len(self.masses))):raise ValueError('unordered native nodes')
        return max(abs(node['body_force'][j]-self.masses[i]*self.gravity[j]) for i,node in enumerate(snap['nodes']) for j in range(3))

    def metrics(self,step,snap):
        positions=[node['position'] for node in snap['nodes']]
        gaps=[norm([positions[a][j]-(1-t)*positions[b][j]-t*positions[c][j] for j in range(3)]) for a,b,c,t in self.stitches]
        targets={int(c[1]):list(c[2:]) for c in snap['constraints']}
        if targets!=self.targets:raise ValueError('fixed body targets changed')
        speeds=[norm(node['velocity']) for node in snap['nodes'][:self.n]]
        result=dict(step=step,time_s=self.sim.t,seam_max_m=max(gaps),
            seam_rms_m=math.sqrt(sum(x*x for x in gaps)/len(gaps)),
            cloth_max_speed_m_s=max(speeds),kinetic_energy_j=sum(.5*self.masses[i]*v*v for i,v in enumerate(speeds)),
            displacement_max_m=max(norm([positions[i][j]-self.previous[i][j] for j in range(3)]) for i in range(self.n)),
            body_max_error_m=max(abs(positions[i][j]-targets[i][j]) for i in self.fixed for j in range(3)),
            effective_gravity=list(self.gravity),effective_force_error_n=self.force_error(snap),native_step=dict(snap['step']))
        self.previous=[list(p) for p in positions]
        return result

    def relax(self,before):
        self.jgsl.MeshIO.Zero_Velocity(self.sim.nodeAttr)
        after=self.snapshot()
        for a,b in zip(before['nodes'],after['nodes']):
            if any(a[k]!=b[k] for k in ('id','position','mass','body_force')) or any(b['velocity']):
                raise ValueError('relaxation changed more than velocities or failed to reset')
        if any(before[k]!=after[k] for k in before if k!='nodes'):
            raise ValueError('relaxation changed native constraints/material/topology/step record')
        return dict(applied=True,method='native Zero_Velocity',post_reset_max_speed_m_s=0.,
            positions_mass_forces_constraints_material_unchanged=True,
            scope='initialization only; all convergence metrics recorded before reset')
