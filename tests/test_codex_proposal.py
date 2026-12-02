"""Adapter contracts. Fake CLI events below are NOT evidence of model inference."""
import json
import os
from pathlib import Path

import pytest

from clothbenchagent import codex_proposal as adapter
from tests.test_scene_package_pipeline import tmp_path


def completed(**updates):
    usage = dict(input_tokens=21, cached_input_tokens=12, output_tokens=7)
    usage.update(updates)
    return {'type': 'turn.completed', 'usage': usage}


def test_cli_usage_counts_cached_input_once_and_distinguishes_requests():
    usage = adapter.usage_from_events([completed(reasoning_output_tokens=3), completed(),
        {'type': 'item.completed', 'item': {'type': 'command_execution'}}])
    assert usage['input_tokens'] == 42 and usage['output_tokens'] == 14
    assert usage['cached_input_tokens'] == 24 and usage['completed_turns'] == 2
    assert usage['command_items'] == 1 and usage['service_request_count'] is None
    assert usage['complete']


@pytest.mark.parametrize('event', [completed(input_tokens=-1), completed(output_tokens=True),
    completed(cached_input_tokens=100), {'type': 'turn.completed'}, [],
    completed(input_tokens=1.0)])
def test_usage_rejects_ambiguous_or_invalid_counters(event):
    with pytest.raises(ValueError):
        adapter.usage_from_events([event])


@pytest.mark.parametrize('events', [[], [{'type': 'turn.failed'}],
    [completed(), {'type': 'error'}], [completed(), {'type': 'turn.failed'}]])
def test_interrupted_usage_is_unknown_not_zero(events):
    assert not adapter.usage_from_events(events)['complete']


def test_completed_turn_after_transport_retry_has_real_measured_usage():
    assert adapter.usage_from_events([{'type': 'error', 'message': 'Reconnecting...'}, completed()])['complete']
    assert not adapter.usage_from_events([completed(), {'type': 'turn.started'}])['complete']


def test_cli_flags_preserve_existing_model_and_forbid_ambient_configuration():
    args = adapter.cli_command({'cli': '/usr/bin/codex', 'model': 'gpt-5.6-sol',
        'reasoning_effort': 'xhigh'}, '/schema', '/last', '/work')
    assert args[args.index('--model')+1] == 'gpt-5.6-sol'
    assert args[args.index('--sandbox')+1] == 'read-only'
    assert {'--ephemeral', '--ignore-user-config', '--ignore-rules', '--json'}.issubset(args)
    assert 'features.multi_agent=false' in args
    assert 'features.code_mode_host=true' in args
    assert not any('danger' in a or 'bypass' in a for a in args)


def adapter_fixture(tmp_path, monkeypatch, final=None, returncode=0, events=None):
    cli = tmp_path/'codex_fixture'
    cli.write_text('fixture, not real Codex')
    auth = tmp_path/'private_auth.json'
    secret = 'synthetic-credential-must-never-persist'
    auth.write_text(secret)
    out = tmp_path/'output'
    out.mkdir()
    context = tmp_path/'context.json'
    context.write_text(json.dumps({'skill_mode': 'off'}))
    config = dict(cli=str(cli), cli_sha256=adapter._sha(cli), cli_version='synthetic fixture',
        auth_file=str(auth), auth_sha256=adapter._sha(auth), model='explicit-model-fixture',
        reasoning_effort='high', proxy_environment={}, documentation_paths=[], ephemeral_parent=str(tmp_path))
    spec = tmp_path/'adapter.json'
    spec.write_text(json.dumps(config))
    for key, value in dict(CBA_PROPOSAL_PATH=str(out/'proposal.json'), CBA_USAGE_PATH=str(out/'usage.json'),
        CBA_CONTEXT_PATH=str(context), CBA_CONTEXT_DIGEST='owner-digest', CBA_SKILL_MODE='off', CBA_TOKEN_ALLOWANCE='100').items():
        monkeypatch.setenv(key, value)
    homes = []
    class FakeProcess:
        def __init__(self, command, stdin, stdout, stderr, env):
            self.returncode = returncode
            home = Path(env['CODEX_HOME'])
            homes.append(home)
            assert (home/'auth.json').read_text() == secret
            assert (home/'auth.json').stat().st_mode & 0o777 == 0o600
            assert not (home/'config.toml').exists()
            assert 'OPENAI_API_KEY' not in env
            self.last = Path(command[command.index('--output-last-message')+1])
            self.events = stdout
        def communicate(self, prompt):
            assert b'no' in prompt and secret.encode() not in prompt
            self.last.write_text(json.dumps(final if final is not None else
                {'proposal_json': json.dumps({'type': 'investigation', 'findings': 'synthetic'})}))
            for event in events if events is not None else [completed()]:
                self.events.write((json.dumps(event)+'\n').encode())
    monkeypatch.setattr(adapter.subprocess, 'Popen', FakeProcess)
    monkeypatch.setattr(adapter, 'preflight', lambda *args: None)
    return spec, out, homes, secret


def test_adapter_captures_proposal_and_never_persists_or_modifies_credentials(tmp_path, monkeypatch):
    spec, out, homes, secret = adapter_fixture(tmp_path, monkeypatch)
    before = (tmp_path/'private_auth.json').read_bytes()
    adapter.run_adapter(spec)
    assert adapter._json(out/'proposal.json')['type'] == 'investigation'
    assert adapter._json(out/'usage.json')['context_digest'] == 'owner-digest'
    assert adapter._json(out/'usage.json')['input_tokens'] == 21
    assert (tmp_path/'private_auth.json').read_bytes() == before
    assert homes and all(not h.exists() for h in homes)
    assert not any(secret in p.read_text() for p in out.iterdir())


@pytest.mark.parametrize('final', [{}, {'proposal_json': 'bad json'}, {'proposal_json': '[]'},
    {'proposal_json': '{"x":1,"x":2}'}, {'proposal_json': '{"x":NaN}'}])
def test_invalid_final_answer_is_not_fixed_but_actual_usage_survives(tmp_path, monkeypatch, final):
    spec, out, homes, _ = adapter_fixture(tmp_path, monkeypatch, final=final)
    with pytest.raises(ValueError):
        adapter.run_adapter(spec)
    assert not (out/'proposal.json').exists()
    assert adapter._json(out/'usage.json')['output_tokens'] == 7
    assert all(not h.exists() for h in homes)


def test_failed_cli_does_not_replay_a_fixture_or_assume_zero_tokens(tmp_path, monkeypatch):
    spec, out, homes, _ = adapter_fixture(tmp_path, monkeypatch, returncode=17, events=[{'type': 'turn.failed'}])
    with pytest.raises(RuntimeError, match='no canned fallback'):
        adapter.run_adapter(spec)
    assert not (out/'proposal.json').exists() and not (out/'usage.json').exists()
    assert adapter._json(out/'codex_usage_audit.json')['returncode'] == 17
    assert all(not h.exists() for h in homes)


def test_local_preflight_failure_is_provably_before_model_invocation(tmp_path, monkeypatch):
    spec, out, homes, _ = adapter_fixture(tmp_path, monkeypatch)
    def fail(*args):
        raise RuntimeError('local configuration failure')
    monkeypatch.setattr(adapter, 'preflight', fail)
    with pytest.raises(RuntimeError, match='local configuration'):
        adapter.run_adapter(spec)
    assert homes == []  # No codex exec process.
    usage = adapter._json(out/'usage.json')
    assert usage['input_tokens'] == usage['output_tokens'] == 0
    assert 'before codex exec' in usage['source']


@pytest.mark.skipif(os.environ.get('CBA_RUN_CODEX_PREFLIGHT') != '1', reason='local installed Codex + real bwrap opt-in; no model call')
@pytest.mark.parametrize('legacy_memory', [False, True])
def test_real_codex_configuration_and_readonly_tools_without_model(legacy_memory):
    import tempfile
    # /tmp is deliberately not an allowed source mount in the provider. Keep
    # this fixture below the workspace, independently of pytest's basetemp.
    root = Path(__file__).resolve().parents[1]/'output'
    root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='codex-local-preflight-', dir=str(root)) as folder:
        _check_real_preflight(Path(folder), legacy_memory)


def _check_real_preflight(tmp_path, legacy_memory=False):
    from clothbenchagent.contracts.scene_package import immutable_json
    from clothbenchagent.shared_proposal_budget import SharedProposalCommand
    repo = Path(__file__).resolve().parents[1]
    cli = '/usr/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex'
    auth = tmp_path/'dummy_auth.json'
    auth.write_text('{}')  # No credential needed by the local preflight.
    command = adapter.write_provider(tmp_path/'config', tmp_path/'ledger', {
        'repository_root': str(repo), 'file_ids': {'driver': 'source'}, 'max_file_bytes': 1000, 'max_total_bytes': 1000},
        {'max_calls': 1, 'max_seconds': 50, 'seconds_per_call': 50, 'max_tokens': 1,
         'tokens_per_call': 1, 'max_output_bytes': 1024**2, 'max_memory_bytes': 8*1024**3},
        cli, auth, 'gpt-5.6-sol', 'xhigh')
    spec = adapter._json(command)
    spec['argv'].append('--preflight-only')
    spec['network'] = 'disabled'
    if legacy_memory:
        spec['schema_version'] = 'isolated-proposal-command-v2'
        del spec['memory_profile']
        del spec['model_delivery']
    bound = immutable_json(tmp_path/'preflight.json', spec)
    shared = immutable_json(tmp_path/'shared.json', {'schema_version': 'shared-proposal-command-v1',
        'campaign': {'root': str(tmp_path/'shared_budget'), 'campaign_id': 'local-preflight',
            'skill_mode': 'off', 'limits': {'max_calls': 1, 'max_seconds': 50, 'max_tokens': 1}},
        'stage': {'id': 'construction', 'task_identity': 'local-preflight-no-model'},
        'provider': {'command_file': str(bound), 'sha256': adapter._sha(bound)}})
    owner = SharedProposalCommand(shared, tmp_path/'ignored', repo, 50)
    context = {'repository_root': str(repo), 'source_inventory': {}, 'skill_mode': 'off',
        'skill': None, 'procedures': [], 'owner_task_identity': 'local-preflight-no-model',
        'agent_call_timeout_seconds': 50, 'task_type': 'initial_scene_construction'}
    if legacy_memory:
        with pytest.raises(RuntimeError, match='isolated provider failed'):
            owner.invoke(context, 'local-preflight')
        record = adapter._json(owner.child.root/'call_1/output/codex_preflight.json')
        assert record['status'] == 'FAIL' and record['model_invoked'] is False
        assert 'Failed to reserve the virtual address space' in record['checks'][-1]['error']
        assert owner.journal.totals()['tokens'] == 0
        return
    result = owner.invoke(context, 'local-preflight')
    assert result == {'type': 'investigation', 'preflight': 'PASS', 'model_invoked': False}
    assert owner.journal.totals()['tokens'] == 0
    assert not list(owner.child.root.rglob('auth.json'))
    checks = adapter._json(owner.child.root/'call_1/output/codex_preflight.json')['checks']
    assert checks[-1]['check'] == 'code_mode_execution'
    assert checks[-1]['rlimit_data'] == [8*1024**3]*2
    assert checks[-1]['rlimit_as'] == [2*1024**4]*2


def test_v8_profile_keeps_data_bounded_without_breaking_virtual_reservation():
    import resource
    import subprocess
    from clothbenchagent.proposal_provider import process_memory_limits
    old = {'limits': {'max_memory_bytes': 64*1024**2}}
    assert process_memory_limits(old) == {'address_space_bytes': 64*1024**2, 'data_bytes': None}
    spec = dict(old, memory_profile={'profile': 'v8-data-limit-v1', 'address_space_bytes': 2*1024**4})
    limits = process_memory_limits(spec)
    def constrain():
        resource.setrlimit(resource.RLIMIT_AS, (limits['address_space_bytes'],)*2)
        resource.setrlimit(resource.RLIMIT_DATA, (limits['data_bytes'],)*2)
    code = '''import mmap
mapping = mmap.mmap(-1, 256*1024**2, flags=mmap.MAP_PRIVATE|mmap.MAP_ANONYMOUS, prot=0)
mapping.close()
try:
    mapping = mmap.mmap(-1, 256*1024**2, flags=mmap.MAP_PRIVATE|mmap.MAP_ANONYMOUS, prot=mmap.PROT_READ|mmap.PROT_WRITE)
except OSError:
    print("RESERVATION_ALLOWED_DATA_BLOCKED")
else:
    mapping.close()
    raise SystemExit("data limit not enforced")
'''
    result = subprocess.check_output(['/usr/bin/python3', '-c', code], preexec_fn=constrain, universal_newlines=True)
    assert result.strip() == 'RESERVATION_ALLOWED_DATA_BLOCKED'


@pytest.mark.parametrize('profile', [{'profile': 'unlimited', 'address_space_bytes': 2*1024**4},
    {'profile': 'v8-data-limit-v1', 'address_space_bytes': 3*1024**4},
    {'profile': 'v8-data-limit-v1', 'address_space_bytes': True}])
def test_memory_profile_cannot_silently_disable_limits(profile):
    from clothbenchagent.proposal_provider import process_memory_limits
    with pytest.raises(ValueError):
        process_memory_limits({'limits': {'max_memory_bytes': 8*1024**3}, 'memory_profile': profile})


def test_completed_model_with_disabled_host_is_not_retried_as_bad_scene(tmp_path, monkeypatch):
    events = [{'type': 'item.completed', 'item': {'type': 'error',
        'message': 'Code Mode is unavailable because code-mode host is disabled.'}}, completed()]
    spec, out, _, _ = adapter_fixture(tmp_path, monkeypatch, events=events)
    with pytest.raises(RuntimeError, match='tool infrastructure'):
        adapter.run_adapter(spec)
    assert not (out/'proposal.json').exists()
    assert adapter._json(out/'usage.json')['input_tokens'] == 21


@pytest.mark.parametrize('target', ['cli', 'auth_file'])
def test_frozen_cli_or_auth_change_is_rejected_before_invocation(tmp_path, monkeypatch, target):
    spec, out, homes, _ = adapter_fixture(tmp_path, monkeypatch)
    Path(adapter._json(spec)[target]).write_text('changed')
    with pytest.raises(ValueError, match='changed'):
        adapter.run_adapter(spec)
    assert homes == [] and not list(out.iterdir())


@pytest.mark.parametrize('value', ['{"x":1,"x":2}', '{"x":Infinity}'])
def test_strict_json_rejects_duplicate_and_nonfinite_values(tmp_path, value):
    path = tmp_path/'bad.json'
    path.write_text(value)
    with pytest.raises(ValueError):
        adapter._json(path)


def test_experiment_token_increase_needs_bound_owner_record(tmp_path):
    from tools.run_codex_msc_construction import token_authority
    from clothbenchagent.contracts.scene_package import immutable_json, file_digest
    assert token_authority(240000, None, None) is None
    with pytest.raises(ValueError, match='authorization'):
        token_authority(360000, None, None)
    prior = tmp_path/'prior'
    immutable_json(prior/'result.json', {'status': 'ERROR', 'fixture': True})
    record = {'schema_version': 'codex-budget-amendment-v1', 'previous_run': str(prior),
        'previous_result_sha256': file_digest(prior/'result.json'), 'authorized_total_tokens': 360000,
        'unchanged_limits': {'total_proposals': 4, 'total_proposal_seconds': 1800},
        'user_message': 'synthetic authorization fixture', 'approval_context': 'unit test only'}
    path = immutable_json(tmp_path/'amendment.json', record)
    assert token_authority(360000, prior, path)['record'] == record
    with pytest.raises(ValueError, match='differs'):
        token_authority(360000, prior, path, total_calls=5)
    second = dict(record, schema_version='codex-budget-amendment-v2', authorized_limits={
        'total_tokens': 360000, 'total_proposals': 5, 'total_proposal_seconds': 1800})
    second.pop('unchanged_limits')
    second.pop('authorized_total_tokens')
    second_path = immutable_json(tmp_path/'call_amendment.json', second)
    assert token_authority(360000, prior, second_path, total_calls=5)['record'] == second
    with pytest.raises(ValueError, match='differs'):
        token_authority(360000, prior, second_path, total_calls=6)
    with pytest.raises(ValueError, match='differs'):
        token_authority(360001, prior, path)
    (prior/'result.json').write_text('{}')
    with pytest.raises(ValueError, match='differs'):
        token_authority(360000, prior, path)
