"""Independent continuous sewn-state audit, not an initialization controller.

Consumes owner-verified streams only. Phase labels are checked against actual
commands, continuous native inputs, paper reference and source body poses.
Geometry can be unavailable, but that must never become an accepted result.
No garment name, target trajectory or fitted driver is embedded here.
"""
import math
from copy import deepcopy

from .contracts.scene_package import digest,file_digest,number
from .cipc_garment_assets import read_native_obj
from .cipc_state_port import validate_input,validate_binding
from .garment_dynamics import verify_entry,constant_input
from .workspace_objects import transformed_asset


def norm(v):return math.sqrt(sum(number(x)**2 for x in v))


def initial_binding(state,raw,assets):
    parts=state['components']
    if len(parts)!=2 or sorted(c['kind'] for c in parts)!=['body','garment']:
        raise ValueError('current wearable check covers one composed garment asset and one body, no hidden extra objects')
    cloth=next(c for c in parts if c['kind']=='garment');body=next(c for c in parts if c['kind']=='body')
    if {c['asset'] for c in parts}!=set(assets):raise ValueError('frozen assets and actual loaded objects differ')
    ca,ce,cb,cf=cloth['range'];ba,be,bb,bf=body['range']
    if ca!=0 or ce!=0 or ba!=cb or be!=cf or bb!=len(state['positions']) or bf!=len(state['triangles']):
        raise ValueError('incomplete or reordered garment/body ownership')
    stages={};error=0.
    for c in parts:
        asset=assets[c['asset']]
        if file_digest(asset['path'])!=asset['sha256']:raise ValueError('frozen asset changed')
        paper=c['kind']=='garment';mesh=read_native_obj(asset['path'],paper);stages[c['kind']]=mesh
        a,es,b,ee=c['range'];expected=transformed_asset(mesh,c)
        if len(expected)!=b-a or len(mesh['faces'])!=ee-es:raise ValueError('wrong loaded inventory')
        if [[i+a for i in f] for f in mesh['faces']]!=state['triangles'][es:ee]:raise ValueError('native asset topology mismatch')
        if max(abs(x-y) for p,q in zip(state['positions'][a:b],expected) for x,y in zip(p,q))>2e-9:
            raise ValueError('native asset transform mismatch')
        reference=mesh['uv'] if paper else expected
        for i,face in enumerate(mesh['faces']):
            p,q,r=[reference[j] for j in face];u=[x-y for x,y in zip(q,p)];v=[x-y for x,y in zip(r,p)]
            uv=sum(x*y for x,y in zip(u,v));g=[sum(x*x for x in u),uv,uv,sum(x*x for x in v)]
            error=max(error,max(abs(x-y) for x,y in zip(g,raw['input']['rest_metric'][es+i][1])))
    if error>1e-10:raise ValueError('native material reference differs from paper coordinates')
    seams=[[a,b,c,t] for (a,b,c),t in stages['garment']['stitches']]
    if not seams or seams!=raw['stitches']:raise ValueError('native seam correspondence differs from paper')
    if sorted(c['vertex'] for c in state['constraints'])!=list(range(ba,bb)):raise ValueError('wearable cloth must be free; only complete body may be prescribed')
    if any(any(v) for v in state['velocities']):raise ValueError('initial velocity is not zero')
    return dict(cloth=cloth,body=body,seams=seams,stages=stages,reference_max_error_m2=error)


def replay_controls(previous,events,phase,index):
    expected=deepcopy(previous)
    for e in events:
        if e.get('after_step')!=index-1:raise ValueError('control event time mismatch')
        op=e['operation']
        if op=='begin_phase':
            if e['phase']!={'initialization':'static','static':'motion'}.get(phase):raise ValueError('phase rewind or skipped phase')
            phase=e['phase'];continue
        if phase!='initialization':raise ValueError('initialization actuator used in physical phase')
        if op=='set':
            if e['field'] not in ('dt','frame_dt','k_stitch'):raise ValueError('unknown mutable initialization field')
        elif op=='set_effective_gravity':
            for n in expected['nodes']:n['body_force']=[n['mass']*number(g) for g in e['gravity']]
        elif op=='reset_initialization_velocity':
            if digest(expected)!=e['before_sha256']:raise ValueError('reset input is not previous actual native state')
            for n in expected['nodes']:n['velocity']=[0.,0.,0.]
            if digest(expected)!=e['after_sha256']:raise ValueError('reset changed more than native velocities')
        else:raise ValueError('unreviewed state control event')
    return expected,phase


def validate_policy(p):
    required={'dt','static_seconds','qualification_seconds','maximum_settling_seconds','gravity',
        'motion_assets','static_seam_max_m','motion_seam_max_m','geometry_seam_tolerance_m',
        'body_static_error_m','body_motion_error_m','body_relative_l2_error',
        'speed_max_m_s','displacement_max_m','stretch_max','motion_spike_m'}
    if set(p)!=required:raise ValueError('explicit complete garment checking policy required')
    if not isinstance(p['gravity'],list) or len(p['gravity'])!=3 or not any(p['gravity']):raise ValueError('explicit physical gravity required')
    for x in p['gravity']:number(x)
    if not isinstance(p['motion_assets'],list) or not p['motion_assets'] or len(set(p['motion_assets']))!=len(p['motion_assets']):raise ValueError('ordered unique source poses required')
    for key in required-{'gravity','motion_assets'}:
        if key=='qualification_seconds' and type(p[key]) in (int,float) and p[key]==0:continue
        if type(p[key]) not in (int,float) or number(p[key])<=0:raise ValueError('positive check value required: '+key)
    for key in ('static_seconds','qualification_seconds','maximum_settling_seconds'):
        if abs(p[key]/p['dt']-round(p[key]/p['dt']))>1e-9:raise ValueError('check window must contain integer steps')
    if p['geometry_seam_tolerance_m']>p['static_seam_max_m']:raise ValueError('geometry adjacency cannot be relaxed beyond static seam closure')


def audit(rows,assets,poses,p,geometry=None,emit=None):
    """Streaming audit. geometry must be an owner evaluator, never candidate JSON.

    Native binding can pass while physical checks fail or are unavailable.
    The result keeps these separate and does not claim universal certification.
    """
    validate_policy(p)
    if set(poses)!=set(p['motion_assets']):raise ValueError('submitted poses differ from required exact source coverage')
    issues=[];count=0;binding=None;last=None;previous=None;constant=None;phase='initialization'
    fixed=None;stable=0;phase_counts=dict(initialization=0,static=0,motion=0);static_parameters=None
    time=0.;geometry_count=0;maximum_gap=maximum_body_error=0.;metrics_last=None;stream_complete=False
    required_stable=round((p['static_seconds']+p['qualification_seconds'])/p['dt'])
    max_static=required_stable+round(p['maximum_settling_seconds']/p['dt'])
    def require(ok,reason):
        if not ok:raise ValueError(reason)
    try:
        for index,(state,raw) in enumerate(rows):
            count+=1;snap=raw['snapshot'];inp=raw['input'];trace=raw['trace']
            validate_input(inp);validate_binding(inp,snap)
            for field,key in [('positions','position'),('velocities','velocity'),('masses','mass'),('forces','body_force')]:
                require(state[field]==[n[key] for n in snap['nodes']],'normalized state differs from native '+key)
            require(state['triangles']==[r[1:] for r in snap['triangles']],'normalized topology differs')
            require(state['constraints']==[dict(vertex=int(r[1]),target=r[2:],dofs=[0,1,2]) for r in snap['constraints']], 'normalized targets differ')
            require(state['sequence']==snap['step']['sequence']==trace['process_integrator_calls']==index,'wrong integration sequence')
            if not index:
                binding=initial_binding(state,raw,assets);constant=constant_input(inp)
                require(state['time']==0 and raw['phase']=='initialization' and not state['completed'],'initial state not fresh')
                fixed={c['vertex']:c['target'] for c in state['constraints']}
                previous=deepcopy(snap);last=state
            else:
                before,new_phase=replay_controls(previous,raw['control_events'],phase,index)
                if new_phase=='motion' and phase!='motion':require(stable>=required_stable,'motion began before continuous static qualification/validation')
                require(new_phase==raw['phase']==state['phase'],'uncommanded phase label')
                phase=new_phase;phase_counts[phase]+=1
                require(state['phase_step']==phase_counts[phase],'wrong phase step count')
                require(state['components']==last['components'],'native ownership or material changed')
                require(raw['stitches']==binding['seams'],'stitches changed during simulation')
                target=dict(fixed);consumed=raw['target_consumption']
                if phase=='motion':
                    i=phase_counts['motion']-1
                    require(i<len(p['motion_assets']),'extra motion step')
                    key=p['motion_assets'][i];entry=poses[key]
                    require(consumed is not None and consumed['asset']==key and consumed['sha256']==entry['sha256'] and consumed['body']==binding['body']['asset'] and consumed['for_step']==index,'wrong or skipped source pose')
                    require(file_digest(entry['path'])==entry['sha256'],'frozen motion pose changed')
                    pose=read_native_obj(entry['path']);base=binding['stages']['body'];a,_,b,_=binding['body']['range']
                    require(pose['faces']==base['faces'] and len(pose['vertices'])==b-a,'motion topology mismatch')
                    shift=consumed['translation'];require(len(shift)==3,'body motion translation missing')
                    target.update({a+j:[v[k]+number(shift[k]) for k in range(3)] for j,v in enumerate(pose['vertices'])})
                    # Source zero and all subsequent poses use ONE rigid offset.
                    if i==0:
                        require(max(abs(x-y) for j in target for x,y in zip(target[j],fixed[j]))<=2e-6,'motion frame zero does not match initial body transform')
                        motion_shift=shift
                    else:require(shift==motion_shift,'per-frame retargeting would change registered motion')
                else:require(consumed is None,'motion source consumed outside motion phase')
                verify_entry(trace,snap,before,binding['seams'],raw['command'],target,constant)
                h=raw['command']['dt'];time+=h
                require(abs(state['time']-time)<=1e-9 and state['native_dt']==h,'retimed or incomplete native trajectory')
                require(state['completed'] and not state['terminated'] and state['collision'],'step incomplete/terminated/collision disabled')
                if phase!='initialization':
                    require(h==p['dt'] and raw['command']['gravity']==p['gravity'],'physical clock or gravity differs')
                    controls=dict(inp['parameters'],seam_stiffness=raw['command']['seam_stiffness'])
                    if static_parameters is None:static_parameters=controls
                    require(controls==static_parameters,'physical-phase native controls changed')
                    step=snap['step'];require(step['converged'] and number(step['residual'])<=number(step['tolerance']),'native nonlinear solve did not satisfy its own stopping test')
            a,_,b,_=binding['cloth']['range'];points=state['positions']
            gaps=[norm([points[i][j]-(1-t)*points[k][j]-t*points[l][j] for j in range(3)]) for i,k,l,t in binding['seams']]
            gap=max(gaps);speed=max(norm(v) for v in state['velocities'][a:b])
            displacement=max(norm([x-y for x,y in zip(v,w)]) for v,w in zip(points[a:b],last['positions'][a:b])) if index else 0.
            error=max(abs(points[c['vertex']][j]-c['target'][j]) for c in state['constraints'] for j in range(3))
            maximum_gap=max(maximum_gap,gap);maximum_body_error=max(maximum_body_error,error)
            measured=geometry(state,raw,binding,p) if geometry is not None else None
            if measured is not None:
                geometry_count+=1
                require(measured['geometry_seam_tolerance_m']==p['geometry_seam_tolerance_m'],'geometry adjacency tolerance changed')
                require(abs(measured['export_seam_max_m']-gap)<1e-10,'geometry and native seam metrics disagree')
                keys=('body_triangle_intersections','nonadjacent_cloth_intersections')
                require(all(type(measured['geometry'][k]) is int and measured['geometry'][k]>=0 for k in keys),'invalid intersection counts')
                if any(measured['geometry'][k] for k in keys):
                    # Keep the offending frame and continue valid native state
                    # replay. An intersection rejects the run, but does not
                    # justify hiding its evidence or the later trajectory.
                    issues.append(dict(step=index,error='surface intersections detected',geometry=measured['geometry']))
            metrics_last=dict(step=index,time=state['time'],phase=phase,seam_max_m=gap,body_max_coordinate_error_m=error,
                cloth_max_speed_m_s=speed,displacement_max_m=displacement,geometry=measured)
            if emit:emit(metrics_last)
            if index and phase!='initialization':
                require(gap<=(p['static_seam_max_m'] if phase=='static' else p['motion_seam_max_m']),'physical seam gap exceeds declared limit')
                if measured is not None:require(number(measured['maximum_stretch'])<=p['stretch_max'],'material stretch exceeds declared limit')
                if phase=='static':
                    require(error<=p['body_static_error_m'],'static body drift')
                    require(phase_counts['static']<=max_static,'settling time allowance exceeded')
                    require(displacement<=p['motion_spike_m'] and speed<=p['motion_spike_m']/p['dt'],'unbounded static settling motion')
                    stable=stable+1 if speed<=p['speed_max_m_s'] and displacement<=p['displacement_max_m'] else 0
                else:
                    require(error<=p['body_motion_error_m'],'body motion maximum coordinate error exceeds declared limit')
                    done=trace['completion'];e2=done['target_error_squared_m2'];d2=done['requested_displacement_squared_m2']
                    require(e2<=(1e-20 if d2<=1e-20 else d2*p['body_relative_l2_error']**2+1e-20),'body aggregate target progress insufficient')
            previous=deepcopy(snap);last=state
        stream_complete=True
    except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
        issues.append(dict(step=count-1,error=type(exc).__name__+': '+str(exc)))
    if stream_complete:
        if phase_counts['motion']!=len(p['motion_assets']):issues.append(dict(error='incomplete exact motion source coverage'))
        if not phase_counts['initialization'] or not phase_counts['static']:issues.append(dict(error='missing continuous initialization/static phase'))
    missing=[] if stream_complete and geometry_count==count and count else ['complete per-state surface-intersection and material-stretch audit']
    return dict(status='GARMENT_CHECK_REJECTED' if issues else 'GARMENT_EVIDENCE_INCOMPLETE' if missing else 'GARMENT_DECLARED_CHECKS_VERIFIED',
        states=count,phase_steps=phase_counts,continuous_time_s=time,issues=issues,missing_evidence=missing,
        stream_fully_evaluated=stream_complete,geometry_evaluated_states=geometry_count,
        coverage_scope='Counts describe evaluated states, not necessarily the whole available trajectory; an aborted audit does not prove missing simulation frames.',
        maximum_seam_gap_m=maximum_gap,maximum_body_coordinate_error_m=maximum_body_error,
        last=metrics_last,scene_accepted=False,physics_certified=False,
        scope='Declared paper/seam, continuous native dynamics, exact prescribed motion and surface checks; no universal material accuracy or closed-body containment proof')


def geometry_measure(state,raw,binding,p):
    """Runs only in the installed owner geometry environment (NumPy + CGAL)."""
    import numpy as np
    from tools.audit_cipc_sewing import intersections
    a,_,b,_=binding['cloth']['range'];ba,_,bb,_=binding['body']['range']
    garment=binding['stages']['garment'];body=binding['stages']['body']
    points=np.asarray(state['positions']);f=np.asarray(garment['faces']);v=points[a:b];uv=np.asarray(garment['uv'])[f]
    dm=np.stack((uv[:,1]-uv[:,0],uv[:,2]-uv[:,0]),axis=2);tri=v[f]
    ds=np.stack((tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=2)
    sigma=np.linalg.svd(ds@np.linalg.inv(dm),compute_uv=False)
    gaps=[norm(v[i]-(1-t)*v[j]-t*v[k]) for (i,j,k),t in garment['stitches']]
    tolerance=p['geometry_seam_tolerance_m']
    return dict(maximum_stretch=float(sigma.max()),minimum_stretch=float(sigma.min()),
        export_seam_max_m=max(gaps),geometry_seam_tolerance_m=tolerance,
        geometry=intersections(v,f,points[ba:bb],np.asarray(body['faces']),garment['stitches'],tolerance),
        scope='Native coordinates, not rounded OBJ; exact-predicate surface intersections, not containment proof')
