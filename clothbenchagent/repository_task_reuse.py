"""Explicit changed-task trial scope for an unchanged qualified adapter.

Adapter provenance and accounting predecessor are distinct. The original
integration's balance cannot be branched. Prior target output is owner evidence
only, never source material made available to the new task's Agent.
"""
from pathlib import Path
from .contracts import strict_io
from .contracts.scene_package import digest,file_digest,immutable_json

BASE_FIELDS={'registry','profile_id','version','roots','activity_id','workspace','job'}


def selection(value):
    strict_io.exact_fields(value,BASE_FIELDS,{'task_scope'})
    return {k:value[k] for k in BASE_FIELDS}


def _base(value):
    from .contracts.repository_profile import load_registered_repository_profile
    from .adapter_reference_validation import archived_probe
    base=selection(value)
    profile=load_registered_repository_profile(base['registry'],base['profile_id'],base['version'],base['roots'])
    probe=archived_probe(base['workspace'],base['job']);q=profile.get('adapter_qualification') or {}
    if (q.get('bundle_digest')!=digest(probe['manifest']) or
            q.get('environment_identity')!=probe['environment']['identity'] or not q.get('trial') or
            q['trial']['activity_id']!=base['activity_id']):
        raise ValueError('reused adapter qualification/probe/activity differs')
    return base,profile,probe


def publish(base_selection,previous_review,request,output,repeat_validation=False):
    """Owner-selected next NL, no model calls or automatic widening of scope."""
    from .repository_target_review import verify as verify_review
    from .workspace_archive import ArchivedReadOnlyWorkspace
    from tools.deliver_natural_scene import verify_playback
    if type(repeat_validation) is not bool:raise ValueError('explicit repeat-validation flag required')
    if not isinstance(request,str) or not request.strip() or len(request)>10000:
        raise ValueError('bounded changed-task natural language required')
    base,p,probe=_base(base_selection);review=Path(previous_review).resolve();r=verify_review(review)
    if r['status']!='RETAINED_TARGET_CHECKED' or r['diagnostic_status']!='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS':
        raise ValueError('previous target needs reviewed binding with no outstanding screened anomaly')
    playback=verify_playback(review/'delivery')
    if playback['source']['run_id']!=r['job'] or str(review/'result.json') not in playback['source']['bindings']:
        raise ValueError('prior review delivery is not bound to this target')
    parent=ArchivedReadOnlyWorkspace(Path(r['original_root'])/'workspace');parent.verify()
    a=parent.authority.get('adapter_target') or {}
    if (selection(a['selection'])!=base or a['bundle_digest']!=r['bundle_digest'] or
            a['bundle_digest']!=digest(probe['manifest']) or a['environment_identity']!=probe['environment']['identity']):
        raise ValueError('prior target cannot authorize another adapter/runtime or lineage')
    if repeat_validation!=(request==a['original_request']):
        raise ValueError('repeat validation requires the same NL; changed-task trial needs different original natural language')
    out=Path(output).absolute()
    if out.exists() or out!=out.resolve() or not out.parent.is_dir() or parent.root in out.parents:
        raise ValueError('fresh canonical owner scope directory outside parent workspace required')
    scope=dict(schema_version='repository-changed-task-scope-v1',base_selection=base,
        parent_workspace=str(parent.root),previous_review=str(review),previous_review_sha256=file_digest(review/'result.json'),
        previous_delivery_manifest_sha256=file_digest(review/'delivery/manifest.json'),
        previous_authority_sha256=file_digest(parent.owner/'authority.json'),
        bundle_digest=a['bundle_digest'],environment_identity=a['environment_identity'],
        capabilities=a['coverage']['capabilities'],request=request,
        scene_accepted=False,adapter_registered=False,
        scope='One changed-task trial using the exact adapter. Previous target was owner-reviewed, not relabelled autonomous success. Fresh assets and independent requirements/checks remain mandatory.')
    if repeat_validation:
        scope.update(validation_kind='repeated_task',scope='Explicit fresh repetition of the same NL after framework maintenance. '
            'Reuse only the exact adapter and valid repository knowledge, not prior target assets/choices. '
            'Previous failures and cumulative costs remain; not changed-task evidence or reusable certification.')
    out.mkdir();immutable_json(out/'scope.json',scope)
    selected=dict(base,task_scope=dict(path=str(out/'scope.json'),sha256=file_digest(out/'scope.json')))
    immutable_json(out/'selection.json',selected)
    return selected


def verify(value,request,required_capabilities=None):
    from .repository_target_review import verify as verify_review
    from .workspace_archive import ArchivedReadOnlyWorkspace
    from tools.deliver_natural_scene import verify_playback
    base,p,probe=_base(value);ref=value.get('task_scope')
    if ref is None:raise ValueError('explicit changed-task scope required')
    strict_io.exact_fields(ref,{'path','sha256'});path=Path(ref['path'])
    if path.is_symlink() or file_digest(path)!=ref['sha256']:raise ValueError('changed-task scope changed')
    s=strict_io.load(path)
    strict_io.exact_fields(s,{'schema_version','base_selection','parent_workspace','previous_review','previous_review_sha256',
        'previous_delivery_manifest_sha256','previous_authority_sha256','bundle_digest','environment_identity','capabilities',
        'request','scene_accepted','adapter_registered','scope'},{'validation_kind'})
    mode=s.get('validation_kind','changed_task')
    if mode not in ('changed_task','repeated_task'):raise ValueError('unknown reuse validation kind')
    if (s['schema_version']!='repository-changed-task-scope-v1' or s['base_selection']!=base or
            s['request']!=request or s['bundle_digest']!=digest(probe['manifest']) or
            s['environment_identity']!=probe['environment']['identity'] or
            s['scene_accepted'] is not False or s['adapter_registered'] is not False):
        raise ValueError('changed-task request/adapter/environment scope differs')
    parent=ArchivedReadOnlyWorkspace(Path(s['parent_workspace']));parent.verify();a=parent.authority['adapter_target']
    if (file_digest(parent.owner/'authority.json')!=s['previous_authority_sha256'] or selection(a['selection'])!=base or
            s['capabilities']!=a['coverage']['capabilities'] or
            (mode=='repeated_task')!=(request==a['original_request'])):
        raise ValueError('changed-task parent/coverage differs')
    rpath=Path(s['previous_review']);r=verify_review(rpath);view=verify_playback(rpath/'delivery')
    if (r['status']!='RETAINED_TARGET_CHECKED' or r['diagnostic_status']!='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS' or
            r['original_root']!=str(parent.root.parent) or r['bundle_digest']!=s['bundle_digest'] or
            view['source']['run_id']!=r['job'] or str(rpath/'result.json') not in view['source']['bindings'] or
            file_digest(rpath/'result.json')!=s['previous_review_sha256'] or
            file_digest(rpath/'delivery/manifest.json')!=s['previous_delivery_manifest_sha256']):
        raise ValueError('changed-task prior review/delivery differs')
    admitted={c for c,state in p['adapter_qualification']['capability_states'].items() if state!='DRAFT'}
    if not set(s['capabilities'])<=admitted:raise ValueError('changed-task scope exceeds base capability validation')
    if required_capabilities is not None and (not required_capabilities or not set(required_capabilities)<=set(s['capabilities'])):
        raise ValueError('new task needs capabilities outside prior checked scope; return to adaptation')
    return dict(s,scope_sha256=file_digest(path),state='CHANGED_TASK_TRIAL_ADMITTED_NOT_REUSABLE_CERTIFICATION')
