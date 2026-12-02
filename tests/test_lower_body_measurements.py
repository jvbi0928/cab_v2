import numpy as np
import pytest
from clothbenchagent import lower_body_measurements as module


def loops_at_level(vertices,faces,axis,level):
    if level>=.75:return [np.array([[-.2,level,0],[0,level,.1],[.2,level,0],[0,level,-.1]])]
    return [np.array([[x-.03,level,0],[x,level,.04],[x+.03,level,0],[x,level,-.04]]) for x in (-.1,.1)]


def test_registered_bracket_measurement_and_provenance(monkeypatch):
    monkeypatch.setattr(module,'plane_loops',loops_at_level)
    result=module.lower_body_sections([],[],.8,(.7,.78))
    lo,hi=result['crotch_transition_interval_m']
    assert lo<.75<=hi and hi-lo<=.0001
    assert result['leg_circ_cm']==pytest.approx(20)
    assert result['crotch_hip_diff_cm']==pytest.approx(5,abs=.01)
    assert 'not anatomical ground truth' in result['scope']


def test_small_central_extra_section_does_not_falsify_leg_connectivity(monkeypatch):
    def query(v,f,axis,y):
        result=loops_at_level(v,f,axis,y)
        if .745<y<.75:
            result.append(np.array([[-.001,y,0],[0,y,.001],[.001,y,0],[0,y,-.001]]))
        return result
    monkeypatch.setattr(module,'plane_loops',query)
    result=module.lower_body_sections([],[],.8,(.7,.78))
    assert any(row['loops']==3 and not row['legs_connected'] for row in result['observations'])
    assert result['crotch_hip_diff_cm']==pytest.approx(5,abs=.01)


@pytest.mark.parametrize('mode',['one','three','wrong_side','nonmonotonic'])
def test_ambiguous_sections_are_not_silently_measured(monkeypatch,mode):
    def query(v,f,axis,y):
        q=loops_at_level(v,f,axis,y)
        if mode=='one':return q[:1]
        if mode=='three':return q*3
        if mode=='wrong_side':return [x+[1,0,0] for x in q]
        return loops_at_level(v,f,axis,.76 if .71<y<.73 else y)
    monkeypatch.setattr(module,'plane_loops',query)
    with pytest.raises(ValueError):module.lower_body_sections([],[],.8,(.7,.78))
