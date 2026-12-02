"""Adapt registered numeric motion assets; audit actual targets and positions.

The IPC environment needs no NumPy. A bounded, hash-bound world vertex stream
is derived here before execution, not invented inside the native observer.
"""
import math
from pathlib import Path
from clothbenchagent.asset_formats import read_mesh,read_motion
from clothbenchagent.contracts.scene_package import file_digest,immutable_json


def indenter_specification(n,name,material):
    from tools.gallery_extended_specs import cloth,box,matrix
    objects=[cloth('layer_'+str(i),n,(1.,1.),(0,.02*i,0)) for i in range(1,4)]
    objects.append(box('support',[1.2,.12,1.2],(0,-.06,0),.025))
    objects.append({'object_id':'indenter','kind':'rigid_surface','shape':'sphere','radius':.15,
        'segments':64,'rings':32,'matrix':matrix((0,.40,0)),'mode':'prescribed'})
    motion={'object_id':'indenter','time':[0.,.2,1.,1.2],
        'translation':[[0,.40,0],[0,.40,0],[0,.153,0],[0,.153,0]],
        'rotation_axis':[0,1,0],'angle':[0.,0.,0.,0.],
        'interpolation':'linear_unwrapped_axis_angle','frame':'world','pivot':[0,0,0]}
    return {'candidate_id':'S18','name':name,'segments':n,'dt':.02,'steps':60,'duration':1.2,
        'objects':objects,'contact_pairs':[['support','layer_1'],['layer_1','layer_2'],['layer_2','layer_3'],['layer_3','indenter']],
        'material':material,'fall_subjects':['layer_3'],'body_motion':motion,
        'body_acceptance':{'profile':'cipc-moving-dbc-l2-v1','relative_position_residual':.01,
            'absolute_l2_floor_m':1e-6,'target_tolerance_m':1e-6,'absolute_vertex_cap_m':.0001},
        'physical_scope':'Three independent free cloth layers on a fixed rounded support; rigid sphere follows an explicit vertical trajectory, not a free MSC ball.',
        'notes':['Generated rigid-pose NPZ is adapted to every native step. Zero initial velocities; indenter holds, descends, and holds.',
            'The prescribed body has external actuation; no energy-conservation or force-control claim.'],
        'limits':{'solver_seconds':3600,'address_space_bytes':16*1024**3,'output_bytes':2*1024**3}}


def interpolate(times,values,t):
    if t<times[0]-1e-12 or t>times[-1]+1e-12: raise ValueError('motion time outside asset coverage')
    for i in range(1,len(times)):
        if t<=times[i]+1e-12:
            w=max(0.,min(1.,(t-times[i-1])/(times[i]-times[i-1])))
            return [(1-w)*a+w*b for a,b in zip(values[i-1],values[i])]
    return list(values[-1])


def runtime_sequence(root,spec,config):
    import numpy as np
    root=Path(root); objects=[]; positions={}; receipts=[]
    for obj in config['objects']:
        if obj['mode']!='prescribed': continue
        oid=obj['object_id']; mesh=read_mesh(obj['path'],'obj-tri-v1')
        path=root/'production/artifacts'/(oid+'.motion.npz')
        profile='fixed-topology-npz-v1' if obj['representation']=='kinematic_surface' else 'rigid-pose-npz-v1'
        receipt=read_motion(path,profile)
        with np.load(str(path),allow_pickle=False) as archive: data={k:archive[k].tolist() for k in archive.files}
        clock=[i*spec['dt'] for i in range(spec['steps']+1)]
        if profile=='rigid-pose-npz-v1':
            if any(v!=0 for v in data['angle']): raise ValueError('this audited adapter handles translation-only rigid profiles')
            source=spec['body_motion']
            if any(data[k]!=source[k] for k in ('time','translation','angle','rotation_axis')):
                raise ValueError('generated rigid motion differs from frozen owner trajectory')
            deltas=[[x-y for x,y in zip(interpolate(data['time'],data['translation'],t),data['translation'][0])] for t in clock]
            positions[oid]=[[[x+y for x,y in zip(p,delta)] for p in mesh['vertices']] for delta in deltas]
        else:
            if (data['vertex_ids']!=list(range(len(mesh['vertices']))) or data['faces']!=mesh['faces'] or
                    len(data['time'])!=len(clock) or any(abs(x-y)>1e-12 for x,y in zip(data['time'],clock))):
                raise ValueError('deforming asset must explicitly cover the exact native grid and topology')
            positions[oid]=data['positions']
            from tools.gallery_arm_spec import audit_generated_deformation
            receipt['deformation_audit']=audit_generated_deformation(spec,mesh,positions[oid])
        if any(abs(x-y)>1e-6 for p,q in zip(positions[oid][0],mesh['vertices']) for x,y in zip(p,q)):
            raise ValueError('sequence initial pose does not match exported world body')
        objects.append({'object_id':oid,'asset_sha256':obj['sha256'],'vertex_count':len(mesh['vertices'])})
        receipts.append(dict(receipt,path=str(path)))
    result={'schema':'world-prescribed-surface-sequence-v1','dt':spec['dt'],'steps':spec['steps'],'objects':objects,
        'frames':[{'step':i,'positions':{oid:frames[i] for oid,frames in positions.items()}} for i in range(spec['steps']+1)]}
    from clothbenchagent.cipc_body_targets import validate_sequence
    validate_sequence(result,spec['steps'],spec['dt'])
    immutable_json(root/'body_sequence.json',result)
    immutable_json(root/'body_sequence_manifest.json',{'motion_assets':receipts,'sequence_sha256':file_digest(root/'body_sequence.json'),
        'adapter_sha256':file_digest(__file__),'scope':'Numeric adapter only; native state must independently demonstrate execution.'})
    return result


def audit_body_frame(spec,sequence,snapshot,components,step,previous):
    import numpy as np
    profile=spec['body_acceptance']
    if (profile['profile']!='cipc-moving-dbc-l2-v1' or profile['relative_position_residual']!=.01 or
            profile['absolute_l2_floor_m']!=1e-6 or profile['target_tolerance_m']!=1e-6 or
            not 0<profile['absolute_vertex_cap_m']<=.0001): raise ValueError('unregistered prescribed-body acceptance')
    constraints={int(r[1]):r[2:] for r in snapshot['constraints']}
    external=snapshot.get('external_dirichlet_driver')
    expected_ids=set(); findings=[]; ok=external is not None
    for obj in sequence['objects']:
        oid=obj['object_id']; comp=next(c for c in components if c['object_id']==oid); a,_,b,_=comp['range']
        ids=set(range(a,b)); expected_ids.update(ids)
        if not ids<=set(constraints): raise ValueError('prescribed body missing actual Dirichlet nodes')
        target=np.array(sequence['frames'][step]['positions'][oid]); actual=np.array([constraints[v] for v in range(a,b)])
        points=np.array([n['position'] for n in snapshot['nodes'][a:b]])
        target_error=float(np.linalg.norm(actual-target,axis=1).max()); position_error=float(np.linalg.norm(points-target,axis=1).max())
        valid=target_error<=profile['target_tolerance_m'] and position_error<=profile['absolute_vertex_cap_m']; ok &= valid
        findings.append({'object_id':oid,'max_native_target_error_m':target_error,'max_actual_position_error_m':position_error,'valid':valid})
    if external is None or {int(r[1]) for r in external['constraints']}!=expected_ids: ok=False
    residual2=initial2=0.
    for vertex,target in constraints.items():
        point=snapshot['nodes'][vertex]['position']; prior=previous['nodes'][vertex]['position'] if step else point
        residual2+=sum((x-y)**2 for x,y in zip(point,target)); initial2+=sum((x-y)**2 for x,y in zip(prior,target))
    residual=math.sqrt(residual2); allowance=.01*math.sqrt(initial2)+1e-6
    ok &= residual<=allowance
    findings.append({'scope':'all_native_DBCs','actual_position_residual_l2_m':residual,'allowed_position_residual_l2_m':allowance,
        'exact_external_driver_membership':external is not None and {int(r[1]) for r in external['constraints']}==expected_ids,
        'valid':bool(residual<=allowance)})
    return bool(ok),findings
