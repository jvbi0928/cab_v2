"""Bind an owner-authorized unregistered adapter trial to one original request.

Independent retained-probe array checks, not model self-certification. Does not
run a target, change qualification, relax numerical comparisons or edit inputs.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--workspace',type=Path,required=True)
    p.add_argument('--job',required=True)
    p.add_argument('--accounting-parent',type=Path,required=True)
    p.add_argument('--request',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--reason',required=True)
    p.add_argument('--deferred-finding',action='append',required=True)
    p.add_argument('--evidence',type=Path,action='append',default=[])
    a=p.parse_args()
    from clothbenchagent.adapter_reference_validation import archived_probe
    from clothbenchagent.repository_validation_trial import SCHEMA,verify
    probe=archived_probe(a.workspace,a.job)
    formats=list(probe['manifest']['execution'].get('observations',{}).values())
    if formats==['cipc-passive-readback-v1']:
        from clothbenchagent.cipc_mixed_audit import inspect_probe
    elif formats==['cipc-sewn-passive-readback-v1']:
        from clothbenchagent.cipc_sewn_audit import inspect_probe
    else:
        raise ValueError('no independent boundary-check dispatcher for this observation format')
    audit=inspect_probe(probe)
    if audit['status']!='CHECKED_CALL_BOUNDARY_SAMPLES' or audit['states']<3:
        raise ValueError('initial and at least two returned steps must pass independent checks')
    if a.output.exists():raise ValueError('fresh validation authority directory required')
    a.output.mkdir(parents=True)
    report=a.output/'boundary_audit.json'
    immutable_json(report,dict(schema_version='adapter-boundary-audit-v1',status='BOUNDARY_CHECKS_PASSED',
        probe_identity=probe['identity'],bundle_digest=digest(probe['manifest']),audit=audit,
        adapter_registered=False,qualification_passed=False,
        scope='Retained probe call boundaries only. Independent reference qualification remains unresolved.'))
    evidence={str(path.resolve()):file_digest(path) for path in [report]+a.evidence}
    selection=dict(schema_version=SCHEMA,workspace=str(a.workspace.resolve()),job=a.job,
        accounting_parent=str(a.accounting_parent.resolve()),bundle_digest=digest(probe['manifest']),
        environment_identity=probe['environment']['identity'],request_sha256=hashlib.sha256(a.request.read_text().encode()).hexdigest(),
        evidence=evidence,deferred_findings=a.deferred_finding,reason=a.reason)
    verified=verify(selection,a.request.read_text())
    immutable_json(a.output/'selection.json',selection)
    print(json.dumps(dict(verified,selection=str((a.output/'selection.json').resolve())),ensure_ascii=False),flush=True)


if __name__=='__main__':main()
