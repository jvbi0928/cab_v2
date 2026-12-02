"""Thin native-call safety/observation port, not a prewritten scene driver.

Only the reviewed fresh-shell build is admitted. All setup calls and operands
come from the internal proposal. Owner code observes native arrays, never
accepts model-supplied observations, and cannot grant target-scene acceptance.
"""
import json
import os
from pathlib import Path
import sys

from .contracts.scene_package import digest, file_digest, immutable_json, number
from .contracts.strict_io import load
from .native_probe_program import Program


def policy():
    return dict(factories=['Drivers.FEMDiscreteShellBase'],
        constructors=['JGSL.Vector2d','JGSL.Vector3d','JGSL.Vector4i'],
        fields=['gravity','dt','frame_dt','frame_num','withCollision','mu','bendingStiffMult','PNTol'],
        methods={'add_shell_3D':1,'add_shell_with_scale_3D':1,'set_DBC':2,'set_DBC_with_range':2,'initialize':1,'initialize_OIPC':1},
        advance_methods=['advance_one_time_step'])


def target_policy():
    result=policy()
    # These are native material barrier operands, not a target call sequence.
    result['fields']+=['s','kappa_s']
    return result


def execution_settings(value=None):
    from .contracts.strict_io import exact_fields
    if value is None:return dict(mode='probe',max_steps=10,max_seconds=120,max_memory_bytes=4*1024**3,max_file_bytes=32*1024**2)
    exact_fields(value,{'mode','max_steps','max_seconds','max_memory_bytes','max_file_bytes'})
    if value['mode']!='target_stream':raise ValueError('unknown owner execution mode')
    for name,lo,hi in [('max_steps',1,400),('max_seconds',1,7200),('max_memory_bytes',1024**3,16*1024**3),
                       ('max_file_bytes',32*1024**2,4*1024**3)]:
        if type(value[name]) is not int or not lo<=value[name]<=hi:raise ValueError('unbounded native resource grant: '+name)
    return dict(value)


def bounded_components(value,expected_type,dimension):
    """Never iterate an unchecked native __getitem__ until IndexError.

    Some pybind vector types do not implement length or bounds checks. Check
    the approved constructor type and access ONLY its known valid dimensions.
    """
    if not isinstance(value,expected_type) or type(dimension) is not int or not 1<=dimension<=4:
        raise ValueError('wrong approved native vector type/dimension')
    return [number(value[i]) for i in range(dimension)]


def runtime(repository, build, python, root, program_path, fixture_path, identity, observe, readiness_only=False, execution=None):
    """Reuse the established isolated Python launcher and exact-file mounts."""
    from .cipc_state_port import verify
    from .python_runtime import prepare_launch
    verify(repository,build)
    settings=execution_settings(execution)
    root=Path(root); root.mkdir(parents=True,exist_ok=False)
    framework=Path(__file__).resolve().parents[1]
    files={}
    def add(key,path,category='source'):
        path=Path(path).resolve()
        files[key]=dict(path=str(path),sha256=file_digest(path),category=category)
    for path in sorted((framework/'clothbenchagent').rglob('*')):
        if path.is_file() and path.suffix in ('.py','.json'):
            add('framework_'+path.relative_to(framework).as_posix().replace('/','_'),path)
    for path in sorted((Path(repository)/'Python/Drivers').glob('*.py')):
        add('native_'+path.name,path)
    add('python',python,'executable'); add('sandbox','/usr/bin/bwrap','executable')
    add('launcher',framework/'clothbenchagent/python_runtime.py')
    add('port',Path(__file__)); add('jgsl',next(Path(build).glob('JGSL*.so')),'library')
    from .runtime_libraries import inventory
    libraries=inventory(load(Path(build)/'build_manifest.json')['dependency_hashes'])
    for i,path in enumerate(libraries['files']):add('shared_library_'+str(i),path,'library')
    add('native_init',Path(repository)/'Python/Drivers/__init__.py')
    add('program',program_path); add('fixture',fixture_path,'config')
    fixture=load(fixture_path); add('asset',fixture['asset'],'asset')
    driver=root.parent/(root.name+'_delegate.py')
    with driver.open('x') as stream:
        stream.write('from clothbenchagent.cipc_interface_probe import main\nif __name__ == "__main__":\n    main()\n')
    add('driver',driver)
    config=immutable_json(root.parent/(root.name+'_config.json'),dict(program=str(program_path),fixture=str(fixture_path),
        identity=identity,observe=observe,output=str(root),execution=execution))
    add('config',config,'config')
    profile=dict(schema_version='controlled-python-runtime-v1',interpreter_file_id='python',launcher_file_id='launcher',
        sandbox_file_id='sandbox',python_prefix=str(Path(python).resolve().parents[1]),driver_file_id='driver',
        module_roots=[str(framework),str(Path(build).resolve()),str(Path(repository)/'Python')],
        entry_module='clothbenchagent.cipc_interface_probe',entry_function='main',module_checks=[
            dict(module='clothbenchagent.cipc_interface_probe',file_id='port',attributes=['main']),
            dict(module='JGSL',file_id='jgsl',attributes=['FEM.DiscreteShell.CBA_Runtime_Snapshot','FEM.DiscreteShell.CBA_Input_Trace']),
            dict(module='Drivers',file_id='native_init',attributes=['FEMDiscreteShellBase'])],
        limits=dict(max_memory_bytes=settings['max_memory_bytes'],max_file_bytes=settings['max_file_bytes'],max_cpu_seconds=settings['max_seconds']))
    if settings['mode']=='target_stream':
        add('target_stream_module',Path(__file__).with_name('native_target_observation.py'))
        profile['module_checks'].append(dict(module='clothbenchagent.native_target_observation',
            file_id='target_stream_module',attributes=['StateWriter']))
    argv=[files['python']['path'],str(driver),'--config',str(config)]
    stages={'probe':dict(argv=argv)}
    command,environment,receipt=prepare_launch(profile,files,stages,argv,root,root,{},readiness_only=readiness_only)
    return command,environment,profile,receipt,files


def _normalize(sim, backend, observed, initial, sequence, components=None):
    from .cipc_state_port import read_input, validate_input, validate_binding, material_quantities
    snap=json.loads(json.dumps(backend.CBA_Runtime_Snapshot(sim.X,sim.nodeAttr,sim.DBC,sim.DBCMotion,
        sim.Elem,sim.tet,sim.elasticity,sim.tetElasticity,sim.bodyForce),allow_nan=False))
    trace=backend.CBA_Input_Trace()
    mixed=components is not None
    if observed and sequence>0 and not trace['input_json']:
        raise ValueError('native integrator did not capture supported consumed input; no post-step substitution')
    raw=read_input(backend,sim,snap,fixed_volumes=mixed) if not observed or sequence==0 else json.loads(trace['input_json'])
    validate_input(raw); validate_binding(raw,snap,fixed_volumes=mixed)
    if sequence==1 and observed and raw!=initial:
        raise ValueError('first actual integrator input differs from loaded input')
    n=snap['node_count']; e=len(snap['triangles'])
    parts=[dict(c,material={k.split('.')[-1]:v for k,v in material_quantities(raw,c).items() if k.startswith('material.')})
        if c['kind']=='shell' else dict(c) for c in components] if mixed else None
    if mixed:
        material={}
        for c in parts:
            for k,v in c.get('material',{}).items():
                name='material.'+k
                if name not in material:material[name]=dict(v)
                else:
                    material[name]['minimum']=min(material[name]['minimum'],v['minimum'])
                    material[name]['maximum']=max(material[name]['maximum'],v['maximum'])
                    material[name]['sample_count']+=v['sample_count']
    else:material=material_quantities(raw,dict(range=[0,0,n,e]))
    data=dict(positions=[r['position'] for r in snap['nodes']],velocities=[r['velocity'] for r in snap['nodes']],
        masses=[r['mass'] for r in snap['nodes']],forces=[r['body_force'] for r in snap['nodes']],
        triangles=[r[1:] for r in snap['triangles']],
        constraints=[dict(vertex=int(r[1]),target=r[2:],dofs=[0,1,2]) for r in snap['constraints']],
        material={k.split('.')[-1]:v for k,v in material.items() if k.startswith('material.')},
        time=number(sim.t),sequence=snap['step']['sequence'],process_integrator_calls=trace['process_integrator_calls'],
        native_dt=snap['step']['h'] if snap['step']['available'] else raw['parameters']['h'],
        collision=raw['parameters']['collision'],terminated=raw['parameters']['terminate'],
        completed=snap['step']['available'],input_consumed_by_first_step=False)
    if mixed:
        data.update(components=parts,tetrahedra=[r[1:] for r in snap['tetrahedra']],
            volume_evidence_scope='stationary fully constrained bodies; no dynamic-volume rest-basis certificate')
    return data,dict(snapshot=snap,input=raw,trace=dict(trace,input_json='')),raw


def main():
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('--config',required=True)
    cfg=load(parser.parse_args().config); fixture=load(cfg['fixture']); program=load(cfg['program'])
    settings=execution_settings(cfg.get('execution'));target=settings['mode']=='target_stream'
    if type(fixture['steps']) is not int or not 1<=fixture['steps']<=settings['max_steps']:
        raise ValueError('owner step grant exceeded')
    output=Path(cfg['output']);identity=cfg['identity']
    if digest(program)!=identity['program_digest'] or digest(fixture)!=identity['fixture_digest'] or file_digest(fixture['asset'])!=fixture['asset_sha256']:
        raise ValueError('native probe inputs changed')
    import JGSL
    import Drivers
    if file_digest(JGSL.__file__)!=identity['binary_sha256']:
        raise ValueError('wrong native probe binary')
    os.environ['CIPC_OUTPUT_FOLDER']=str(output/'native')
    backend=JGSL.FEM.DiscreteShell
    JGSL.Set_Parameter('CBA.observe',cfg['observe'])
    # Observation-only switch; no owner changes to material/loads/constraints.
    backend.CBA_Reset_Observation()
    def trace(phase,kind,name):
        with (output/'native_calls.jsonl').open('a') as stream:
            stream.write(json.dumps(dict(phase=phase,kind=kind,name=name))+'\n')
    def guard(kind,name,args):
        trace('GUARD_ENTERED',kind,name)
        if kind=='create' and args!=['double',3]: raise ValueError('port only audits double/3D')
        if kind=='call' and name in ('add_shell_3D','add_shell_with_scale_3D') and (len(args)!=(5 if name=='add_shell_3D' else 6) or args[0]!=fixture['asset']):
            raise ValueError('loader must use the current frozen fixture asset')
        if kind=='call' and name=='initialize':
            if len(args)!=5 or not (0<number(args[0])<=1e5 and 0<number(args[1])<=1e9 and -.9<number(args[2])<.5 and 0<number(args[3])<=.1 and args[4]==0):
                raise ValueError('material initialization outside safe shell probe envelope')
        if kind=='set':
            if name in ('dt','frame_dt') and not 1e-6<=number(args)<=.1: raise ValueError('unsafe probe dt')
            if name=='frame_num' and (type(args) is not int or not 0<=args<=settings['max_steps']): raise ValueError('unsafe frame count')
            if name=='withCollision' and type(args) is not bool: raise ValueError('boolean collision switch required')
            if name in ('mu','bendingStiffMult','PNTol') and not 0<=number(args)<=1000: raise ValueError('unsafe probe scalar')
            if target and name=='PNTol' and not 1e-8<=number(args)<=1e-3:raise ValueError('cannot loosen native default numerical tolerance')
            if name=='gravity':bounded_components(args,JGSL.Vector3d,3)
            if name in ('s','kappa_s'):
                values=bounded_components(args,JGSL.Vector2d,2)
                if any(not 0<=v<=1e5 for v in values):raise ValueError('unsafe material barrier vector')
        if kind=='advance' and (len(args)!=1 or not 1e-6<=number(args[0])<=.1): raise ValueError('unsafe advancement')
        trace('NATIVE_CALL_READY',kind,name)
    def vector(factory,arity,integer=False):
        def make(*args):
            if len(args)!=arity or any(abs(number(x))>1e6 or (integer and type(x) is not int) for x in args):
                raise ValueError('bounded native vector required')
            return factory(*args)
        return make
    machine=Program(program,target_policy() if target else policy(),{'Drivers.FEMDiscreteShellBase':Drivers.FEMDiscreteShellBase},
        {'JGSL.Vector2d':vector(JGSL.Vector2d,2),'JGSL.Vector3d':vector(JGSL.Vector3d,3),
         'JGSL.Vector4i':vector(JGSL.Vector4i,4,True)},fixture,guard,
         lambda kind,name:trace('NATIVE_CALL_RETURNED',kind,name))
    sim=machine.setup(); states=[];initial=None;writer=None
    if target and cfg['observe']:
        from .native_target_observation import StateWriter
        writer=StateWriter(output,identity)
    if cfg['observe']:
        row,raw,initial=_normalize(sim,backend,True,None,0)
        if raw['trace']['process_integrator_calls']!=0 or row['sequence']!=0 or row['time']!=0:
            raise ValueError('probe did not start in a fresh native process')
        if writer:writer.append(row,raw)
        else:states.append(row); immutable_json(output/'raw_0.json',raw)
    for i in range(fixture['steps']):
        machine.advance()
        if cfg['observe']:
            row,raw,_=_normalize(sim,backend,True,initial,i+1)
            if writer:writer.append(row,raw)
            else:states.append(row); immutable_json(output/('raw_'+str(i+1)+'.json'),raw)
    if writer:
        writer.finish(consumed=True)
        return
    if cfg['observe']:
        states[0]['input_consumed_by_first_step']=True
        value=dict(identity=identity,observer_origin='owner_native_readback',states=states)
    else:
        # No observation during integration. The final read cannot change the
        # already completed trajectory; parity is checked by the parent.
        JGSL.Set_Parameter('CBA.observe',True)
        row,raw,_=_normalize(sim,backend,False,None,fixture['steps'])
        immutable_json(output/'raw_final.json',raw)
        value=dict(identity=identity,observer_origin='owner_native_readback',final_state=row)
    immutable_json(output/'observations.json',value)
