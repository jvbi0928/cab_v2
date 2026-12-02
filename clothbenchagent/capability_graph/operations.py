"""Public operation vocabulary, independent of Skill and solver names.

Source anchors and explicit arguments establish an auditable binding, not a
proof of arbitrary program semantics. Native observations remain mandatory.
Legacy descriptive features are retained, but never promoted into operations.
"""
from ..contracts.strict_io import exact_fields
from ..contracts.scene_package import MODES, approved_file, file_digest


CONTRACT = 'scene-capability-operations-v1'
MODE_OPERATION = 'object_motion_mode@1'
REGISTRY = {
    MODE_OPERATION: {
        'meaning': 'Select the native mechanical mode of an identified object; '
                   'static constraints and free dynamics are not prescribed animation; '
                   'dynamic_constraint means partial constraints with remaining dynamic DOFs.',
        'required_fields': ['field_path', 'modes', 'source_refs', 'argument'],
        'source_refs': 'Exact path/sha256/symbol/line anchors for the field consumer '
                       'and its native constraint or dynamics activation path.',
        'argument': 'Explain how the field is consumed and how each declared mode '
                    'reaches native initialization. A name match alone is insufficient.'}}


def contract_context(requirements=None):
    return {'version': CONTRACT, 'registry': REGISTRY,
            'required_by_role': requirements or {},
            'declaration': 'Set capability_contract_version on BOTH mapping and capabilities. '
            'Each capability node has operations: {operation_id: {field_path, modes, source_refs, argument}}. '
            'Each mapping.roles entry has verified_operations: [operation_id]. '
            'Operation field_path must equal its node field_path; modes are a subset of node modes. '
            'Keep ordinary features as descriptions, never use them as operation evidence. '
            'Return actual source evidence, not these instructions as an argument.'}


def profile_source_anchors(native_context, source_roots):
    """Exact registered anchors only, not a general cross-repository read grant."""
    if not native_context or not source_roots:
        return {}
    profile = native_context.get('profile')
    if not profile:
        return {}
    return {key:dict(ref, resolved_root=source_roots[ref['root']])
            for key,ref in profile['source_refs'].items() if ref['root'] in source_roots}


def check_source_ref(ref, repository, registered_sources=None):
    exact_fields(ref, {'path', 'sha256', 'symbol', 'line'}, {'profile_source_id'})
    if 'profile_source_id' in ref:
        pinned = (registered_sources or {}).get(ref['profile_source_id'])
        if not pinned or any(ref[k] != pinned[k] for k in ('path','sha256','symbol','line')):
            raise ValueError('source anchor differs from exact registered profile source')
        path = approved_file(pinned['resolved_root'], ref['path'])
    else:
        path = approved_file(repository, ref['path'])
    if file_digest(path) != ref['sha256']:
        raise ValueError('operation source version changed')
    lines = path.read_text(encoding='utf-8').splitlines()
    if (type(ref['line']) is not int or not 1 <= ref['line'] <= len(lines) or
            not isinstance(ref['symbol'], str) or not ref['symbol'] or
            ref['symbol'] not in lines[ref['line']-1]):
        raise ValueError('operation source symbol absent from declared line')


def validate_operations(instance, mapping, capabilities, repository, required=None, registered_sources=None):
    required = required or {}
    version = mapping.get('capability_contract_version')
    if not version and not capabilities.get('capability_contract_version') and not required:
        # Preserve read-only historical/legacy workflows without claiming the
        # new repair readiness. Reject unversioned operation claims.
        if any(b.get('verified_operations') for b in mapping.get('roles', {}).values()) or any(
                n.get('operations') for n in capabilities.get('capabilities', [])):
            raise ValueError('operation claims require a versioned capability contract')
        return
    if version != CONTRACT or capabilities.get('capability_contract_version') != CONTRACT:
        raise ValueError('both mapping and capabilities require '+CONTRACT)
    if set(required)-set(instance['roles']):
        raise ValueError('required operation references an unknown task role')
    nodes = {n['capability_id']: n for n in capabilities['capabilities']}
    for node in nodes.values():
        operations = node.get('operations', {})
        if not isinstance(operations, dict) or set(operations)-set(REGISTRY):
            raise ValueError('unregistered operation or operation version')
        for op, record in operations.items():
            exact_fields(record, {'field_path', 'modes', 'source_refs', 'argument'})
            if record['field_path'] != node.get('field_path'):
                raise ValueError('operation field differs from capability field')
            modes = record['modes']
            if (not isinstance(modes, list) or not modes or any(not isinstance(mode, str) for mode in modes) or
                    len(set(modes)) != len(modes) or
                    not set(modes).issubset(MODES) or
                    not set(modes).issubset(set(node.get('modes', [])))):
                raise ValueError('operation needs explicit native modes supported by its node')
            if not isinstance(record['argument'], str) or not record['argument'].strip():
                raise ValueError('operation needs a source-to-behavior argument')
            if not isinstance(record['source_refs'], list) or not record['source_refs']:
                raise ValueError('operation lacks consumer/activation source anchors')
            for ref in record['source_refs']:
                check_source_ref(ref, repository, registered_sources)
    for role, binding in mapping['roles'].items():
        declared = binding.get('verified_operations', [])
        if not isinstance(declared, list) or any(not isinstance(op, str) for op in declared) or len(set(declared)) != len(declared):
            raise ValueError('unique operation IDs required per role')
        node = nodes.get(binding.get('capability_id'), {})
        supported = node.get('operations', {})
        if set(declared)-set(supported) or set(required.get(role, []))-set(declared):
            raise ValueError('role {} missing source-bound operations: {}'.format(role, required.get(role, [])))
        if declared and node.get('status') != 'supported':
            raise ValueError('operation binding requires a supported capability node')
        for op in declared:
            if instance['roles'][role]['mode'] not in supported[op]['modes']:
                raise ValueError('operation cannot implement frozen role mode')


def mode_bindings(issue, mapping):
    """Narrow only from the complete native inventory, never a model label."""
    from ..scene_verifier.checks import inventory_mode_mismatches
    mismatches = inventory_mode_mismatches(issue)
    if not mismatches or mapping.get('capability_contract_version') != CONTRACT:
        return []
    roles = {row['role'] for row in mismatches}
    bindings = [mapping.get('roles', {}).get(role, {}) for role in sorted(roles)]
    return bindings if all(b and b in issue['binding_refs'] for b in bindings) else []


def repair_capability_check_ids(feedback, mapping):
    """Common guard used with Skill both on and off (no procedure knowledge)."""
    from ..scene_verifier.checks import inventory_mode_mismatches
    allowed = set()
    for issue in feedback['issues']:
        if mapping.get('capability_contract_version') == CONTRACT and inventory_mode_mismatches(issue):
            bindings = mode_bindings(issue, mapping)
            if not bindings or any(MODE_OPERATION not in b.get('verified_operations', []) for b in bindings):
                continue
        allowed.add(issue['check_id'])
    return allowed
