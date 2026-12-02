"""Reviewed loader/format bindings, distinct from generic mesh readability.

Entries describe narrow source-audited APIs. The selected repository profile
must independently establish its asset/task scope and current source bytes.
Neither a filename suffix nor a successful framework read proves native use.
"""
from types import MappingProxyType

from .asset_formats import read_mesh, inspect_mesh
from .contracts.scene_package import digest, file_digest
from .contracts.strict_io import exact_fields


LOADERS = MappingProxyType({
    'cipc-shell-obj-v1': {
        'repository_id':'codim_ipc', 'format_profile':'obj-tri-v1', 'representation':'shell',
        'task_representations':['cloth','shell'], 'source_ref_id':'tiny_shell_loader',
        'source_symbol':'def add_shell_3D', 'source_path':'Python/Drivers/FEMDiscreteShellBase.py',
        'source_sha256':'cb55d470a0b102c2b648d63a868ab1bf223b8def8dd14bcf6a69fccb6d8ae364',
        'material_coordinates':'not_certified_by_this_port', 'coordinate_unit':'m',
    },
    'cipc-volume-vtk-v1': {
        'repository_id':'codim_ipc', 'format_profile':'vtk-legacy-ascii-tet4-v1', 'representation':'tet',
        'task_representations':['deformable','tet'], 'source_ref_id':'tiny_volume_loader',
        'source_symbol':'def add_object_3D', 'source_path':'Python/Drivers/FEMDiscreteShellBase.py',
        'source_sha256':'cb55d470a0b102c2b648d63a868ab1bf223b8def8dd14bcf6a69fccb6d8ae364',
        'material_coordinates':'not_applicable_volume_geometry', 'coordinate_unit':'m',
    },
})


def validate_asset_loaders(plan, files, instance, mapping, repository_root):
    contracts = plan.get('asset_loaders')
    if contracts is None:
        return None
    if not isinstance(contracts, list) or not contracts:
        raise ValueError('explicit asset loader contracts required')
    from .scene_verifier.observer_registry import resolve_profile_reference
    if not plan.get('repository_profile'):
        raise ValueError('native loader claim requires a registered repository semantic profile')
    profile = resolve_profile_reference(plan['repository_profile'],repository_root)
    checks = {c['check_id']:c for c in instance['checks']}
    identities, seen = [], set()
    for contract in contracts:
        exact_fields(contract, {'loader_id','interface_id','asset_file_id','role','format_profile','loaded_check_ids'})
        loader = LOADERS.get(contract['loader_id'])
        role = contract['role']
        if not loader or profile['repository']['repository_id'] != loader['repository_id']:
            raise ValueError('unregistered native loader/repository combination')
        if contract['format_profile'] != loader['format_profile']:
            raise ValueError('target format differs from source-audited native loader; suffix is not a contract')
        source = profile['source_refs'].get(loader['source_ref_id'])
        if (not source or source['path'] != loader['source_path'] or source['symbol'] != loader['source_symbol'] or
                source['sha256'] != loader['source_sha256'] or source['basis'] != 'native_verified'):
            raise ValueError('native loader source/version lacks known-asset validation')
        interface = profile['interfaces'].get(contract['interface_id'])
        if (not interface or interface['category'] != 'asset_loader' or interface['status'] != 'verified' or
                loader['source_ref_id'] not in interface['source_refs']):
            raise ValueError('native loader interface is not verified for this API')
        scope = interface.get('scope_constraints', {})
        if instance['package_id'] not in scope.get('package_ids', []):
            raise ValueError('native loader task outside independently verified scope')
        entry = files.get(contract['asset_file_id'])
        if not entry or entry['category'] != 'asset':
            raise ValueError('loader asset is not an inventoried mesh dependency')
        sha = file_digest(entry['path'])
        if sha not in scope.get('asset_sha256_allowlist', []):
            raise ValueError('native loader asset is outside its known-asset validation; no automatic generalization')
        if (role not in instance['roles'] or role not in mapping['roles'] or
                mapping['roles'][role]['representation'] not in loader['task_representations']):
            raise ValueError('native loader cannot change the task representation')
        key = (contract['asset_file_id'],role)
        if key in seen:
            raise ValueError('duplicate native asset/role claim')
        seen.add(key)
        if not isinstance(contract['loaded_check_ids'],list) or not contract['loaded_check_ids']:
            raise ValueError('native loader requires loaded reference-geometry obligations')
        for cid in contract['loaded_check_ids']:
            check = checks.get(cid)
            if (not check or not check['mandatory'] or check['stage'] != 'loaded' or
                    check['predicate_id'] != 'geometry.reference_shape' or role not in check['subjects']):
                raise ValueError('native loader must be verified against independent loaded reference geometry')
        # Generic readability is a preflight only. Final geometry/indices still
        # come from the separate native reader during loaded-stage checking.
        info = inspect_mesh(read_mesh(entry['path'],loader['format_profile']),loader['representation'])
        identities.append({'loader_id':contract['loader_id'],'loader_registration_digest':digest(dict(loader)),
            'profile_digest':plan['repository_profile']['profile_digest'],'interface_id':contract['interface_id'],
            'asset_sha256':sha,'role':role,'format_profile':loader['format_profile'],
            'material_coordinates':loader['material_coordinates'],
            'vertex_count':info['vertex_count'],'loaded_check_ids':contract['loaded_check_ids'],
            'status':'SOURCE_AND_ASSET_PREFLIGHT_ONLY','native_loaded_geometry':'requires_current_candidate_checks'})
    return identities
