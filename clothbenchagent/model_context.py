"""Model-only projection. Full owner evidence never enters the model mount.

This does not alter checks, geometry, or their evaluation. Array hashes bind the
summary to the retained owner context; summaries are NOT verification evidence.
"""
import copy
import hashlib
import json
import re


def encoded(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False,
                      sort_keys=True, separators=(',', ':')).encode('utf-8')


def project_execution_inventories(data, readable_ids=None):
    """Project owner manifests by access/usage, never by task or solver name.

    Called only after the host has materialized the authorized source view.
    Repair and construction use the same rule. This changes no execution input
    and grants no access: the untouched owner context is the launch authority.
    """
    receipts = []
    if readable_ids is None:
        if not isinstance(data.get('source_view'), dict):
            return receipts
        readable_ids = data['source_view'].get('files', {})
    readable = set(readable_ids)

    def retain(container, key, keep, pointer):
        inventory = container.get(key)
        if not isinstance(inventory, dict):
            return
        selected = {k: v for k, v in inventory.items() if keep(k, v)}
        if len(selected) == len(inventory):
            return
        receipts.append(dict(json_pointer=pointer, omitted_entries=len(inventory)-len(selected),
            owner_inventory_sha256=hashlib.sha256(encoded(inventory)).hexdigest(),
            reason='Owner retains launch authority; model retains authorized sources and referenced inputs.'))
        container[key] = selected

    retain(data, 'source_inventory', lambda k, v: k in readable, '/source_inventory')
    # Repair sessions publish the same owner dependencies under input_inventory
    # rather than construction_policy.dependencies. Apply the same access rule
    # to both representations; never deliver a second full framework/library
    # manifest just because the workflow has entered repair.
    repair_inputs=set(data.get('repair_policy',{}).get('allowed_json_fields',{}))
    retain(data, 'input_inventory', lambda k,v: k in readable|repair_inputs or
           v.get('category') in ('asset','executable','build_receipt'), '/input_inventory')
    # Public policy containers share the execution-plan schema. No arbitrary
    # recursive pruning: a scientific field named "dependencies" is untouched.
    for key, policy in data.items():
        if not key.endswith('_policy') or not isinstance(policy, dict):
            continue
        plan = policy.get('plan', {})
        if not isinstance(plan, dict):
            continue
        inputs = set()
        for stage in plan.get('stages', {}).values():
            for arg in stage.get('argv', []):
                if isinstance(arg, str):
                    inputs.update(re.findall(r'\{input:([^{}]+)\}', arg))
        binary = plan.get('execution_contract', {}).get('binary_file_id')
        if binary:
            inputs.add(binary)
        retain(policy, 'dependencies', lambda k, v: k in readable | inputs or
            v.get('category') in ('asset', 'executable', 'build_receipt'), '/'+key+'/dependencies')
    return receipts


def compact_context(context, max_bytes=128*1024):
    removed = []
    blocked_summaries = []

    def visit(value, path):
        if isinstance(value, list):
            # Dense numeric buffers, including vertex/triangle/tet/state arrays.
            numeric = bool(value) and all(type(v) in (int, float) or
                isinstance(v, list) and all(type(x) in (int, float) for x in v) for v in value)
            if numeric and len(value) > 32:
                payload = encoded(value)
                summary = {'model_view': 'owner_numeric_array_not_delivered',
                    'items': len(value), 'bytes': len(payload),
                    'sha256': hashlib.sha256(payload).hexdigest()}
                if isinstance(value[0], list) and all(len(v) == len(value[0]) for v in value):
                    summary['shape'] = [len(value), len(value[0])]
                removed.append(dict(summary, json_pointer=path))
                return summary
            return [visit(v, path+'/'+str(i)) for i, v in enumerate(value)]
        if isinstance(value, dict):
            return {k: visit(v, path+'/'+k.replace('~', '~0').replace('/', '~1')) for k, v in value.items()}
        return value

    original = encoded(context)
    data = copy.deepcopy(context)
    inventory_projection = project_execution_inventories(data)
    feedback = data.get('feedback')
    if isinstance(feedback, dict) and isinstance(feedback.get('issues'), list):
        # A failed root check may block dozens of downstream checks. Their
        # repeated expected/binding payloads are not additional observations.
        # Retain every check and its dependency/status, but only summarize rows
        # with NO actual observations/evidence; real failures stay untouched.
        keys = ('check_id', 'mandatory', 'status', 'reason', 'stage', 'family',
                'route', 'sufficiency', 'related_check_ids', 'requirement_refs')
        for index, issue in enumerate(feedback['issues']):
            if (not isinstance(issue, dict) or issue.get('status') != 'UNAVAILABLE' or
                    issue.get('reason') != 'dependency_not_established' or
                    issue.get('observed') is not None or issue.get('evidence_refs') or
                    issue.get('observed_evidence_kinds') or not issue.get('related_check_ids')):
                continue
            payload = encoded(issue)
            summary = {key: issue[key] for key in keys if key in issue}
            summary.update(model_view='dependency_blocked_check_summary',
                owner_issue_sha256=hashlib.sha256(payload).hexdigest(),
                notice='Not evaluated because dependencies failed; not a separate observed fault. '
                       'Owner retains full definition and will recheck after repair.')
            if len(encoded(summary)) >= len(payload):
                continue
            feedback['issues'][index] = summary
            blocked_summaries.append({'check_id': issue['check_id'],
                'json_pointer': '/feedback/issues/'+str(index), 'owner_bytes': len(payload),
                'owner_issue_sha256': summary['owner_issue_sha256']})
    if data.get('skill'):
        # One copy, accessible through the bounded read tool, not in every view.
        data['skill'].pop('resources', None)
        data['skill']['resource_access'] = 'Use bounded reads of /skill/<file>; no inline duplicate.'
    result = visit(data, '')
    result['model_delivery'] = {'schema_version': 'compact-model-context-v1',
        'owner_context_sha256': hashlib.sha256(original).hexdigest(),
        'owner_bytes': len(original), 'removed_arrays': removed,
        'blocked_check_summaries': blocked_summaries,
        'inventory_projection':inventory_projection,
        'notice': 'Only model delivery is reduced. Owner checks retain complete arrays unchanged.'}
    payload = encoded(result)
    if len(payload) > max_bytes:
        raise ValueError('compact model context exceeds delivery limit; no raw fallback')
    return result
