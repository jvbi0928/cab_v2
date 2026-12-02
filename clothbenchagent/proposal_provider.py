"""Versioned proposal-only command with real bubblewrap isolation and a ledger.

No built-in model, credentials or canned solver answers. A model adapter must
consume CBA_CONTEXT_PATH and emit proposal.json and optional usage.json. Token
usage is adapter-reported, not independently metered by this process runner.
"""
import os
from pathlib import Path
import resource
import signal
import subprocess
import time
import uuid

from .contracts.strict_io import exact_fields, load
from .contracts.scene_package import digest, file_digest, immutable_json, number
from .workflow_budget import WorkflowJournal, WorkflowBudgetExceeded, process_identity
from .proposal_protocol import ProposalFormatError, verified_format_error
from .provider_service import ProviderServiceError, verified_service_error


def process_memory_limits(spec):
    """Explicit profiles; v1/v2 keep their original address-space limit.

    The V8 profile bounds writable data allocations separately from virtual
    reservations. RLIMIT_DATA is NOT a resident-memory or process-tree quota.
    """
    data = spec['limits']['max_memory_bytes']
    profile = spec.get('memory_profile')
    if profile is None:
        return {'address_space_bytes': data, 'data_bytes': None}
    exact_fields(profile, {'profile', 'address_space_bytes'})
    address = profile['address_space_bytes']
    if (profile['profile'] != 'v8-data-limit-v1' or type(address) is not int or
            not data <= address <= 2*1024**4 or not hasattr(resource, 'RLIMIT_DATA')):
        raise ValueError('explicit bounded V8 virtual reservation and data-limit profile required')
    return {'address_space_bytes': address, 'data_bytes': data}


class IsolatedProposalCommand:
    def __init__(self, command_file, output_root, cwd, total_seconds):
        self.spec = load(command_file)
        s = self.spec
        versions = ('isolated-proposal-command-v1', 'isolated-proposal-command-v2', 'isolated-proposal-command-v3', 'isolated-proposal-command-v4')
        extra = {'candidate_access'} if s.get('schema_version') in versions[1:] else set()
        if s.get('schema_version') in versions[2:]:
            extra.add('memory_profile')
        if s.get('schema_version') == versions[3]:
            extra.add('model_delivery')
        exact_fields(s, {'schema_version', 'ledger_root', 'argv', 'executable_sha256', 'runtime_roots', 'read_files',
                         'network', 'environment', 'limits', 'usage_required'} | extra, {'token_mode'})
        if s.get('token_mode','enforce') not in ('enforce','observe_only'):
            raise ValueError('unknown token accounting mode')
        self.observe_tokens = s.get('token_mode') == 'observe_only'
        if s['schema_version'] not in versions or s['network'] not in ('disabled', 'owner_authorized_host'):
            raise ValueError('registered isolated provider and explicit network policy required')
        if not s['argv'] or any(not isinstance(v, str) or not v for v in s['argv']) or not Path(s['argv'][0]).is_absolute():
            raise ValueError('absolute executable and explicit argv required')
        if type(s['usage_required']) is not bool:
            raise ValueError('explicit usage policy required')
        keys = {'max_calls', 'max_seconds', 'seconds_per_call', 'max_tokens', 'tokens_per_call', 'max_output_bytes', 'max_memory_bytes'}
        exact_fields(s['limits'], keys)
        if any(type(v) is not int or v <= 0 for v in s['limits'].values()):
            raise ValueError('positive finite integer provider limits required')
        if s['limits']['seconds_per_call'] > s['limits']['max_seconds'] or s['limits']['tokens_per_call'] > s['limits']['max_tokens']:
            raise ValueError('per-call allowance exceeds total budget')
        process_memory_limits(s)
        if s.get('schema_version') == versions[3] and s['model_delivery'] != {
                'profile': 'compact-model-context-v1', 'max_bytes': 128*1024}:
            raise ValueError('unsupported bounded model delivery policy')
        if not Path(s['ledger_root']).is_absolute() or number(total_seconds) <= 0:
            raise ValueError('explicit absolute lineage journal and remaining caller budget required')
        self.root = Path(s['ledger_root']).absolute()
        self.caller_seconds = total_seconds
        self.last_receipt = None
        self.cwd = Path(cwd).resolve()
        self.implementation_digest = self._implementation_digest()
        self.journal = WorkflowJournal(self.root, {'protocol': s, 'cwd': str(self.cwd), 'runner_digest': self.implementation_digest},
            {'calls': s['limits']['max_calls'], 'seconds': s['limits']['max_seconds'], 'tokens': s['limits']['max_tokens']},
            ('tokens',) if self.observe_tokens else ())
        immutable_json(self.root/'provider_spec.json', s)
        self._validate_access()

    def _validate_access(self):
        s = self.spec
        if self._implementation_digest() != self.implementation_digest or load(self.root/'provider_spec.json') != s:
            raise ValueError('provider implementation or owner specification changed')
        if file_digest(s['argv'][0]) != s['executable_sha256']:
            raise ValueError('provider executable changed')
        if 'candidate_access' in s:
            from .proposal_access import validate_source_policy
            validate_source_policy(s['candidate_access'])
        for value in s['runtime_roots']:
            p = Path(value)
            # These mounts are installed runtimes only, not a repository, home,
            # owner journal, credentials directory or unrestricted host root.
            if not p.is_absolute() or not p.is_dir() or str(p) not in ('/usr', '/bin', '/lib', '/lib64'):
                raise ValueError('v1 runtime mount must be a standard system runtime directory')
        if not s['runtime_roots'] or len(set(s['runtime_roots'])) != len(s['runtime_roots']):
            raise ValueError('explicit unique runtime roots required')
        for entry in s['read_files']:
            exact_fields(entry, {'path', 'sha256'})
            p = Path(entry['path'])
            if not p.is_absolute() or any(q.is_symlink() for q in (p,) + tuple(p.parents)) or file_digest(p) != entry['sha256']:
                raise ValueError('readable source missing, redirected or changed')
            if p == self.root or self.root in p.parents or str(p).startswith(('/proc/', '/dev/', '/tmp/')):
                raise ValueError('provider authority or virtual paths cannot be exposed as source')
            if str(p).startswith(('/out/', '/skill/', '/inputs/', '/runtime/')) or str(p) in ('/context.json', '/inputs', '/runtime'):
                raise ValueError('source mount overlaps provider protocol')
        if not isinstance(s['environment'], dict) or any(not isinstance(k, str) or not isinstance(v, str)
                or not k.startswith('PROVIDER_') for k, v in s['environment'].items()):
            raise ValueError('only explicit PROVIDER_* environment fields accepted; no inherited credentials')

    @staticmethod
    def _implementation_digest():
        root = Path(__file__).parent
        return digest({name: file_digest(root/name) for name in
                       ('proposal_provider.py', 'proposal_protocol.py', 'provider_service.py', 'proposal_access.py', 'model_context.py', 'shared_proposal_budget.py', 'execution_budget.py', 'resource_envelope.py', 'workflow_budget.py', 'skill_runtime.py',
                        'contracts/strict_io.py', 'contracts/scene_package.py')})

    def __call__(self, context):
        return self.invoke(context, uuid.uuid4().hex)

    def invoke(self, context, key):
        with self.journal.writer():
            self.last_receipt = None
            self._validate_access()
            shared_binding = self.root/'shared_budget_owner.json'
            if shared_binding.exists():
                owner = getattr(self, '_shared_owner', None)
                if owner is None:
                    raise ValueError('enrolled provider must be invoked through its shared budget owner')
                owner.authorize_child(context, key, load(shared_binding))
            task = context.get('frozen_instance_digest') or (digest(context['request']) if context.get('request') else context.get('owner_task_identity'))
            if not task:
                raise ValueError('provider context lacks owner task identity')
            immutable_json(self.root/'task_identity.json', {'task': task, 'skill_mode': context.get('skill_mode', 'off')})
            if context.get('skill_mode', 'off') not in ('on', 'off'):
                raise ValueError('unknown Skill treatment')
            from .skill_runtime import SKILL_ROOT
            if context.get('skill_mode', 'off') == 'off' and any(SKILL_ROOT in Path(e['path']).parents for e in self.spec['read_files']):
                raise ValueError('Skill-off provider source inventory exposes Skill files')
            limits = self.spec['limits']
            available = self.journal.limits['seconds'] - self.journal.totals()['seconds']
            timeout = number(context['agent_call_timeout_seconds'])
            token_cap = context.get('agent_token_allowance', limits['tokens_per_call'])
            if type(token_cap) is not int or token_cap < (0 if self.observe_tokens else 1) or timeout <= 0:
                raise ValueError('positive caller time/token allowances required')
            allocation = {'calls': 1, 'seconds': max(0, min(limits['seconds_per_call'], timeout, self.caller_seconds, available)),
                          'tokens': 0 if self.observe_tokens else min(limits['tokens_per_call'], token_cap)}
            ident, replay = self.journal.reserve(key, context, allocation)
            folder = self.root/('call_'+str(ident))
            if replay:
                row = next(r for r in self.journal.rows() if r['id'] == ident)
                if row['status'] == 'SERVICE_UNAVAILABLE':
                    error = verified_service_error(folder/'output',row['receipt']['delivered_context_digest'],
                        row['receipt']['returncode'],limits['max_output_bytes'])
                    if error is None or error.diagnostic != row['receipt']['service_error']:
                        raise ValueError('retained service failure changed')
                    self.last_receipt = dict(row['receipt'],status=row['status'],charged=row['charged'])
                    raise error
                if row['status'] == 'FORMAT_REJECTED':
                    error = verified_format_error(folder/'output', row['receipt']['delivered_context_digest'],
                        row['receipt']['usage'], row['receipt']['returncode'], limits['max_output_bytes'])
                    if error.diagnostic != row['receipt']['format_error']:
                        raise ValueError('retained format rejection changed')
                    self.last_receipt = dict(row['receipt'], status=row['status'], charged=row['charged'])
                    raise error
                if row['status'] != 'COMPLETE':
                    raise RuntimeError('prior call is not reusable: '+row['status'])
                result = load(folder/'response.json')
                if digest(result) != row['receipt']['response_digest']:
                    raise ValueError('retained provider response changed')
                self.last_receipt = dict(row['receipt'], status=row['status'], charged=row['charged'])
                return result
            started, process, status, response = time.monotonic(), None, 'ERROR', None
            format_error = service_error = None
            charged = dict(allocation)
            receipt = {'usage': None, 'usage_basis': 'unknown; full token reservation charged', 'returncode': None,
                       'provider_key': key, 'context_digest': digest(context), 'token_usage_complete':False}
            if self.observe_tokens:
                receipt.update(usage_basis='observation only; zero is a lower bound until a complete usage receipt',
                    token_mode='observe_only', token_usage_complete=False)
            try:
                folder.mkdir()
                output, argv, env, delivered, manifest = self._prepare(folder, context, allocation)
                receipt['delivered_context_digest'] = digest(delivered)
                receipt['source_view_digest'] = digest(manifest) if manifest is not None else None
                if allocation['seconds'] <= 0:
                    raise WorkflowBudgetExceeded('caller/provider time budget exhausted')
                def resources():
                    memory = process_memory_limits(self.spec)
                    resource.setrlimit(resource.RLIMIT_AS, (memory['address_space_bytes'],)*2)
                    if memory['data_bytes'] is not None:
                        resource.setrlimit(resource.RLIMIT_DATA, (memory['data_bytes'],)*2)
                    resource.setrlimit(resource.RLIMIT_FSIZE, (limits['max_output_bytes'],)*2)
                    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
                with (folder/'stdout.txt').open('wb') as out, (folder/'stderr.txt').open('wb') as err:
                    process = subprocess.Popen(argv, env=env, cwd=str(folder), stdout=out, stderr=err,
                                               start_new_session=True, preexec_fn=resources)
                    immutable_json(folder/'process.json', process_identity(process.pid) or {'exited_before_identity': True})
                    while process.poll() is None:
                        if time.monotonic()-started > allocation['seconds']:
                            raise TimeoutError('provider timeout')
                        files = list(output.rglob('*'))
                        if len(files) > 128 or any(p.is_symlink() for p in files) or sum(p.stat().st_size for p in files if p.is_file()) > limits['max_output_bytes']:
                            raise ValueError('redirected or oversized provider output')
                        time.sleep(.02)
                    receipt['returncode'] = process.returncode
                files = list(output.rglob('*'))
                if len(files) > 128 or any(p.is_symlink() for p in files) or sum(p.stat().st_size for p in files if p.is_file()) > limits['max_output_bytes']:
                    raise ValueError('redirected or oversized final provider output')
                self._validate_access()
                if manifest is not None:
                    from .proposal_access import verify_source_view
                    verify_source_view(folder/'inputs', manifest)
                read_receipt_path = output/'source_reads.json'
                if read_receipt_path.exists():
                    read_receipt = load(read_receipt_path, limits['max_output_bytes'])
                    if (read_receipt.get('schema_version') != 'source-read-receipt-v1' or
                            read_receipt.get('context_digest') != digest(delivered) or
                            read_receipt.get('source_view_digest') != receipt['source_view_digest']):
                        raise ValueError('source read receipt is not bound to this invocation')
                    receipt['source_read_receipt_sha256'] = file_digest(read_receipt_path)
                usage_path = output/'usage.json'
                if usage_path.exists():
                    usage = load(usage_path, limits['max_output_bytes'])
                    exact_fields(usage, {'context_digest', 'input_tokens', 'output_tokens', 'source'})
                    if usage['context_digest'] != digest(delivered) or not usage['source'] or any(
                            type(usage[k]) is not int or usage[k] < 0 for k in ('input_tokens', 'output_tokens')):
                        raise ValueError('unbound or invalid provider usage')
                    charged['tokens'] = usage['input_tokens'] + usage['output_tokens']
                    receipt.update(usage=usage, usage_basis='adapter-reported; not independently metered')
                    receipt['token_usage_complete'] = True
                    if not self.observe_tokens and charged['tokens'] > allocation['tokens']:
                        raise WorkflowBudgetExceeded('adapter exceeded token reservation; actual overrun retained')
                stop_path = output/'provider_stop.json'
                if stop_path.exists():
                    stop = load(stop_path,16384)
                    exact_fields(stop,{'context_digest','kind','reason'})
                    if stop['context_digest'] != digest(delivered) or stop['kind'] not in ('budget','timeout','protocol') or not isinstance(stop['reason'],str):
                        raise ValueError('invalid provider stop receipt')
                    receipt['provider_stop'] = stop
                    if stop['kind'] == 'budget':
                        raise WorkflowBudgetExceeded('provider stopped live before more work: '+stop['reason'])
                service_error = verified_service_error(output,digest(delivered),process.returncode,limits['max_output_bytes'])
                if service_error is not None:
                    raise service_error
                if not usage_path.exists() and self.spec['usage_required']:
                    raise ValueError('required provider usage missing; no zero-cost assumption')
                if time.monotonic()-started > allocation['seconds']:
                    raise WorkflowBudgetExceeded('provider completed outside reserved time')
                if (output/'proposal_error.json').exists():
                    raise verified_format_error(output, digest(delivered), receipt['usage'],
                                                process.returncode, limits['max_output_bytes'])
                if process.returncode:
                    raise RuntimeError('isolated provider failed; no unsandboxed fallback; see stderr')
                response = load(output/'proposal.json', limits['max_output_bytes'])
                if not isinstance(response, dict):
                    raise ValueError('structured proposal object required')
                immutable_json(folder/'response.json', response)
                receipt['response_digest'] = digest(response)
                status = 'COMPLETE'
            except ProposalFormatError as exc:
                format_error = exc
                receipt.update(format_error=exc.diagnostic, error=str(exc))
                status = 'FORMAT_REJECTED'
            except ProviderServiceError as exc:
                service_error = exc
                # This registered failed-turn profile explicitly has an
                # unknown tail. A stray usage.json cannot make it exact or
                # refund an enforcement-mode reservation.
                receipt.update(service_error=exc.diagnostic,error=str(exc),token_usage_complete=False)
                if not self.observe_tokens:
                    charged['tokens']=max(charged['tokens'],allocation['tokens'])
                status = 'SERVICE_UNAVAILABLE'
            except Exception as exc:
                receipt['error'] = '{}: {}'.format(type(exc).__name__, exc)
                raise
            finally:
                if process is None:
                    # _prepare has no model subprocess. Refuse bad admission
                    # without fabricating token consumption from a reservation.
                    charged['tokens'] = 0
                    receipt['usage_basis'] = 'owner admission failed before provider process; no model invoked'
                    receipt['token_usage_complete'] = True
                if process is not None:
                    if process.poll() is None:
                        os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                    receipt['returncode'] = process.returncode
                # A cancellation/timeout may leave only a live lower bound. It
                # is not a complete zero-cost receipt, nor capped at reservation.
                checkpoint = folder/'output'/'usage_checkpoint.json'
                if receipt['usage'] is None and checkpoint.is_file():
                    try:
                        live = load(checkpoint, 16384)
                        if (live['context_digest'] != receipt.get('delivered_context_digest') or
                                any(type(live[k]) is not int or live[k] < 0
                                    for k in ('input_tokens', 'output_tokens'))):
                            raise ValueError('unbound live usage checkpoint')
                        charged['tokens'] = max(charged['tokens'], live['input_tokens']+live['output_tokens'])
                        receipt.update(usage_checkpoint=live,
                            usage_basis='max(reservation, observed lower bound); interrupted tail unknown')
                        if self.observe_tokens:
                            receipt['usage_basis'] = 'observed lower bound only; interrupted tail unknown, not zero cost'
                    except Exception as checkpoint_error:
                        receipt['checkpoint_error'] = str(checkpoint_error)
                charged['seconds'] = time.monotonic()-started
                if (format_error or service_error) and charged['seconds'] > allocation['seconds']:
                    status = 'BUDGET_EXCEEDED'
                self.caller_seconds -= charged['seconds']
                receipt['allocation'] = allocation
                self.last_receipt = dict(receipt, status=status, charged=charged)
                immutable_json(folder/'receipt.json', dict(receipt, status=status, charged=charged))
                self.journal.finish(ident, status, charged, receipt)
            if status == 'BUDGET_EXCEEDED':
                raise WorkflowBudgetExceeded('format recovery exhausted provider time budget')
            if format_error:
                raise format_error
            if service_error:
                raise service_error
            return response

    def _prepare(self, folder, context, allocation):
        output = folder/'output'
        output.mkdir()
        immutable_json(folder/'owner_context.json', context)
        manifest = None
        if 'candidate_access' in self.spec:
            from .proposal_access import materialize_source_view
            context, manifest = materialize_source_view(folder/'inputs', context, self.spec['candidate_access'], (self.root,))
        if self.spec.get('model_delivery'):
            from .model_context import compact_context
            context = compact_context(context, self.spec['model_delivery']['max_bytes'])
        immutable_json(folder/'context.json', context)
        argv = ['/usr/bin/bwrap', '--unshare-all', '--die-with-parent', '--new-session']
        if self.spec['network'] == 'owner_authorized_host':
            argv += ['--share-net']
        for path in self.spec['runtime_roots']:
            argv += ['--ro-bind', path, path]
        for entry in self.spec['read_files']:
            argv += ['--ro-bind', entry['path'], entry['path']]
        if manifest is not None:
            argv += ['--ro-bind', str(folder/'inputs'), '/inputs']
        argv += ['--proc', '/proc', '--dev', '/dev', '--tmpfs', '/tmp', '--tmpfs', '/runtime', '--bind', str(output), '/out',
                 '--ro-bind', str(folder/'context.json'), '/context.json', '--chdir', '/out']
        env = dict(self.spec['environment'], PATH='/usr/bin:/bin', CBA_CONTEXT_PATH='/context.json',
                   CBA_PROPOSAL_PATH='/out/proposal.json', CBA_USAGE_PATH='/out/usage.json',
                   CBA_TOKEN_ALLOWANCE=str(allocation['tokens']), CBA_CONTEXT_DIGEST=digest(context),
                   CBA_CALL_SECONDS=str(allocation['seconds']),
                   CBA_SKILL_MODE=context.get('skill_mode', 'off'))
        if context.get('skill_mode') == 'on':
            from .skill_runtime import export_skill
            export_skill(folder/'skill', expected_digest=context['skill']['bundle_digest'])
            argv += ['--ro-bind', str(folder/'skill'), '/skill']
            env['CBA_SKILL_DIR'] = '/skill'
        elif context.get('skill') or context.get('procedures'):
            raise ValueError('Skill-off context contains Skill material')
        argv += ['--'] + self.spec['argv']
        immutable_json(folder/'launch.json', {'argv': argv, 'context_digest': digest(context),
            'network': self.spec['network'], 'read_files': self.spec['read_files']})
        return output, argv, env, context, manifest

    def reconcile(self, ident):
        from .workflow_budget import reconcile_stopped
        with self.journal.writer():
            folder = self.root/('call_'+str(ident))
            if (folder/'receipt.json').exists():
                value = load(folder/'receipt.json')
                status, charged = value.pop('status'), value.pop('charged')
                if status == 'COMPLETE' and digest(load(folder/'response.json')) != value['response_digest']:
                    raise ValueError('retained provider response changed')
                self.journal.finish(ident, status, charged, value)
            else:
                reconcile_stopped(self.journal, ident, folder/'process.json')
