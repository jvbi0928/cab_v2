"""Review packets preserve executed semantics without fabricating approval."""
import os
from pathlib import Path
import pytest
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import file_digest, validate_scene_package
from tools.prepare_msc_protocol_packet import prepare
from tests.test_scene_package_pipeline import tmp_path


@pytest.mark.skipif(not os.environ.get('CBA_ALL_GENERATED_ROOT'), reason='recorded seven-asset MSC baseline required')
def test_review_packet_has_complete_engineering_values_but_no_formal_approval(tmp_path):
    baseline = Path(os.environ['CBA_ALL_GENERATED_ROOT'])
    source = baseline/'production/scene_package.draft.json'
    before = file_digest(source)
    result = prepare(baseline, tmp_path/'review')
    proposed = load(tmp_path/'review/proposed_scene_package.json')
    old = load(source)
    assert proposed['checks'] == old['checks'] and proposed['parameters'] == old['parameters']
    assert result['mandatory_checks'] == 51 and result['checks'] == 52
    assert result['unresolved_required_parameters'] == result['missing_budgets'] == []
    assert proposed['definition_status'] == 'draft'
    assert not validate_scene_package(proposed)['execution_ready']
    assert result['owner_confirmation_written'] is result['formal_scientific_acceptance'] is False
    assert not (tmp_path/'review/confirmation.json').exists()
    assert file_digest(source) == before
