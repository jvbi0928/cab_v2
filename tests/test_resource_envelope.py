"""Kernel envelope checks: file-backed unit doubles are not kernel proof."""
import json
from pathlib import Path

import pytest
from clothbenchagent.resource_envelope import (V1, V2, _discover_group, inspect_envelope,
                                             require_envelope, validate_envelope)
from tests.test_scene_package_pipeline import tmp_path, session_fixture


def envelope():
    return {'backend': 'inherited-cgroup-v2-v1', 'max_memory_bytes': 1024**3, 'max_swap_bytes': 0, 'max_tasks': 64}


@pytest.mark.parametrize('bad', ['missing', 'unlimited', 'memory', 'swap', 'tasks', 'valid'])
def test_required_controller_values_are_checked_without_fallback(tmp_path, monkeypatch, bad):
    import clothbenchagent.resource_envelope as module
    monkeypatch.setattr(module, '_current_group', lambda: tmp_path)
    values = {'memory.max': str(1024**3), 'memory.swap.max': '0', 'pids.max': '64'}
    if bad == 'missing': del values['memory.max']
    elif bad == 'unlimited': values['memory.max'] = 'max'
    elif bad == 'memory': values['memory.max'] = str(2*1024**3)
    elif bad == 'swap': values['memory.swap.max'] = '1'
    elif bad == 'tasks': values['pids.max'] = '65'
    for key, value in values.items(): (tmp_path/key).write_text(value)
    if bad == 'valid':
        assert require_envelope(envelope())['verified_limits']['pids.max'] == 64
    else:
        with pytest.raises(RuntimeError, match='no fallback'): require_envelope(envelope())


def test_missing_kernel_envelope_stops_solver_before_launch(tmp_path, monkeypatch):
    import clothbenchagent.resource_envelope as module
    from clothbenchagent.scene_verifier.session import SceneSession
    template = session_fixture(tmp_path, skill_mode='off')
    plan = dict(template.plan, resource_envelope=envelope())
    owner = SceneSession(tmp_path/'guarded', template.instance, template.files, template.mapping_definition,
                         template.capabilities, plan, template.repository_root, skill_mode='off')
    monkeypatch.setattr(module, '_current_group', lambda: tmp_path/'unavailable')
    result = owner.run()
    assert result['status'] == 'ERROR' and 'no fallback' in result['reason']
    assert result['solver_executions'] == 0
    assert not list((owner.root/'executions').glob('*'))


def v1_envelope():
    return {'backend': V1, 'max_memory_bytes': 1024**3,
            'max_memory_plus_swap_bytes': 2*1024**3, 'max_tasks': 64}


def controller_fixture(tmp_path, monkeypatch, backend=V1):
    """Ordinary files emulate kernel data, never kernel enforcement."""
    import clothbenchagent.resource_envelope as module
    if backend == V2:
        root = tmp_path/'v2'
        root.mkdir()
        groups = {'memory': root, 'pids': root}
        values = {'memory.max': str(1024**3), 'memory.swap.max': '0', 'pids.max': '64'}
        for name, value in values.items(): (root/name).write_text(value)
        monkeypatch.setattr(module, '_current_group', lambda: root)
    else:
        groups = {key: tmp_path/key for key in ('memory', 'pids')}
        for root in groups.values(): root.mkdir()
        values = {'memory.limit_in_bytes': str(1024**3), 'memory.memsw.limit_in_bytes': str(2*1024**3),
                  'memory.use_hierarchy': '1', 'memory.oom_control': 'oom_kill_disable 0\nunder_oom 0\noom_kill 0',
                  'memory.swappiness': '60'}
        for name, value in values.items(): (groups['memory']/name).write_text(value)
        (groups['pids']/'pids.max').write_text('64')
        monkeypatch.setattr(module, '_current_v1_groups', lambda: groups)
    return groups


def test_v1_verifies_separate_memory_and_pid_groups_without_swap_claim(tmp_path, monkeypatch):
    groups = controller_fixture(tmp_path, monkeypatch)
    result = require_envelope(v1_envelope())
    assert result['cgroups'] == {k: str(v) for k, v in groups.items()}
    assert result['verified_limits']['memory.memsw.limit_in_bytes'] == 2*1024**3
    assert result['verified_limits']['memory.use_hierarchy'] == 1
    assert not result['independent_swap_limit_verified']
    assert not result['fallback_used'] and not result['provisioned_by_framework']
    assert not result['disk_hard_quota']


@pytest.mark.parametrize('name,value', [
    ('memory.limit_in_bytes', None), ('memory.memsw.limit_in_bytes', None), ('pids.max', None),
    ('memory.use_hierarchy', None), ('memory.oom_control', None),
    ('memory.limit_in_bytes', str(2*1024**3)),
    ('memory.limit_in_bytes', '9223372036854771712'),
    ('memory.memsw.limit_in_bytes', '9223372036854771712'),
    ('memory.memsw.limit_in_bytes', str(3*1024**3)),
    ('memory.memsw.limit_in_bytes', '1'),
    ('pids.max', 'max'), ('pids.max', '65'), ('pids.max', '-1'),
    ('memory.limit_in_bytes', 'garbage'), ('memory.limit_in_bytes', '-1'),
    ('memory.use_hierarchy', '0'), ('memory.oom_control', 'oom_kill_disable 1'),
    ('memory.oom_control', 'under_oom 0'),
    ('memory.oom_control', 'oom_kill_disable 0\noom_kill_disable 1'),
])
def test_v1_rejects_missing_weaker_or_unsafe_kernel_limits(tmp_path, monkeypatch, name, value):
    groups = controller_fixture(tmp_path, monkeypatch)
    target = groups['pids' if name == 'pids.max' else 'memory']/name
    if value is None: target.unlink()
    else: target.write_text(value)
    with pytest.raises(RuntimeError, match='no fallback'):
        require_envelope(v1_envelope())


@pytest.mark.parametrize('backend', [V1, V2])
def test_permission_denied_is_unavailable_and_never_claims_kernel_success(tmp_path, monkeypatch, backend):
    groups = controller_fixture(tmp_path, monkeypatch, backend)
    spec = v1_envelope() if backend == V1 else envelope()
    target = groups['memory']/('memory.limit_in_bytes' if backend == V1 else 'memory.max')
    original = Path.read_text
    def denied(path, *args, **kwargs):
        if path == target: raise PermissionError('synthetic denied read')
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_text', denied)
    with pytest.raises(RuntimeError, match='no fallback'): require_envelope(spec)
    report = inspect_envelope(spec)
    assert report['status'] == 'UNAVAILABLE' and 'denied' in report['reason']
    assert not report['stress_test_performed'] and not report['kernel_settings_changed']


def test_v1_equal_memsw_and_memory_is_not_zero_swap(tmp_path, monkeypatch):
    groups = controller_fixture(tmp_path, monkeypatch)
    spec = v1_envelope()
    spec['max_memory_plus_swap_bytes'] = spec['max_memory_bytes']
    (groups['memory']/'memory.memsw.limit_in_bytes').write_text(str(spec['max_memory_bytes']))
    assert not require_envelope(spec)['independent_swap_limit_verified']
    with pytest.raises(ValueError, match='independent'):
        validate_envelope(dict(spec, max_swap_bytes=0))


@pytest.mark.parametrize('bad', ['backend', 'bool', 'negative', 'zero', 'infinite_sentinel', 'total_too_small', 'unknown'])
def test_v1_requires_explicit_valid_contract(bad):
    spec = v1_envelope()
    if bad == 'backend': spec['backend'] = 'auto'
    elif bad == 'bool': spec['max_tasks'] = True
    elif bad == 'negative': spec['max_memory_bytes'] = -1
    elif bad == 'zero': spec['max_tasks'] = 0
    elif bad == 'infinite_sentinel': spec['max_memory_plus_swap_bytes'] = 9223372036854771712
    elif bad == 'total_too_small': spec['max_memory_plus_swap_bytes'] = 1
    else: spec['fallback_allowed'] = True
    with pytest.raises(ValueError): validate_envelope(spec)


def test_requested_v2_never_silently_uses_available_v1(tmp_path, monkeypatch):
    import clothbenchagent.resource_envelope as module
    controller_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(module, '_current_group', lambda: tmp_path/'unavailable_v2')
    assert inspect_envelope(v1_envelope())['status'] == 'VERIFIED'
    assert inspect_envelope(envelope())['status'] == 'UNAVAILABLE'


def test_discovery_uses_controller_membership_and_actual_mount_root():
    membership = '11:memory,cpu:/tenant/job\n10:pids:/tenant/other-job\n0::/tenant/unified-job\n'
    mounts = ('1 0 0:1 /tenant /m/mem rw - cgroup cgroup rw,cpu,memory\n'
              '2 0 0:2 / /m/pids rw - cgroup cgroup rw,pids\n'
              '3 0 0:3 /tenant /m/unified rw - cgroup2 cgroup2 rw\n')
    assert _discover_group('memory', membership, mounts) == Path('/m/mem/job')
    assert _discover_group('pids', membership, mounts) == Path('/m/pids/tenant/other-job')
    assert _discover_group(None, membership, mounts) == Path('/m/unified/unified-job')


def test_discovery_decodes_mount_escapes_and_prefers_visible_subtree():
    membership = '11:memory:/tenant/job:a\n'
    mounts = ('1 0 0:1 / /full rw - cgroup cgroup rw,memory\n'
              '2 0 0:1 /tenant /mounted\\040group rw - cgroup cgroup rw,memory\n')
    assert _discover_group('memory', membership, mounts) == Path('/mounted group/job:a')


@pytest.mark.parametrize('membership,mounts', [
    ('11:notmemory:/job', '1 0 0:1 / /m rw - cgroup cgroup rw,memory'),
    ('11:memory:/job', '1 0 0:1 / /m rw - cgroup cgroup rw,notmemory'),
    ('11:memory:/job', '1 0 0:1 / /m rw - ext4 /dev/device rw,memory'),
    ('11:memory:/job', '1 0 0:1 /elsewhere /m rw - cgroup cgroup rw,memory'),
    ('11:memory:/../job', '1 0 0:1 / /m rw - cgroup cgroup rw,memory'),
    ('11:memory:job', '1 0 0:1 / /m rw - cgroup cgroup rw,memory'),
    ('11:memory:/job\n12:memory:/job', '1 0 0:1 / /m rw - cgroup cgroup rw,memory'),
    ('11:memory:/', '1 0 0:1 / /m rw - cgroup cgroup rw,memory'),
    ('11:memory:/job', '1 0 0:1 / /m\\777 rw - cgroup cgroup rw,memory'),
    ('broken', '1 0 0:1 / /m rw - cgroup cgroup rw,memory'),
    ('11:memory:/job', 'broken'),
])
def test_discovery_does_not_guess_missing_unsafe_or_root_groups(membership, mounts):
    with pytest.raises(RuntimeError, match='no fallback'):
        _discover_group('memory', membership, mounts)


@pytest.mark.parametrize('backend,available', [(V1, True), (V1, False), (V2, True), (V2, False)])
def test_read_only_cli_reports_actual_reason_without_mutating_controllers(tmp_path, monkeypatch, capsys, backend, available):
    from clothbenchagent.cli import main
    from clothbenchagent.contracts.scene_package import immutable_json
    from clothbenchagent.contracts.strict_io import load
    groups = controller_fixture(tmp_path, monkeypatch, backend)
    if not available: (groups['pids']/'pids.max').write_text('max')
    before = {str(p): p.read_bytes() for root in set(groups.values()) for p in root.iterdir()}
    spec = v1_envelope() if backend == V1 else envelope()
    authority = immutable_json(tmp_path/'authority.json', spec)
    output = tmp_path/'report.json'
    args = ['scene-package', 'resource-envelope', '--authority', str(authority), '--output', str(output)]
    assert main(args) == (0 if available else 2)
    report = load(output)
    assert report == json.loads(capsys.readouterr()[0])
    assert report['status'] == ('VERIFIED' if available else 'UNAVAILABLE')
    assert not report['tool_or_solver_launched'] and not report['kernel_settings_changed']
    assert before == {str(p): p.read_bytes() for root in set(groups.values()) for p in root.iterdir()}
    # A changed later diagnosis cannot overwrite an earlier evidence file.
    (groups['pids']/'pids.max').write_text('1' if not available else 'max')
    assert main(args) == 2
    assert load(output) == report


@pytest.mark.parametrize('backend', [V1, V2])
def test_required_limits_block_production_and_proposal_before_work(tmp_path, monkeypatch, backend):
    from clothbenchagent.scene_production import SceneProduction
    from tests.test_scene_production import authoring_fixture
    from tests.test_shared_proposal_budget import shared_fixture, stage_context, synthetic_child
    groups = controller_fixture(tmp_path, monkeypatch, backend)
    (groups['pids']/'pids.max').write_text('max')
    spec = v1_envelope() if backend == V1 else envelope()
    request, proposal, audit, policy = authoring_fixture()
    policy['resource_envelope'] = spec
    owner = SceneProduction(tmp_path/'production', request, policy)
    monkeypatch.setattr(owner, '_run', lambda *a: pytest.fail('must not start Blender'))
    with pytest.raises(RuntimeError, match='no fallback'): owner.run(proposal, audit)
    assert not (owner.root/'resource_envelope.json').exists()
    campaign = {'root': str(tmp_path/'campaign'), 'campaign_id': 'synthetic-envelope-test', 'skill_mode': 'off',
                'limits': {'max_calls': 3, 'max_seconds': 20, 'max_tokens': 300}, 'resource_envelope': spec}
    provider, _ = shared_fixture(tmp_path, campaign=campaign)
    calls = synthetic_child(monkeypatch, provider)
    with pytest.raises(RuntimeError, match='no fallback'): provider.invoke(stage_context(), 'blocked')
    assert calls == [] and provider.journal.rows() == provider.child.journal.rows() == []


@pytest.mark.parametrize('available', [True, False])
def test_v1_contract_reaches_existing_solver_gate(tmp_path, monkeypatch, available):
    from clothbenchagent.scene_verifier.session import SceneSession
    groups = controller_fixture(tmp_path, monkeypatch)
    if not available: (groups['memory']/'memory.use_hierarchy').write_text('0')
    template = session_fixture(tmp_path, skill_mode='off')
    owner = SceneSession(tmp_path/'guarded', template.instance, template.files, template.mapping_definition,
                         template.capabilities, dict(template.plan, resource_envelope=v1_envelope()),
                         template.repository_root, skill_mode='off')
    result = owner.run()
    # The positive case executes a synthetic solver, not a kernel quota test.
    assert result['status'] == ('ACCEPTED' if available else 'ERROR'), result
    assert result['solver_executions'] == (3 if available else 0)
