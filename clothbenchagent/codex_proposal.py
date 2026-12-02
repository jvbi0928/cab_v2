"""Existing Codex CLI as a proposal-only adapter, not a second model service.

The standalone entrypoint uses only the standard library inside the versioned
isolated provider (v3 explicitly separates V8 reservations and data limits).
No canned construction/repair answers are supplied here.
Authentication is explicitly owner-mounted, copied to an ephemeral CLI home,
and never included in context, responses or audit artifacts. This retains the
normal trust in Codex with account credentials; it is not a credential vault
against a malicious CLI/model or a network egress firewall.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import select
import struct
import sys
import tempfile
import time


RESPONSE_SCHEMA = {"type": "object", "properties": {"proposal_json": {"type": "string",
                   "description": "JSON serialization of the proposal object, encoded once, not a pre-escaped JSON fragment."}},
                   "required": ["proposal_json"], "additionalProperties": False}
PROMPT = """You are the autonomous proposal agent for ClothBenchAgent.
Read /context.json to learn the exact current task and proposal contract. It may
be large: inspect its keys and relevant sections with Python before dumping it.
Read approved source snapshots listed in source_view at their view_path. Use
their original repository_relative paths and hashes for source evidence; /inputs
is a delivery path, not a repository source reference. Read the actual source
and anchor real symbols/line numbers. Read /skill/SKILL.md when skill_mode is on;
when off, do not seek Skill material. Other approved API documentation is listed
below. Follow construction_feedback or feedback when present.

Return your independently derived proposal only. The final structured response
has one field, proposal_json, containing the JSON serialization of the proposal
object required by the context. Do not return an already accepted example.
For construction, supply all approved file contents, exact mapping and supported
capabilities. For repair, diagnose from the current evidence and only propose
allowlisted operations. If evidence is insufficient, return an investigation
object explaining the gap rather than fabricate support. Never declare PASS.

The owner, not you, writes candidate files, runs Blender/the solver, and judges
results. Do not run simulations or edit owner inputs, checks, budgets, reports,
or acceptance rules. You may use read-only shell commands for source inspection
and calculations. Do not spawn agents, access the network with tools, invoke a
model, read credentials/authentication files, or seek historical run answers.
Do not write the final output file yourself; the CLI captures your final answer.
Token allowance is an accounting ceiling, not a provider-enforced hard cutoff.
Keep inspection concise and batch related reads: repeated input tokens also
consume the allowance. Do not dump large geometry-reference vertex arrays when
you only need the task roles, parameters, approved assets and source bindings.
"""


def _sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def _json(path):
    def reject(value):
        raise ValueError('nonfinite JSON: ' + value)
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate JSON key: ' + key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(), parse_constant=reject, object_pairs_hook=unique)


def _write(path, value):
    # Only adapter-owned outputs, atomically replaced for a crash-safe receipt.
    path = Path(path)
    temp = path.with_name(path.name + '.tmp')
    with temp.open('x') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(str(temp), str(path))


def usage_from_events(events):
    """CLI input includes cached input; do not double-count cached/reasoning.

Only completed turn usage is known. A failed/interrupted turn is not zero-cost.
The caller uses the full reservation when complete usage cannot be established.
"""
    counters = dict(input_tokens=0, output_tokens=0, cached_input_tokens=0)
    completed, failed, pending, commands = 0, False, False, 0
    for event in events:
        if not isinstance(event, dict):
            raise ValueError('Codex event must be an object')
        if event.get('type') == 'turn.failed':
            failed = True
        if event.get('type') in ('turn.started', 'error'):
            pending = True
        if event.get('type') == 'item.completed' and event.get('item', {}).get('type') == 'command_execution':
            commands += 1
        if event.get('type') != 'turn.completed':
            continue
        usage = event.get('usage')
        if not isinstance(usage, dict):
            raise ValueError('completed Codex turn lacks usage')
        for key in counters:
            value = usage.get(key, 0) if key == 'cached_input_tokens' else usage.get(key)
            if type(value) is not int or value < 0:
                raise ValueError('invalid Codex token counter: ' + key)
            counters[key] += value
        if usage.get('cached_input_tokens', 0) > usage['input_tokens']:
            raise ValueError('cached input exceeds total input')
        completed += 1
        pending = False  # transient reconnect errors are resolved by completion
    return dict(counters, completed_turns=completed, command_items=commands,
                complete=bool(completed) and not failed and not pending,
                service_request_count=None,
                source='codex_exec_turn_completed; CLI-reported, not billing API')


def cli_command(config, schema, last_message, work):
    return [config['cli'], 'exec', '--ephemeral', '--ignore-user-config', '--ignore-rules',
            '--model', config['model'], '-c', 'model_reasoning_effort=' + json.dumps(config['reasoning_effort']),
            '-c', 'approval_policy="never"', '-c', 'web_search="disabled"',
            '-c', 'agents.enabled=false', '-c', 'features.multi_agent=false',
            '-c', 'features.code_mode_host=true', '-c', 'features.apps=false',
            '-c', 'features.plugins=false', '-c', 'features.hooks=false',
            '-c', 'features.browser_use=false', '-c', 'features.image_generation=false',
            '-c', 'features.unbounded_connection_retries=false',
            '--sandbox', 'read-only',
            '--skip-git-repo-check', '--cd', str(work), '--json',
            '--output-schema', str(schema), '--output-last-message', str(last_message), '-']


def code_host_preflight(config, env):
    """Execute real V8 code using this installed host's version-1 IPC.

    This deliberately tests more than --help or a successful handshake: the V8
    sandbox reservation occurs at session/execute. No model or credentials are
    involved in the probe. Protocol mismatch is a failure, never a bypass.
    """
    if _sha(config['code_mode_host']) != config['code_mode_host_sha256']:
        raise ValueError('frozen code-mode host binary changed')
    process = subprocess.Popen([config['code_mode_host']], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    deadline = time.monotonic()+10
    def send(value):
        data = json.dumps(value).encode()
        process.stdin.write(struct.pack('<I', len(data))+data)
        process.stdin.flush()
    def read_bytes(n):
        data = b''
        while len(data) < n:
            remaining = deadline-time.monotonic()
            if remaining <= 0 or not select.select([process.stdout], [], [], remaining)[0]:
                raise TimeoutError('code-mode host preflight timeout')
            part = os.read(process.stdout.fileno(), n-len(data))
            if not part:
                raise RuntimeError('code-mode host closed before actual execution completed')
            data += part
        return data
    def receive():
        size = struct.unpack('<I', read_bytes(4))[0]
        if size > 65536:
            raise ValueError('oversized code-mode preflight message')
        return json.loads(read_bytes(size))
    rows, failure = [], None
    try:
        send({'type': 'connection/hello', 'supportedVersions': [1], 'requiredCapabilities': [], 'optionalCapabilities': []})
        hello = receive()
        if hello.get('type') != 'connection/ready' or hello.get('selectedVersion') != 1:
            raise ValueError('unsupported code-mode preflight handshake')
        send({'type': 'operation/request', 'id': 1, 'request': {'method': 'session/open', 'sessionId': 'cba-preflight'}})
        opened = receive()
        if opened.get('result', {}).get('value', {}).get('type') != 'session/ready':
            raise ValueError('code-mode preflight session did not open')
        send({'type': 'operation/request', 'id': 2, 'request': {'method': 'session/execute',
            'sessionId': 'cba-preflight', 'request': {'tool_call_id': 'local-preflight', 'enabled_tools': [],
                'source': 'text("CBA_CODE_HOST_OK")', 'yield_time_ms': 1000, 'max_output_tokens': 100}}})
        while True:
            row = receive()
            rows.append(row)
            if row.get('type') != 'execute/initialResponse':
                continue
            result = row.get('result', {}).get('value', {}).get('Result', {})
            if (result.get('error_text') is not None or
                    not any(i.get('text') == 'CBA_CODE_HOST_OK' for i in result.get('content_items', []))):
                raise RuntimeError('code-mode preflight did not execute the actual JavaScript marker')
            break
        memory = [s for s in Path('/proc/{}/status'.format(process.pid)).read_text().splitlines()
                  if s.startswith(('VmPeak:', 'VmSize:', 'VmRSS:', 'VmData:'))]
    except Exception as exc:
        failure = exc
    finally:
        if process.poll() is None:
            process.terminate()
        try:
            _, stderr = process.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            _, stderr = process.communicate()
    if failure:
        raise RuntimeError('{}; host stderr: {}'.format(failure, stderr.decode(errors='replace')[-3000:]))
    import resource
    return {'check': 'code_mode_execution', 'returncode': 0, 'model_invoked': False,
        'host_sha256': config['code_mode_host_sha256'], 'events': rows, 'host_memory': memory,
        'rlimit_as': list(resource.getrlimit(resource.RLIMIT_AS)),
        'rlimit_data': list(resource.getrlimit(resource.RLIMIT_DATA))}


def preflight(config, env, work, output):
    """Local configuration + actual sandboxed shell; never a model request."""
    command = cli_command(config, '/unused-schema', '/unused-final', work)
    overrides = []
    for i, arg in enumerate(command):
        if arg == '-c':
            overrides.extend([arg, command[i+1]])
    checks = [([config['cli']] + overrides + ['features', 'list'], 'configuration'),
        ([config['cli']] + overrides + ['--sandbox', 'read-only', 'sandbox', '--',
          '/usr/bin/python3', '-c',
          'import json,pathlib; p=pathlib.Path("/context.json"); json.loads(p.read_text()); '
          'print("CBA_READONLY_CONTEXT_OK")'], 'readonly_command')]
    rows = []
    for argv, name in checks:
        result = subprocess.run(argv, env=env, cwd=str(work), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)
        stdout, stderr = result.stdout.decode(errors='replace'), result.stderr.decode(errors='replace')
        row = {'check': name, 'returncode': result.returncode, 'stdout': stdout, 'stderr': stderr}
        rows.append(row)
        if result.returncode or (name == 'readonly_command' and 'CBA_READONLY_CONTEXT_OK' not in stdout):
            _write(output/'codex_preflight.json', {'status': 'FAIL', 'model_invoked': False, 'checks': rows})
            raise RuntimeError('local Codex preflight failed before model invocation: '+name)
    try:
        rows.append(code_host_preflight(config, env))
    except Exception as exc:
        rows.append({'check': 'code_mode_execution', 'returncode': None, 'error': str(exc)})
        _write(output/'codex_preflight.json', {'status': 'FAIL', 'model_invoked': False, 'checks': rows})
        raise
    _write(output/'codex_preflight.json', {'status': 'PASS', 'model_invoked': False, 'checks': rows})


def run_adapter(config_path, preflight_only=False):
    config = _json(config_path)
    if _sha(config['cli']) != config['cli_sha256']:
        raise ValueError('frozen Codex binary changed')
    if _sha(config['auth_file']) != config['auth_sha256']:
        raise ValueError('authorized authentication changed; rebind explicitly')
    output = Path(os.environ['CBA_PROPOSAL_PATH']).parent
    context = _json(os.environ['CBA_CONTEXT_PATH'])
    if context.get('skill_mode') != os.environ['CBA_SKILL_MODE']:
        raise ValueError('Skill treatment mismatch')
    schema = output/'response_schema.json'
    _write(schema, RESPONSE_SCHEMA)
    last_message = output/'codex_last_message.json'
    events_path = output/'codex_events.jsonl'
    stderr_path = output/'codex_stderr.txt'
    # Codex refuses helper aliases under /tmp. /runtime is a separate ephemeral
    # tmpfs in the outer bwrap, never a persisted artifact or host home.
    with tempfile.TemporaryDirectory(prefix='cba-codex-', dir=config['ephemeral_parent']) as temp:
        home = Path(temp)
        home.chmod(0o700)
        auth = home/'auth.json'
        shutil.copyfile(config['auth_file'], str(auth))
        auth.chmod(0o600)
        work = home/'work'
        work.mkdir()
        env = dict(PATH='/usr/bin:/bin', HOME=temp, CODEX_HOME=temp, CODEX_CI='1')
        env.update(config['proxy_environment'])
        try:
            preflight(config, env, work, output)
        except Exception:
            _write(os.environ['CBA_USAGE_PATH'], {'input_tokens': 0, 'output_tokens': 0,
                'source': 'adapter preflight stopped before codex exec; no model invoked',
                'context_digest': os.environ['CBA_CONTEXT_DIGEST']})
            raise
        if preflight_only:
            _write(os.environ['CBA_USAGE_PATH'], {'input_tokens': 0, 'output_tokens': 0,
                'source': 'explicit local preflight only; no model invoked',
                'context_digest': os.environ['CBA_CONTEXT_DIGEST']})
            _write(os.environ['CBA_PROPOSAL_PATH'], {'type': 'investigation', 'preflight': 'PASS', 'model_invoked': False})
            return
        if config.get('transport') == 'monitored-app-server-v1':
            from codex_monitor import run_monitored
            run_monitored(config, context, env, work, output, RESPONSE_SCHEMA)
            _capture_proposal(last_message, output)
            return
        command = cli_command(config, schema, last_message, work)
        prompt = PROMPT + '\nApproved additional API documentation:\n' + '\n'.join(config['documentation_paths'])
        _write(output/'codex_invocation.json', {
            'schema_version': 'codex-proposal-invocation-v1', 'model': config['model'],
            'reasoning_effort': config['reasoning_effort'], 'cli_sha256': config['cli_sha256'],
            'cli_version': config['cli_version'], 'prompt': prompt,
            'context_digest': os.environ['CBA_CONTEXT_DIGEST'],
            'skill_mode': context['skill_mode'], 'token_allowance': int(os.environ['CBA_TOKEN_ALLOWANCE']),
            'token_enforcement': 'posthoc CLI usage; not a service hard cap',
            'authentication': 'existing saved account; temporary home; original never modified',
            'filesystem': 'outer isolated-v3 read-only mounts plus CLI read-only tool sandbox',
            'network': 'owner_authorized_host; no per-domain egress firewall',
            'proposal_authorship': 'autonomous_codex_exec; no mailbox or response fixture'})
        with events_path.open('xb') as out, stderr_path.open('xb') as err:
            child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out, stderr=err, env=env)
            child.communicate(prompt.encode('utf-8'))
        events = [json.loads(line) for line in events_path.read_text().splitlines() if line.strip()]
        usage = usage_from_events(events)
        _write(output/'codex_usage_audit.json', dict(usage, returncode=child.returncode,
            events_sha256=_sha(events_path), context_digest=os.environ['CBA_CONTEXT_DIGEST']))
        if child.returncode or not usage['complete']:
            raise RuntimeError('Codex did not complete; retain events and charge unknown usage, no canned fallback')
        # Preserve measured cost even if subsequent schema/proposal parsing fails.
        _write(os.environ['CBA_USAGE_PATH'], dict(
            {key: usage[key] for key in ('input_tokens', 'output_tokens', 'source')},
            context_digest=os.environ['CBA_CONTEXT_DIGEST']))
        if any(e.get('type') == 'item.completed' and e.get('item', {}).get('type') == 'error' and
               'code-mode host is disabled' in e['item'].get('message', '') for e in events):
            raise RuntimeError('Codex tool infrastructure unavailable; abort before repeating construction')
        _capture_proposal(last_message, output)


def _capture_proposal(last_message, output):
    stage = 'envelope'
    try:
        envelope = _json(last_message)
        if not isinstance(envelope, dict) or set(envelope) != {'proposal_json'} or not isinstance(envelope['proposal_json'], str):
            raise ValueError('Codex final response does not match the output schema')
        embedded = output/'embedded_proposal.json'
        with embedded.open('x') as stream:
            stream.write(envelope['proposal_json'])
        stage = 'embedded'
        proposal = _json(embedded)
        if not isinstance(proposal, dict):
            raise ValueError('Codex must return a proposal object')
    except ValueError as exc:
        # Called only after terminal completion; owner independently verifies
        # these hashes, usage and the parse error before allowing a new call.
        names = ['codex_last_message.json', 'codex_usage_audit.json', 'usage.json']
        if stage == 'embedded':
            names.append('embedded_proposal.json')
        _write(output/'proposal_error.json', {
            'schema_version': 'completed-proposal-format-error-v1',
            'context_digest': os.environ['CBA_CONTEXT_DIGEST'], 'stage': stage,
            'message': str(exc)[:512], 'line': getattr(exc, 'lineno', None),
            'column': getattr(exc, 'colno', None), 'position': getattr(exc, 'pos', None),
            'artifacts': {name: _sha(output/name) for name in names}})
        raise
    _write(os.environ['CBA_PROPOSAL_PATH'], proposal)


def write_provider(directory, ledger_root, source_policy, limits, cli, auth_file,
                   model, reasoning_effort, documentation_paths=(), proxy_environment=None, token_mode='enforce'):
    """Owner helper: explicit existing account/network access, never auto-run.

    V3 retains v2 hash-bound files, source views and owner-authorized networking,
    and explicitly uses RLIMIT_DATA plus bounded V8 virtual address reservation.
    It does not claim RSS or whole-process-tree memory enforcement. No legacy
    unisolated provider, new API service, or budget reset is introduced.
    """
    from .contracts.scene_package import immutable_json, file_digest
    from urllib.parse import urlsplit
    if token_mode not in ('enforce','observe_only'):
        raise ValueError('explicit supported token accounting mode required')
    root = Path(directory).resolve()
    root.mkdir(parents=True, exist_ok=False)
    cli, auth_file = Path(cli).resolve(), Path(auth_file).absolute()
    if not model or reasoning_effort not in ('low', 'medium', 'high', 'xhigh'):
        raise ValueError('explicit model and supported reasoning effort required')
    if not auth_file.is_file() or any(p.is_symlink() for p in (auth_file,) + tuple(auth_file.parents)):
        raise ValueError('explicit nonredirected existing authentication file required')
    proxies = dict(proxy_environment or {})
    allowed = {'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'}
    if not set(proxies).issubset(allowed) or any(not isinstance(v, str) for v in proxies.values()):
        raise ValueError('only explicit proxy environment accepted')
    for key, value in proxies.items():
        if key.lower() != 'no_proxy' and (urlsplit(value).username or urlsplit(value).password):
            raise ValueError('proxy credentials cannot be stored in provider specifications')
    version = subprocess.check_output([str(cli), '--version'], universal_newlines=True, stderr=subprocess.DEVNULL).strip()
    documents = [str(Path(p).resolve()) for p in documentation_paths]
    config = {'cli': str(cli), 'cli_sha256': file_digest(cli), 'cli_version': version,
              'auth_file': str(auth_file), 'auth_sha256': file_digest(auth_file),
              'model': model, 'reasoning_effort': reasoning_effort,
              'documentation_paths': documents, 'proxy_environment': proxies, 'ephemeral_parent': '/runtime'}
    config['transport'] = 'monitored-app-server-v1'
    config['token_mode'] = token_mode
    host = cli.with_name('codex-code-mode-host')
    config.update(code_mode_host=str(host), code_mode_host_sha256=file_digest(host))
    config_path = immutable_json(root/'codex_config.json', config)
    adapter = Path(__file__).resolve()
    files = [adapter, adapter.with_name('codex_monitor.py'), adapter.with_name('model_context.py'),
             config_path, auth_file] + [Path(p) for p in documents]
    # DNS and trust roots are exact read-only files, not an /etc or home mount.
    for path in ('/etc/resolv.conf', '/etc/ssl/certs/ca-certificates.crt'):
        if Path(path).is_file():
            files.append(Path(path).resolve())
    spec = {'schema_version': 'isolated-proposal-command-v4', 'ledger_root': str(Path(ledger_root).resolve()),
            'argv': ['/usr/bin/python3', str(adapter), str(config_path)],
            'executable_sha256': file_digest('/usr/bin/python3'),
            'runtime_roots': ['/usr', '/bin', '/lib', '/lib64'],
            'read_files': [{'path': str(p), 'sha256': file_digest(p)} for p in sorted(set(files))],
            'network': 'owner_authorized_host', 'environment': {}, 'limits': limits,
            'usage_required': True, 'candidate_access': source_policy,
            'model_delivery': {'profile': 'compact-model-context-v1', 'max_bytes': 128*1024},
            'memory_profile': {'profile': 'v8-data-limit-v1', 'address_space_bytes': 2*1024**4}}
    if token_mode != 'enforce':
        spec['token_mode'] = token_mode
    return immutable_json(root/'provider.json', spec)


if __name__ == '__main__':
    run_adapter(sys.argv[1], preflight_only=sys.argv[2:] == ['--preflight-only'])
