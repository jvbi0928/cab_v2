"""Source applicability and separately identified parameter experiments.

The owner checks evidence identity and experiment controls, not whether an
agent's scientific argument is true. No scene name chooses a material here.
The current execution bridge uses the registered shell checker; other domains
need their own readback/checker, not an assumed universal native schema.
"""
import copy
import math
import re

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load, exact_fields
from .contracts.tool_feedback import bounded_list
from .workspace_decisions import bounded_text, source_reference, proposal, validate_values, PARAMETERS

FACTORS = ('scale', 'discretization', 'constraints', 'loading_motion', 'contact', 'material_model', 'numerics')


def document_contract():
    from .workspace_proposal_contract import applicability_schema
    return applicability_schema()


def applicability(workspace, row):
    exact_fields(row, {'search_scope', 'references', 'selected', 'comparison', 'groups', 'validation'})
    bounded_text(row['search_scope'], 'reference search scope')
    refs = row['references']
    bounded_list(refs,'applicability.references',1,6)
    labels = set()
    for index,ref in enumerate(refs):
        exact_fields(ref, {'label', 'sources', 'conditions'})
        label = bounded_text(ref['label'], 'reference label', 120)
        if label in labels: raise ValueError('duplicate reference label')
        labels.add(label)
        bounded_list(ref['sources'],'applicability.references[%d].sources'%index,1,12)
        for citation in ref['sources']: source_reference(workspace, citation)
        exact_fields(ref['conditions'], set(FACTORS))
        for value in ref['conditions'].values():
            if value is not None: bounded_text(value, 'reference condition', 1500)
    if row['selected'] not in labels: raise ValueError('select a declared reference')
    selected = next(ref for ref in refs if ref['label'] == row['selected'])
    exact_fields(row['comparison'], set(FACTORS))
    for name, value in row['comparison'].items():
        exact_fields(value, {'relation', 'reason'})
        if value['relation'] not in ('same', 'different', 'unknown'): raise ValueError('invalid comparison relation')
        if selected['conditions'][name] is None and value['relation'] != 'unknown':
            raise ValueError('unknown reference condition cannot be declared equivalent')
        bounded_text(value['reason'], 'migration implication', 1500)
    groups = row['groups']; covered = []
    if not isinstance(groups, list) or not 1 <= len(groups) <= len(PARAMETERS):
        raise ValueError('bounded coupled parameter groups required')
    for group in groups:
        exact_fields(group, {'parameters', 'decision', 'reason'})
        if not isinstance(group['parameters'], list) or not group['parameters']:
            raise ValueError('parameter group cannot be empty')
        covered.extend(group['parameters'])
        if group['decision'] not in ('reuse', 'convert', 'change', 'user_required'):
            raise ValueError('invalid parameter transfer decision')
        bounded_text(group['reason'], 'units/coupling/transfer explanation')
    if sorted(covered) != sorted(PARAMETERS): raise ValueError('groups must cover each selected parameter exactly once')
    exact_fields(row['validation'], {'question', 'expected_observation', 'risks'})
    for key in ('question', 'expected_observation'): bounded_text(row['validation'][key], key)
    risks = row['validation']['risks']
    if not isinstance(risks, list) or not 1 <= len(risks) <= 12: raise ValueError('disclose validation limitations')
    for risk in risks: bounded_text(risk, 'validation risk', 1500)
    return copy.deepcopy(row)


def requirements(workspace):
    req = load(workspace.file('source/task/requirements.json'))
    if req.get('parameter_contract') != workspace.authority.get('parameter_contract'):
        raise ValueError('task parameter authority differs')
    return req


def target_check(workspace, job):
    from .workspace_scene import check_job, retained_check
    from .workspace_progress import job_folder
    folder = job_folder(workspace, job)
    spec = load(folder/'spec.json')
    if spec.get('kind') != 'native' or spec.get('parameter_probe'):
        raise ValueError('baseline must be an original target job, not a diagnostic probe')
    check = workspace.owner/'scene_checks'/job
    if not (check/'scene_check.json').exists():
        result = check_job(workspace, requirements(workspace), job, check)
    else: result = retained_check(workspace, requirements(workspace), job)
    if result['requirements_digest'] != digest(requirements(workspace)):
        raise ValueError('baseline requirements changed')
    if result['status'] != 'TARGET_BINDING_VERIFIED':
        raise ValueError('baseline must complete original geometry, material, constraints and time checks')
    return result


def plan_probe(workspace, path):
    """Freeze the agent's hypothesis BEFORE launch; never write its driver."""
    from .native_workspace import observations
    from .diagnostic_adapters import adapter_for
    from .workspace_decisions import selected_choice
    row = proposal(workspace, path)
    from .workspace_proposal_contract import validate_document
    validate_document(workspace,'plan_parameter_probe',row)
    exact_fields(row, {'baseline_job', 'question', 'parameters', 'numerics', 'dt',
                       'coupling_reason', 'expected_observation', 'sources'})
    for name in ('question', 'coupling_reason', 'expected_observation'): bounded_text(row[name], name)
    validate_values(row['parameters'], complete=False)
    if not isinstance(row['sources'], list) or not 1 <= len(row['sources']) <= 12:
        raise ValueError('probe requires source evidence, not an arbitrary tuning sweep')
    for ref in row['sources']: source_reference(workspace, ref)
    adapter = adapter_for(workspace.authority.get('native'))
    if not hasattr(adapter, 'probe_contract'): raise ValueError('no controlled-probe readback for this adapter')
    req = requirements(workspace)
    target_check(workspace, row['baseline_job'])
    first = None
    for state, raw in observations(workspace, row['baseline_job']):
        current=adapter.probe_contract(state, raw)
        if first is None: first=current
        elif current['controls'] != first['controls']:
            raise ValueError('baseline algorithm controls change over time; this constant-control probe bridge cannot establish a matched comparison')
    if first is None: raise ValueError('baseline lacks initial state')
    choice = selected_choice(workspace)
    if not choice: raise ValueError('controlled parameter probes require a frozen selection')
    values = dict(choice['parameters']); values.update(row['parameters']); validate_values(values)
    if not isinstance(row['numerics'], dict) or set(row['numerics']) - set(first['numerical_bounds']):
        raise ValueError('unregistered numerical control; do not infer a universal solver tolerance')
    for name, value in row['numerics'].items():
        low, high = first['numerical_bounds'][name]
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError('numerical probe exceeds registered safety bounds')
    dt = req['dt'] if row['dt'] is None else row['dt']
    low, high = first['dt_bounds']
    if type(dt) not in (int, float) or not math.isfinite(dt) or not low <= dt <= high:
        raise ValueError('invalid probe dt')
    steps = round(req['duration']/dt)
    if not 1 <= steps <= workspace.authority['native']['limits']['max_steps'] or not math.isclose(steps*dt, req['duration'], rel_tol=1e-10, abs_tol=1e-12):
        raise ValueError('probe must cover the SAME physical duration with integral supported steps')
    differences = {k: dict(before=choice['parameters'][k], after=v) for k, v in row['parameters'].items() if choice['parameters'][k] != v}
    differences.update({'numerical.'+k: dict(before=first['controls'][k], after=v) for k, v in row['numerics'].items() if first['controls'][k] != v})
    if dt != req['dt']: differences['dt'] = dict(before=req['dt'], after=dt)
    if not differences: raise ValueError('probe declares no effective change')
    if any(load(p/'spec.json').get('parameter_probe') is None and p.name > row['baseline_job'] and load(p/'spec.json').get('kind') == 'native' for p in workspace.jobs()):
        raise ValueError('use latest original target, not an older successful attempt')
    folder = workspace.owner/'parameter_probes'; folder.mkdir(exist_ok=True)
    number = len(list(folder.glob('probe_*.json')))+1
    if number > 16: raise ValueError('controlled-probe plan grant exhausted')
    probe_id = 'probe_%04d' % number
    baseline = workspace.owner/'jobs'/row['baseline_job']
    result = dict(row, schema_version='parameter-probe-v1', probe_id=probe_id,
        requirements_digest=digest(req), choice_digest=digest(choice),
        baseline_spec_sha256=file_digest(baseline/'spec.json'),
        baseline_stream_sha256=file_digest(baseline/'native/stream_manifest.json'),
        actual_baseline=first, effective_parameters=values, effective_dt=dt, effective_steps=steps,
        declared_differences=differences, role='DIAGNOSTIC_ONLY_NEVER_TARGET',
        evidence_status='PLANNED_NOT_EXECUTED_NOT_PHYSICAL_ACCEPTANCE',
        hypothesis_status='AGENT_JUDGMENT_NOT_VERIFIED_FACT')
    immutable_json(folder/(probe_id+'.json'), result)
    dest = workspace.root/'evidence/parameter_probes'; dest.mkdir(exist_ok=True)
    immutable_json(dest/(probe_id+'.json'), result)
    return dict(probe=probe_id, changes=differences, steps=steps, dt=dt,
        instruction='Author your own diagnostic driver and call native_exec with this probe ID. Same assets, geometry, supports, load and physical duration required. Original target selection remains frozen.')


def probe_record(workspace, probe):
    from .workspace_decisions import selected_choice
    if not isinstance(probe, str) or not re.fullmatch(r'probe_[0-9]{4}', probe): raise ValueError('known probe ID required')
    result = load(workspace.owner/'parameter_probes'/(probe+'.json'))
    if result['probe_id'] != probe or result['requirements_digest'] != digest(requirements(workspace)) or result['choice_digest'] != digest(selected_choice(workspace)):
        raise ValueError('probe authority changed')
    baseline = workspace.owner/'jobs'/result['baseline_job']
    if file_digest(baseline/'spec.json') != result['baseline_spec_sha256'] or file_digest(baseline/'native/stream_manifest.json') != result['baseline_stream_sha256']:
        raise ValueError('probe baseline changed')
    return result


def probe_requirements(workspace, req, spec):
    """Registered checker bridge; diagnostic overrides NEVER mutate req."""
    from .workspace_decisions import MATERIAL, NATIVE
    record = spec.get('parameter_probe')
    if not record: return req
    if probe_record(workspace, record['probe_id']) != record: raise ValueError('job probe binding changed')
    result = copy.deepcopy(req)
    result['material'] = {k: record['effective_parameters'][k] for k in MATERIAL}
    result['native_parameters'] = {k: record['effective_parameters'][k] for k in NATIVE}
    result['dt'] = record['effective_dt']; result['steps'] = record['effective_steps']
    return result


def verify_probe_controls(workspace, spec, states):
    """Independent initial/control comparison, not candidate stdout."""
    from .diagnostic_adapters import adapter_for
    record = spec['parameter_probe']; adapter = adapter_for(workspace.authority['native'])
    baseline = record['actual_baseline']
    expected = dict(baseline['controls']); expected.update(record['numerics']); expected['h'] = record['effective_dt']
    baseline_assets = load(workspace.owner/'jobs'/record['baseline_job']/'spec.json')['native_assets']
    if sorted(v['sha256'] for v in spec['native_assets'].values()) != sorted(v['sha256'] for v in baseline_assets.values()):
        raise ValueError('probe changed original mesh assets')
    count = 0
    for state, raw in states:
        current = adapter.probe_contract(state, raw)
        if count == 0 and current['initial_identity'] != baseline['initial_identity']:
            raise ValueError('probe changed initial geometry, reference, velocity or supports')
        if current['controls'] != expected:
            import json
            differences={k:dict(expected=expected.get(k),observed=current['controls'].get(k))
                for k in set(expected)|set(current['controls']) if expected.get(k)!=current['controls'].get(k)}
            raise ValueError('probe has undeclared numerical/contact algorithm changes: '+json.dumps(differences,sort_keys=True))
        count += 1
    if count != record['effective_steps']+1: raise ValueError('probe coverage differs')


def review_probe(workspace, job):
    from .workspace_progress import job_folder
    from .workspace_scene import check_job
    folder = job_folder(workspace, job); spec = load(folder/'spec.json')
    if not spec.get('parameter_probe'): raise ValueError('job is not a registered parameter probe')
    report = workspace.owner/'scene_checks'/job
    if not (report/'scene_check.json').exists():
        result = check_job(workspace, requirements(workspace), job, report)
    else: result = load(report/'scene_check.json')
    from .native_stream_validation import verify
    # Recheck all sealed bytes on repeat reads, including negative check
    # records; do not reparse an already-validated full trajectory.
    verify(workspace,job)
    return result


def validation_status(workspace, target, check, probes):
    """Observed levels, not an agent-authored 'suitable=true' checkbox."""
    from .workspace_decisions import selected_choice
    if not workspace.authority.get('parameter_contract'): return None
    choice = selected_choice(workspace)
    relevant = [p for p in probes if p.get('baseline_job') == target]
    controlled = [p['job'] for p in relevant if p.get('status') == 'DIAGNOSTIC_BINDING_VERIFIED']
    diagnostic = check.get('diagnostic_status')
    if diagnostic == 'NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS': status='TARGET_SCREENED_NOT_CALIBRATED'
    elif diagnostic == 'REVIEW_REQUIRED':
        status='ANOMALY_WITH_CONTROLLED_COMPARISON' if controlled else 'ANOMALY_WITHOUT_CONTROLLED_COMPARISON'
    else: status='DIAGNOSTIC_EVIDENCE_INSUFFICIENT'
    return dict(status=status,
        applicability_recorded=bool(choice and choice.get('applicability')),
        target_job=target, controlled_probe_jobs=controlled,
        target_diagnostic_status=check.get('diagnostic_status'),
        limitations='Verified sources and controls do not prove the migration argument or establish force balance. Original target warnings remain authoritative.',
        scene_accepted=False, physics_certified=False)
