from .test_scene_package_pipeline import tmp_path
from clothbenchagent.contracts.scene_package import immutable_json
from tools.report_msc_completion import classify_dispatch


def test_started_without_receipt_is_neither_not_started_nor_assumed_alive(tmp_path):
    immutable_json(tmp_path/'dispatch/started/launch.json',{'controller_pid':12345})
    original={'trials':[{'id':name,'kind':'fresh','skill':'on','status':'NOT_RUN'} for name in ('started','new')],
        'summary':{'fresh_on':{'planned':2,'successful':0,'not_run':2}}}
    result=classify_dispatch(tmp_path,original)
    assert result['trials'][0]['status']=='STARTED_UNRESOLVED'
    assert result['trials'][1]['status']=='NOT_RUN'
    assert result['summary']['fresh_on']['started_unresolved']==1
    assert result['summary']['fresh_on']['not_started']==1
    assert original['trials'][0]['status']=='NOT_RUN'
