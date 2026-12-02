"""No live migration or privilege calls: archive-policy guards in fixtures."""
from types import SimpleNamespace

import pytest
from tools import archive_scene_history_20261010 as policy
from .test_scene_package_pipeline import tmp_path


def test_exact_allowlist_retains_failures_and_excludes_builds_and_images():
    assert len(policy.TARGETS) == 62
    assert 's17_contact_mesh80_20261010_r01' in policy.TARGETS
    assert 's02_shape_adjustment_20261010_r02' in policy.TARGETS
    assert all('/' not in name and '..' not in name for name in policy.TARGETS)
    assert all(not any(x in name for x in ('native_release_fix', 'preview', 'images', 'build', 'validation'))
               for name in policy.TARGETS)


def test_open_handle_requires_component_boundary():
    from pathlib import Path
    roots = [Path('/example/trial')]
    assert policy.under_target('/example/trial', roots)
    assert policy.under_target('/example/trial/frame.obj', roots)
    assert not policy.under_target('/example/trial_new/frame.obj', roots)
    assert not policy.under_target('/example/other', roots)


def test_retirement_rejects_incomplete_audit(monkeypatch):
    monkeypatch.setattr(policy.core, 'load', lambda path: {'passed': True, 'findings': {}})
    with pytest.raises(ValueError, match='Complete bound'):
        policy.retirement_gate()


def test_authority_rejects_policy_mutation(monkeypatch):
    monkeypatch.setattr(policy.core, 'load', lambda path: {'targets': {}})
    with pytest.raises(ValueError, match='policy changed'):
        policy.authority()


def test_retirement_rejects_manifest_mutation(monkeypatch):
    findings = {name: {'manifest_sha256': 'old'} for name in policy.TARGETS}
    monkeypatch.setattr(policy.core, 'load', lambda path: {
        'passed': True, 'findings': findings, 'authority_sha256': 'current'})
    monkeypatch.setattr(policy.core, 'digest_file', lambda path: 'current')
    with pytest.raises(ValueError, match='manifest changed'):
        policy.retirement_gate()


def test_prepare_freezes_real_source_hashes_and_preserves_failed_result(tmp_path, monkeypatch):
    source = tmp_path / 'source'
    trial = source / 'trial'
    trial.mkdir(parents=True)
    (trial / 'result.json').write_text('{"status":"ERROR"}')
    monkeypatch.setattr(policy, 'TARGETS', {'trial': 'result.json'})
    monkeypatch.setattr(policy, 'inactive', lambda: None)
    for key, value in {'SOURCE': source, 'VOLUME': tmp_path, 'DEST': tmp_path / 'destination',
                       'RECORDS': tmp_path / 'records'}.items():
        monkeypatch.setattr(policy.core, key, value)
    # Archive admission deliberately reserves 2 GiB on the destination. Keep
    # this unit test independent of the developer machine's current free space.
    monkeypatch.setattr(policy.os, 'statvfs', lambda path: SimpleNamespace(
        f_bavail=3 * 1024**3, f_frsize=1))
    policy.prepare()
    bound = policy.authority()
    assert bound['logical_bytes']['trial'] == (trial / 'result.json').stat().st_size
    policy.terminal_check('trial', bound)
    assert policy.core.load(trial / 'result.json')['status'] == 'ERROR'
    assert not policy.core.DEST.exists()
    with pytest.raises(ValueError, match='Fresh archive'):
        policy.prepare()
