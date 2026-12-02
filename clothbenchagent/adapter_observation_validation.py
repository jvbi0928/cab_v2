"""Cross-check candidate readback data; never import its reader into the owner.

Passing finite independent comparisons establishes engineering evidence for
these samples. It is not an unforgeable telemetry channel or an all-input proof.
Unknown formats stay unknown. Observations retain candidate-reader provenance.
"""
import math
from pathlib import Path

from .contracts import strict_io
from .contracts.scene_package import file_digest

FORMAT='cipc-shell-readback-v1'
NUMERIC_POLICY=dict(atol=1e-12,rtol=1e-10,
    basis='Same-build double-state comparison, fixed before execution; integers/booleans/structure exact. Not a scene acceptance tolerance.')


def differences(a,b,path='',limit=32):
    result=[]
    def visit(x,y,key):
        if len(result)>=limit:return
        if type(x) is bool or type(y) is bool:
            ok=type(x) is type(y) and x==y
        elif isinstance(x,dict) and isinstance(y,dict):
            if set(x)!=set(y):result.append(key+': field inventory differs');return
            for name in sorted(x):visit(x[name],y[name],key+'/'+name)
            return
        elif isinstance(x,list) and isinstance(y,list):
            if len(x)!=len(y):result.append(key+': array inventory differs');return
            for i,(u,v) in enumerate(zip(x,y)):visit(u,v,key+'/'+str(i))
            return
        elif type(x) is int and type(y) is int:ok=x==y
        elif type(x) in (int,float) and type(y) in (int,float):
            ok=math.isfinite(x) and math.isfinite(y) and math.isclose(x,y,
                rel_tol=NUMERIC_POLICY['rtol'],abs_tol=NUMERIC_POLICY['atol'])
        else:ok=type(x) is type(y) and x==y
        if not ok:result.append(key+': value differs')
    visit(a,b,path)
    return result


def normalize(value):
    """Pure validation/projection of native arrays; no solver or candidate import."""
    from .cipc_state_port import validate_input,validate_binding,material_quantities
    strict_io.validate_data(value)
    strict_io.exact_fields(value,{'schema_version','driver_time_s','snapshot','input','trace'})
    if value['schema_version']!=FORMAT:raise ValueError('unsupported readback schema')
    time=value['driver_time_s']
    if type(time) not in (int,float) or not math.isfinite(time) or time<0:
        raise ValueError('finite nonnegative native driver time required')
    trace=value['trace']
    strict_io.exact_fields(trace,{'process_integrator_calls','input_json'})
    if type(trace['process_integrator_calls']) is not int or trace['process_integrator_calls']<0:
        raise ValueError('native integral entry count required')
    raw=validate_input(value['input']);snap=value['snapshot']
    strict_io.exact_fields(snap,{'constraint_motions','constraints','node_attribute_count','node_count','nodes',
        'shell_material','step','tetrahedra','triangles','volume_material'})
    if snap['tetrahedra'] or snap['volume_material']:raise ValueError('shell readback excludes volume observations')
    step=snap['step']
    if type(step['sequence']) is not int or step['sequence']!=trace['process_integrator_calls']:
        raise ValueError('native entry and completion counts disagree')
    if type(step['available']) is not bool or step['available']!=(step['sequence']>0):
        raise ValueError('native completion availability disagrees')
    if step['available']:
        if not isinstance(trace['input_json'],str) or not trace['input_json']:
            raise ValueError('completed step needs actual integrator input trace, not post-step storage')
        if strict_io.loads(trace['input_json'])!=raw:raise ValueError('readback input differs from consumed native input trace')
    elif trace['input_json']!='':raise ValueError('fresh initial observation cannot contain a prior integration')
    validate_binding(raw,snap)
    n=snap['node_count'];e=len(snap['triangles'])
    if type(n) is not int or n<=0 or len(snap['nodes'])!=n:raise ValueError('complete native storage required')
    material=material_quantities(raw,dict(range=[0,0,n,e]))
    state=dict(positions=[r['position'] for r in snap['nodes']],velocities=[r['velocity'] for r in snap['nodes']],
        masses=[r['mass'] for r in snap['nodes']],forces=[r['body_force'] for r in snap['nodes']],
        triangles=[r[1:] for r in snap['triangles']],
        constraints=[dict(vertex=int(r[1]),target=r[2:],dofs=[0,1,2]) for r in snap['constraints']],
        material={k.split('.')[-1]:v for k,v in material.items() if k.startswith('material.')},
        time=time,sequence=step['sequence'],process_integrator_calls=trace['process_integrator_calls'],
        native_dt=step['h'] if step['available'] else raw['parameters']['h'],collision=raw['parameters']['collision'],
        terminated=raw['parameters']['terminate'],completed=step['available'],input_consumed_by_first_step=False)
    # Compare with reference raw data without duplicate serialized input bytes.
    canonical=dict(snapshot=snap,input=raw,trace=dict(trace,input_json=''))
    return state,canonical


def compare(probe,reference_root):
    from .cipc_adapter_reference import observed_checks,validate_task
    from .artifact_geometry import read
    formats=probe['manifest']['execution'].get('observations',{})
    ids=[name for name,fmt in formats.items() if fmt==FORMAT]
    if len(ids)!=1:
        return dict(status='UNKNOWN',reason='Exactly one supported native readback stream required',
                    candidate_origin='candidate_reader_unvalidated')
    name=ids[0];task=probe['task'];asset=task['assets'][task['objects'][0]['asset']]
    mesh=strict_io.confined(Path(probe['input_root']),asset['path'][len('/inputs/'):])
    geometry=validate_task(task,mesh);samples=[];previous=None
    for i,row in enumerate(probe['rows']):
        info=row.get('observations',{}).get(name)
        if info is None:
            samples.append(dict(seq=i,status='FAIL',failures=['missing required readback']));continue
        path=strict_io.confined(Path(probe['snapshot_root']),info['retained_path'])
        if file_digest(path)!=info['sha256']:raise ValueError('retained native readback changed')
        ref=strict_io.load(Path(reference_root)/('%04d_native.json'%i),max_bytes=32*1024**2)
        try:
            value=strict_io.load(path,max_bytes=32*1024**2)
            state,raw=normalize(value)
            checks=observed_checks(state,raw,task['configuration'],geometry,probe['steps'],i,previous)
            errors=list(checks['failures'])
            errors+=differences(raw,ref['raw'],'native_raw')
            errors+=differences(state,ref['state'],'native_state')
            errors+=differences(state['time'],row['reported_time'],'export/native_time')
            # Bind readback to the independently parsed actual candidate OBJ.
            obj=task['objects'][0]['id'];out=row['objects'][obj]
            exported=read(strict_io.confined(Path(probe['snapshot_root']),out['retained_path']),out['format'])
            if exported['faces']!=state['triangles'] or len(exported['vertices'])!=len(state['positions']):
                errors.append('native/export topology differs')
            else:
                from .repository_adapter_runtime import INITIAL_EXPORT_ATOL_M,INITIAL_EXPORT_RTOL
                if any(abs(a-b)>INITIAL_EXPORT_ATOL_M+INITIAL_EXPORT_RTOL*abs(b)
                        for v,w in zip(exported['vertices'],state['positions']) for a,b in zip(v,w)):
                    errors.append('native/export position differs')
            previous=state
            samples.append(dict(seq=i,status='FAIL' if errors else 'PASS',failures=errors[:64],
                observed_driver_time_s=state['time'],native_entry_count=state['process_integrator_calls'],
                native_completion_count=state['sequence'],native_iterations=raw['snapshot']['step'].get('iterations')))
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            samples.append(dict(seq=i,status='FAIL',failures=[type(exc).__name__+': '+str(exc)[:1000]]))
    return dict(status='PASS' if samples and all(s['status']=='PASS' for s in samples) else 'FAIL',samples=samples,
        candidate_origin='candidate_reader_cross_checked_against_independent_native_reference',
        numeric_policy=NUMERIC_POLICY,unforgeable_native_channel=False,
        scope='Finite same-input engineering validation of this reader/bundle; not cryptographic provenance, all-input correctness or trial admission.')
