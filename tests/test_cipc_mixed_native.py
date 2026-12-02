"""Opt-in audits of an explicitly selected real retained candidate probe.

Tampered copies below are negative checker tests, never reported simulations.
"""
import copy
import os
from pathlib import Path
import pytest

ROOT=os.environ.get('CBA_MIXED_PROBE_ROOT')
pytestmark=pytest.mark.skipif(not ROOT,reason='explicit retained real mixed probe required')


@pytest.fixture
def probe():
    from clothbenchagent.adapter_reference_validation import archived_probe
    return archived_probe(ROOT,os.environ.get('CBA_MIXED_PROBE_JOB','job_0003'))


def test_retained_actual_arrays_and_complete_volume_exports(probe):
    from clothbenchagent.cipc_mixed_audit import inspect_probe
    result=inspect_probe(probe)
    assert result['states']==len(probe['steps'])+1
    assert result['maximum_fixed_drift_m']==0
    assert result['contact_steps']>0
    assert result['consumed_input_witness'] is False
    assert result['native_contact_pairs'] is None


@pytest.mark.parametrize('field', ['volume_rest','volume_material','tetrahedra','body_force','mass_matrix'])
def test_tampered_real_volume_initialization_is_rejected(probe,field):
    from clothbenchagent.cipc_mixed_audit import meshes
    from clothbenchagent.cipc_mixed_observation import StreamInspector
    from clothbenchagent.contracts.strict_io import load
    row=probe['rows'][0];data=load(Path(probe['snapshot_root'])/row['observations']['native_state']['retained_path'])
    altered=copy.deepcopy(data);native=altered['after']
    if field=='volume_rest':native[field][0][1][0]+=.25
    elif field=='volume_material':native[field][0][1]*=2
    elif field=='tetrahedra':native[field][0][1][0]=0
    elif field=='body_force':native[field][-2]*=2
    else:native[field][-1][-1]*=2
    with pytest.raises(ValueError):
        StreamInspector(probe['task'],meshes(probe),probe['steps']).consume(altered,0)
