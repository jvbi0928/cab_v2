"""Read-only retrospective diagnostics; never resume or relabel an old trial.

An old workspace intentionally cannot execute against changed framework code.
This separate owner tool checks its archived implementation and original input /
stream identities, then writes a NEW report outside that workspace. It is not a
new model experiment, new simulation, or evidence of autonomous repair.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clothbenchagent.agent_workspace import Workspace, inventory
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.diagnostic_adapters import adapter_for
from clothbenchagent.native_workspace import observations
from clothbenchagent.workspace_diagnostics import summarize


class ArchivedReadOnlyWorkspace(Workspace):
    def verify(self):
        if load(self.owner/'authority.json') != self.authority:
            raise ValueError('archive authority changed')
        expected = self.authority['implementation']
        with zipfile.ZipFile(str(self.owner/'frozen_implementation.zip')) as archive:
            if len(archive.namelist()) != len(expected) or set(archive.namelist()) != set(expected):
                raise ValueError('archived implementation inventory mismatch')
            for name, sha in expected.items():
                if hashlib.sha256(archive.read(name)).hexdigest() != sha:
                    raise ValueError('archived implementation hash mismatch: '+name)
        actual = inventory(self.root/'source', dict(self.limits, max_file_bytes=2*1024**2,
            max_work_bytes=64*1024**2, max_work_files=4096))
        if {k:v['sha256'] for k,v in actual.items()} != {k:v['sha256'] for k,v in self.authority['source_inventory'].items()}:
            raise ValueError('archived source snapshot changed')


def replay(root, job, output):
    implementation={str(p.relative_to(ROOT)):file_digest(p) for p in sorted((ROOT/'clothbenchagent').rglob('*.py'))}
    tool_sha=file_digest(__file__)
    workspace = ArchivedReadOnlyWorkspace(root)
    output = Path(output)
    if output.exists() or output != output.resolve() or not output.parent.is_dir() or workspace.root in output.parents:
        raise ValueError('fresh canonical output outside original workspace required')
    rows = observations(workspace, job)
    adapter = adapter_for(workspace.authority.get('native'))
    output.mkdir()
    summary = summarize(rows, output, job, adapter)
    if any(file_digest(ROOT/name)!=sha for name,sha in implementation.items()) or file_digest(__file__)!=tool_sha:
        raise ValueError('analysis implementation changed during replay; incomplete report retained')
    # Keep experiment identity distinct from retrospective checker identity.
    original = workspace.owner/'jobs'/job/'native/stream_manifest.json'
    report = dict(mode='RETROSPECTIVE_DIAGNOSTICS_NOT_NEW_SIMULATION', original_workspace=str(workspace.root), job=job,
        original_authority_sha256=file_digest(workspace.owner/'authority.json'),
        original_stream_manifest_sha256=file_digest(original),
        original_frozen_implementation_sha256=file_digest(workspace.owner/'frozen_implementation.zip'),
        analysis_implementation=implementation,
        replay_tool_sha256=tool_sha, new_model_calls=0, new_simulation_steps=0,
        external_candidate_edits=0, scene_accepted=False, physics_certified=False,
        result=dict(status=summary['status'], states=summary['states'], flags=summary['flags'], coverage=summary['coverage']),
        files={p.name:dict(bytes=p.stat().st_size,sha256=file_digest(p)) for p in sorted(output.iterdir())})
    immutable_json(output/'replay_manifest.json', report)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--job', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    result = replay(args.workspace, args.job, args.output)
    print(json.dumps(dict(mode=result['mode'], **result['result']), ensure_ascii=False))
