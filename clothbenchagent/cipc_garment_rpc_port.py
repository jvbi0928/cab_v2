"""Agent-programmed sewn-shell calls, not a clothing scene constructor.

The agent chooses geometry, native operands, initialization commands and loops.
Only a pinned native worker observes state. Phase labels grant no acceptance;
they delimit which initialization-only actuators remain legal. Formal task
checks must separately evaluate duration, fit, intersections and motion.
"""
import json
import math
from copy import deepcopy

from .cipc_rpc_port import Port as ShellPort, FIELDS, READABLE, METHODS
from .cipc_state_port import read_shell_storage,validate_input,validate_binding,material_quantities
from .cipc_garment_assets import read_native_obj
from .contracts.scene_package import number,file_digest,digest
from .garment_dynamics import verify_entry,constant_input
from .native_target_observation import StateWriter
from .native_transforms import validate_axis_angle

EXTRA_METHODS=['add_garment_3D','add_mannequin','initialize_garment',
               'set_effective_gravity','reset_initialization_velocity',
               'begin_phase','load_body_targets']


def interface_contract(config):
    from .cipc_rpc_port import interface_contract as shell_contract
    row=shell_contract(config)
    status=row['status_response']
    status['required'].pop('inventory_available');status['required'].pop('fixed_vertices')
    status['required'].update(placement_restored='boolean: initialize_garment restored placed geometry',
        vertices='integer or null: tracked native loader range count, not a complete current-state audit',
        phase='initialization, static or motion; a label is not readiness evidence',
        phase_steps='integer: completed integrations in the current phase')
    status['optional']['metrics']='object: present only after an observed native state; garment quantities and native_step are nested here'
    status['scope']+=' This port does not return inventory_available or fixed_vertices. Do not import status fields from another port. A query does not finish incomplete paper/material setup.'
    row.update(port='cipc-sewn-shell-rpc-v1',fields=FIELDS+['k_stitch'],readable=READABLE+['k_stitch'],
        methods=[m for m in METHODS if m not in ('add_object_3D','initialize_added_objects')]+EXTRA_METHODS,
        auxiliary_assets=sorted(config.get('auxiliary_assets',{})),
        geometry_query=dict(available=bool(config.get('geometry')),operation='geometry',
            input='seam_tolerance_m and seconds only; actual coordinates read by native worker',
            scope='Read-only bounded CGAL surface query, not full-trajectory acceptance'),
        scope=__doc__,
        native_limitation='Exactly one composed garment asset, loaded first. Upstream Add_Garment appends local seam IDs without a second-asset offset; compose paper assets before loading multiple clothing items.',
        phases=['initialization','static','motion'],
        evidence='Per-step native entry/completion, UV rest metrics, actual seam storage and explicit target source consumption; no automatic physical acceptance.')
    return row


def plain(value):
    return json.loads(json.dumps(value,allow_nan=False))


class Port(ShellPort):
    def __init__(self,jgsl,drivers,config):
        super().__init__(jgsl,drivers,config)
        import CBA_SEAMS
        from .cipc_garment_port import SEAMS
        if file_digest(CBA_SEAMS.__file__)!=SEAMS:raise ValueError('wrong seam observer')
        self.seam_reader=CBA_SEAMS
        jgsl.Set_Parameter('CBA.garment_trace',True)
        self.placed=False;self.phase='initialization';self.phase_steps=0
        self.previous=None;self.constant=None;self.stitches=None
        self.events=[];self.target_history=[];self.active_targets=None
        self.pending_pose=False;self.initial_binding=None

    def describe(self):
        return interface_contract(self.config)

    def native_snapshot(self):
        s=self.sim
        return plain(self.backend.CBA_Runtime_Snapshot(s.X,s.nodeAttr,s.DBC,s.DBCMotion,
            s.Elem,s.tet,s.elasticity,s.tetElasticity,s.bodyForce))

    def status(self):
        # Do not read incomplete paper/material state between initialize() and
        # initialize_garment(). A status query must not silently finish setup.
        self.native_entries+=int(self.sim is not None)
        row=dict(created=self.sim is not None,initialized=self.initialized,
            placement_restored=self.placed,steps=self.steps,
            phase=self.phase,phase_steps=self.phase_steps,
            time=number(self.sim.t) if self.sim is not None else None,
            vertices=self.node_count if self.sim is not None else None,
            scene_accepted=False,source='separate_native_worker_readback')
        if self.last is not None:row['metrics']=self.last['garment_metrics']
        return row

    def binding(self,raw,snap):
        """Check loaded positions/rest/seams against frozen inputs, not a config."""
        from .workspace_objects import transformed_asset
        from .asset_formats import read_mesh
        seams=[];placement_error=metric_error=0.;covered=set();faces=set();body_nodes=set()
        for c in self.components:
            info=self.config['assets'][c['asset']]
            if file_digest(info['path'])!=info['sha256']:raise ValueError('frozen garment/body changed')
            garment=c['kind']=='garment'
            mesh=read_native_obj(info['path'],True) if garment else read_mesh(info['path'],'obj-tri-v1')
            a,es,b,ee=c['range'];wanted=transformed_asset(mesh,c)
            if b-a!=len(wanted) or ee-es!=len(mesh['faces']):raise ValueError('native loader range mismatch')
            if covered & set(range(a,b)) or faces & set(range(es,ee)):raise ValueError('overlapping native ownership')
            covered.update(range(a,b));faces.update(range(es,ee))
            actual=[r[1] for r in raw['positions'][a:b]]
            placement_error=max(placement_error,max(abs(x-y) for p,q in zip(actual,wanted) for x,y in zip(p,q)))
            expected=[[i+a for i in f] for f in mesh['faces']]
            if expected!=[r[1] for r in raw['triangles'][es:ee]]:raise ValueError('native garment/body topology differs')
            reference=mesh['uv'] if garment else wanted
            for i,f in enumerate(mesh['faces']):
                p,q,r=[reference[v] for v in f];u=[x-y for x,y in zip(q,p)];v=[x-y for x,y in zip(r,p)]
                uv=sum(x*y for x,y in zip(u,v));g=[sum(x*x for x in u),uv,uv,sum(x*x for x in v)]
                metric_error=max(metric_error,max(abs(x-y) for x,y in zip(g,raw['rest_metric'][es+i][1])))
            if garment:seams.extend([[x+a for x in ids]+[ratio] for ids,ratio in mesh['stitches']])
            if c['kind']=='body':body_nodes.update(range(a,b))
        if covered!=set(range(snap['node_count'])) or faces!=set(range(len(raw['triangles']))):raise ValueError('unowned native geometry')
        actual_seams=plain(self.seam_reader.snapshot(self.sim.stitchInfo,self.sim.stitchRatio))
        if not seams or actual_seams!=seams:raise ValueError('native stitches differ from paper asset')
        # add_mannequin uses temporary translation followed by subtraction;
        # allow its documented floating-point cancellation, not millimetre drift.
        if placement_error>2e-9 or metric_error>1e-10:raise ValueError('native paper rest metric or initial placement differs')
        fixed={int(c[1][0]) for c in raw['constraints']}
        if len(fixed)!=len(raw['constraints']) or not body_nodes.issubset(fixed):raise ValueError('body DBC incomplete or duplicated')
        if any(n['velocity']!=[0.,0.,0.] for n in snap['nodes']):raise ValueError('unexpected native initial velocity')
        self.stitches=actual_seams
        self.initial_binding=dict(placement_max_error_m=placement_error,rest_metric_max_error_m2=metric_error,
            seam_count=len(seams),body_nodes=len(body_nodes),fixed_nodes=len(fixed),
            scope='actual input binding only; no fit, duration or collision-free certificate')

    def snapshot(self,index):
        self.native_entries+=1
        snap=self.native_snapshot();trace_raw=self.backend.CBA_Garment_Trace()
        if index==0:
            if trace_raw['process_integrator_calls']!=0 or snap['step']['sequence']!=0 or self.sim.t!=0:
                raise ValueError('garment native process is not fresh')
            raw=read_shell_storage(self.backend,self.sim);trace=dict(process_integrator_calls=0,entry=None,completion=None)
        else:
            if not trace_raw['entry_json'] or not trace_raw['completion_json']:raise ValueError('missing actual sewn-shell trace')
            trace=dict(process_integrator_calls=trace_raw['process_integrator_calls'],
                entry=json.loads(trace_raw['entry_json']),completion=json.loads(trace_raw['completion_json']))
            raw=trace['entry']['shell']
        validate_input(raw);validate_binding(raw,snap)
        if snap['tetrahedra'] or snap['volume_material'] or any(len(getattr(self.sim,k)) for k in ('segs','rod','discrete_particle')):raise ValueError('sewn-shell scope excludes volume/rod/particle state')
        command=dict(dt=number(self.sim.dt),seam_stiffness=number(self.sim.k_stitch),gravity=self.vec(self.sim.gravity))
        if index==0:
            self.binding(raw,snap);self.constant=constant_input(raw)
            self.writer=StateWriter(self.config['output'],self.config['identity'],
                checkpointed=self.config.get('observation_protocol')=='native-step-checkpoints-v1')
            self.initial=raw
        else:
            targets={int(c[1][0]):list(c[1][1:]) for c in raw['constraints']}
            if targets!=self.active_targets:raise ValueError('integrator consumed uncommanded body targets')
            verify_entry(trace,snap,self.previous,self.stitches,command,targets,self.constant)
            self.phase_steps+=1
        if snap['step']['sequence']!=index or trace['process_integrator_calls']!=index:raise ValueError('wrong native call count')
        parts=[dict(c,material={k.split('.')[-1]:v for k,v in material_quantities(raw,c).items() if k.startswith('material.')}) for c in self.components]
        positions=[r['position'] for r in snap['nodes']]
        cloth=[i for c in self.components if c['kind']=='garment' for i in range(c['range'][0],c['range'][2])]
        gaps=[math.sqrt(sum((positions[a][j]-(1-t)*positions[b][j]-t*positions[c][j])**2 for j in range(3))) for a,b,c,t in self.stitches]
        metrics=dict(seam_max_m=max(gaps),seam_rms_m=math.sqrt(sum(v*v for v in gaps)/len(gaps)),
            cloth_max_speed_m_s=max(math.sqrt(sum(v*v for v in snap['nodes'][i]['velocity'])) for i in cloth),
            body_max_coordinate_error_m=trace['completion']['body_max_coordinate_error_m'] if index else 0.,
            native_converged=snap['step'].get('converged') if index else None)
        from .paper_metrics import stretch_extrema
        cloth_faces=[i for c in self.components if c['kind']=='garment' for i in range(c['range'][1],c['range'][3])]
        metrics.update(stretch_extrema(positions,[raw['triangles'][i][1] for i in cloth_faces],
            [raw['rest_metric'][i][1] for i in cloth_faces]))
        metrics.update(displacement_max_m=max(math.sqrt(sum((positions[i][j]-self.previous['nodes'][i]['position'][j])**2 for j in range(3))) for i in cloth) if self.previous is not None else 0.,
            effective_gravity=command['gravity'],effective_force_error_n=max(abs(n['body_force'][j]-n['mass']*command['gravity'][j]) for n in snap['nodes'] for j in range(3)),
            native_step={k:v for k,v in snap['step'].items() if k!='stencils'},
            geometry_intersections_available=False,
            geometry_scope='Surface intersection audit occurs independently on completed streams; missing live geometry is not zero intersections.')
        state=dict(positions=positions,velocities=[r['velocity'] for r in snap['nodes']],
            masses=[r['mass'] for r in snap['nodes']],forces=[r['body_force'] for r in snap['nodes']],
            triangles=[r[1:] for r in snap['triangles']],tetrahedra=[],components=parts,
            constraints=[dict(vertex=int(r[1]),target=r[2:],dofs=[0,1,2]) for r in snap['constraints']],
            time=number(self.sim.t),sequence=index,process_integrator_calls=trace['process_integrator_calls'],
            native_dt=command['dt'],collision=raw['parameters']['collision'],terminated=raw['parameters']['terminate'],
            completed=snap['step']['available'],phase=self.phase,phase_step=self.phase_steps,
            garment_metrics=metrics,input_consumed_by_first_step=False)
        evidence=dict(snapshot=snap,input=raw,trace=trace,stitches=self.stitches,command=command,
            phase=self.phase,control_events=self.events,initial_binding=self.initial_binding,
            target_consumption=self.target_history[-1] if self.pending_pose else None)
        self.writer.append(state,evidence);self.last=state;self.previous=deepcopy(snap);self.events=[]
        if index==0:
            from .workspace_admission import inspect_initial
            inspect_initial(self.config,state,evidence)
        self.pending_pose=False
        self.active_targets={int(c[1]):list(c[2:]) for c in snap['constraints']}

    def _request(self,row):
        op=row.get('op');name=row.get('name')
        if op=='geometry':
            if (set(row)!={'id','op','seam_tolerance_m','seconds'} or
                    type(row['seam_tolerance_m']) not in (int,float) or not math.isfinite(row['seam_tolerance_m']) or
                    not 0<=row['seam_tolerance_m']<=.05 or type(row['seconds']) is not int or not 1<=row['seconds']<=120):
                raise ValueError('geometry accepts only a bounded tolerance and time, never candidate coordinates')
            cfg=self.config.get('geometry')
            if not cfg:return dict(status='UNAVAILABLE',reason='no owner-registered geometry runtime',scene_accepted=False)
            if self.closed or not self.placed or not self.oipc:
                raise ValueError('geometry requires a complete loaded native surface')
            from pathlib import Path
            from .native_geometry import payload,observe
            self.native_entries+=1;before=self.native_snapshot()
            seams=plain(self.seam_reader.snapshot(self.sim.stitchInfo,self.sim.stitchRatio))
            query=payload(before,self.components,seams,row['seam_tolerance_m'])
            result=observe(cfg,query,Path(self.config['output'])/('geometry_%06d'%row['id']),
                self.config['identity'],dict(step=self.steps,time=number(self.sim.t)),row['seconds'])
            self.native_entries+=1
            if digest(self.native_snapshot())!=digest(before):raise ValueError('native geometry query mutated state')
            return result
        special=(op=='set' and name in ('k_stitch','gravity','dt','frame_dt') or
                 op=='get' and name=='k_stitch' or op=='call' and name in EXTRA_METHODS)
        if not special:
            if op=='close' and self.started and (self.events or self.pending_pose):raise ValueError('unconsumed control changes at close; observe their actual integration before completion')
            if op=='call' and name in ('add_object_3D','initialize_added_objects'):raise ValueError('sewn-shell port excludes volumes')
            if op=='call' and name=='initialize_OIPC' and not self.placed:raise ValueError('contact initialization requires restored garment placement')
            if op=='call' and name=='advance_one_time_step':
                if not self.placed or not self.oipc:raise ValueError('restore garment placement and initialize contact before advancing')
                if self.phase=='motion' and not self.pending_pose:raise ValueError('each motion step must explicitly load its next frozen pose')
            return super()._request(row)
        expected={'id','op','handle','name'}|({'args'} if op=='call' else {'value'} if op=='set' else set())
        if set(row)!=expected or self.closed or self.sim is None or row['handle']!='sim':raise ValueError('invalid sewn-shell operation')
        if op=='get':
            self.native_entries+=1;return number(self.sim.k_stitch)
        if op=='set':
            if name=='gravity' and self.initialized:raise ValueError('gravity field alone does not update native force; call set_effective_gravity')
            if name!='k_stitch' and not self.started:return super()._request(row)
            value=self.decode(row['value'])
            if self.started and self.phase!='initialization':raise ValueError('post-initialization material/clock controls are frozen')
            if name=='k_stitch' and not 0<number(value)<=1000:raise ValueError('unsafe seam stiffness')
            if name in ('dt','frame_dt') and not 1e-6<=number(value)<=.1:raise ValueError('unsafe timestep')
            self.native_entries+=1;setattr(self.sim,name,value)
            self.events.append(dict(operation='set',field=name,value=row['value'],after_step=self.steps))
            return None
        args=row['args']
        if not isinstance(args,list):raise ValueError('explicit argument list required')
        if name in ('add_garment_3D','add_mannequin'):
            return self.load(name,args)
        if name=='initialize_garment':
            if args or not self.initialized or self.started or self.placed or not any(c['kind']=='garment' for c in self.components):raise ValueError('restore placed garment once after material initialization')
            self.native_entries+=1;self.sim.initialize_garment();self.placed=True;return None
        if name=='begin_phase':
            nxt={'initialization':'static','static':'motion'}.get(self.phase)
            if args!=[nxt] or nxt is None or not self.started or not self.phase_steps or self.pending_pose:raise ValueError('phases require completed initialization then static then motion; no rewind')
            self.phase=nxt;self.phase_steps=0
            self.events.append(dict(operation=name,phase=nxt,after_step=self.steps))
            return dict(phase=nxt,accepted=False,reason='label only; independent task checks still required')
        if name=='set_effective_gravity':
            if len(args)!=1 or not self.initialized or self.phase!='initialization':raise ValueError('gravity ramp is initialization-only')
            v=self.decode(args[0]);g=self.vec(v)
            if any(abs(x)>100 for x in g):raise ValueError('unsafe effective gravity')
            self.native_entries+=1;snap=self.native_snapshot();self.sim.gravity=v
            if len(self.sim.bodyForce)!=3*len(snap['nodes']):raise ValueError('native force inventory changed')
            for i,n in enumerate(snap['nodes']):
                for j in range(3):self.sim.bodyForce[3*i+j]=n['mass']*g[j]
            actual=self.native_snapshot()
            if any(abs(n['body_force'][j]-n['mass']*g[j])>1e-12 for n in actual['nodes'] for j in range(3)):raise ValueError('native force update failed')
            self.events.append(dict(operation=name,gravity=g,after_step=self.steps));return None
        if name=='reset_initialization_velocity':
            if args or not self.started or self.phase!='initialization':raise ValueError('velocity reset is initialization-only after observed steps')
            self.native_entries+=1;before=self.native_snapshot();self.jgsl.MeshIO.Zero_Velocity(self.sim.nodeAttr);after=self.native_snapshot()
            expected=deepcopy(before)
            for n in expected['nodes']:n['velocity']=[0.,0.,0.]
            if after!=expected:raise ValueError('relaxation changed more than velocities')
            self.previous=after
            self.events.append(dict(operation=name,after_step=self.steps,before_sha256=digest(before),after_sha256=digest(after)))
            return None
        if name=='load_body_targets':return self.load_targets(args)
        raise ValueError('unsupported sewn-shell operation')

    def load(self,name,args):
        if self.initialized or self.loads>=8 or len(args)!=6:raise ValueError('loader phase/arity limit')
        asset=args[0]
        if not isinstance(asset,dict) or set(asset)!={'asset'} or asset['asset'] not in self.config['assets']:raise ValueError('frozen native asset required')
        key=asset['asset'];entry=self.config['assets'][key];garment=name=='add_garment_3D'
        if key in self.loaded_assets or entry.get('kind')!=('garment' if garment else 'shell'):raise ValueError('asset representation or duplicate loader mismatch')
        if garment and self.loads:raise ValueError('native seam indices require one composed garment asset loaded first')
        if not garment and not any(c['kind']=='garment' for c in self.components):raise ValueError('load garment before mannequin')
        decoded=[self.decode(v) for v in args[1:]]
        trans,scale,center,axis=[self.vec(v) for v in decoded[:4]];angle=number(decoded[4])
        if any(v<=0 for v in scale):raise ValueError('positive nondegenerate scale required')
        validate_axis_angle(axis,angle)
        self.native_entries+=1;before=self.native_snapshot();a=before['node_count'];es=len(before['triangles'])
        getattr(self.sim,name)(entry['path'],*decoded)
        after=self.native_snapshot();b=after['node_count'];ee=len(after['triangles'])
        if b-a!=entry['vertices'] or ee-es!=entry['triangles']:raise ValueError('native loaded inventory differs from frozen asset')
        self.components.append(dict(asset=key,kind='garment' if garment else 'body',range=[a,es,b,ee],
            object_id=next((k for k,v in (self.config.get('objects') or {}).items() if v==key),key),loader=name,operands=args[1:]))
        self.loads+=1;self.loaded_assets.add(key);self.node_count=b
        return dict(vector='JGSL.Vector4i',values=[a,es,b,ee])

    def load_targets(self,args):
        if len(args)!=3 or self.phase!='motion' or self.pending_pose:raise ValueError('load one explicit body pose per motion step')
        body,ref,translation=args
        if not isinstance(body,str):raise ValueError('loaded body asset key required')
        candidates=[c for c in self.components if c['kind']=='body' and c['asset']==body]
        if len(candidates)!=1 or not isinstance(ref,dict) or set(ref)!={'asset'} or ref['asset'] not in self.config.get('auxiliary_assets',{}):raise ValueError('known body and frozen auxiliary pose required')
        entry=self.config['auxiliary_assets'][ref['asset']];component=candidates[0];offset,_,end,_=component['range']
        pose=read_native_obj(entry['path']);base=read_native_obj(self.config['assets'][body]['path'])
        shift=self.vec(self.decode(translation))
        if pose['faces']!=base['faces'] or len(pose['vertices'])!=end-offset:raise ValueError('body pose topology differs from loaded body')
        if file_digest(entry['path'])!=entry['sha256']:raise ValueError('frozen pose changed')
        expected=dict(self.active_targets)
        if not set(range(offset,end)).issubset(expected):raise ValueError('body not fully constrained')
        expected.update({offset+i:[p[j]+shift[j] for j in range(3)] for i,p in enumerate(pose['vertices'])})
        self.native_entries+=1
        self.jgsl.FEM.Load_Dirichlet(entry['path'],offset,self.jgsl.Vector3d(*shift),self.sim.DBC)
        actual={int(c[1]):list(c[2:]) for c in self.native_snapshot()['constraints']}
        if actual!=expected:raise ValueError('loaded native body targets differ from explicit source pose')
        self.active_targets=actual;self.pending_pose=True
        self.target_history.append(dict(asset=ref['asset'],sha256=entry['sha256'],body=body,translation=shift,
            for_step=self.steps+1,source='frozen_pose_native_DBC_readback'))
        return dict(target_count=end-offset,source_pose=ref['asset'],readback_verified=True)
