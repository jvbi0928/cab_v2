"""Phase-aware garment validation; moving cloth must not pass a static gate.

This remains an engineering contract, not certification of arbitrary garments.
"""
import math
from copy import deepcopy
from pathlib import Path
from .cipc_garment_assets import read_native_obj,max_error
from .contracts.scene_package import file_digest


DEFAULT_MOTION_ACCURACY = 'absolute-5mm-v3'
MOTION_ACCURACY_POLICIES = ('strict-v1', 'balanced-v2', 'absolute-5mm-v3')


def motion_accuracy_policy(name=DEFAULT_MOTION_ACCURACY):
    """Declared engineering tolerance, not a physical constant or solver knob.

    Legacy mesh-relative policies retain their original definitions. The v3
    policy uses an absolute 5 mm maximum coordinate tolerance for new runs;
    the aggregate criterion remains unchanged.
    """
    if name not in MOTION_ACCURACY_POLICIES:
        raise ValueError('unregistered body motion accuracy policy')
    if name=='absolute-5mm-v3':
        return dict(name=name,maximum_error_m=.005,relative_l2_error=.01,
            metric='maximum_absolute_coordinate_error',reference='absolute_metre')
    return dict(name=name,median_edge_fraction=.25 if name=='strict-v1' else .3125,
        maximum_error_cap_m=.005,relative_l2_error=.01,
        metric='maximum_absolute_coordinate_error',
        reference='original_parent_body_median_edge')


def motion_accuracy_limit(reference_median,accuracy):
    if (not isinstance(accuracy,dict) or accuracy!=motion_accuracy_policy(accuracy.get('name')) or
            type(reference_median) not in (int,float) or not math.isfinite(reference_median) or reference_median<=0):
        raise ValueError('invalid body motion accuracy policy or reference scale')
    if accuracy['reference']=='absolute_metre':
        return accuracy['maximum_error_m']
    return min(accuracy['maximum_error_cap_m'],reference_median*accuracy['median_edge_fraction'])


def validate_motion_accuracy(manifest):
    # Historical requests retain their explicitly recorded numerical limits.
    # A new default must never reinterpret an old request.
    if 'motion_accuracy_policy' not in manifest:return
    accuracy=manifest['motion_accuracy_policy']
    reference=manifest.get('body_threshold_reference_median_edge_m',manifest.get('body_median_edge_m'))
    limit=motion_accuracy_limit(reference,accuracy)
    if manifest.get('body_max_error_m')!=limit or manifest.get('body_relative_l2_error')!=accuracy['relative_l2_error']:
        raise ValueError('body motion accuracy thresholds differ from declared policy')


def motion_manifest(repository,body_path,sequence,frames,body_bundle=None,accuracy_policy=DEFAULT_MOTION_ACCURACY):
    accuracy=motion_accuracy_policy(accuracy_policy)
    if sequence not in ('Kick','Rumba_Dancing') or type(frames) is not int or not 1<=frames<=121:
        raise ValueError('reviewed native sequence and bounded frame count required')
    body=read_native_obj(body_path);world=[[x,z,-y] for x,y,z in body['vertices']]
    folder=Path(repository)/'Projects/FEMShell/input'/sequence
    projection=None
    if body_bundle is not None:
        from .cipc_body_variant import verify
        projection=verify(body_bundle,body_path,sequence,frames,repository)
    manifest=[]
    for i in range(frames):
        path=projection['paths'][i] if projection is not None else folder/('shell%d.obj'%i)
        mesh=read_native_obj(path)
        if mesh['faces']!=body['faces'] or len(mesh['vertices'])!=len(world):raise ValueError('motion topology changed')
        points=[[x,y-.75,z] for x,y,z in mesh['vertices']]
        if i==0 and max_error(points,world)>2e-6:raise ValueError('motion frame zero differs from initial body')
        manifest.append(dict(source_frame=i,path=str(path.resolve()),sha256=file_digest(path),
            max_coordinate_displacement_from_initial_m=max_error(points,world)))
    edges={tuple(sorted((a,b))) for f in body['faces'] for a,b in zip(f,f[1:]+f[:1])}
    lengths=sorted(math.sqrt(sum((world[a][j]-world[b][j])**2 for j in range(3))) for a,b in edges)
    median=lengths[len(lengths)//2]
    reference_median=median
    if projection is not None:
        import json
        record=json.loads(Path(body_bundle).read_text())
        reference=read_native_obj(record['source_body']['path']);rv=[[x,z,-y] for x,y,z in reference['vertices']]
        re={tuple(sorted((a,b))) for f in reference['faces'] for a,b in zip(f,f[1:]+f[:1])}
        rl=sorted(math.sqrt(sum((rv[a][j]-rv[b][j])**2 for j in range(3))) for a,b in re)
        reference_median=rl[len(rl)//2]
    bound=('5 mm absolute, independent of mesh resolution' if accuracy['reference']=='absolute_metre' else
        '%.5g times median body edge, capped at 5 mm'%accuracy['median_edge_fraction'])
    result=dict(sequence=sequence,frames=manifest,dt=.04,body_nodes=len(world),
        transform='[x,y-0.75,z]',frame_convention='first motion step consumes shell0, no skipping or interpolation',
        body_median_edge_m=median,
        body_max_error_m=motion_accuracy_limit(reference_median,accuracy),body_relative_l2_error=accuracy['relative_l2_error'],
        motion_accuracy_policy=accuracy,
        threshold_basis='native >=99%% aggregate DBC progress plus independently declared maximum coordinate error <= %s; %s engineering policy, not paper-certified accuracy'%(bound,accuracy['name']))
    if projection is not None:
        result['body_variant']=dict(bundle_path=str(Path(body_bundle).resolve()),
            bundle_sha256=projection['bundle_sha256'],mapping_verified=projection['mapping_verified'],
            retained_vertices=projection['retained_vertices'],removed_vertices=projection['removed_vertices'],
            inputs=projection['inputs'])
        result['body_threshold_reference_median_edge_m']=reference_median
        result['threshold_basis']+=('; absolute limit unchanged for derived body; parent median retained for provenance'
            if accuracy['reference']=='absolute_metre' else
            '; derived body inherits its original parent body threshold unchanged')
    return result


def finite(value):
    return type(value) in (int,float) and math.isfinite(value) and value>=0


def dynamics_checks(row,phase,p,manifest,trace_check,bounded_stability=False,seam_quality=None):
    from .garment_seam_quality import seam_limit
    validate_motion_accuracy(manifest)
    native=row.get('native_step',{});geometry=row.get('geometry') or {}
    checks=dict(native_entry_witness=trace_check is True,
        converged=native.get('converged') is True and finite(native.get('residual')) and finite(native.get('tolerance')) and native['residual']<=native['tolerance'],
        collision_enabled=native.get('collision_enabled') is True,
        finite_motion=all(finite(row.get(k)) for k in ('cloth_max_speed_m_s','displacement_max_m','seam_max_m','maximum_stretch','body_max_error_m')),
        seam_closed=finite(row.get('seam_max_m')) and row['seam_max_m']<=seam_limit(phase,p,seam_quality),
        strain_bounded=finite(row.get('maximum_stretch')) and row['maximum_stretch']<=p['stretch_max'],
        geometry_clear=all(type(geometry.get(k)) is int and geometry[k]==0 for k in ('body_triangle_intersections','nonadjacent_cloth_intersections')),
        full_gravity=row.get('effective_gravity')==p['gravity_m_s2'] and finite(row.get('effective_force_error_n')) and row['effective_force_error_n']<=1e-12,
        no_velocity_reset=row.get('relaxation',{}).get('applied') is False)
    if seam_quality is not None:
        checks['unchanged_collision_closure']=row.get('geometry_seam_tolerance_m')==seam_quality['geometry_closure_m']
    if phase in ('settling','static_validation'):
        checks.update(body_fixed=finite(row.get('body_max_error_m')) and row['body_max_error_m']<=p['body_error_max_m'],
            stationary=finite(row.get('cloth_max_speed_m_s')) and row['cloth_max_speed_m_s']<=p['speed_max_m_s'] and
                finite(row.get('displacement_max_m')) and row['displacement_max_m']<=p['displacement_max_m'])
        if bounded_stability:
            checks['bounded_settling_motion']=(finite(row.get('displacement_max_m')) and
                row['displacement_max_m']<=p['motion_spike_m'] and
                finite(row.get('cloth_max_speed_m_s')) and row['cloth_max_speed_m_s']<=p['motion_spike_m']/manifest['dt'])
        elif phase=='settling':
            raise ValueError('settling requires an explicit bounded stability policy')
    elif phase=='body_motion':
        dbc=row.get('dbc_progress') or {}
        start=dbc.get('requested_displacement_squared_m2');error=dbc.get('target_error_squared_m2')
        relative_ok=finite(start) and finite(error) and (error<=1e-20 if start<=1e-20 else error<=start*manifest['body_relative_l2_error']**2+1e-20)
        checks.update(body_target_precision=finite(row.get('body_max_error_m')) and row['body_max_error_m']<=manifest['body_max_error_m'],
            body_aggregate_target_progress=relative_ok,
            target_loading=row.get('motion_target_readback_error_m') is not None and finite(row['motion_target_readback_error_m']) and row['motion_target_readback_error_m']<=1e-12)
    else:raise ValueError('unknown post-initialization phase')
    return checks


class PostInitializationSchedule:
    """Replayable static qualification/validation followed by exact source poses.

    Old requests without stability_window keep their strict fixed schedule.
    """
    def __init__(self, config, initialization_steps):
        from .stability_window import StabilityWindow
        if type(initialization_steps) is not int or initialization_steps<0:
            raise ValueError('valid initialization prefix length required')
        self.config=deepcopy(config);self.initialization_steps=initialization_steps
        validate_motion_accuracy(config['motion'])
        if 'seam_quality_policy' in config:
            from .garment_seam_quality import validate_seam_quality
            validate_seam_quality(config['seam_quality_policy'])
        self.window=StabilityWindow(config['stability_window']) if 'stability_window' in config else None
        if type(config['static_steps']) is not int or config['static_steps']<1 or not config['motion']['frames']:
            raise ValueError('nonempty exact static and motion schedule required')
        if self.window and (self.window.config['validation_steps']!=config['static_steps'] or
                            self.window.config['dt']!=config['motion']['dt']):
            raise ValueError('stability window differs from requested duration/timestep')
        self.static_done=self.settling_done=self.motion_done=self.steps=0
        self.failure=None

    @property
    def terminal(self):
        return self.failure is not None or self.motion_done==len(self.config['motion']['frames'])

    def next(self):
        if self.terminal:raise ValueError('terminal post-initialization schedule')
        if self.window and self.window.phase!='ready':return self.window.phase,None
        if not self.window and self.static_done<self.config['static_steps']:return 'static_validation',None
        return 'body_motion',self.config['motion']['frames'][self.motion_done]

    def observe(self, step, checks):
        if step!=self.initialization_steps+self.steps+1:
            raise ValueError('noncontiguous post-initialization schedule')
        if not checks or any(type(v) is not bool for v in checks.values()):
            raise ValueError('explicit per-check boolean evidence required')
        phase,_=self.next()
        required={'native_entry_witness','converged','collision_enabled','finite_motion','seam_closed',
                  'strain_bounded','geometry_clear','full_gravity','no_velocity_reset'}
        required.update({'body_aggregate_target_progress','body_target_precision','target_loading'}
                        if phase=='body_motion' else {'body_fixed','stationary'})
        if self.window and phase!='body_motion':required.add('bounded_settling_motion')
        if 'seam_quality_policy' in self.config:required.add('unchanged_collision_closure')
        if not required.issubset(checks):raise ValueError('incomplete post-initialization checks')
        self.steps+=1
        if phase=='settling':self.settling_done+=1
        elif phase=='static_validation':self.static_done+=1
        else:self.motion_done+=1
        decision=None
        if self.window and phase!='body_motion':
            if not {'stationary','bounded_settling_motion','body_fixed'}.issubset(checks):
                raise ValueError('incomplete bounded stability checks')
            hard=[k for k,v in checks.items() if k!='stationary' and not v]
            decision=self.window.observe(checks['stationary'],not hard)
            if self.window.phase=='failed':
                self.failure=dict(step=step,phase=phase,failed_checks=hard,
                                  reason=self.window.failure)
        elif not all(checks.values()):
            self.failure=dict(step=step,phase=phase,failed_checks=[k for k,v in checks.items() if not v])
        return decision

    def result(self):
        dt=self.config['motion']['dt']
        result=dict(completed=self.terminal and self.failure is None,
                    static_steps_completed=self.static_done,motion_steps_completed=self.motion_done,
                    static_duration_s=self.static_done*dt,motion_duration_s=self.motion_done*dt,
                    failure=self.failure)
        if self.window:
            accepted=self.config['static_steps'] if self.window.phase=='ready' else 0
            result.update(stability_window=self.window.summary(),settling_steps_completed=self.settling_done,
                          settling_duration_s=self.settling_done*dt,accepted_static_steps=accepted,
                          accepted_static_duration_s=accepted*dt)
        return result


def verify_entry(trace,snapshot,previous,stitches,command,expected_targets,constant_shell):
    """Bind actual C++ entry operands and completion to consecutive native states."""
    entry=trace['entry'];done=trace['completion'];shell=entry['shell'];step=snapshot['step']
    seq=step['sequence'];h=command['dt']
    for key in ('h','target_error_squared_m2','requested_displacement_squared_m2',
                'body_max_coordinate_error_m','initial_dbc_alpha','final_dbc_penalty_stiffness','target_relative_error'):
        if not finite(done[key]):raise ValueError('nonfinite or negative native diagnostic: '+key)
    if trace['process_integrator_calls']!=seq or entry['sequence']!=seq or done['sequence']!=seq or not step['available']:
        raise ValueError('native integrator entry/completion sequence mismatch')
    if step['h']!=h or done['h']!=h or shell['parameters']['h']!=h:raise ValueError('native step mismatch')
    if entry['stitches']!=stitches or entry['seam_stiffness']!=command['seam_stiffness']:
        raise ValueError('actual integrator seam operands differ')
    if entry.get('seam_collision_policy')!='weighted-seam-endpoints-v1':
        raise ValueError('unverified native seam collision policy')
    if entry['rayleigh_alpha']!=.02 or entry['rayleigh_beta']!=.001:
        raise ValueError('reviewed native damping changed')
    if shell['parameters']['collision'] is not True or shell['parameters']['static_solve'] is not False:
        raise ValueError('wrong integration path')
    actual_targets={int(c[1][0]):list(c[1][1:]) for c in shell['constraints']}
    if actual_targets!=expected_targets:raise ValueError('targets actually sent into integrator differ')
    if any(shell[k]!=v for k,v in constant_shell.items()):raise ValueError('native material/rest/topology/mass changed')
    if len(shell['positions'])!=len(previous['nodes']) or len(shell['nodes'])!=len(previous['nodes']):raise ValueError('incomplete entry nodes')
    force=0.
    for i,(node,old) in enumerate(zip(shell['nodes'],previous['nodes'])):
        if node[0]!=i or shell['positions'][i]!=[i,list(old['position'])] or node[2]!=list(old['velocity']) or node[3]!=old['mass']:
            raise ValueError('entry does not continue previous native state')
        force=max(force,max(abs(shell['force'][3*i+j]-node[3]*command['gravity'][j]) for j in range(3)))
    if force>1e-12:raise ValueError('effective integration force differs from requested gravity')
    e2=0.;d2=0.;maximum=0.
    for i,target in expected_targets.items():
        actual=snapshot['nodes'][i]['position'];old=previous['nodes'][i]['position']
        for j in range(3):
            e=actual[j]-target[j];d=target[j]-old[j];e2+=e*e;d2+=d*d;maximum=max(maximum,abs(e))
    for key,value in [('target_error_squared_m2',e2),('requested_displacement_squared_m2',d2),('body_max_coordinate_error_m',maximum)]:
        if abs(done[key]-value)>1e-12*max(1.,abs(value)):raise ValueError('native DBC diagnostics disagree with state')
    if not 0<=done['initial_dbc_alpha']<=1 or not 1<=done['rayleigh_cache_origin_sequence']<=seq:
        raise ValueError('invalid native DBC/cache provenance')
    return True


def constant_input(raw):
    # Normalize pybind tuples to JSON lists, as persisted native traces do.
    import json
    return json.loads(json.dumps({k:v for k,v in raw.items() if k not in
        ('positions','nodes','constraints','force','parameters')}))


def motion_targets(frame,offset):
    if file_digest(frame['path'])!=frame['sha256']:raise ValueError('motion source changed')
    mesh=read_native_obj(frame['path'])
    return {offset+i:[x,y-.75,z] for i,(x,y,z) in enumerate(mesh['vertices'])}
