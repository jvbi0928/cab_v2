"""Bounded, valid feedback with an immutable link to the complete owner report."""
import json
import shutil
import tempfile
from pathlib import Path

from .contracts.scene_package import file_digest, immutable_json
from .contracts.strict_io import load


def check_feedback(workspace, job):
    from .workspace_progress import job_folder
    job_folder(workspace, job)
    workspace.verify()
    source = workspace.owner / 'scene_checks' / job / 'scene_check.json'
    report = load(source, max_bytes=16 * 1024**2)
    if report.get('job') != job:
        raise ValueError('check report job identity mismatch')
    sha = file_digest(source)
    dest = workspace.root / 'evidence' / ('check_' + job)
    if not dest.exists():
        temp = Path(tempfile.mkdtemp(prefix='check_export_', dir=str(workspace.owner)))
        shutil.copyfile(str(source), str(temp / 'scene_check.json'))
        if file_digest(temp / 'scene_check.json') != sha:
            raise ValueError('check report changed during export')
        immutable_json(temp / 'identity.json', dict(source_sha256=sha, job=job))
        temp.rename(dest)
    if (load(dest / 'identity.json') != dict(source_sha256=sha, job=job) or
            file_digest(dest / 'scene_check.json') != sha):
        raise ValueError('existing check evidence changed; refusing overwrite')
    result = dict(job=job, report='evidence/' + dest.name + '/scene_check.json',
                  report_sha256=sha, scene_accepted=False, physics_certified=False)
    for key in ('status', 'diagnostic_status', 'requirements_digest', 'states',
                'available_native_states', 'expected_states', 'stream_fully_evaluated',
                'duration', 'final_time'):
        if key in report:
            value = report[key]
            if isinstance(value, (str, int, float, bool)) or value is None:
                result[key] = value[:512] if isinstance(value, str) else value
    for name in ('issues', 'missing_evidence', 'flags'):
        items = report.get(name, [])
        if not isinstance(items, list):
            items = [items]
        result[{'issues': 'issue_count', 'flags': 'flag_count'}.get(name, name + '_count')] = len(items)
        examples = []
        for item in items[:5]:
            if isinstance(item, dict):
                small = {k: v for k, v in item.items() if k in
                         ('step', 'previous_step', 'sequence', 'kind', 'code', 'error', 'message', 'object_id', 'metric')}
                small = {k: (v[:320] if isinstance(v, str) else v)
                         for k, v in small.items() if isinstance(v, (str, int, float, bool)) or v is None}
            else:
                small = str(item)[:320]
            examples.append(small)
        result[name + '_examples'] = examples
    activity=report.get('solver_activity')
    if isinstance(activity,dict):
        result['solver_activity']={k:activity[k] for k in ('status','states','completed_integrations_observed',
            'states_without_counter','steps_reporting_zero_nonlinear_iterations','last_native_integrator_calls',
            'live_inner_iteration_heartbeat','physics_certified') if k in activity and
            (type(activity[k]) in (int,bool) or activity[k] is None or isinstance(activity[k],str) and len(activity[k])<=128)}
    result['summary_scope'] = 'Bounded examples, not the full report; missing fields are not inferred passes.'
    from .workspace_continuity import summary
    result['execution_concerns']=summary(workspace,job)
    if report.get('status')=='TARGET_BINDING_VERIFIED':
        result['handoff_next_action'] = ('Use the retained report and diagnostics for a factual handoff, then finish your response. '
            'In the natural-language scene runner, full HTML/MP4 rendering starts AFTER that handoff. '
            'Do not poll the completed native job for future playback paths; owner delivery remains a separate obligation. '
            'Disclose diagnostic warnings, unavailable observations and retained concerns; a warning alone does not require simulation replay. '
            'New evidence of a real unresolved requirement must still be reported, not hidden.')
    if len(json.dumps(result, ensure_ascii=False).encode('utf-8')) > 12000:
        for key in ('issues_examples', 'missing_evidence_examples', 'flags_examples'):
            result[key] = []
    return result
