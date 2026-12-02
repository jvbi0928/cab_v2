"""Explicit owner permission to exercise an unregistered adapter end-to-end.

Uses the SAME target services and independent checks as qualified targets.
This permission does not turn a failed reference comparison into a pass, grant
reusable registration, or hide adaptation limits. Models cannot issue it.
"""
from pathlib import Path
from .contracts import strict_io
from .contracts.scene_package import digest,file_digest

SCHEMA='owner-adapter-validation-selection-v1'


def selected(value):return value.get('schema_version')==SCHEMA


def verify(selection,request=None,environment=None):
    from .adapter_reference_validation import archived_probe
    from .repository_environment import verify as verify_environment
    strict_io.exact_fields(selection,{'schema_version','workspace','job','accounting_parent',
        'bundle_digest','environment_identity','request_sha256','evidence','deferred_findings','reason'})
    if not selected(selection):raise ValueError('explicit owner validation selection required')
    for name in ('reason',):
        if not isinstance(selection[name],str) or not 1<=len(selection[name])<=3000:raise ValueError('bounded owner reason required')
    if not isinstance(selection['deferred_findings'],list) or not selection['deferred_findings'] or any(
            not isinstance(v,str) or not 1<=len(v)<=3000 for v in selection['deferred_findings']):
        raise ValueError('unregistered validation must disclose its unresolved qualification limits')
    if request is not None:
        import hashlib
        if hashlib.sha256(request.encode()).hexdigest()!=selection['request_sha256']:
            raise ValueError('validation permission belongs to a different original NL request')
    probe=archived_probe(selection['workspace'],selection['job'])
    if digest(probe['manifest'])!=selection['bundle_digest'] or probe['environment']['identity']!=selection['environment_identity']:
        raise ValueError('validation permission adapter/environment identity changed')
    verify_environment(probe['environment'])
    if environment is not None and environment['identity']!=selection['environment_identity']:
        raise ValueError('validation target environment differs from source-bound candidate')
    if not isinstance(selection['evidence'],dict) or not selection['evidence']:raise ValueError('owner-check evidence bindings required')
    checked=False
    for name,sha in selection['evidence'].items():
        path=Path(name)
        if not path.is_absolute() or path.is_symlink() or file_digest(path)!=sha:raise ValueError('validation evidence changed')
        row=strict_io.load(path)
        if (row.get('schema_version')=='adapter-boundary-audit-v1' and row.get('probe_identity')==probe['identity']
                and row.get('bundle_digest')==selection['bundle_digest'] and row.get('status')=='BOUNDARY_CHECKS_PASSED'):
            checked=True
    if not checked:raise ValueError('no independent array-check record for this exact candidate probe')
    return dict(status='OWNER_AUTHORIZED_UNREGISTERED_VALIDATION',bundle_digest=selection['bundle_digest'],
        environment_identity=selection['environment_identity'],deferred_findings=selection['deferred_findings'],
        evidence=selection['evidence'],adapter_registered=False,qualification_passed=False,
        scope='One request-bound end-to-end validation; all target checks and repair/resource controls remain enabled.')
