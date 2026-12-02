"""Opt-in checks of retained REAL native installation controls, not a new run.

The fixture directory is explicit; absent installation evidence is skipped,
never replaced by synthetic data or counted as a physics pass.
"""
import json
import os
from pathlib import Path
import numpy as np
import pytest

CONTROL=os.environ.get('CBA_PASSIVE_CONTROL_ROOT')
pytestmark=pytest.mark.skipif(not CONTROL,reason='explicit retained native controls required')


@pytest.mark.parametrize('case',['free','fixed_contact','dynamic_contact'])
def test_native_readback_mass_force_and_volume_reference(case):
    folder=Path(CONTROL)/case/'read/readback'
    data=json.loads((folder/'0000.json').read_text())
    x=np.array([r[1] for r in data['positions']])
    mass=np.array([r[3] for r in data['nodes']])
    force=np.array(data['body_force']).reshape(-1,3)
    assert np.max(np.abs(force-mass[:,None]*[0.,-9.81,0.]))<1e-12
    lumped=np.zeros(len(x))
    for tet,rest,material in zip(data['tetrahedra'],data['volume_rest'],data['volume_material']):
        ids=tet[1];p=x[ids];basis=(p[1:]-p[0]).T;volume=np.linalg.det(basis)/6
        assert volume>0 and abs(volume-material[1])<1e-14
        assert np.max(np.abs(np.linalg.inv(basis)-np.array(rest[1]).reshape(3,3)))<1e-10
        lumped[ids]+=volume/4
        _,_,lam,mu=material
        assert abs(mu*(3*lam+2*mu)/(lam+mu)-1e6)<1e-6
        assert abs(lam/(2*(lam+mu))-.3)<1e-12
    mask=lumped>0
    if case!='free':
        assert mask.sum()==125
        assert np.max(np.abs(mass[mask]/lumped[mask]-1000.))<1e-8


@pytest.mark.parametrize('case',['free','fixed_contact','dynamic_contact'])
def test_native_retained_velocity_matches_each_actual_step(case):
    from clothbenchagent.cipc_passive_readback import normalize,native_counters
    root=Path(CONTROL);plan=json.loads((root/'plan.json').read_text());cfg=plan['cases'][case]
    folder=root/case/'read';states=[]
    for path in sorted((folder/'readback').glob('*.json')):
        states.append(normalize(json.loads(path.read_text())))
    assert len(states)==cfg['steps']+1
    for i,(before,after) in enumerate(zip(states,states[1:]),1):
        assert abs(after['driver_time_s']-cfg['dt']*i)<1e-12
        velocity=np.array(after['velocities'])
        difference=(np.array(after['positions'])-np.array(before['positions']))/cfg['dt']
        assert np.max(np.abs(velocity-difference))<1e-11
        for constraint in after['constraints']:
            assert after['positions'][constraint['vertex']]==constraint['target']
    counts=native_counters((folder/'output/parity/counter.txt').read_text(),cfg['collision'],cfg['steps'])
    assert counts['iterations']==states[-1]['driver_iterations']
    if cfg['solid']:assert any(s['contact_stencil_count'] for s in counts['steps'])
