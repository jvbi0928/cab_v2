"""Bounded initial construction before SceneSession's existing verification loop.

The agent supplies file CONTENT and bindings, never executable permissions.
The execution owner supplies exact writable paths and a frozen command plan.
"""
import ast
import copy
import json
from pathlib import Path
import time
import uuid

from .agent_run import build_scene_agent_context
from .capability_graph.adapter_check import validate_mapping_bindings
from .contracts.scene_package import (approved_file, digest, file_digest, immutable_json, inside,
                                      number, validate_instance)
from .scene_verifier.session import BudgetExhausted, SceneSession, fingerprint_inputs
from .skill_runtime import skill_treatment
from .contracts.strict_io import load
from .workflow_budget import WorkflowJournal, WorkflowBudgetExceeded
from .proposal_protocol import ProposalFormatError
from .provider_service import ProviderServiceError
from .scene_verifier.versioning import checker_code_digest


def _relative(value):
    if not isinstance(value, str):
        raise ValueError("normalized non-root relative candidate path required")
    path = Path(value)
    if not isinstance(value, str) or not value or path.is_absolute() or ".." in path.parts or str(path) != value or value == ".":
        raise ValueError("normalized non-root relative candidate path required")
    return path


class SceneConstruction:
    def __init__(self, root, instance, repository_root, policy, skill_mode="on"):
        validate_instance(instance)
        self.instance, self.policy = copy.deepcopy(instance), copy.deepcopy(policy)
        self.repository = Path(repository_root).resolve()
        self.root = Path(root).resolve()
        self.treatment = skill_treatment(skill_mode)
        self.skill_mode = skill_mode
        self.calls, self.seconds, self.contexts, self.events = 0, 0., [], []
        self._validate_policy()
        self.root.mkdir(parents=True, exist_ok=False)
        self.namespace = self.repository / _relative(policy["candidate_namespace"]) / uuid.uuid4().hex
        if not inside(self.namespace, self.repository) or any(p.is_symlink() for p in self.namespace.parents if inside(p, self.repository)):
            raise ValueError("candidate namespace escaped repository or follows a symlink")
        if inside(self.root, self.namespace) or inside(self.namespace, self.root):
            raise ValueError("authority records and generated candidate files must be separate")
        self.namespace.mkdir(parents=True, exist_ok=False)
        self.authority = {"frozen_instance.json": self.instance, "build_policy.json": self.policy, "skill_treatment.json": self.treatment}
        for name,value in self.authority.items():
            immutable_json(self.root / name, value)
        self.baseline = {name: file_digest(entry["path"]) for name,entry in self.policy["dependencies"].items()}
        self.identity = {'schema_version': 'construction-recovery-v1', 'repository': str(self.repository),
                         'namespace': str(self.namespace), 'authority_digest': digest(self.authority),
                         'checker_digest': checker_code_digest(), 'dependencies': self.baseline}
        immutable_json(self.root/'construction_identity.json', self.identity)
        self._open_budget()

    def _open_budget(self):
        self.journal = WorkflowJournal(self.root/'construction_budget', self.identity,
            {'calls': self.instance['budgets']['max_agent_calls'], 'seconds': self.instance['budgets']['max_agent_seconds']})
        self.calls, self.seconds = self.journal.totals()['calls'], self.journal.totals()['seconds']

    @classmethod
    def resume(cls, root):
        """Reopen current-code owner state; never refund unresolved work."""
        owner = object.__new__(cls)
        owner.root = Path(root).absolute()
        if any(p.is_symlink() for p in (owner.root,) + tuple(owner.root.parents)):
            raise ValueError('redirected construction root')
        owner.identity = load(owner.root/'construction_identity.json')
        owner.repository, owner.namespace = Path(owner.identity['repository']), Path(owner.identity['namespace'])
        owner.authority = {name: load(owner.root/name) for name in ('frozen_instance.json', 'build_policy.json', 'skill_treatment.json')}
        if digest(owner.authority) != owner.identity['authority_digest'] or checker_code_digest() != owner.identity['checker_digest']:
            raise ValueError('construction authority or implementation changed; explicit migration required')
        owner.instance, owner.policy, owner.treatment = [owner.authority[k] for k in ('frozen_instance.json', 'build_policy.json', 'skill_treatment.json')]
        owner.skill_mode = owner.treatment['skill_mode']
        owner.baseline = owner.identity['dependencies']
        owner._validate_policy()
        owner.events = [load(p) for p in sorted((owner.root/'events').glob('*.json'), key=lambda p: int(p.stem))]
        owner.contexts = [{'path': p.relative_to(owner.root).as_posix(), 'sha256': file_digest(p)}
                          for p in sorted((owner.root/'contexts').glob('*.json'), key=lambda p: int(p.stem))]
        owner._open_budget()
        owner._audit()
        return owner

    def _validate_policy(self):
        p = self.policy
        if p.get("schema_version") != "scene-construction-v1" or not p.get("dependency_inventory_confirmed"):
            raise ValueError("reviewed construction policy and dependency inventory required")
        _relative(p["candidate_namespace"])
        if type(p["max_generated_bytes"]) is not int or p["max_generated_bytes"] <= 0:
            raise ValueError("positive explicit generated-file size budget required")
        if not p["files"] or set(p["files"]).intersection(p["dependencies"]):
            raise ValueError("distinct nonempty generated-file IDs required")
        paths = []
        for entry in p["files"].values():
            path = _relative(entry["path"])
            if entry["category"] not in ("config", "source") or path.suffix not in (".json", ".py"):
                raise ValueError("initial construction supports approved JSON configs and Python driver files only")
            if entry["category"] == "config" and path.suffix != ".json":
                raise ValueError("configuration must be JSON")
            paths.append(path)
        if len(set(paths)) != len(paths) or any(a in b.parents for a in paths for b in paths if a != b):
            raise ValueError("overlapping generated-file destinations")
        allowed_assets = {a["sha256"] for a in self.instance["assets"] if a["asset_id"] in self.instance["access"]["construction_asset_ids"]}
        categories = {e["category"] for e in p["files"].values()} | {e["category"] for e in p["dependencies"].values()}
        if not {"config","source","executable"}.issubset(categories):
            raise ValueError("config, source and executable must be inventoried before construction")
        for entry in p["dependencies"].values():
            path = Path(entry["path"])
            if path.is_symlink() or not path.is_file() or file_digest(path) != entry["sha256"]:
                raise ValueError("construction dependency missing, redirected or changed")
            if entry["category"] == "asset" and entry["sha256"] not in allowed_assets:
                raise ValueError("nonconstruction asset cannot be exposed to builder")
        if p.get("evidence_basis") not in ("synthetic_fixture", "measured_solver_run"):
            raise ValueError("explicit construction evidence basis required")
        if p["plan"].get("evidence_basis") != p["evidence_basis"]:
            raise ValueError("construction and execution evidence basis must agree")
        if 'material_review' in p:
            from .material_review import validate_material_review
            validate_material_review(p['material_review'], p['dependencies'], p['files'])

    def _audit(self):
        if skill_treatment(self.skill_mode) != self.treatment:
            raise ValueError("Skill treatment changed during construction")
        for name,value in self.authority.items():
            path = self.root / name
            if path.is_symlink() or json.loads(path.read_text()) != value:
                raise ValueError("construction authority record changed")
        if any(file_digest(self.policy["dependencies"][key]["path"]) != sha for key,sha in self.baseline.items()):
            raise ValueError("agent directly changed an inventoried repository dependency")
        for entry in self.contexts:
            if file_digest(approved_file(self.root, entry["path"])) != entry["sha256"]:
                raise ValueError("construction context record changed")
        for index,event in enumerate(self.events):
            if json.loads((self.root / "events" / (str(index)+".json")).read_text()) != event:
                raise ValueError("construction event record changed")
        if hasattr(self, 'journal'):
            for row in self.journal.rows():
                if digest(load(self.root/'contexts'/(str(row['id'])+'.json'))) != row['request']:
                    raise ValueError('durable construction context changed')

    def _event(self, kind, value):
        row = {"event": kind, "details": copy.deepcopy(value), "sequence": len(self.events)}
        immutable_json(self.root / "events" / (str(len(self.events))+".json"), row)
        self.events.append(row)

    def context(self, candidate, feedback=None):
        from .proposal_access import source_inventory
        context = build_scene_agent_context(self.instance, skill_mode=self.skill_mode)
        context["task_type"] = "initial_scene_construction"
        context["proposal_contract"] = {
            "type": "construction (or investigation)", "required_fields": ["type", "instance_digest", "files", "mapping", "capabilities"],
            "files": "exact approved file_id -> UTF-8 content, not paths or shell commands",
            "source_refs": "real repository-relative source anchors with actual sha256, symbol and line",
            "boundary": "no direct writes, no execution, no PASS; owner supplies all command permissions"}
        context.update(repository_root=str(self.repository), candidate_directory=str(candidate),
                       candidate_relative=candidate.relative_to(self.repository).as_posix(),
                       construction_policy=copy.deepcopy(self.policy), construction_feedback=feedback,
                       source_inventory=source_inventory(self.policy['dependencies']),
                       agent_call_timeout_seconds=self.instance["budgets"]["max_agent_seconds"] - self.seconds)
        from .capability_graph.operations import contract_context
        context['capability_contract'] = contract_context(self.policy.get('required_operations'))
        from .capability_graph.adapter_check import mapping_contract_context
        context['mapping_contract'] = mapping_contract_context()
        from .scene_verifier.observer_registry import native_mapping_context
        native = native_mapping_context(self.policy['plan'], self.repository)
        if native:
            from .capability_graph.native_binding import native_binding_contract
            context['native_binding_contract'] = native_binding_contract(native['profile'], native['observer'])
        return context

    def _admit(self, proposal, candidate, recovering=False):
        if not isinstance(proposal, dict) or set(proposal) != {"type","instance_digest","files","mapping","capabilities"} or proposal["type"] != "construction":
            raise ValueError("exact construction proposal fields required; agent may not supply execution authority")
        if proposal["instance_digest"] != self.instance["instance_digest"] or set(proposal["files"]) != set(self.policy["files"]):
            raise ValueError("construction must match frozen instance and complete file allowlist")
        payloads = {}
        for key,content in proposal["files"].items():
            if not isinstance(content, str):
                raise ValueError("generated content must be a UTF-8 string")
            payloads[key] = content.encode("utf-8")
            if self.policy["files"][key]["path"].endswith(".json"):
                digest(json.loads(content))  # finite canonical JSON only
            else:
                ast.parse(content)  # syntax only; not a security sandbox
        if sum(len(v) for v in payloads.values()) > self.policy["max_generated_bytes"]:
            raise ValueError("generated contents exceed frozen size budget")
        runtime = self.policy['plan'].get('python_runtime')
        if runtime:
            from .python_runtime import validate_driver
            validate_driver(proposal['files'][runtime['driver_file_id']],runtime)
        if 'material_review' in self.policy:
            from .material_review import check_material_bindings
            check_material_bindings(self.policy['material_review'], proposal['files'])
        if any(candidate.iterdir()) and not recovering:
            raise ValueError("agent wrote files directly into candidate directory")
        if recovering:
            allowed = {candidate/entry['path'] for entry in self.policy['files'].values()}
            allowed_dirs = {p for file in allowed for p in file.parents if p != candidate and inside(p, candidate)}
            if any(p.is_symlink() or p not in allowed | allowed_dirs for p in candidate.rglob('*')):
                raise ValueError('unexpected files in interrupted construction candidate')
        inputs = copy.deepcopy(self.policy["dependencies"])
        for key,payload in payloads.items():
            definition = self.policy["files"][key]
            path = candidate / definition["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            if recovering and path.exists():
                if path.is_symlink() or path.read_bytes() != payload:
                    raise ValueError('interrupted candidate differs from retained proposal')
            else:
                with path.open("xb") as stream:
                    stream.write(payload)
            inputs[key] = {"path": str(path), "category": definition["category"]}
        def resolve(value):
            if isinstance(value, str):
                value = value.replace("{candidate_dir}", str(candidate))
                for key,entry in inputs.items():
                    value = value.replace("{input:"+key+"}", str(entry["path"]))
                return value
            if isinstance(value, list):
                return [resolve(v) for v in value]
            if isinstance(value, dict):
                return {k:resolve(v) for k,v in value.items()}
            return value
        plan = resolve(self.policy["plan"])
        from .scene_verifier.observer_registry import native_mapping_context
        binding = validate_mapping_bindings(self.instance, proposal["mapping"], proposal["capabilities"], self.repository,
                                            self.policy.get('required_operations'), native_mapping_context(plan, self.repository),
                                            source_roots=plan.get('repository_profile', {}).get('roots'))
        immutable_json(self.root/'readiness'/(candidate.name+'.json'), binding)
        if not binding["valid"]:
            raise ValueError("constructed source/mapping bindings invalid: " + json.dumps(binding["issues"]))
        fingerprint_inputs(inputs)
        # Validate the same execution plan without running a subprocess or
        # creating a second set of acceptance rules/temporary permits.
        probe = object.__new__(SceneSession)
        probe.instance, probe.budgets, probe.files, probe.plan, probe.root = self.instance, self.instance["budgets"], inputs, plan, self.root
        probe.repository_root = self.repository
        probe.mapping_definition = proposal['mapping']
        probe._validate_plan()
        return {"input_files": inputs, "mapping": proposal["mapping"], "capabilities": proposal["capabilities"], "plan": plan}

    def run(self, provider, run_after_build=False, repair_provider=None):
        with self.journal.writer():
            return self._run(provider, run_after_build, repair_provider)

    def _run(self, provider, run_after_build, repair_provider):
        feedback, admitted, pending_service_retry = None, None, None
        try:
            if not self.policy.get("agent_isolation_reviewed"):
                raise ValueError("external builder read/write isolation must be reviewed before invocation")
            if (self.root/'construction_record.json').exists():
                return self._handoff(load(self.root/'construction_record.json'), run_after_build, repair_provider)
            # Read durable responses in order before considering any new call.
            index = 0
            while True:
                self._audit()
                rows = self.journal.rows()
                recovering = index < len(rows)
                number = index+1
                candidate = self.namespace/('call_'+str(number))
                admission = self.root/'admissions'/(str(number)+'.json')
                if recovering:
                    row = rows[index]
                    if row['status'] == 'RESERVED':
                        raise RuntimeError('construction call unresolved; explicit reconciliation required')
                    if row['status'] == 'FORMAT_REJECTED':
                        feedback = ProposalFormatError(row['receipt']['format_error']).feedback()
                        if load(admission) != feedback:
                            raise ValueError('retained format admission changed')
                        index += 1
                        continue
                    if row['status']=='SERVICE_UNAVAILABLE':
                        binding=load(self.root/'provider_bindings'/(str(number)+'.json'))
                        if (not hasattr(provider,'next_service_retry') or str(provider.root)!=binding['provider_root'] or
                                digest(provider.spec)!=binding['provider_spec_digest']):
                            raise RuntimeError('service recovery requires the original bound provider')
                        plan=provider.next_service_retry(binding['provider_key'])
                        if not plan['allowed']: raise RuntimeError(plan['reason'])
                        pending_service_retry=plan
                        index+=1
                        continue
                    if row['status'] != 'COMPLETE':
                        raise RuntimeError('prior construction call is not recoverable: '+row['status'])
                    context_path = self.root/'contexts'/(str(number)+'.json')
                    if file_digest(context_path) != row['receipt']['context_sha256']:
                        raise ValueError('retained construction context changed')
                    proposal = load(self.root/'responses'/(str(number)+'.json'))
                    if digest(proposal) != row['receipt']['proposal_digest']:
                        raise ValueError('retained construction proposal changed')
                    if admission.exists():
                        feedback = load(admission)
                        if feedback['status'] != 'ADMITTED':
                            index += 1
                            continue
                else:
                    if self.calls >= self.instance['budgets']['max_agent_calls'] or self.seconds >= self.instance['budgets']['max_agent_seconds']:
                        raise BudgetExhausted('initial construction exhausted shared agent budget')
                    if provider is None:
                        raise ValueError('a proposal provider is required for a new construction call')
                    # A crash may leave the empty candidate/context before the
                    # durable reservation. No subprocess has authority yet.
                    candidate.mkdir(exist_ok=True)
                    if candidate.is_symlink() or any(candidate.iterdir()):
                        raise ValueError('unreserved candidate is not an empty owner directory')
                    context = self.context(candidate, feedback)
                    path = immutable_json(self.root/'contexts'/(str(number)+'.json'), context)
                    entry = {'path': path.relative_to(self.root).as_posix(), 'sha256': file_digest(path)}
                    if entry not in self.contexts:
                        self.contexts.append(entry)
                    key = 'construction_'+digest({'root': str(self.root), 'call': number})
                    service_retry=pending_service_retry
                    pending_service_retry=None
                    if service_retry is not None: key=service_retry['key']
                    binding = {'provider_key': key, 'context_sha256': file_digest(path),
                               'provider_root': str(provider.root) if hasattr(provider, 'invoke') else None,
                               'provider_spec_digest': digest(provider.spec) if hasattr(provider, 'spec') else None}
                    immutable_json(self.root/'provider_bindings'/(str(number)+'.json'), binding)
                    allocation = {'calls': 1, 'seconds': self.instance['budgets']['max_agent_seconds']-self.seconds}
                    ident, _ = self.journal.reserve('call_'+str(number), context, allocation)
                    started, status = time.monotonic(), 'ERROR'
                    service_error=None
                    receipt = {'context_sha256': file_digest(path)}
                    try:
                        if service_retry is not None:
                            proposal=provider.invoke(copy.deepcopy(context),key,retry_of=service_retry['previous_key'])
                        else:
                            proposal = provider.invoke(copy.deepcopy(context), key) if hasattr(provider, 'invoke') else provider(copy.deepcopy(context))
                        immutable_json(self.root/'responses'/(str(number)+'.json'), proposal)
                        receipt['proposal_digest'] = digest(proposal)
                        status = 'COMPLETE'
                    except ProposalFormatError as exc:
                        receipt.update(error=str(exc), format_error=exc.diagnostic)
                        status = 'FORMAT_REJECTED'
                        feedback = exc.feedback()
                        immutable_json(admission, feedback)
                        self._event('construction_format_rejected', feedback)
                    except ProviderServiceError as exc:
                        service_error=exc
                        receipt.update(error=str(exc),service_error=exc.diagnostic)
                        status='SERVICE_UNAVAILABLE'
                    except Exception as exc:
                        receipt['error'] = '{}: {}'.format(type(exc).__name__, exc)
                        raise
                    finally:
                        charged = {'calls': 1, 'seconds': time.monotonic()-started}
                        if charged['seconds'] > allocation['seconds']:
                            status = 'BUDGET_EXCEEDED'
                        immutable_json(self.root/'call_receipts'/(str(number)+'.json'), {'status': status, 'charged': charged, 'receipt': receipt})
                        self.journal.finish(ident, status, charged, receipt)
                        self.calls, self.seconds = self.journal.totals()['calls'], self.journal.totals()['seconds']
                    if status == 'BUDGET_EXCEEDED':
                        raise BudgetExhausted('initial construction exhausted shared agent time')
                    if status == 'FORMAT_REJECTED':
                        index += 1
                        continue
                    if status=='SERVICE_UNAVAILABLE':
                        plan=provider.next_service_retry(key) if hasattr(provider,'next_service_retry') else {'allowed':False}
                        if not plan['allowed']: raise service_error
                        pending_service_retry=plan
                        index+=1
                        continue
                self._audit()
                if self.seconds > self.instance["budgets"]["max_agent_seconds"]:
                    raise BudgetExhausted("initial construction exhausted shared agent time")
                if any(candidate.iterdir()) and not recovering:
                    raise ValueError("agent directly wrote candidate files; only proposals are allowed")
                if not recovering:
                    self._event("construction_proposal", proposal)
                if isinstance(proposal, dict) and proposal.get("type") == "investigation":
                    feedback = {"status": "INVESTIGATION_ONLY", "findings": proposal}
                    immutable_json(admission, feedback)
                    index += 1
                    continue
                try:
                    admitted = self._admit(proposal, candidate, recovering=recovering)
                    immutable_json(admission, {'status': 'ADMITTED', 'candidate_digest': digest(admitted)})
                    break
                except (ValueError, TypeError, KeyError, SyntaxError, OSError) as exc:
                    if recovering and admission.exists() and load(admission)['status'] == 'ADMITTED':
                        raise  # Previously admitted files were altered; no new attempt.
                    feedback = {"status": "REJECTED", "reason": str(exc)}
                    immutable_json(admission, feedback)
                    if not recovering:
                        self._event("construction_rejected", feedback)
                index += 1
            if admitted is None:
                raise BudgetExhausted("initial construction exhausted shared agent calls")
            record = self._summary("BUILT", "candidate admitted; runtime correctness not yet established")
            record["candidate"] = admitted
            record["candidate_input_fingerprint"] = fingerprint_inputs(admitted["input_files"])
            immutable_json(self.root / "construction_record.json", record)
            return self._handoff(record, run_after_build, repair_provider)
        except (BudgetExhausted, ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
            record = self._summary("BUDGET_EXHAUSTED" if isinstance(exc, (BudgetExhausted, WorkflowBudgetExceeded)) else "ERROR", str(exc))
            return self._save_summary(record)

    def _handoff(self, record, run_after_build, repair_provider):
        self._audit()
        if record['agent_calls'] != self.calls or record['agent_seconds'] != self.seconds:
            raise ValueError('construction record budget differs from durable journal')
        admitted = record['candidate']
        approval = load(self.root/'admissions'/(str(self.calls)+'.json'))
        if approval['status'] != 'ADMITTED' or approval['candidate_digest'] != digest(admitted):
            raise ValueError('construction record differs from admitted proposal')
        root = self.root/'scene_run'
        if not root.exists() and fingerprint_inputs(admitted['input_files']) != record['candidate_input_fingerprint']:
            raise ValueError('constructed inputs changed before runtime handoff')
        if run_after_build:
            if (root/'run_card.json').exists():
                raise ValueError('completed native session is immutable; use explicit evidence re-audit')
            session = (SceneSession.resume(root) if root.exists() else SceneSession(root, self.instance, admitted['input_files'], admitted['mapping'],
                       admitted['capabilities'], admitted['plan'], self.repository, skill_mode=self.skill_mode,
                       construction_record=self.root/'construction_record.json'))
            try:
                result = session.run(repair_provider)
            except (BudgetExhausted, ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
                # A failed final report is not an unexecuted construction.
                # Preserve the live session's charged work without pretending
                # that its acceptance/record graph was finalized successfully.
                failed=dict(record,status='BUDGET_EXHAUSTED' if isinstance(exc,(BudgetExhausted,WorkflowBudgetExceeded)) else 'ERROR',
                    reason='{}: {}'.format(type(exc).__name__,exc),scene_run_dir=str(session.root),
                    runtime_handoff_incomplete=True,construction_agent_calls=self.calls,construction_agent_seconds=self.seconds,
                    agent_calls=session.agent_calls,agent_seconds=session.agent_seconds,
                    solver_executions=session.solver_executions,solver_seconds=session.solver_seconds,
                    repair_attempts=session.attempts,
                    skill_context_calls=session.initial_skill_calls+len(session.skill_context_digests))
                return self._save_summary(failed)
            record = dict(record, status=result['status'], reason=result['reason'],
                          construction_agent_calls=self.calls, construction_agent_seconds=self.seconds,
                          scene_run_dir=str(session.root), scene_result=result)
            for key in ('agent_calls', 'agent_seconds', 'skill_context_calls', 'solver_executions', 'solver_seconds', 'repair_attempts'):
                record[key] = result[key]
        return self._save_summary(record)

    def _save_summary(self, record):
        path = self.root/'build_summary.json'
        if path.exists() and load(path) != record:
            folder = self.root/'resume_summaries'
            path = folder/(str(len(list(folder.glob('*.json')))+1)+'.json')
        immutable_json(path, record)
        return record

    def reconcile_call(self, ident, provider=None):
        """Complete a settlement only from a retained owner receipt.

        If the parent receipt is absent, only an already bound isolated runner's
        settled call can recover the response. Unknown parent time is charged
        in full. Never launch a replacement call during reconciliation.
        """
        with self.journal.writer():
            self._audit()
            row = next((r for r in self.journal.rows() if r['id'] == ident), None)
            if row is None:
                raise ValueError('unknown construction reservation')
            saved = self.root/'call_receipts'/(str(ident)+'.json')
            if not saved.exists():
                from .proposal_provider import IsolatedProposalCommand
                from .shared_proposal_budget import SharedProposalCommand
                binding = load(self.root/'provider_bindings'/(str(ident)+'.json'))
                if (not isinstance(provider, (IsolatedProposalCommand, SharedProposalCommand)) or
                        str(provider.root) != binding['provider_root'] or digest(provider.spec) != binding['provider_spec_digest']):
                    raise ValueError('recovery requires the bound isolated provider; unknown launch remains charged')
                context_path = self.root/'contexts'/(str(ident)+'.json')
                if file_digest(context_path) != binding['context_sha256']:
                    raise ValueError('bound construction context changed')
                context = load(context_path)
                child = next((r for r in provider.journal.rows() if r['key'] == binding['provider_key']), None)
                if child is None:
                    raise ValueError('provider launch state unknown; no automatic replacement call')
                if child['request'] != digest(context):
                    raise ValueError('provider call belongs to a different construction context')
                if child['status'] == 'RESERVED':
                    provider.reconcile(child['id'])
                    child = next(r for r in provider.journal.rows() if r['id'] == child['id'])
                charged = dict(row['reserved'])
                # A measured child overrun is never hidden by a smaller parent
                # reservation, even when parent elapsed time was lost.
                charged['seconds'] = max(charged['seconds'], child['charged']['seconds'])
                receipt = {'context_sha256': binding['context_sha256'],
                           'recovery': 'settled provider call reused; unknown parent time fully charged',
                           'provider_key': binding['provider_key'], 'provider_receipt_digest': digest(child)}
                status = 'INTERRUPTED'
                if child['status'] == 'COMPLETE':
                    proposal = provider.invoke(context, binding['provider_key'])  # verified replay only
                    immutable_json(self.root/'responses'/(str(ident)+'.json'), proposal)
                    receipt['proposal_digest'] = digest(proposal)
                    status = 'COMPLETE'
                if charged['seconds'] > row['reserved']['seconds']:
                    status = 'BUDGET_EXCEEDED'
                immutable_json(saved, {'status': status, 'charged': charged, 'receipt': receipt})
            value = load(saved)
            if value['status'] == 'COMPLETE':
                proposal = load(self.root/'responses'/(str(ident)+'.json'))
                if digest(proposal) != value['receipt']['proposal_digest']:
                    raise ValueError('retained construction proposal changed')
            if file_digest(self.root/'contexts'/(str(ident)+'.json')) != value['receipt']['context_sha256']:
                raise ValueError('retained construction context changed')
            self.journal.finish(ident, value['status'], value['charged'], value['receipt'])
            self.calls, self.seconds = self.journal.totals()['calls'], self.journal.totals()['seconds']

    def _summary(self, status, reason):
        return {"status": status, "reason": reason, "instance_digest": self.instance["instance_digest"],
                "agent_calls": self.calls, "agent_seconds": self.seconds, "contexts": self.contexts,
                "contexts_scope": "initial_construction_only; repair contexts are in scene_run/agent_contexts",
                "skill_context_calls": len(self.contexts) if self.skill_mode == "on" else 0,
                "skill_mode": self.skill_mode, "treatment_digest": digest(self.treatment),
                "solver_executions": 0, "repair_attempts": 0, "evidence_basis": self.policy["evidence_basis"],
                "trust_boundary": "review marker and hashes do not implement OS isolation"}
