"""Publish a NEW profile revision with exact runtime metric identifiers.

No reader/source/binary or historical evidence is changed. Registration of the
new profile still verifies every existing source and native artifact.
"""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json


def prepare():
    source=ROOT/'clothbenchagent/repository_profiles/cipc_cpu_fresh_shell_20261105.json'
    profile=load(source)
    if profile['profile_version']!='1.0.0': raise ValueError('unexpected baseline profile')
    profile['profile_version']='1.1.0'
    names={name:('native.'+name if name.startswith('ipc_') else 'material.'+name)
           for name in profile['metrics'] if name!='initial_state'}
    profile['metrics']={names.get(k,k):v for k,v in profile['metrics'].items()}
    profile['repository']['limitations'].append('Version 1.1.0 corrects metric identifiers to the exact exported names; no new solver mode or native physics claim.')
    target=ROOT/'clothbenchagent/repository_profiles/cipc_cpu_fresh_shell_20261105_v1_1.json'
    immutable_json(target,profile)
    print(str(target))


if __name__=='__main__':prepare()
