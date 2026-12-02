"""Negative guard tests; real volume dynamics remain separate evidence."""
import pytest
from clothbenchagent import cipc_scene_driver


@pytest.mark.parametrize('stage,kwargs',[('formal',{'development_unprojected_rayleigh':True}),
    ('formal',{'development_output_bytes':1024**3}),('material_study',{'development_output_bytes':5*1024**3}),
    ('material_study',{'development_output_bytes':True}),('material_study',{'development_unprojected_rayleigh':1})])
def test_existing_volume_stage_budgets_are_not_silently_expanded(monkeypatch,stage,kwargs):
    monkeypatch.setattr(cipc_scene_driver,'validate_config',lambda config:None)
    monkeypatch.setenv('CBA_RUN_ID','synthetic-guard'); monkeypatch.setenv('CBA_STAGE',stage)
    with pytest.raises(ValueError,match='separate owner development'):
        cipc_scene_driver.run({},'/unopened','/unopened','/unopened',1,**kwargs)
