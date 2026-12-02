"""Owner-reviewed native launch adapters, never executable candidate metadata.

New solvers require a reviewed code entry here. Profiles constrain an entry;
they cannot install Python modules, shell commands or environment variables.
Legacy unprofiled C-IPC plans remain readable, explicitly labeled as such.
"""
import copy
from pathlib import Path
from types import MappingProxyType

from ..contracts.scene_package import digest, file_digest
from ..contracts.strict_io import exact_fields


def _cipc_config(config):
    exact_fields(config, {'adapter', 'center_definition', 'length_unit'})
    if (config['length_unit'] != 'm' or
            config['center_definition'] not in ('centroid', 'bbox_center', 'center_of_mass')):
        raise ValueError('C-IPC observer requires meter units and an explicit supported center definition')


def _cipc_environment(config, output):
    return {'CBA_NATIVE_OBSERVATIONS': '1', 'CBA_CENTER_DEFINITION': config['center_definition'],
            'CBA_LENGTH_UNIT': config['length_unit'], 'CIPC_OUTPUT_FOLDER': str(output)}


def _cipc_state_config(config):
    exact_fields(config,{'adapter','center_definition','length_unit','effective_port'})
    if (config['center_definition']!='bbox_center' or config['length_unit']!='m'
            or config['effective_port']!='cipc-ie-fresh-shell-state-v1'):
        raise ValueError('fresh-shell observer requires the audited bbox-center/meter state port')


def _cipc_state_environment(config,output):
    # The controlled shell CLI owns output paths and constructs the recorder.
    # Do not enable the legacy driver's automatic second recorder.
    return {'CBA_EFFECTIVE_PORT':config['effective_port']}


def _stiffgipc_config(config):
    exact_fields(config, {'adapter','scene_no','frame_limit','length_unit','center_definition'})
    if (type(config['scene_no']) is not int or config['scene_no'] != 3 or
            type(config['frame_limit']) is not int or not 1 <= config['frame_limit'] <= 10 or
            config['length_unit'] != 'm' or config['center_definition'] != 'centroid'):
        raise ValueError('GPU observer supports only source-audited scene 3, 1..10 completed steps and meter centroid')


def _stiffgipc_environment(config, output):
    return {'CBA_STIFFGIPC_OBSERVE':'1','CAB_SCENE_NO':str(config['scene_no']),
            'CAB_FRAME_LIMIT':str(config['frame_limit']),'CAB_AUTOSTART':'1','CAB_SAVE_SURFACE':'1',
            'CAB_OUTPUT_DIR':str(output)+'/'}


_ENTRIES = MappingProxyType({
    'cipc-shell-state-v1': {
        'manifest': {
            'schema_version':'native-observer-registration-v1',
            'observer_id':'cipc-shell-state-v1','observer_version':'1.0.0',
            'reader_id':'cipc-native-jsonl-v1','profile_reader_id':'cipc_native_jsonl',
            'profile_observer_id':'cipc_shell_state_v1','repository_id':'codim_ipc','execution_modes':['cpu'],
            'configuration_fields':['adapter','center_definition','length_unit','effective_port'],
            'managed_environment':['CBA_EFFECTIVE_PORT'],
            'artifacts':[{'path':'observations/observations.jsonl','format':'cipc-native-v1','reader_id':'cipc-native-jsonl-v1'}],
            'observation_kinds':['object_state','constraint','constraint_dofs','effective_parameter','effective_vector',
                'execution_state','position','bounds','metric','contact','vertex_positions','mesh_topology','numerical_state'],
            'authority':'source-bound native shell inputs and completed-step snapshots',
            'completion_boundary':'actual solver input at entry; completed-step readback after synchronous return',
            'limitations':['Fresh-process double/3D OIPC hinge, pure gravity and fixed/free shells only.',
                'No arbitrary checkpoint, moving supports, volumes, wind, stitching, GPU or mixed state.'],
        },
        'validate':_cipc_state_config,'environment':_cipc_state_environment,
    },
    'stiffgipc-device-v1': {
        'manifest': {
            'schema_version':'native-observer-registration-v1',
            'observer_id':'stiffgipc-device-v1','observer_version':'1.0.0',
            'reader_id':'stiffgipc-device-jsonl-v1','profile_reader_id':'stiffgipc_device_jsonl',
            'profile_observer_id':'stiffgipc_device_v1','repository_id':'stiffgipc',
            'execution_modes':['gpu'],
            'configuration_fields':['adapter','scene_no','frame_limit','length_unit','center_definition'],
            'managed_environment':['CBA_STIFFGIPC_OBSERVE','CAB_SCENE_NO','CAB_FRAME_LIMIT','CAB_AUTOSTART',
                                   'CAB_SAVE_SURFACE','CAB_OUTPUT_DIR'],
            'artifacts':[{'path':'device_snapshots.jsonl','format':'stiffgipc-device-snapshot-v1',
                          'reader_id':'stiffgipc-device-jsonl-v1'}],
            'observation_kinds':['object_state','position','bounds','vertex_positions','mesh_topology',
                                 'constraint','effective_parameter','numerical_state'],
            'authority':'fresh blocking CUDA device readback, never renderer host mirror',
            'completion_boundary':'native total_Frames after velocity update and device synchronize; then observer sync/readback',
            'limitations':['Single-component native scene 3 only; no ABD, soft controls, contacts or material-law equivalence.',
                           'Requires a fresh source-bound build and explicit backend execution contract.',
                           'Registered code alone does not certify a native run or task.'],
        },
        'validate':_stiffgipc_config,'environment':_stiffgipc_environment,
    },
    'cipc-native-v1': {
        'manifest': {
            'schema_version': 'native-observer-registration-v1',
            'observer_id': 'cipc-native-v1', 'observer_version': '1.0.0',
            'reader_id': 'cipc-native-jsonl-v1', 'profile_reader_id': 'cipc_native_jsonl',
            'profile_observer_id': 'cipc_native_v1', 'repository_id': 'codim_ipc',
            'execution_modes': ['cpu'],
            'configuration_fields': ['adapter', 'center_definition', 'length_unit'],
            'managed_environment': ['CBA_NATIVE_OBSERVATIONS', 'CBA_CENTER_DEFINITION',
                                    'CBA_LENGTH_UNIT', 'CIPC_OUTPUT_FOLDER'],
            'artifacts': [{'path': 'native/observations.jsonl', 'format': 'cipc-native-v1',
                           'reader_id': 'cipc-native-jsonl-v1'}],
            'observation_kinds': ['object_state', 'constraint', 'effective_parameter', 'position', 'bounds',
                                  'metric', 'contact', 'vertex_positions', 'mesh_topology', 'constraint_dofs', 'numerical_state','effective_vector','execution_state'],
            'authority': 'hash-bound native CBA_Runtime_Snapshot arrays; not configuration values',
            'completion_boundary': 'synchronous native return and validated completed-step clock',
            'limitations': ['CPU double audited dynamic path only',
                            'Registration does not prove a task or a particular execution passed',
                            'No GPU or asynchronous snapshot support'],
        },
        'validate': _cipc_config, 'environment': _cipc_environment,
    },
})


def observer_manifest(observer_id):
    if not isinstance(observer_id, str) or observer_id not in _ENTRIES:
        raise ValueError('unregistered native observer')
    manifest = copy.deepcopy(_ENTRIES[observer_id]['manifest'])
    from .native_state import state_layout
    manifest['state_contract'] = state_layout({'cipc-native-v1':'cipc-host-state-v1','cipc-shell-state-v1':'cipc-host-state-v1',
        'stiffgipc-device-v1':'stiffgipc-device-state-v1'}[observer_id])
    return manifest


def validate_observer_plan(config):
    if config is None:
        return None
    if not isinstance(config, dict):
        raise ValueError('native observer configuration must be an object')
    manifest = observer_manifest(config.get('adapter'))
    _ENTRIES[config['adapter']]['validate'](config)
    return manifest


def observer_environment(config, base, output):
    manifest = validate_observer_plan(config)
    result = dict(base)
    for entry in _ENTRIES.values():
        for name in entry['manifest']['managed_environment']:
            result.pop(name, None)
    if manifest:
        delta = _ENTRIES[config['adapter']]['environment'](config, Path(output).resolve())
        if set(delta) - set(manifest['managed_environment']):
            raise ValueError('observer launch hook exceeded registered environment authority')
        result.update(delta)
    return result


def resolve_profile_reference(reference, repository_root):
    """Recheck an owner-registered profile, including current source/artifact bytes."""
    from ..contracts.repository_profile import load_registered_repository_profile
    from ..contracts.strict_io import content_hash
    exact_fields(reference, {'registry_root', 'profile_id', 'profile_version', 'profile_digest',
                             'roots', 'observer_key', 'build_id'})
    if not isinstance(reference['roots'], dict):
        raise ValueError('explicit repository profile evidence roots required')
    for key in ('registry_root', 'profile_id', 'profile_version', 'profile_digest', 'observer_key', 'build_id'):
        if not isinstance(reference[key], str) or not reference[key]:
            raise ValueError('nonempty repository profile reference field required: ' + key)
    profile = load_registered_repository_profile(reference['registry_root'], reference['profile_id'],
                                                  reference['profile_version'], reference['roots'])
    if content_hash(profile) != reference['profile_digest']:
        raise ValueError('registered repository profile digest mismatch')
    source_root = profile['repository']['source_root']
    if (source_root not in reference['roots'] or
            Path(reference['roots'][source_root]).resolve() != Path(repository_root).resolve()):
        raise ValueError('registered profile belongs to another execution repository')
    return profile


def session_observer_identity(plan, repository_root, files):
    """Compatibility is not a claim that the solver actually used this backend.

    The identity is frozen into candidate/launch/receipt. Run-specific backend
    evidence is separate; source support alone never proves runtime success.
    """
    manifest = validate_observer_plan(plan.get('native_observer'))
    reference = plan.get('repository_profile')
    if reference is not None and manifest is None:
        raise ValueError('repository profile requires an explicit registered native observer')
    if manifest is None:
        return None
    identity = {'observer_id': manifest['observer_id'], 'observer_version': manifest['observer_version'],
                'reader_id': manifest['reader_id'], 'manifest_digest': digest(manifest),
                'configuration_digest': digest(plan['native_observer']),
                'profile_binding': 'legacy_unprofiled'}
    identity['state_contract_digest'] = digest(manifest['state_contract'])
    if reference is None:
        return identity
    profile = resolve_profile_reference(reference, repository_root)
    if profile['repository']['repository_id'] != manifest['repository_id']:
        raise ValueError('observer incompatible with repository profile')
    observer = profile['observers'].get(reference['observer_key'])
    if (reference['observer_key'] != manifest['profile_observer_id'] or not observer or
            observer['status'] != 'verified' or observer['reader_id'] != manifest['profile_reader_id'] or
            observer['observer_version'] != manifest['observer_version']):
        raise ValueError('profile observer/reader version is not the registered implementation')
    if set(observer['configuration_fields']) != set(plan['native_observer']):
        raise ValueError('observer configuration fields differ from registered profile')
    for key, definition in observer['configuration_fields'].items():
        if plan['native_observer'][key] not in definition['allowed_values']:
            raise ValueError('observer configuration outside registered profile: ' + key)
    build = profile['builds'].get(reference['build_id'])
    if (not build or build['status'] != 'verified' or
            build['backend']['actual'] not in observer['execution_modes'] or
            build['backend']['actual'] not in manifest['execution_modes']):
        raise ValueError('observer does not support selected build/backend')
    if 'state_contract' in build['backend']:
        from .native_state import validate_state_reference
        layout = validate_state_reference(build['backend']['state_contract'],profile,build['backend']['actual'])
        if digest(layout)!=identity['state_contract_digest']:
            raise ValueError('profile state layout is not the selected observer implementation')
    binary_hash = build['binary']['sha256']
    if not any(entry['category'] in ('executable', 'library') and file_digest(entry['path']) == binary_hash
               for entry in files.values()):
        raise ValueError('profile binary absent from execution dependency inventory')
    for stage in plan.get('stages', {}).values():
        for config in [stage] + stage.get('extensions', []):
            if not any(source.get('adapter_id') == manifest['reader_id'] and
                       source.get('path') in {item['path'] for item in manifest['artifacts']} and
                       source.get('origin') == 'runtime_export' for source in config.get('sources', [])):
                raise ValueError('profiled stage requires the registered observer artifact and reader')
    identity.update(profile_binding='registered', profile_id=profile['profile_id'],
                    profile_version=profile['profile_version'], profile_digest=reference['profile_digest'],
                    repository_version=profile['repository']['version_identity'],
                    build_id=reference['build_id'], build_digest=digest(build), binary_sha256=binary_hash,
                    supported_backend=build['backend']['actual'],
                    backend_evidence_scope='profile build support; actual execution requires separate proof')
    return identity


def native_mapping_context(plan, repository_root):
    if plan.get('repository_profile') is None:
        return None
    return {'profile': resolve_profile_reference(plan['repository_profile'], repository_root),
            'observer': validate_observer_plan(plan.get('native_observer'))}
