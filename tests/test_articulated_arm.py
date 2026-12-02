import math
import numpy as np
from clothbenchagent.articulated_arm import tube,bend
from clothbenchagent.asset_formats import inspect_mesh


def test_arm_is_closed_and_sleeve_has_two_open_cuffs():
    for closed in (False,True):
        p,f=tube(.65,.065,40,48,closed)
        stats=inspect_mesh({'vertices':p,'faces':f,'tets':[]},'rigid_surface' if closed else 'shell')
        assert stats['components']==1 and stats['boundary_edges']==(0 if closed else 96)
        mesh=np.array(p); faces=np.array(f)
        # Signed enclosed volume only meaningful for closed arm.
        if closed: assert np.sum(np.cross(mesh[faces[:,0]],mesh[faces[:,1]])*mesh[faces[:,2]])/6>0


def test_elbow_sequence_is_not_a_rigid_pose():
    p,f=tube(.65,.065,40,48,True); q=bend(p,.325,.20,math.pi/3)
    assert bend(p,.325,.20,0)==p
    assert q[:48]==p[:48]  # upper arm end is truly fixed in material space
    assert not np.allclose(q[-50:-2],p[-50:-2])
    # A rigid pose preserves every pair distance; this cross-joint pair does not.
    before=np.linalg.norm(np.array(p[0])-p[40*48]); after=np.linalg.norm(np.array(q[0])-q[40*48])
    assert abs(before-after)>.01
    inspect_mesh({'vertices':q,'faces':f,'tets':[]},'rigid_surface')
