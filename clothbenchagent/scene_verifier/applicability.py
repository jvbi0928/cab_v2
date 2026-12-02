"""Frozen conditional task requirements; never infer NA from absent support."""
from ..contracts.strict_io import exact_fields


BOUNDARY_STATIC = {'boundary.stationary', 'boundary.component_stationary', 'boundary.component_selection'}
MESH_DOMAINS = {'tet': {'deformable'}, 'shell': {'cloth'}, 'rigid_surface': {'rigid_surface'},
                'kinematic_surface': {'kinematic_surface'}}


def validate_applicability(task):
    checks = task.get('checks', [])
    declarations = [row for row in checks+task.get('requirements', []) if 'applicability' in row]
    if not declarations:
        return
    requirements = {row['requirement_id']: row for row in task['requirements']}
    if declarations and task['schema_version'] != '1.1':
        raise ValueError('conditional applicability requires explicit scene schema 1.1; no silent legacy upgrade')
    for row in declarations:
        guard = row['applicability']
        exact_fields(guard, {'rule', 'role', 'allowed', 'source_refs'})
        if (guard['role'] not in task['roles'] or guard['rule'] not in ('role_mode_in@1', 'role_representation_in@1') or
                not isinstance(guard['allowed'], list) or not guard['allowed'] or
                any(not isinstance(value, str) for value in guard['allowed']) or
                len(set(guard['allowed'])) != len(guard['allowed']) or
                not isinstance(guard['source_refs'], list) or not guard['source_refs'] or
                not set(guard['source_refs']).issubset(task['sources'])):
            raise ValueError('invalid frozen applicability domain or source reference')
    for check in checks:
        guard = check.get('applicability')
        for rid in check['requirement_refs']:
            if requirements[rid].get('applicability') != guard:
                raise ValueError('conditional check must exactly match its original requirement applicability')
        if guard is None:
            continue
        if guard['role'] not in check['subjects']:
            raise ValueError('applicability role outside check subjects')
        if guard['rule'] == 'role_mode_in@1':
            if check['predicate_id'] not in BOUNDARY_STATIC or set(guard['allowed']) != {'static'}:
                raise ValueError('predicate has no registered static-only conditional domain')
        else:
            if (check['predicate_id'] != 'geometry.mesh_validity' or
                    set(guard['allowed']) != MESH_DOMAINS.get(check['parameters'].get('representation'))):
                raise ValueError('predicate representation domain does not match applicability')
        # An incorrect actual mode/representation must still fail inventory;
        # declaring a conditional check cannot suppress this independent gate.
        if not any(c['predicate_id'] == 'object.inventory' and c['mandatory'] and
                   guard['role'] in c['subjects'] and not c.get('applicability') and c['stage'] == 'loaded'
                   for c in checks):
            raise ValueError('conditional role requires an unconditional mandatory loaded inventory check')


def applicability_verdict(check, task):
    guard = check.get('applicability')
    if guard is None:
        return True
    role = task['roles'][guard['role']]
    actual = {role['mode']} if guard['rule'] == 'role_mode_in@1' else set(role['representations'])
    allowed = set(guard['allowed'])
    if actual.issubset(allowed):
        return True
    if not actual.intersection(allowed):
        return False
    # A task allowing both shell and volume is not enough to assert NA.
    return None
