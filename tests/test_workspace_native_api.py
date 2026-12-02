"""Pre-execution interface disclosure; synthetic unless explicitly marked."""
import pytest
from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import invoke
from tests.test_native_workspace import fake_port
from clothbenchagent.agent_workspace import create
from clothbenchagent.workspace_native_api import contract
from clothbenchagent.cipc_rpc_port import interface_contract
from clothbenchagent.workspace_briefing import prepare


def test_live_port_and_readonly_help_share_constructor_names_and_arguments(tmp_path,monkeypatch):
    cfg=dict(port='cipc-fresh-shell-rpc-v1',identity={},limits=dict(max_steps=3))
    monkeypatch.setattr('clothbenchagent.native_workspace.registration',lambda spec:cfg)
    monkeypatch.setattr('clothbenchagent.native_workspace.verify_registration',lambda spec:None)
    w=create(tmp_path/'w','Synthetic API contract',native=cfg,mainline=True)
    reply,row=invoke(w,'api',op='native_api')
    assert reply['success'] and not row['process_started'] and not row['scene_accepted']
    p,_=fake_port();live=p.describe()
    for key in ('factories','constructors','vectors','fields','methods','readable','status_response'):
        assert row['api'][key]==live[key]
    assert row['api']['constructors']['Drivers.FEMDiscreteShellBase']['required_arguments']==['double',3]
    assert prepare(w)['native_interface']==row and not w.jobs()
    for op in ('exec','native_exec'):
        _,help_row=invoke(w,'help-'+op,op='tool_help',operation=op)
        assert help_row['execution_paths']==row['execution_paths']
        assert help_row['execution_paths']['cwd']=='/work'


@pytest.mark.parametrize('name,args,message',[
    ('FEMDiscreteShellBase',['double',3],'expected Drivers.FEMDiscreteShellBase'),
    ('Drivers.FEMDiscreteShellBase',[],'explicit positional arguments'),
])
def test_constructor_errors_identify_the_actual_contract_without_entering_native(name,args,message):
    p,calls=fake_port();p.sim=None;entries=p.native_entries
    with pytest.raises(ValueError,match=message):p.request(dict(id=2,op='create',name=name,args=args))
    assert p.sim is None and p.native_entries==entries and not calls


def test_unregistered_interface_is_explicitly_unavailable(tmp_path):
    w=create(tmp_path/'w','No native port')
    assert contract(w)['status']=='UNAVAILABLE' and not w.jobs()


def test_each_port_discloses_its_actual_status_without_making_up_common_fields():
    from tests.test_workspace_garments import fake
    shell,_=fake_port();garment,calls=fake()
    for port in (shell,garment):
        port.sim.t=0.
        definition=port.describe()['status_response'];value=port.status()
        assert set(value)==set(definition['required'])
        assert value['steps']==0 and not value['scene_accepted']
    assert 'inventory_available' in shell.describe()['status_response']['required']
    assert 'inventory_available' not in garment.describe()['status_response']['required']
    assert 'fixed_vertices' not in garment.describe()['status_response']['required']
    garment.last={'garment_metrics':{'seam_max_m':.001}}
    value=garment.status();definition=garment.describe()['status_response']
    assert set(value)==set(definition['required'])|{'metrics'} and 'metrics' in definition['optional']
    assert value['metrics']['seam_max_m']==.001 and garment.steps==0 and not calls
