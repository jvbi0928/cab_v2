"""Machine-readable state owners and mirror lifetimes of reviewed ports.

These records describe code, not a successful run. Readers still validate every
snapshot; profiles cannot substitute a self-declared synchronization flag.
"""
import copy
from pathlib import Path

from ..contracts.scene_package import digest, file_digest
from ..contracts.strict_io import exact_fields


def state_layout(registration_id):
    if registration_id == 'cipc-host-state-v1':
        groups = [('geometry','X, triangles, tetrahedra'),('motion','nodeAttr velocity and DBCMotion'),
                  ('constraints','DBC'),('mass_body_force','nodeAttr mass and bodyForce'),
                  ('material','shellMaterial and volumeMaterial'),('completed_step','CBA_Last_Step()')]
        owner,reader,completion = 'host_native','cipc-native-jsonl-v1','synchronous_native_return'
        sources = [
            {'path':'Library/FEM/Shell/DISCRETE_SHELL.h','symbol':'inline py::dict CBA_Runtime_Snapshot',
             'sha256':'811d42556ca38add7500a4f6b24c25d3304a6c35e420dd13d9025683c54da5fd'},
            {'path':'Library/FEM/Shell/CBA_OBSERVATION.h','symbol':'CBA_Capture_Step',
             'sha256':'712876190e7307a02d4476140e1363c6be16a538a2fc9f6c0c31e98aca5b1a21'}]
        effects = ['native_initialization','native_DBC_update','native_solver_update',
                   'CBA_Capture_Step','synchronous_native_return','native_array_query']
        unknown = ['GPU_state','arbitrary_other_integrator_paths']
    elif registration_id == 'stiffgipc-device-state-v1':
        groups = [('positions','GIPC._vertexes'),('velocities','device_TetraData.velocities'),
                  ('mass','device_TetraData.masses'),('constraints','device_TetraData.BoundaryType'),
                  ('gravity_activation','device_TetraData.apply_gravity'),
                  ('topology','device_TetraData.triangles and tetrahedras')]
        owner,reader,completion = 'cuda_device','stiffgipc-device-jsonl-v1','device_sync_blocking_readback_device_sync'
        port = Path(__file__).resolve().parents[1]/'native_ports/stiffgipc_snapshot_v1.hpp'
        sources = [
            {'path':'clothbenchagent/native_ports/stiffgipc_snapshot_v1.hpp','symbol':'inline void snapshot',
             'sha256':file_digest(port)},
            {'path':'StiffGIPC/gl_main.cu','symbol':'cudaMemcpy(d_tetMesh.BoundaryType,',
             'sha256':'1f3fd41928d8b868d5879c32aa49f29f78a6e55bb6751be4dec5e18343b1ddbf'}]
        effects = ['initialize_host_fields','blocking_H2D_before_solver','native_solver_update',
                   'native_completed_step','device_sync','fresh_blocking_D2H','device_sync']
        unknown = ['material_law_effective_state','object_pair_contact','ABD','multiple_devices','multiple_stream_dependencies']
    else:
        raise ValueError('unregistered native state layout')
    states = []
    for key,buffer in groups:
        states.append({'state_id':key,'authoritative_owner':owner,'native_buffer':buffer,
            'read_mode':'native_array_query' if owner=='host_native' else 'fresh_device_readback',
            'mirrors':[{'location':'host','purpose':'immutable_export_snapshot',
                'refresh':'native_query' if owner=='host_native' else 'blocking_device_to_host_copy',
                'validity':'this_completed_step_only','generation_match_required':True,
                'renderer_cache_may_substitute':False}],
            'updates_require':'source_audited_native_api_or_reinitialize',
            'host_configuration_edit_is_effective_proof':False})
    return {'schema_version':'registered-native-state-layout-v1','registration_id':registration_id,
        'backend':'cpu' if owner=='host_native' else 'gpu','reader_id':reader,
        'states':states,'effect_order':effects,'completion_boundary':completion,
        'source_requirements':sources,'unobserved_domains':unknown,
        'scope':'reviewed port code contract; current run completion, identities and effective states still required'}


def validate_state_reference(reference,profile,backend):
    exact_fields(reference,{'registration_id','definition_digest','source_refs','validation_artifact_ids'})
    layout = state_layout(reference['registration_id'])
    if reference['definition_digest']!=digest(layout) or backend!=layout['backend']:
        raise ValueError('state owner/backend layout identity differs from registered port')
    sources = []
    for key in reference['source_refs']:
        if key not in profile['source_refs']:
            raise ValueError('state layout source anchor missing')
        sources.append(profile['source_refs'][key])
    for required in layout['source_requirements']:
        if not any(all(source[k]==v for k,v in required.items()) for source in sources):
            raise ValueError('state layout lacks exact reviewed native buffer/update source')
    if (not reference['validation_artifact_ids'] or
            any(key not in profile['artifacts'] for key in reference['validation_artifact_ids'])):
        raise ValueError('state layout validation evidence missing')
    return copy.deepcopy(layout)
