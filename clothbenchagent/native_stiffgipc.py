"""Bounded, fixed-topology single-cloth StiffGIPC device observer reader.

Only the source-audited native scene 3 (hard-fixed corner cloth) is admitted.
No ABD/multi-component/contact/material-law support is inferred from these rows.
"""
from .contracts.scene_package import digest, number
from .contracts.strict_io import loads, exact_fields


def read_snapshots(path, run_id):
    previous, topology, device_identity, fixed_dt = -1, None, None, None
    with path.open(encoding='utf-8') as stream:
        for line, text in enumerate(stream, 1):
            if len(text) > 64*1024**2:
                raise ValueError('native GPU snapshot exceeds bounded reader size')
            row = loads(text)
            if row.get('schema_version') != 'stiffgipc-device-snapshot-v1' or row.get('run_id') != run_id:
                raise ValueError('GPU snapshot version/run identity mismatch')
            step = row['native_completed_step']
            if type(step) is not int or step != previous+1 or row['driver_completed_step'] != step:
                raise ValueError('GPU completed-step clock is discontinuous or warmed-up before t=0')
            dt, t = number(row['dt']), number(row['time'])
            if dt <= 0 or t != step*dt or fixed_dt is not None and dt != fixed_dt:
                raise ValueError('GPU physical clock or dt changed')
            if row['actual_backend'] != 'gpu' or row['precision'] != 'double':
                raise ValueError('GPU request cannot accept fallback/unknown backend or changed precision')
            device = row['device']
            exact_fields(device, {'ordinal','name','driver_version','runtime_version','compute_capability'})
            if (type(device['ordinal']) is not int or device['ordinal'] < 0 or not device['name'] or
                    any(type(device[k]) is not int or device[k] < 1 for k in ('driver_version','runtime_version')) or
                    len(device['compute_capability']) != 2 or any(type(v) is not int or v < 0 for v in device['compute_capability'])):
                raise ValueError('actual queried CUDA device identity required')
            if device_identity is not None and device != device_identity:
                raise ValueError('CUDA device changed mid-execution')
            snap = row['snapshot']
            if (snap.get('owner') != 'cuda_device' or snap.get('source') != 'GIPC._vertexes and device_TetraData buffers' or
                    snap.get('generation') != step or snap.get('readback_generation') != step or
                    snap.get('host_mirror_reused') is not False or snap.get('readback_complete') is not True or
                    snap.get('completion') != 'cudaDeviceSynchronize success then blocking fresh cudaMemcpy then sync' or
                    snap.get('validity') != 'immutable snapshot of this completed step only'):
                raise ValueError('GPU snapshot uses stale/uncompleted mirror or invalid synchronization contract')
            count = len(row['nodes'])
            if not 0 < count <= 2000000:
                raise ValueError('bounded nonempty GPU node array required')
            for key in ('nodes','velocities'):
                if len(row[key]) != count or any(len(v) != 3 for v in row[key]):
                    raise ValueError('GPU vector arrays disagree')
                for v in row[key]:
                    for x in v: number(x)
            if len(row['masses']) != count or any(number(m) < 0 for m in row['masses']):
                raise ValueError('invalid native mass array')
            for key in ('boundary_types','apply_gravity'):
                if len(row[key]) != count or any(type(v) is not int or v not in (0,1) for v in row[key]):
                    raise ValueError('unsupported native constraint/gravity encoding')
            if row['tetrahedra'] or row['soft_target_indices'] or row['soft_target_positions']:
                raise ValueError('single-cloth hard-boundary observer does not support volume or soft-target scene')
            faces = row['triangles']
            if not faces or any(len(f) != 3 or len(set(f)) != 3 or any(type(i) is not int or not 0 <= i < count for i in f) for f in faces):
                raise ValueError('invalid GPU shell connectivity')
            identity = digest({'count':count,'faces':faces})
            if topology is not None and identity != topology:
                raise ValueError('GPU material topology/numbering changed')
            if previous == -1:
                from .asset_formats import inspect_mesh
                info = inspect_mesh({'vertices':row['nodes'],'faces':faces,'tets':[]},'shell')
                if info['components'] != 1:
                    raise ValueError('single-component native scope exceeded')
            for key in ('solver_wall_seconds','device_stream_seconds','observer_sync_seconds','observer_readback_seconds'):
                if number(row['timing'][key]) < 0:
                    raise ValueError('negative GPU timing')
            if step == 0 and (row['timing']['solver_wall_seconds'] != 0 or row['timing']['device_stream_seconds'] != 0):
                raise ValueError('initial snapshot contains unregistered simulation warmup')
            previous, topology, device_identity, fixed_dt = step, identity, device, dt
            yield row, 'line:{}'.format(line)
    if previous < 0:
        raise ValueError('native GPU stream empty')


def observation_rows(path, source):
    if source.get('coordinate_transform') or source.get('time_mapping'):
        raise ValueError('GPU port currently requires source-audited world meter/second coordinates')
    if source['expected_subjects'] != ['cloth:0']:
        raise ValueError('GPU observer currently supports one source-audited cloth component only')
    for state, locator in read_snapshots(path, source['run_id']):
        nodes = state['nodes']
        ids = [i for i, v in enumerate(state['boundary_types']) if v == 1]
        mode = 'free_dynamics' if not ids else 'static' if len(ids) == len(nodes) else 'dynamic_constraint'
        common = {'subjects':['cloth:0'], 'time':state['time'],'time_unit':'s','unit':'1'}
        rows = []
        def emit(kind, value, unit='1', **extra):
            rows.append(dict(common, kind=kind, value=value, **dict(extra, unit=unit)))
        emit('object_state', {'present':True,'representation':'cloth','mode':mode})
        emit('vertex_positions', {str(i):v for i,v in enumerate(nodes)}, 'm', component_complete=True,
             vertex_identity='stable_material_vertex_ids', identity_source_ref='stiffgipc-device-v1:fixed_device_topology')
        emit('mesh_topology', {'complete':True,'faces':state['triangles'],'tets':[]})
        emit('bounds', {'min':[min(v[k] for v in nodes) for k in range(3)],'max':[max(v[k] for v in nodes) for k in range(3)]}, 'm')
        emit('position', [sum(v[k] for v in nodes)/len(nodes) for k in range(3)], 'm', center_definition='centroid')
        # This narrow port has only nonmoving hard-fixed corner BCs. Do not
        # expose targets as prescribed motions or conflate soft penalties.
        emit('constraint', {'vertex_ids':ids,'constraint_type':'dirichlet','complete':True})
        emit('numerical_state', {'finite':True,'fields':['position','velocity','mass'],'nonfinite':[]}, basis='source_audited_numeric_export')
        emit('effective_parameter', sum(state['masses']), 'kg', metric='total_mass', basis='runtime_effective')
        emit('effective_parameter', state['dt'], 's', metric='native_dt', basis='runtime_effective')
        for row in rows:
            yield row, locator+' (fresh CUDA device readback)'
