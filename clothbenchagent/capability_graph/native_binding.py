"""Task-specific implementation/effect/observation bindings to reviewed profiles.

Readiness is admission to execution, not proof of runtime conformance. Missing
interfaces, adapter work and observations remain separate axes and explicit gaps.
"""
from ..contracts.strict_io import content_hash, exact_fields
from .operations import check_source_ref


OPERATIONS = {
    'asset.load@1': {'asset_loader'}, 'geometry.transform@1': {'coordinates_units', 'asset_loader'},
    'boundary.apply@1': {'index_constraints'}, 'material.assign@1': {'material_loading'},
    'time.configure@1': {'time_motion'}, 'motion.drive@1': {'time_motion', 'index_constraints'},
    'contact.enable@1': {'contact'}, 'observation.export@1': {'observation'},
    'backend.update@1': {'execution'},
}
CALL_STAGES = {'before_initialize', 'initialize', 'after_initialize', 'before_step', 'completed_step', 'export'}
EFFECTS = {'loader_return', 'native_update', 'upload', 'reinitialize', 'synchronous_return',
           'completed_step', 'readback', 'export'}
PREDICATE_OPERATIONS = {
    'object': {'asset.load@1'}, 'geometry': {'asset.load@1', 'geometry.transform@1'},
    'spatial': {'asset.load@1', 'geometry.transform@1'}, 'boundary': {'boundary.apply@1'},
    'motion': {'motion.drive@1', 'boundary.apply@1'}, 'physics': {'material.assign@1', 'time.configure@1'},
    'interaction': {'contact.enable@1'}, 'evidence': {'observation.export@1'},
    'metric': {'observation.export@1'}, 'numerical': {'observation.export@1'},
    'execution': {'time.configure@1', 'backend.update@1'},
}


def validate_native_task_binding(instance, mapping, profile, observer, repository, registered_sources=None):
    from ..scene_verifier.applicability import applicability_verdict
    binding = mapping.get('native_binding')
    axes = {name: {'status': 'ready', 'gaps': []} for name in ('capability', 'adaptation', 'observation')}
    semantics, issues = {}, []
    def gap(axis, requirement, reason, unsupported=False):
        axes[axis]['status'] = 'incomplete'
        row = {'axis': axis, 'requirement_id': requirement, 'reason': reason,
               'status': 'UNSUPPORTED' if unsupported else 'UNAVAILABLE'}
        axes[axis]['gaps'].append(row)
        issues.append(row)
    def scope_valid(interface):
        scope = interface.get('scope_constraints')
        if scope is None:
            return True
        return (instance['package_id'] in scope['package_ids'] and bool(instance['assets']) and
                {asset['sha256'] for asset in instance['assets']}.issubset(scope['asset_sha256_allowlist']))
    if profile is None or observer is None:
        gap('capability', None, 'native task binding requires an owner-registered profile and observer')
    else:
        try:
            exact_fields(binding, {'schema_version', 'profile_digest', 'requirements'})
            if binding['schema_version'] != 'native-task-binding-v1' or binding['profile_digest'] != content_hash(profile):
                raise ValueError('native task binding profile/version identity mismatch')
            entries = binding['requirements']
            if not isinstance(entries, list):
                raise ValueError('explicit per-requirement native bindings required')
            requirements = {row['requirement_id']: row for row in instance['requirements']}
            checks = {row['check_id']: row for row in instance['checks']}
            inactive = {rid for rid in requirements if
                        any(rid in c['requirement_refs'] for c in instance['checks']) and
                        all(applicability_verdict(c, instance) is False for c in instance['checks']
                            if rid in c['requirement_refs'])}
            seen = set()
            for entry in entries:
                exact_fields(entry, {'requirement_id', 'operations', 'observations', 'gap'})
                rid = entry['requirement_id']
                if rid not in requirements or rid in seen:
                    raise ValueError('unknown or duplicate bound requirement')
                seen.add(rid)
                if rid in inactive:
                    continue
                if entry['gap'] is not None:
                    if not isinstance(entry['gap'], str) or not entry['gap'].strip():
                        raise ValueError('gap must be explicit text or null')
                    gap('adaptation', rid, entry['gap'])
                if not isinstance(entry['operations'], list) or not entry['operations']:
                    gap('adaptation', rid, 'no implementation/effect operation binding')
                else:
                    for op in entry['operations']:
                        exact_fields(op, {'operation_id', 'interface_id', 'native_binding', 'call_stage',
                                          'effect_chain', 'source_refs', 'effective_check_ids'})
                        interface = profile['interfaces'].get(op['interface_id'])
                        if not interface or interface['status'] != 'verified':
                            gap('capability', rid, 'native interface not verified: '+str(op['interface_id']),
                                bool(interface and interface['status'] == 'unsupported'))
                            continue
                        if not scope_valid(interface):
                            gap('capability', rid, 'task/assets outside verified interface scope', True)
                            continue
                        if (op['operation_id'] not in OPERATIONS or
                                interface['category'] not in OPERATIONS[op['operation_id']] or
                                op['native_binding'] != interface['native_binding']):
                            gap('adaptation', rid, 'operation does not match the exact profile interface/category')
                        if op['call_stage'] not in CALL_STAGES:
                            gap('adaptation', rid, 'unregistered native call stage')
                        if not isinstance(op['source_refs'], list) or not op['source_refs']:
                            gap('adaptation', rid, 'no task driver/consumer source anchors')
                        else:
                            for ref in op['source_refs']:
                                check_source_ref(ref, repository, registered_sources)
                        effects = op['effect_chain']
                        if not isinstance(effects, list) or not effects:
                            gap('adaptation', rid, 'missing setting-to-effective-state chain')
                        else:
                            for effect in effects:
                                exact_fields(effect, {'action', 'source_ref_ids'})
                                if (effect['action'] not in EFFECTS or not isinstance(effect['source_ref_ids'], list) or
                                        not effect['source_ref_ids'] or
                                        not set(effect['source_ref_ids']).issubset(profile['source_refs'])):
                                    gap('adaptation', rid, 'effect step lacks registered action/source evidence')
                        targets = op['effective_check_ids']
                        if (not isinstance(targets, list) or not targets or
                                any(cid not in checks or rid not in checks[cid]['requirement_refs'] for cid in targets)):
                            gap('observation', rid, 'implementation has no related effective-state check exit')
                declared_checks = set()
                if not isinstance(entry['observations'], list):
                    gap('observation', rid, 'observation bindings must be a list')
                    continue
                for ob in entry['observations']:
                    exact_fields(ob, {'check_id', 'interface_id', 'observer_key', 'reader_id', 'evidence_kinds', 'metric_id'})
                    cid = ob['check_id']
                    if cid not in checks or rid not in checks[cid]['requirement_refs'] or cid in declared_checks:
                        raise ValueError('observation check does not belong to requirement or is duplicated')
                    declared_checks.add(cid)
                    check = checks[cid]
                    interface = profile['interfaces'].get(ob['interface_id'])
                    if not interface or interface['status'] != 'verified':
                        gap('observation', rid, 'observation interface not verified')
                        continue
                    if not scope_valid(interface):
                        gap('observation', rid, 'task/assets outside verified observation interface scope', True)
                        continue
                    if (ob['observer_key'] != observer['profile_observer_id'] or ob['reader_id'] != observer['reader_id'] or
                            not isinstance(ob['evidence_kinds'], list) or
                            set(ob['evidence_kinds']) != set(check['evidence_requirements']) or
                            not set(ob['evidence_kinds']).issubset(observer['observation_kinds'])):
                        gap('observation', rid, 'observer/reader/kind mismatch with frozen check')
                        continue
                    metric = None
                    parameter_metric = check['parameters'].get('metric', check['parameters'].get('parameter'))
                    if ob['metric_id'] is not None:
                        metric = profile['metrics'].get(ob['metric_id'])
                        if (not metric or metric['status'] != 'verified' or metric['check_use'] != 'predicate_evidence' or
                                check['predicate_id']+'@'+check['predicate_version'] not in metric['supported_predicates'] or
                                metric['reader_id'] != observer['profile_reader_id'] or
                                metric['observation_kind'] not in ob['evidence_kinds'] or parameter_metric != ob['metric_id'] or
                                (check['parameters'].get('unit') is not None and check['parameters']['unit'] != metric['unit'])):
                            gap('observation', rid, 'metric semantics/unit/predicate/reader mismatch')
                            continue
                    elif parameter_metric is not None:
                        gap('observation', rid, 'named runtime metric has no verified semantic definition')
                        continue
                    semantic = dict(ob, profile_digest=binding['profile_digest'], metric_definition=metric,
                                    interface_source_refs=interface['source_refs'],
                                    sampling_stage=interface['sampling_stage'], prerequisites=interface['prerequisites'])
                    if cid in semantics and semantics[cid] != semantic:
                        raise ValueError('one check has contradictory native semantic bindings')
                    semantics[cid] = semantic
                required_checks = {c['check_id'] for c in instance['checks'] if c['mandatory'] and rid in c['requirement_refs']}
                if required_checks-declared_checks:
                    gap('observation', rid, 'mandatory checks missing native observation bindings: '+str(sorted(required_checks-declared_checks)))
                for op in entry['operations'] if isinstance(entry['operations'], list) else []:
                    if set(op.get('effective_check_ids', []))-declared_checks:
                        gap('observation', rid, 'effect-chain exit lacks observation binding')
                for cid in required_checks:
                    allowed = PREDICATE_OPERATIONS.get(checks[cid]['predicate_id'].split('.')[0], set())
                    implementing = {op['operation_id'] for op in entry['operations']
                                    if cid in op['effective_check_ids']} if isinstance(entry['operations'], list) else set()
                    if not allowed.intersection(implementing):
                        gap('adaptation', rid, 'check has no registered implementation operation for its predicate domain: '+cid)
            for rid, requirement in requirements.items():
                if requirement['mandatory'] and rid not in seen and rid not in inactive:
                    for axis in axes:
                        gap(axis, rid, 'mandatory requirement not bound to native implementation and observation')
        except (ValueError, KeyError, TypeError, OSError) as exc:
            gap('adaptation', None, str(exc))
    return {'schema_version': 'native-task-readiness-v1', 'ready': not issues, 'axes': axes,
            'issues': issues, 'check_semantics': semantics,
            'validation_level': 'source-bound admission only; runtime checks still mandatory'}


def enforce_observation_semantics(semantic, used):
    """Called on actual predicate-used rows, not candidate-written basis labels."""
    metric = semantic['metric_definition']
    for row in used:
        refs = row.get('raw_refs', [])
        if not refs or any(ref.get('adapter_id') != semantic['reader_id'] for ref in refs):
            raise ValueError('actual evidence was not parsed by the profile-bound reader')
        if row['kind'] not in semantic['evidence_kinds']:
            raise ValueError('actual observation kind differs from frozen semantic binding')
        if metric and row['kind'] == metric['observation_kind']:
            if row.get('metric') != semantic['metric_id'] or row['unit'] != metric['unit']:
                raise ValueError('actual runtime metric/unit differs from verified semantic definition')


def native_binding_contract(profile, observer):
    """Public mechanisms only; historical output/labels/examples are not context.

    Access to actual source files remains controlled by the owner's source
    inventory/mount policy. This is common infrastructure in both Skill arms.
    """
    return {'schema_version': 'native-task-binding-v1', 'profile_digest': content_hash(profile),
            'profile_id': profile['profile_id'], 'profile_version': profile['profile_version'],
            'operations': {key: sorted(value) for key, value in OPERATIONS.items()},
            'call_stages': sorted(CALL_STAGES), 'effect_actions': sorted(EFFECTS),
            'observer_key': observer['profile_observer_id'], 'reader_id': observer['reader_id'],
            'registered_source_anchors': {key:{field:value[field] for field in ('root','path','sha256','symbol','line')}
                for key,value in profile['source_refs'].items()},
            'interfaces': {key: {field: value[field] for field in (
                'category', 'status', 'native_binding', 'prerequisites', 'sampling_stage', 'source_refs', 'limitations',
                'scope_constraints') if field in value}
                for key, value in profile['interfaces'].items()},
            'metrics': {key: {field: value[field] for field in (
                'metric_version', 'status', 'quantity_kind', 'unit', 'object_scope', 'sampling_stage',
                'prerequisites', 'meaning', 'reader_id', 'observation_kind', 'check_use', 'supported_predicates', 'limitations')}
                for key, value in profile['metrics'].items()},
            'binding_fields': ['schema_version', 'profile_digest', 'requirements'],
            'requirement_fields': ['requirement_id', 'operations', 'observations', 'gap'],
            'operation_fields': ['operation_id', 'interface_id', 'native_binding', 'call_stage', 'effect_chain',
                                 'source_refs', 'effective_check_ids'],
            'observation_fields': ['check_id', 'interface_id', 'observer_key', 'reader_id', 'evidence_kinds', 'metric_id'],
            'instructions': 'Attach mapping.native_binding. Bind every mandatory requirement. '
                            'Task source_refs use exact repository path/sha256/symbol/line; effects use action/source_ref_ids. '
                            'For an exact registered framework/other-root anchor, also set profile_source_id to its registered '
                            'source ID and preserve its path/sha256/symbol/line exactly. No arbitrary outside path is allowed. '
                            'Missing information remains a gap. Historical validation data are not target configurations. '
                            'Admission readiness is not runtime PASS.'}
