"""Independent paper/seam/pose checks of passive C-IPC storage copies.

No driver, parameter choice, sewing controller or pose generator is implemented
here. The caller supplies owner-read assets, committed material choices and
the actual owner command. Samples remain candidate-reader observations, not
an unforgeable C++ integrator-entry witness.
"""
import copy
import math
import numpy as np

from .contracts.strict_io import exact_fields
from .cipc_passive_readback import normalize,native_counters
from .cipc_mixed_observation import equal,_span

FORMAT='cipc-sewn-passive-readback-v1'
IMMUTABLE=('triangles','tetrahedra','shell_rest','volume_rest','shell_material',
    'volume_material','mass_matrix','mass_shape','hinge_stiffness','edges','stitches',
    'stitch_ratio','component_ranges','mu_components','constraint_motions')


class StreamInspector:
    def __init__(self,task,meshes,material,native,gravity,poses,record_interventions=False):
        self.task,self.meshes=task,meshes
        self.material,self.native=material,native
        self.gravity=np.asarray(gravity,dtype=float);self.poses=poses
        if self.gravity.shape!=(3,) or not np.isfinite(self.gravity).all() or not np.any(self.gravity):
            raise ValueError('finite nonzero physical gravity required')
        self.first=self.previous=self.parts=None;self.count=0;self.time=0.;self.counters=[]
        self.cloth=self.body=None;self.fixed=None;self.physical_controls=None
        self.phase=None;self.phase_steps=0;self.initialization_controls=[];self.strain_updates=[]
        self.record_interventions=record_interventions

    def _initial(self,raw,state,parts):
        objects={o['id']:o for o in self.task['objects']}
        if len(objects)!=2 or set(objects)!=set(self.meshes) or len(parts)!=2:
            raise ValueError('sewn observation requires one composed paper garment and one prescribed body')
        if sorted(o['role'] for o in objects.values())!=['paper_garment','prescribed_surface']:
            raise ValueError('explicit paper_garment and prescribed_surface roles required')
        if state['tetrahedra'] or raw['volume_rest'] or raw['volume_material']:
            raise ValueError('hidden volume in sewn surface scope')
        n=len(state['positions']);owners=set();faces=set();mass=np.zeros(n);expected_seams=[];seen=set()
        m=self.material;rho,E,nu,h=(m[k] for k in ('density','youngs_modulus','poisson_ratio','thickness'))
        if not (rho>0 and E>0 and h>0 and -1<nu<.5):raise ValueError('invalid committed material')
        lam=E*nu/(1-nu*nu);mu=E/(2*(1+nu))
        for p in parts:
            exact_fields(p,{'object_id','vertex_range','triangle_range'})
            oid=p['object_id']
            if oid not in objects or oid in seen:raise ValueError('wrong or repeated object identity')
            seen.add(oid);obj=objects[oid];mesh=self.meshes[oid];paper=obj['role']=='paper_garment'
            fmt='cipc-unwelded-paper-obj-v1' if paper else 'obj-tri-v1'
            if self.task['assets'][obj['asset']]['format']!=fmt:raise ValueError('loaded asset representation differs')
            vs=_span(p['vertex_range'],n,'vertices');fs=_span(p['triangle_range'],len(state['triangles']),'triangles')
            if not len(vs) or not len(fs) or owners.intersection(vs) or faces.intersection(fs):
                raise ValueError('empty or overlapping ownership')
            owners.update(vs);faces.update(fs)
            if len(vs)!=len(mesh['vertices']) or len(fs)!=len(mesh['faces']):raise ValueError('loaded object size differs')
            equal('fresh world-coordinate asset '+oid,state['positions'][vs.start:vs.stop],mesh['vertices'])
            if state['triangles'][fs.start:fs.stop]!=[[i+vs.start for i in f] for f in mesh['faces']]:
                raise ValueError('loaded object topology differs')
            reference=np.asarray(mesh['uv'] if paper else mesh['vertices'])
            if len(reference)!=len(vs):raise ValueError('paper reference coverage differs')
            node_reference=np.asarray([r[1] for r in raw['nodes'][vs.start:vs.stop]])
            for local,face in enumerate(mesh['faces']):
                points=reference[face];basis=(points[1:]-points[0]).T;metric=basis.T.dot(basis)
                area=math.sqrt(max(0.,float(np.linalg.det(metric))))/2
                if area<=0:raise ValueError('degenerate rest metric')
                e=fs.start+local
                equal('paper/body rest metric',raw['shell_rest'][e][1],metric.ravel())
                equal('rest material',raw['shell_material'][e][1:],[area*h,lam,mu])
                ref=node_reference[face];b=(ref[1:]-ref[0]).T
                equal('nodal rest metric',b.T.dot(b),metric)
                mass[[i+vs.start for i in face]]+=area*h*rho/3
            info=dict(object_id=oid,kind='garment' if paper else 'body',
                asset=obj['asset'],range=[vs.start,fs.start,vs.stop,fs.stop])
            if paper:
                self.cloth=info
                expected_seams=[([i+vs.start for i in ids],r) for ids,r in mesh['stitches']]
            else:self.body=info
        if owners!=set(range(n)) or faces!=set(range(len(state['triangles']))):raise ValueError('hidden native geometry')
        ordered=sorted(parts,key=lambda p:p['vertex_range'][0])
        if raw['component_ranges']!=[p['vertex_range'][1] for p in ordered]:
            raise ValueError('native component range endpoints differ from object ownership')
        if not expected_seams or list(zip(raw['stitches'],raw['stitch_ratio']))!=expected_seams:
            raise ValueError('native weighted stitches differ from paper asset')
        equal('rest mass',state['masses'],mass)
        entries={(i,j):v for i,j,v in raw['mass_matrix']}
        if any(i!=j and v!=0 for (i,j),v in entries.items()):raise ValueError('unexpected off-diagonal mass')
        equal('mass diagonal',[entries.get((i,i),0.) for i in range(3*n)],np.repeat(mass,3))
        equal('hinge stiffness',raw['hinge_stiffness'],E*h**3/(24*(1-nu*nu)))
        equal('zero initial velocity',state['velocities'],np.zeros((n,3)))
        a,_,b,_=self.body['range'];self.fixed={i:state['positions'][i] for i in range(a,b)}
        self._targets(state,self.fixed)

    def _targets(self,state,targets):
        actual={c['vertex']:c['target'] for c in state['constraints']}
        if set(actual)!=set(targets):raise ValueError('only the complete body may be constrained')
        for i in targets:equal('actual body target',actual[i],targets[i])

    def _parameters(self,raw,physical,initial=False):
        d=raw['driver_fields'];m=self.material;n=self.native
        c=self.task.get('configuration')
        if c:
            from .sewn_control_contract import feedback,stiffness_in_bounds
            if feedback(c) and not stiffness_in_bounds(c,d['k_stitch']):
                raise ValueError('actual sewing control outside declared feedback bounds')
            for field,wanted in [('PNTol',c['solver']['newton_residual_tolerance']),
                    ('epsv2',c['contact']['friction_velocity_epsilon_squared_m2_per_s2']),
                    ('fricIterAmt',c['contact']['friction_iterations']),
                    ('strain_threshold',c['shell_material']['strain_limiting']['threshold']),
                    ('strain_limit',c['shell_material']['strain_limiting']['limit'])]:
                equal('submitted control '+field,d[field],wanted)
            if initial:
                equal('nominal initialization default',d['dt'],c['nominal_time_step_s'])
                equal('loaded sewing control',d['k_stitch'],c['sewing']['loaded_state_stiffness_n_per_m'])
        for name,wanted in [('bendingStiffMult',m['bending_multiplier']),('mu',n['mu']),
                ('thickness',n['offset']),('dHat2',n['dhat2'])]:equal('committed '+name,d[name],wanted)
        equal('committed strain limit',d['strain_limit'][0],m['strain_limit'])
        if initial:equal('initial strain stiffness',d['strain_stiffness'],n['kappa_s'])
        for name,wanted in dict(withCollision=True,staticSolve=False,elasticIPC=False,flow=False,
                split=False,zeroVel=False,withVol=False).items():
            if d[name] is not wanted:raise ValueError('unsupported native flag: '+name)
        if type(d['k_stitch']) not in (int,float) or not math.isfinite(d['k_stitch']) or d['k_stitch']<=0:
            raise ValueError('positive finite actual sewing stiffness required')
        equal('declared physical gravity',d['gravity'],self.gravity)
        mass=np.asarray([r[3] for r in raw['nodes']]);force=np.asarray(raw['body_force']).reshape((-1,3))
        nominal=mass[:,None]*self.gravity
        if physical:equal('full physical gravity',force,nominal)
        else:
            scale=float(np.sum(force*nominal)/np.sum(nominal*nominal))
            if not -1e-12<=scale<=1+1e-12:raise ValueError('initialization gravity exceeds declared full gravity')
            equal('uniform bounded initialization gravity',force,nominal*scale)
        # Solver-adaptive upper strain stiffness and barrier fields are checked
        # separately; their internal trigger conditions are not observed.
        fixed={k:v for k,v in d.items() if k not in ('t','dt','PNIterCount','strain_stiffness','barrier_stiffness','k_stitch')}
        if self.first:
            old={k:v for k,v in self.first['driver_fields'].items() if k in fixed}
            if fixed!=old:raise ValueError('native physical parameters changed')
        if physical:
            if self.physical_controls is None:self.physical_controls=dict(k_stitch=d['k_stitch'])
            if self.physical_controls['k_stitch']!=d['k_stitch']:raise ValueError('sewing actuator changed after initialization')

    def consume(self,envelope,index,command):
        exact_fields(envelope,{'schema_version','before','after','counter_text','components'})
        if envelope['schema_version']!=FORMAT or type(index) is not int or index!=self.count:
            raise ValueError('noncontiguous sewn passive stream')
        raw=envelope['after'];state=normalize(raw);intervention=None
        counters=native_counters(envelope['counter_text'],True,index)
        equal('actual native iterations',state['driver_iterations'],counters['iterations'],atol=0,rtol=0)
        if counters['steps'][:len(self.counters)]!=self.counters:raise ValueError('native log history changed')
        if not index:
            if command!=dict(op='initialize',arguments={}) or envelope['before'] is not None:
                raise ValueError('fresh initial export, without hidden solves, required')
            equal('fresh native clock',state['driver_time_s'],0.)
            self._initial(raw,state,envelope['components']);self._parameters(raw,False,initial=True)
            self.first=copy.deepcopy(raw);self.parts=copy.deepcopy(envelope['components'])
            phase='initialization';phase_step=0
        else:
            if command['op']!='advance':raise ValueError('completed interval command required')
            args=command['arguments'];phase=args['stage'];phase_step=args['stage_step'];dt=args['dt']
            if phase not in ('initialization','static','motion'):raise ValueError('uncovered sewn stage semantics')
            prior=self.phase or 'initialization'
            if phase!=prior and phase!={'initialization':'static','static':'motion'}.get(prior):raise ValueError('skipped or reversed physical stage')
            wanted=self.phase_steps+1 if phase==prior else 1
            if phase_step!=wanted:raise ValueError('discontinuous phase step')
            before=envelope['before'];pre=normalize(before);expected=copy.deepcopy(self.previous)
            expected['driver_fields']['dt']=dt
            targets=dict(self.fixed)
            if phase=='motion':
                if not 1<=phase_step<=len(self.poses):raise ValueError('wrong motion source count')
                pose=self.poses[phase_step-1];a,_,b,_=self.body['range']
                mesh=self.meshes[self.body['object_id']]
                if pose['faces']!=mesh['faces'] or len(pose['vertices'])!=b-a:raise ValueError('motion changed topology')
                targets={a+i:v for i,v in enumerate(pose['vertices'])}
            for row in expected['constraints']:
                row[1][1:]=targets[int(row[1][0])]
            if phase=='initialization':
                c=self.task.get('configuration')
                if c:
                    sewing=c['sewing'];init=c['initialization']
                    from .sewn_control_contract import feedback
                    if not feedback(c):
                        def ramp(lo,hi,steps):
                            return hi if phase_step>=steps else lo+(hi-lo)*(phase_step-1)/(steps-1)
                        equal('submitted initialization sewing ramp',before['driver_fields']['k_stitch'],
                            ramp(sewing['loaded_state_stiffness_n_per_m'],sewing['target_stiffness_n_per_m'],sewing['ramp_steps']))
                        scale=ramp(0.,1.,init['gravity_ramp_steps'])
                        equal('submitted initialization gravity ramp',before['body_force'],
                            (np.asarray(pre['masses'])[:,None]*self.gravity*scale).ravel())
                    if phase_step>init['velocity_reset_steps'] and [r[2] for r in before['nodes']]!=[r[2] for r in expected['nodes']]:
                        raise ValueError('velocity reset after submitted initialization reset allowance')
                expected['driver_fields']['k_stitch']=before['driver_fields']['k_stitch']
                expected['body_force']=copy.deepcopy(before['body_force'])
                if [r[2] for r in before['nodes']]!=[r[2] for r in expected['nodes']]:
                    if any(any(r[2]) for r in before['nodes']):raise ValueError('initialization may only explicitly reset velocities to zero')
                    for row in expected['nodes']:row[2]=[0.,0.,0.]
                    self.initialization_controls.append(dict(sequence=index,operation='velocity_reset_observed_before_call'))
            elif phase=='static' and phase!=prior:
                # Leaving initialization restores physical gravity, not state.
                # Native assembly may differ in final floating-point bits from
                # a fresh mass*g evaluation. _parameters verifies that value
                # numerically; all other pre-call fields remain exact.
                expected['body_force']=copy.deepcopy(before['body_force'])
            if before!=expected:raise ValueError('native pre-call state continuity differs')
            # The preceding returned state is retained BEFORE any next-step
            # reset. Never use the zeroed pre-call velocity as proof of quiet.
            a,_,b,_=self.cloth['range']
            old_v=np.asarray([r[2] for r in self.previous['nodes'][a:b]],dtype=float)
            new_v=np.asarray([r[2] for r in before['nodes'][a:b]],dtype=float)
            mass=np.asarray([r[3] for r in before['nodes'][a:b]],dtype=float)
            intervention=dict(changed_velocity=[r[2] for r in before['nodes']]!=[r[2] for r in self.previous['nodes']],
                pre_speed_m_s=float(np.linalg.norm(old_v,axis=1).max()),
                post_speed_m_s=float(np.linalg.norm(new_v,axis=1).max()),
                pre_kinetic_energy_j=float(.5*np.sum(mass[:,None]*old_v**2)),
                post_kinetic_energy_j=float(.5*np.sum(mass[:,None]*new_v**2)),
                origin='verified_previous_return_to_current_call_boundary',
                numerical_kernel_modified=False)
            self._targets(pre,targets);self._targets(state,targets)
            self._parameters(before,phase!='initialization')
            self._parameters(raw,phase!='initialization')
            equal('returned requested interval',raw['driver_fields']['dt'],dt)
            if any(raw[k]!=self.first[k] for k in IMMUTABLE):raise ValueError('paper/material/mass/topology changed')
            if raw['body_force']!=before['body_force']:raise ValueError('forces changed inside returned interval')
            if raw['driver_fields']['k_stitch']!=before['driver_fields']['k_stitch']:raise ValueError('sewing stiffness changed inside returned interval')
            if [(r[1],r[3]) for r in raw['nodes']]!=[(r[1],r[3]) for r in self.first['nodes']]:
                raise ValueError('nodal mass/reference changed')
            if envelope['components']!=self.parts:raise ValueError('object ownership changed')
            equal('returned velocity',state['velocities'],(np.asarray(state['positions'])-np.asarray(pre['positions']))/dt,atol=1e-10)
            prev=before['driver_fields']['strain_stiffness'];now=raw['driver_fields']['strain_stiffness']
            equal('lower strain stiffness',now[1],prev[1],atol=0,rtol=0)
            allowed=prev[0]
            while 0<allowed<1e5 and allowed<now[0]:allowed*=2
            equal('source-permitted upper strain stiffness',now[0],allowed,atol=0,rtol=0)
            if now!=prev:self.strain_updates.append(dict(sequence=index,before=prev,after=now,trigger_observed=False))
            self.time+=dt;equal('cumulative native clock',state['driver_time_s'],self.time)
        self.previous=copy.deepcopy(raw);self.counters=counters['steps'];self.count+=1
        self.phase=phase;self.phase_steps=phase_step
        result=dict(state,sequence=index,time=self.time,phase=phase,phase_step=phase_step,
            components=copy.deepcopy([self.cloth,self.body]),
            forces=np.asarray(raw['body_force']).reshape((-1,3)).tolist(),
            completed_solve_loops=index,native_iterations=counters['iterations'],
            last_native_counter=self.counters[-1] if index else None)
        if self.record_interventions:result['initialization_intervention']=intervention
        return result
