import copy
import pytest
from clothbenchagent.cipc_body_targets import validate_sequence


def fixture():
    return {'schema':'world-prescribed-surface-sequence-v1','dt':.02,'steps':2,
        'objects':[{'object_id':'arm','vertex_count':3,'asset_sha256':'a'*64}],
        'frames':[{'step':i,'positions':{'arm':[[0,0,0],[1,i*.01,0],[0,0,1]]}} for i in range(3)]}


@pytest.mark.parametrize('fault',[None,'dt','missing_frame','retimed','identity','topology_count','nonfinite','duplicate'])
def test_body_sequence_requires_the_full_numeric_time_and_identity_grid(fault):
    seq=fixture()
    if fault=='dt': seq['dt']=.04
    if fault=='missing_frame': seq['frames'].pop()
    if fault=='retimed': seq['frames'][1]['step']=2
    if fault=='identity': seq['frames'][1]['positions']['body']=seq['frames'][1]['positions'].pop('arm')
    if fault=='topology_count': seq['frames'][1]['positions']['arm'].pop()
    if fault=='nonfinite': seq['frames'][1]['positions']['arm'][0][0]=float('nan')
    if fault=='duplicate': seq['objects'].append(copy.deepcopy(seq['objects'][0]))
    if fault:
        with pytest.raises(ValueError): validate_sequence(seq,2,.02)
    else: validate_sequence(seq,2,.02)
