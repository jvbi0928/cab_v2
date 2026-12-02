"""Build additive upstream observations separately; no automatic admission."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_upstream_observer import prepare
from clothbenchagent.cipc_solver_policy import verify_installation
from clothbenchagent.contracts.scene_package import immutable_json, file_digest

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args()
    base=verify_installation()
    root=a.output.absolute()
    if root!=root.resolve() or root.exists():raise ValueError('fresh canonical build directory required')
    root.mkdir()
    manifest=json.loads((Path(base['build'])/'build_manifest.json').read_text())
    overlay=prepare(base['repository'],root/'overlay')
    immutable_json(root/'preparation.json',dict(base=base,overlay=overlay,
        generator_sha256=file_digest(ROOT/'clothbenchagent/cipc_upstream_observer.py'),
        numerical_changes=False,admitted=False))
    return subprocess.call([base['python'],'-B',str(ROOT/'tools/build_cipc_observer.py'),
        '--repository',base['repository'],'--dependency-build',manifest['dependency_build'],
        '--output',str(root/'build'),'--include-overlay',str(root/'overlay'),
        '--mkl-library-directory','/opt/intel/oneapi/mkl/2025.3/lib',
        '--memory-mib','10240','--timeout-seconds','1200'])

if __name__=='__main__':sys.exit(main())
