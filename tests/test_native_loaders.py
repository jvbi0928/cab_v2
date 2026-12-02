"""Loader contracts: synthetic profile fixture, never native validation evidence."""
import copy
import pytest

from clothbenchagent.native_loaders import LOADERS, validate_asset_loaders
from clothbenchagent.contracts.scene_package import file_digest
from tests.test_scene_package_pipeline import tmp_path


def fixture(tmp_path, monkeypatch):
    path = tmp_path/'asset.data'  # Extension is deliberately irrelevant.
    path.write_text('v 0 0 0\nv 1 0 0\nv 0 0 1\nf 1 2 3\n')
    loader = LOADERS['cipc-shell-obj-v1']
    profile = {'repository':{'repository_id':'codim_ipc'}, 'source_refs':{
        'tiny_shell_loader':{'path':loader['source_path'],'symbol':loader['source_symbol'],
                            'sha256':loader['source_sha256'],'basis':'native_verified'}},
        'interfaces':{'load':{'category':'asset_loader','status':'verified','source_refs':['tiny_shell_loader'],
            'scope_constraints':{'package_ids':['fixture'],'asset_sha256_allowlist':[file_digest(path)]}}}}
    monkeypatch.setattr('clothbenchagent.scene_verifier.observer_registry.resolve_profile_reference',
                        lambda *args: profile)
    plan = {'repository_profile':{'profile_digest':'a'*64}, 'asset_loaders':[{
        'loader_id':'cipc-shell-obj-v1','interface_id':'load','asset_file_id':'asset','role':'cloth',
        'format_profile':'obj-tri-v1','loaded_check_ids':['geometry']}]}
    files = {'asset':{'path':str(path),'category':'asset'}}
    instance = {'package_id':'fixture','roles':{'cloth':{}}, 'checks':[{'check_id':'geometry',
        'mandatory':True,'stage':'loaded','predicate_id':'geometry.reference_shape','subjects':['cloth']}]}
    mapping = {'roles':{'cloth':{'representation':'cloth'}}}
    return plan, files, instance, mapping, profile


def test_known_source_scope_still_requires_runtime_geometry(tmp_path,monkeypatch):
    plan,files,instance,mapping,_ = fixture(tmp_path,monkeypatch)
    result = validate_asset_loaders(plan,files,instance,mapping,tmp_path)
    assert result[0]['vertex_count'] == 3
    assert result[0]['status'] == 'SOURCE_AND_ASSET_PREFLIGHT_ONLY'
    assert result[0]['native_loaded_geometry'] == 'requires_current_candidate_checks'
    assert result[0]['material_coordinates'] == 'not_certified_by_this_port'


@pytest.mark.parametrize('change', ['unknown','extension','source','basis','interface','package','asset',
    'representation','loaded_stage','optional_check','inventory_only','duplicate','no_profile','no_check','empty'])
def test_no_guessing_or_scope_promotion(tmp_path,monkeypatch,change):
    plan,files,instance,mapping,profile = fixture(tmp_path,monkeypatch)
    contract = plan['asset_loaders'][0]
    if change == 'unknown': contract['loader_id'] = 'arbitrary_loader'
    elif change == 'extension': contract['format_profile'] = '.obj'
    elif change == 'source': profile['source_refs']['tiny_shell_loader']['sha256'] = '0'*64
    elif change == 'basis': profile['source_refs']['tiny_shell_loader']['basis'] = 'source_audited'
    elif change == 'interface': profile['interfaces']['load']['status'] = 'partial'
    elif change == 'package': instance['package_id'] = 'msc'
    elif change == 'asset': profile['interfaces']['load']['scope_constraints']['asset_sha256_allowlist'] = []
    elif change == 'representation': mapping['roles']['cloth']['representation'] = 'tet'
    elif change == 'loaded_stage': instance['checks'][0]['stage'] = 'formal'
    elif change == 'optional_check': instance['checks'][0]['mandatory'] = False
    elif change == 'inventory_only': instance['checks'][0]['predicate_id'] = 'object.inventory'
    elif change == 'duplicate': plan['asset_loaders'].append(copy.deepcopy(contract))
    elif change == 'no_profile': plan.pop('repository_profile')
    elif change == 'no_check': contract['loaded_check_ids'] = []
    elif change == 'empty': plan['asset_loaders'] = []
    with pytest.raises(ValueError): validate_asset_loaders(plan,files,instance,mapping,tmp_path)


def test_legacy_plan_does_not_gain_loader_certification(tmp_path):
    assert validate_asset_loaders({}, {}, {}, {}, tmp_path) is None
