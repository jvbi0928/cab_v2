import json
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tools.native_observation_summary import last_complete_record,scalar_summary


def record():
    return {'time':.2,'native_snapshot':{'nodes':[{'position':[1,2,3]}]*100,
        'triangles':[[0,1,2,3]]*10,'tetrahedra':[],'constraints':[[0,1,2,3,4]],
        'step':{'sequence':10,'h':.02,'residual':.0001,'tolerance':.001,'iterations':3,
                'converged':True,'stencils':[[1,2,3,4]]*1000}}}


def test_summary_never_embeds_geometry():
    result=scalar_summary(record()); text=json.dumps(result)
    assert result['contact_stencil_count']==1000 and result['node_count']==100
    assert len(text)<2048 and 'position' not in text and 'stencils' not in result
    assert all(type(value) in (str,int,float,bool) for value in result.values())


def test_incomplete_tail_is_not_reported_as_a_complete_sample(tmp_path):
    path=tmp_path/'native.jsonl'; initial=record()
    path.write_text(json.dumps(initial)+'\n'+json.dumps(dict(initial,time=.4))+'\n'+ '{"unfinished":')
    assert scalar_summary(last_complete_record(path))['time_s']==.4


def test_over_budget_record_rejected_without_dumping_it(tmp_path):
    path=tmp_path/'native.jsonl'; path.write_text(json.dumps(record())+'\n')
    with pytest.raises(ValueError): last_complete_record(path,64)


@pytest.mark.parametrize('value',[{'nested_geometry':[[1,2,3]]*1000},[1,2,3],float('inf'),float('nan')])
def test_nested_or_nonfinite_scalar_field_rejected(value):
    data=record(); data['native_snapshot']['step']['sequence']=value
    with pytest.raises(ValueError): scalar_summary(data)
