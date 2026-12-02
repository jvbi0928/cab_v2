"""Execution-owner state machine for frozen scene tasks.

One instance owns counters, subprocesses, input snapshots, observations and
permits. An agent returns proposals, never status grants. A new session cannot
overwrite an old directory. Explicit resume retains durable reservations and
rejects changed authority or an unaccounted running subprocess.
"""
import copy
import datetime
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import uuid

from ..capability_graph.adapter_check import validate_mapping_bindings
from ..contracts.scene_package import (STAGES, digest, file_digest, immutable_json,
                                       inside, number, validate_instance)
from ..utils import write_json
from ..workflow_budget import WorkflowBudgetExceeded
from ..provider_service import ProviderServiceError
from .checks import build_diagnostic_feedback, evaluate_checks, write_check_reports
from .observations import extract_observations
from .skill_handoff import repairable_check_ids, select_procedures, validate_patch
from .ledger import RepairLedger, LedgerBudgetExhausted, atomic_projection, serialized


# Process-local epoch keeps nanoseconds within the exact JSON integer range.
# A resumed/new process has a different domain; do not subtract across domains.
_EVENT_CLOCK_PID = None
_EVENT_CLOCK_DOMAIN = None
_EVENT_CLOCK_ORIGIN = None


def event_timestamp():
    global _EVENT_CLOCK_PID, _EVENT_CLOCK_DOMAIN, _EVENT_CLOCK_ORIGIN
    if _EVENT_CLOCK_PID != os.getpid():
        _EVENT_CLOCK_PID = os.getpid()
        _EVENT_CLOCK_DOMAIN = uuid.uuid4().hex
        _EVENT_CLOCK_ORIGIN = time.monotonic_ns()
    return {"timestamp_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "monotonic_ns": time.monotonic_ns() - _EVENT_CLOCK_ORIGIN,
            "clock_domain_id": _EVENT_CLOCK_DOMAIN}


class BudgetExhausted(RuntimeError):
    pass


def fingerprint_inputs(files):
    records = {}
    for key, entry in sorted(files.items()):
        path = Path(entry["path"])
        if path.is_symlink() or not path.is_file():
            raise ValueError("missing or symlink input: " + key)
        records[key] = {"path": str(path.resolve()), "category": entry["category"], "sha256": file_digest(path)}
    if not records or not {"config", "source", "executable"}.issubset({r["category"] for r in records.values()}):
        raise ValueError("explicit config, source and executable dependency inventory required")
    return records


def invalidate_evidence(change_kind):
    if change_kind == "extractor_only":
        return {"invalidate": ["observations", "checks", "permits"], "reuse": ["raw_outputs"], "new_solver_required": False}
    if change_kind in ("camera_only", "report_only"):
        return {"invalidate": ["visuals", "dependent_checks"], "reuse": ["raw_outputs", "nonvisual_observations"], "new_solver_required": False}
    if change_kind == "protocol":
        return {"invalidate": ["evaluation_version"], "reuse": ["raw_outputs_for_separate_reaudit"], "task_repair": False}
    return {"invalidate": ["loaded_state", "dynamic_outputs", "observations", "checks", "permits"],
            "reuse": ["unchanged_asset_source_evidence"], "new_solver_required": True}


def validate_checkpoint(checkpoint, candidate_digest, executable_digest, time_base):
    return bool(checkpoint.get("candidate_digest") == candidate_digest and
                checkpoint.get("executable_digest") == executable_digest and
                checkpoint.get("time_base") == time_base and checkpoint.get("state_digest") and
                Path(checkpoint.get("path", "")).is_file() and
                file_digest(checkpoint["path"]) == checkpoint["state_digest"])


def _run_process(argv, cwd, env, timeout, output):
    from ..process_receipt import run_process
    return run_process(argv, cwd, env, timeout, output)


class SceneSession:
    def __init__(self, root, instance, input_files, mapping, capabilities, plan, repository_root, skill_mode="on", construction_record=None):
        validate_instance(instance)
        from ..skill_runtime import skill_treatment
        self.treatment = skill_treatment(skill_mode)
        self.treatment_digest = digest(self.treatment)
        self._skill_mode = skill_mode
        self.construction, self.construction_path = None, None
        self.construction_sha = None
        self.initial_agent_calls, self.initial_agent_seconds, self.initial_skill_calls = 0, 0., 0
        if construction_record is not None:
            if Path(construction_record).is_symlink():
                raise ValueError("construction usage record must not be a symlink")
            self.construction_path = Path(construction_record).resolve()
            self.construction = json.loads(self.construction_path.read_text(encoding="utf-8"))
            prior = self.construction
            if (prior.get("status") != "BUILT" or prior.get("instance_digest") != instance["instance_digest"] or
                    prior.get("treatment_digest") != self.treatment_digest or prior.get("skill_mode") != skill_mode or
                    prior.get("candidate") != {"input_files": input_files, "mapping": mapping, "capabilities": capabilities, "plan": plan}):
                raise ValueError("construction usage must bind the same admitted candidate, task and treatment")
            if (type(prior["agent_calls"]) is not int or not 1 <= prior["agent_calls"] <= instance["budgets"]["max_agent_calls"] or
                    not 0 <= number(prior["agent_seconds"]) <= instance["budgets"]["max_agent_seconds"] or
                    len(prior["contexts"]) != prior["agent_calls"] or
                    prior["skill_context_calls"] != (prior["agent_calls"] if skill_mode == "on" else 0)):
                raise ValueError("invalid construction budget debit/context count")
            if prior.get("candidate_input_fingerprint") != fingerprint_inputs(input_files):
                raise ValueError("admitted construction inputs changed before handoff")
            self.construction_sha = file_digest(self.construction_path)
            self.initial_agent_calls, self.initial_agent_seconds = prior["agent_calls"], prior["agent_seconds"]
            self.initial_skill_calls = prior["skill_context_calls"]
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=False)
        self.instance = copy.deepcopy(instance)
        self.files = copy.deepcopy(input_files)
        self.mapping_definition = copy.deepcopy(mapping)
        self.capabilities = copy.deepcopy(capabilities)
        self.plan = copy.deepcopy(plan)
        self.repository_root = Path(repository_root).resolve()
        self.budgets = copy.deepcopy(instance["budgets"])
        self.attempts, self.solver_executions, self.agent_calls = 0, 0, 0
        self.solver_seconds, self.agent_seconds = 0., 0.
        self.agent_calls, self.agent_seconds = self.initial_agent_calls, self.initial_agent_seconds
        self.observation_seconds, self.checking_seconds = 0., 0.
        self.events, self.executions, self.bundles, self.reports = [], [], [], []
        self.permits, self.cache = {}, {}
        self.cache_runs, self.extension_counts = {}, {}
        self.reextractions, self.reextraction_seconds = 0, 0.
        self.reextraction_attempts = set()
        self.frozen_plan_digest = None
        self.candidate_digest, self.current_mapping = None, None
        self.started = time.monotonic()
        from .versioning import checker_code_digest
        self.engine_digest = checker_code_digest()
        self.skill_identity = copy.deepcopy(self.treatment["scene_mapping_skill"])
        self.agent_context_digests = []
        self.skill_context_digests = []
        immutable_json(self.root / "skill_treatment.json", self.treatment)
        immutable_json(self.root / "skill_bundle.json", self.skill_identity)
        self.base_environment = dict(os.environ)
        immutable_json(self.root / "frozen_task_instance.json", instance)
        immutable_json(self.root / "execution_plan.json", plan)
        immutable_json(self.root / "input_inventory.json", input_files)
        immutable_json(self.root / "mapping_plan.json", mapping)
        immutable_json(self.root / "capabilities.json", capabilities)
        if self.construction:
            immutable_json(self.root / "construction_usage.json", self.construction)
        self.lineage_identity = {"protocol": "session-ledger-v1", "instance": instance["instance_digest"],
                                 "treatment": self.treatment_digest, "plan": digest(plan),
                                 "repository_root": str(self.repository_root),
                                 "repair_accounting": "post-candidate-submissions-v2"}
        if plan.get("campaign_binding"):
            from ..contracts.strict_io import exact_fields
            from ..evaluation.campaign_v1 import CampaignRegistry
            binding = plan["campaign_binding"]
            exact_fields(binding, {"root", "trial_id", "manifest_digest"})
            CampaignRegistry(binding["root"]).admit(binding["trial_id"], self.root, instance["instance_digest"], skill_mode, binding["manifest_digest"])
            self.lineage_identity["campaign_binding"] = binding
        immutable_json(self.root / "session_identity.json", self.lineage_identity)
        self.ledger = RepairLedger(self.root / "repair_ledger.sqlite", self.lineage_identity)
        from . import protocol_records
        protocol_records.initialize(self)
        self.record("session_created", {"evidence_basis": plan.get("evidence_basis", "unclassified"),
                                      "skill_mode": self.skill_mode, "treatment_digest": self.treatment_digest,
                                      "trust_boundary": "caller must isolate agent write access from harness records and dependencies"})

    @property
    def skill_mode(self):
        return self._skill_mode

    def record(self, event, details):
        row = {"event": event, "sequence": len(self.events), "details": copy.deepcopy(details),
               "previous_digest": digest(self.events[-1]) if self.events else None}
        row.update(event_timestamp())
        immutable_json(self.root / "events" / ("{:04d}.json".format(len(self.events))), row)
        self.events.append(row)
        self._checkpoint()
        return row

    def _checkpoint(self):
        if not hasattr(self, "ledger"):
            return
        names = ("instance", "files", "mapping_definition", "capabilities", "plan", "budgets", "attempts",
                 "solver_executions", "agent_calls", "solver_seconds", "agent_seconds", "observation_seconds",
                 "checking_seconds", "events", "executions", "bundles", "reports", "permits", "reextractions",
                 "reextraction_seconds", "frozen_plan_digest", "candidate_digest", "current_mapping", "engine_digest",
                 "treatment", "treatment_digest", "skill_identity", "agent_context_digests", "skill_context_digests",
                 "initial_agent_calls", "initial_agent_seconds", "initial_skill_calls", "construction", "construction_sha", "protocol_refs")
        state = {key: getattr(self, key) for key in names}
        state.update(repository_root=str(self.repository_root), skill_mode=self.skill_mode,
                     construction_path=str(self.construction_path) if self.construction_path else None,
                     environment_digest=digest(self.base_environment), elapsed_seconds=time.monotonic()-self.started,
                     extension_counts=[[list(k), v] for k, v in self.extension_counts.items()],
                     reextraction_attempts=[list(k) for k in self.reextraction_attempts],
                     cache=[[list(k), v] for k, v in self.cache.items()],
                     cache_runs=[[list(k), v] for k, v in self.cache_runs.items()])
        self.ledger.save_checkpoint(state)

    @classmethod
    def resume(cls, root, reconcile_executions=False):
        """Resume harness work, never implicitly resume native solver state."""
        from ..contracts.strict_io import load
        root = Path(root).resolve()
        identity = load(root / "session_identity.json")
        if not (root / "repair_ledger.sqlite").is_file():
            raise ValueError("legacy session has no durable ledger; use separate raw-output re-audit")
        ledger = RepairLedger(root / "repair_ledger.sqlite", identity)
        with ledger.writer():
            if (root / "run_card.json").exists():
                raise ValueError("completed run is immutable; use separate re-audit")
            state = ledger.checkpoint()
            if not state or state["environment_digest"] != digest(dict(os.environ)):
                raise ValueError("missing checkpoint or execution environment changed")
            owner = cls.__new__(cls)
            owner.root, owner.ledger, owner.lineage_identity = root, ledger, identity
            for key, value in state.items():
                if key not in ("skill_mode", "environment_digest", "elapsed_seconds", "extension_counts", "reextraction_attempts", "cache", "cache_runs"):
                    setattr(owner, key, value)
            owner._skill_mode = state["skill_mode"]
            from ..contracts.records import RecordStore
            owner.record_store = RecordStore(root/"protocol_records")
            owner.repository_root = Path(owner.repository_root)
            owner.construction_path = Path(owner.construction_path) if owner.construction_path else None
            owner.base_environment = dict(os.environ)
            owner.started = time.monotonic() - state["elapsed_seconds"]
            owner.extension_counts = {tuple(k): v for k, v in state["extension_counts"]}
            owner.reextraction_attempts = {tuple(k) for k in state["reextraction_attempts"]}
            owner.cache = {tuple(k): v for k, v in state["cache"]}
            owner.cache_runs = {tuple(k): v for k, v in state["cache_runs"]}
            # An event may have committed immediately before the checkpoint.
            events = [load(path) for path in sorted((root / "events").glob("*.json"))]
            for index, row in enumerate(events):
                if row["sequence"] != index or row["previous_digest"] != (digest(events[index-1]) if index else None):
                    raise ValueError("broken durable event chain")
            if events[:len(owner.events)] != owner.events:
                raise ValueError("checkpoint event prefix changed")
            owner.events = events
            owner._check_authority()
            started = {e["details"]["run_id"] for e in events if e["event"] == "execution_started"}
            finished = {e["details"]["run_id"] for e in events if e["event"] == "execution_finished"}
            latest = {}
            for e in events:
                if e['event'] == 'execution_started' and e['details']['candidate_digest'] == owner.candidate_digest:
                    latest[e['details']['stage']] = e['details']['run_id']
            parsed = {b['run_id'] for b in owner.bundles}
            pending = (started-finished) | (set(latest.values())-parsed)
            if pending:
                if not reconcile_executions:
                    raise ValueError("unaccounted subprocess after interruption; reconcile exit/raw output before resuming (budget remains charged)")
                owner._reconcile_executions(pending)
            if len(events) and events[-1]["event"] in ("skill_context_supplied", "agent_context_supplied"):
                raise ValueError("unaccounted agent call after interruption; reconcile cost before resuming")
            for attempt in ledger.unfinished():
                # Never publish a half-applied workspace. Restore only bytes
                # matching this journal, not unrelated user changes.
                for change in reversed(attempt["changes"]):
                    path = Path(change["path"])
                    approved_sources = {r['file_id'] for r in owner.plan.get('repair_policy',{}).get('python_driver_slots',[])}
                    approved_sources.update(r['file_id'] for r in owner.plan.get('repair_policy',{}).get('initialization_restorations',[]))
                    if not any(str(Path(entry["path"])) == str(path) and
                               (entry["category"] == "config" or entry["category"] == "source" and fid in approved_sources)
                               for fid,entry in owner.files.items()):
                        raise ValueError("journal target outside approved input inventory")
                    current = path.read_text(encoding="utf-8")
                    if current not in (change["before"], change["after"]):
                        raise ValueError("interrupted repair conflicts with external workspace changes")
                    if current != change["before"]:
                        atomic_projection(path, change["before"])
                ledger.finish(attempt["number"], "INTERRUPTED", {"applied": False, "reason": "recovered reservation without refund"})
            owner.attempts = ledger.count
            owner._refresh_candidate()
            owner.record("session_resumed", {"repair_attempts": owner.attempts, "solver_executions": owner.solver_executions})
            return owner

    def _validate_plan(self):
        if 'execution_budget' in self.plan:
            from ..execution_budget import validate_budget
            validate_budget(self.plan['execution_budget'])
        if 'resource_envelope' in self.plan:
            from ..resource_envelope import validate_envelope
            validate_envelope(self.plan['resource_envelope'])
        if self.plan.get("production_binding"):
            from ..scene_production import verified_production_binding
            verified_production_binding(self.plan["production_binding"], self.instance)
        from .evidence_recovery import validate_recovery_policy
        validate_recovery_policy(self.plan)
        from .observer_registry import session_observer_identity
        session_observer_identity(self.plan, self.repository_root, self.files)
        from .backend_contract import validate_execution_contract
        validate_execution_contract(self.plan, self.files)
        from ..asset_conversion import validate_session_conversions
        validate_session_conversions(self.plan,self.files,self.instance)
        from ..native_loaders import validate_asset_loaders
        validate_asset_loaders(self.plan,self.files,self.instance,self.mapping_definition,self.repository_root)
        from .visual_workflow import validate_plan as validate_visual_plan
        validate_visual_plan(self.plan.get('visual_auxiliary'), self.instance)
        from .driver_patch import validate_policy as validate_driver_patch_policy
        validate_driver_patch_policy(self.plan.get('repair_policy',{}),self.files,self.instance,self.repository_root)
        from .execution_repair import validate_policy as validate_execution_repair_policy
        validate_execution_repair_policy(self.plan.get('repair_policy',{}),self.files,self.instance)
        from .initialization_repair import validate_policy as validate_initialization_policy
        validate_initialization_policy(self.plan.get('repair_policy',{}),self.files,self.instance,self.repository_root)
        from ..python_runtime import validate_profile
        validate_profile(self.plan.get('python_runtime'),self.files,self.plan['stages'])
        if self.budgets.get("max_repair_attempts") != 3:
            raise ValueError("repair budget must be exactly three")
        for key in ("max_solver_executions", "max_agent_calls"):
            if type(self.budgets.get(key)) is not int or self.budgets[key] < 1:
                raise ValueError("positive integer budget required: " + key)
        for key in ("max_solver_seconds", "max_agent_seconds"):
            if number(self.budgets[key]) <= 0:
                raise ValueError("finite positive budget required: " + key)
        if self.plan.get("evidence_basis") not in ("synthetic_fixture", "measured_solver_run"):
            raise ValueError("explicit fixture versus measured execution basis required")
        if self.plan["evidence_basis"] == "measured_solver_run":
            environment = self.plan.get("execution_environment", {})
            required = ("cohort", "os", "hardware", "threads", "gpu", "time_step", "resolution", "stopping_criteria")
            if any(key not in environment or environment[key] is None or environment[key] == "" for key in required):
                raise ValueError("measured runs require frozen cohort/hardware/runtime settings; use explicit not_applicable where justified")
        if self.plan.get("resume_checkpoint"):
            raise ValueError("checkpoint resume requires a validated solver-specific continuation adapter; no implicit resume")
        if not self.plan.get("dependency_inventory_confirmed"):
            raise ValueError("execution owner must confirm dependency inventory, including loaded code/libraries/assets")
        for path in self.files.values():
            if inside(path["path"], self.root):
                raise ValueError("candidate input cannot live inside output/authority directory")
        for stage in STAGES:
            config = self.plan.get("stages", {}).get(stage)
            if not config or not config.get("argv") or not config.get("sources"):
                raise ValueError("explicit command and observation sources required for " + stage)
            if number(config["timeout_seconds"]) <= 0:
                raise ValueError("positive stage timeout required")
            executable = str(Path(config["argv"][0]).resolve())
            if not any(str(Path(f["path"]).resolve()) == executable and f["category"] == "executable" for f in self.files.values()):
                raise ValueError("actual executable missing from input inventory")
            if config.get("input_overrides"):
                raise ValueError("coarse/probe input overrides cannot authorize target configuration")
            for extension in config.get("extensions", []):
                if (not extension.get("argv") or not extension.get("sources") or
                        extension.get("restart_mode") != "from_start" or extension.get("input_overrides")):
                    raise ValueError("invalid pre-registered coverage extension")
                if number(extension["timeout_seconds"]) <= 0:
                    raise ValueError("extension timeout required")
                exe = str(Path(extension["argv"][0]).resolve())
                if not any(str(Path(f["path"]).resolve()) == exe and f["category"] == "executable" for f in self.files.values()):
                    raise ValueError("extension executable is not a fingerprinted dependency")
        for entry in self.instance["assets"]:
            if not any(file_digest(f["path"]) == entry["sha256"] and f["category"] == "asset" for f in self.files.values()):
                raise ValueError("required asset absent from execution input inventory: " + entry["asset_id"])

    def _freeze_execution_plan(self):
        if self.frozen_plan_digest is None:
            self._validate_plan()
            self.frozen_plan_digest = digest(self.plan)
            immutable_json(self.root / "frozen_execution_plan.json", self.plan)
            from .observer_registry import observer_manifest
            if self.plan.get('native_observer'):
                immutable_json(self.root / 'native_observer_manifest.json',
                               observer_manifest(self.plan['native_observer']['adapter']))
        elif digest(self.plan) != self.frozen_plan_digest:
            raise ValueError("execution/recovery plan changed after execution began")

    def _mapping_report(self):
        from .observer_registry import native_mapping_context
        return validate_mapping_bindings(self.instance, self.mapping_definition, self.capabilities, self.repository_root,
                                         native_context=native_mapping_context(self.plan, self.repository_root),
                                         source_roots=self.plan.get('repository_profile', {}).get('roots'))

    def _refresh_candidate(self):
        from .observer_registry import session_observer_identity
        observer_identity = session_observer_identity(self.plan, self.repository_root, self.files)
        from .backend_contract import validate_execution_contract
        backend_identity = validate_execution_contract(self.plan, self.files)
        from ..asset_conversion import validate_session_conversions
        conversion_identity = validate_session_conversions(self.plan,self.files,self.instance)
        from ..native_loaders import validate_asset_loaders
        loader_identity = validate_asset_loaders(self.plan,self.files,self.instance,
                                                self.mapping_definition,self.repository_root)
        records = fingerprint_inputs(self.files)
        candidate = digest({"instance": self.instance["instance_digest"], "inputs": records,
                            "mapping": self.mapping_definition, "capabilities": self.capabilities,
                            "plan": self.plan, "environment_digest": digest(self.base_environment),
                            "treatment_digest": self.treatment_digest, "observer_identity": observer_identity,
                            "backend_identity": backend_identity, "conversion_identity": conversion_identity,
                            "loader_identity": loader_identity})
        if candidate != self.candidate_digest:
            old = self.candidate_digest
            self.candidate_digest = candidate
            self.current_mapping = dict(copy.deepcopy(self.mapping_definition), candidate_digest=candidate)
            # Experiment identity is owner bookkeeping, not a physical field
            # the proposal author must invent. Preserve supplied identifiers;
            # otherwise bind a deterministic one to this exact candidate.
            self.current_mapping.setdefault("combo_id", "candidate-" + candidate)
            if old:
                self.permits.clear()
                self.bundles = []
                self.cache.clear()
                self.cache_runs.clear()
                self.record("evidence_invalidated", {"before": old, "after": candidate,
                                                     "policy": invalidate_evidence("simulation_input")})
            immutable_json(self.root / "candidates" / (candidate + ".json"),
                           {"candidate_digest": candidate, "inputs": records, "mapping": self.current_mapping,
                            "observer_identity": observer_identity, "backend_identity": backend_identity,
                            "conversion_identity": conversion_identity, "loader_identity": loader_identity})
            self._snapshot_inputs(records)
            self.ledger.publish(candidate, self.ledger.head())
            from . import protocol_records
            protocol_records.candidate(self, records)
            self.record("candidate_bound", {"candidate_digest": candidate})
        return records

    def _snapshot_inputs(self, records):
        import shutil
        blobs = self.root / "input_blobs"
        blobs.mkdir(exist_ok=True)
        for entry in records.values():
            destination = blobs / entry["sha256"]
            if not destination.exists():
                temporary = blobs / ("staging-" + uuid.uuid4().hex)
                shutil.copyfile(entry["path"], str(temporary))
                if file_digest(temporary) != entry["sha256"]:
                    raise ValueError("candidate input changed during immutable snapshot")
                os.chmod(str(temporary), 0o444)
                os.replace(str(temporary), str(destination))
            if destination.is_symlink() or file_digest(destination) != entry["sha256"]:
                raise ValueError("immutable input blob changed")

    def _check_authority(self):
        if self.plan.get("production_binding"):
            from ..scene_production import verified_production_binding
            verified_production_binding(self.plan["production_binding"], self.instance)
        from .versioning import checker_code_digest
        from ..skill_runtime import skill_treatment
        self.record_store.verify_graph(list(self.protocol_refs.values()))
        if len(list((self.root / "events").glob("*.json"))) != len(self.events):
            raise ValueError("harness worker is stale; explicitly resume the latest checkpoint")
        if checker_code_digest() != self.engine_digest:
            raise ValueError("checker/adapter/controller changed (including bundled Skill); reparse immutable raw outputs in a new audit, do not reuse old permit")
        if self.frozen_plan_digest is not None and (digest(self.plan) != self.frozen_plan_digest or
                digest(json.loads((self.root / "frozen_execution_plan.json").read_text())) != self.frozen_plan_digest):
            raise ValueError("execution/recovery plan changed after execution began")
        if self.frozen_plan_digest is not None and self.plan.get('native_observer'):
            from .observer_registry import observer_manifest
            from ..contracts.strict_io import load
            if load(self.root/'native_observer_manifest.json') != observer_manifest(self.plan['native_observer']['adapter']):
                raise ValueError('frozen native observer registration changed')
        if (digest(self.treatment) != self.treatment_digest or
                json.loads((self.root / "skill_treatment.json").read_text(encoding="utf-8")) != self.treatment):
            raise ValueError("harness Skill treatment record tampered")
        if skill_treatment(self.skill_mode) != self.treatment:
            raise ValueError("run treatment changed (including bundled Skill); use a new session, do not reuse old permit")
        if json.loads((self.root / "skill_bundle.json").read_text(encoding="utf-8")) != self.skill_identity:
            raise ValueError("harness Skill identity record tampered")
        if self.construction:
            from ..contracts.scene_package import approved_file
            if file_digest(self.construction_path) != self.construction_sha or json.loads((self.root / "construction_usage.json").read_text()) != self.construction:
                raise ValueError("construction usage record changed")
            for context in self.construction["contexts"]:
                if file_digest(approved_file(self.construction_path.parent, context["path"])) != context["sha256"]:
                    raise ValueError("construction context changed after admission")
        for index, expected in enumerate(self.agent_context_digests, self.initial_agent_calls+1):
            path = self.root / "agent_contexts" / ("call_{}.json".format(index))
            if digest(json.loads(path.read_text(encoding="utf-8"))) != expected:
                raise ValueError("harness Skill context record tampered")
        for index, event in enumerate(self.events):
            path = self.root / "events" / ("{:04d}.json".format(index))
            if json.loads(path.read_text(encoding="utf-8")) != event:
                raise ValueError("harness event record tampered")
        stored = json.loads((self.root / "frozen_task_instance.json").read_text(encoding="utf-8"))
        if stored != self.instance:
            raise ValueError("frozen task record tampered")

    def _execute(self, stage, extension=None):
        if self.plan.get('resource_envelope'):
            from ..resource_envelope import require_envelope
            require_envelope(self.plan['resource_envelope'])
        self._freeze_execution_plan()
        if extension is not None and not any(digest(extension) == digest(allowed) for allowed in self.plan["stages"][stage].get("extensions", [])):
            raise ValueError("coverage extension is not in the frozen execution plan")
        binding = self._mapping_report()
        if not binding["valid"]:
            raise ValueError("current source/mapping capability binding invalid: {}".format(binding["issues"]))
        if self.solver_executions >= self.budgets["max_solver_executions"]:
            raise BudgetExhausted("solver execution count exhausted")
        remaining = self.budgets["max_solver_seconds"] - self.solver_seconds
        if remaining <= 0:
            raise BudgetExhausted("solver wall-time budget exhausted")
        config = extension or self.plan["stages"][stage]
        before = self._refresh_candidate()
        if stage != "loaded" and not self.has_permit(STAGES[STAGES.index(stage) - 1]):
            raise ValueError("current candidate lacks prior-stage permit")
        self.solver_executions += 1  # rejected launch / timeout still costs an execution
        run_id = "{}-{}-{}".format(stage, self.solver_executions, uuid.uuid4().hex[:12])
        output = self.root / "executions" / run_id
        output.mkdir(parents=True)
        argv = [arg.replace("{output_dir}", str(output)) for arg in config["argv"]]
        env = dict(self.base_environment, CBA_OUTPUT_DIR=str(output), CBA_STAGE=stage, CBA_RUN_ID=run_id)
        from .observer_registry import observer_environment, session_observer_identity
        env = observer_environment(self.plan.get('native_observer'), env, output)
        observer_identity = session_observer_identity(self.plan, self.repository_root, self.files)
        from .backend_contract import validate_execution_contract
        backend_identity = validate_execution_contract(self.plan, self.files)
        runtime_identity = None
        if self.plan.get('python_runtime'):
            from ..python_runtime import prepare_launch
            argv, env, runtime_identity = prepare_launch(self.plan['python_runtime'],self.files,
                self.plan['stages'],argv,config.get('cwd',str(self.repository_root)),output,env)
        launch = {'run_id': run_id, 'stage': stage, 'argv': argv, 'cwd': config.get('cwd', str(self.repository_root)),
                  'environment_digest': digest(env), 'inputs': before, 'candidate_digest': self.candidate_digest,
                  'config': config, 'output': str(output), 'observer_identity': observer_identity,
                  'backend_identity': backend_identity}
        if runtime_identity is not None: launch['python_runtime_identity'] = runtime_identity
        immutable_json(self.root/'execution_launches'/(run_id+'.json'), launch)
        self.record("execution_started", {"run_id": run_id, "stage": stage, "argv": argv,
                                          'launch_digest': digest(launch),
                                          "candidate_digest": self.candidate_digest, "restart_mode": "from_start"})
        result = {"returncode": None, "timed_out": False, "wall_seconds": 0.}
        started = time.monotonic()
        try:
            if self.plan.get('execution_budget'):
                from ..execution_budget import ExecutionBudget
                budget = ExecutionBudget(self.plan['execution_budget'])
                result = budget.run('solver', self.root, run_id, launch, min(config['timeout_seconds'], remaining),
                    lambda a: _run_process(argv, launch['cwd'], env, a['active_seconds'], output))
            else:
                result = _run_process(argv, launch['cwd'], env, min(config['timeout_seconds'], remaining), output)
        except OSError as exc:
            result["error"] = str(exc)
            result["wall_seconds"] = time.monotonic() - started
        return self._accept_execution(launch, result)

    def _accept_execution(self, launch, result):
        stage, config, argv = launch['stage'], launch['config'], launch['argv']
        run_id, output, before = launch['run_id'], Path(launch['output']), launch['inputs']
        self.solver_seconds += result['wall_seconds']
        readiness = None
        if self.plan.get('python_runtime'):
            from ..python_runtime import verified_readiness
            try:
                readiness = verified_readiness(output,self.plan['python_runtime'],launch['python_runtime_identity'])
                if readiness['status'] != 'READY': result['error'] = 'python_runtime_readiness_failed'
            except (ValueError,KeyError,TypeError,OSError) as exc:
                result['error'] = 'python_runtime_receipt_error: ' + str(exc)
        try:
            after = fingerprint_inputs(self.files)
            from .observer_registry import session_observer_identity
            if session_observer_identity(self.plan, self.repository_root, self.files) != launch.get('observer_identity'):
                raise ValueError('native observer/profile identity changed during execution')
        except (ValueError, OSError) as exc:
            after = None
            result["error"] = "cannot revalidate execution inputs: {}".format(exc)
        artifacts = {}
        for path in sorted(output.rglob("*")):
            if path.is_file():
                if path.is_symlink() or not inside(path, output):
                    result["error"] = "output escaped isolated execution directory"
                    continue
                artifacts[path.relative_to(output).as_posix()] = {"sha256": file_digest(path), "bytes": path.stat().st_size}
        execution = dict(result, run_id=run_id, stage=stage, instance_digest=self.instance["instance_digest"],
                         candidate_digest=self.candidate_digest, combo_id=self.current_mapping["combo_id"],
                         mapping_digest=digest(self.current_mapping), artifacts=artifacts,
                         inputs_unchanged=before == after, output_dir=str(output), evidence_basis=self.plan["evidence_basis"])
        execution['observer_identity'] = launch.get('observer_identity')
        if readiness is not None: execution['python_readiness'] = readiness
        from .backend_contract import verify_backend_execution, native_execution_diagnostics
        try:
            execution['backend_receipt'] = verify_backend_execution(self.plan, self.files, execution)
            execution['native_execution_diagnostics'] = native_execution_diagnostics(self.plan,self.files,execution)
            if execution['native_execution_diagnostics']:
                result['error'] = 'source-audited native execution error reported'
            if self.plan.get('execution_contract') and execution['backend_receipt']['status'] != 'VERIFIED':
                result['error'] = 'native backend proof incomplete: '+execution['backend_receipt'].get('reason','unknown')
        except (ValueError, KeyError, TypeError, OSError, IndexError) as exc:
            execution['backend_receipt'] = {'status':'ERROR','actual_backend':'unknown','reason':str(exc)}
            result['error'] = 'native backend proof rejected: '+str(exc)
        if result.get('error'):
            execution['error'] = result['error']
        immutable_json(self.root / "execution_records" / (run_id + ".json"), execution)
        self.executions.append(execution)
        from . import protocol_records
        protocol_records.execution(self, execution, argv)
        if not any(e['event'] == 'execution_finished' and e['details']['run_id'] == run_id for e in self.events):
            self.record("execution_finished", execution)
        parsing_started = time.monotonic()
        try:
            bundle = extract_observations(self.instance, self.current_mapping, execution, output, config["sources"])
        finally:
            self.observation_seconds += time.monotonic() - parsing_started
        if before != after:
            bundle["errors"].append({"reason": "simulation dependency changed during execution"})
        # A crash before the window is execution failure plus missing observations,
        # never a claim that the requested action was absent in a complete run.
        if result["returncode"] != 0 or result.get("error"):
            bundle["execution_error"] = result
        # From-start continuation replaces the evidence selection for this
        # stage; earlier raw files/records remain archived, never stitched.
        self.bundles = [b for b in self.bundles if b.get("stage") != stage]
        bundle["stage"] = stage
        bundle["selected_sources"] = copy.deepcopy(config["sources"])
        self.bundles.append(bundle)
        protocol_records.observations(self, bundle)
        return bundle

    def _reconcile_executions(self, run_ids):
        from ..contracts.strict_io import load
        from ..process_receipt import read_process_receipt
        for run_id in sorted(run_ids):
            launch = load(self.root/'execution_launches'/(run_id+'.json'))
            event = next(e['details'] for e in self.events if e['event'] == 'execution_started' and e['details']['run_id'] == run_id)
            if (event.get('launch_digest') != digest(launch) or launch['candidate_digest'] != self.candidate_digest or
                    launch['inputs'] != fingerprint_inputs(self.files) or Path(launch['output']) != self.root/'executions'/run_id):
                raise ValueError('interrupted execution inputs, launch or candidate changed')
            result = read_process_receipt(launch['output'], launch['argv'], launch['cwd'], launch['environment_digest'])
            if self.plan.get('execution_budget'):
                from ..execution_budget import ExecutionBudget
                budget = ExecutionBudget(self.plan['execution_budget'])
                key = 'solver_'+digest({'owner': str(self.root), 'key': run_id})
                row = next((r for r in budget.journal.rows() if r['key'] == key), None)
                if row is None:
                    raise ValueError('native execution lacks total budget reservation')
                if row['status'] == 'RESERVED':
                    budget.reconcile(row['id'])
                if budget._receipt(budget._row(row['id']))['status'] != 'COMPLETE':
                    raise ValueError('interrupted native execution exceeded total budget')
            # The event/checkpoint may have failed after execution_records was
            # written. Its bytes must match, not be silently replaced.
            if any(e['run_id'] == run_id for e in self.executions):
                self.executions = [e for e in self.executions if e['run_id'] != run_id]
                self.solver_seconds -= result['wall_seconds']
            bundle = self._accept_execution(launch, result)
            self._evaluate_selected_bundle(launch['stage'], bundle)
            self.record('execution_reconciled', {'run_id': run_id, 'new_solver_launch': False})

    def _combined_bundle(self):
        bundle = {"instance_digest": self.instance["instance_digest"], "candidate_digest": self.candidate_digest,
                  "combo_id": self.current_mapping["combo_id"], "mapping_digest": digest(self.current_mapping),
                  "observations": [], "errors": []}
        for item in self.bundles:
            if item["candidate_digest"] != self.candidate_digest:
                continue
            bundle["observations"].extend(item["observations"])
            bundle["errors"].extend(item["errors"])
        return bundle

    @serialized
    def has_permit(self, stage):
        self._check_authority()
        self._refresh_candidate()
        permit = self.permits.get(stage)
        if not permit or permit["candidate_digest"] != self.candidate_digest:
            return False
        if not self.ledger.has_permit(stage, self.candidate_digest, permit):
            return False
        if not self._raw_records_valid(permit["run_ids"]):
            self.permits.clear()
            return False
        return True

    def _raw_records_valid(self, run_ids):
        found = set()
        for execution in self.executions:
            if execution["run_id"] not in run_ids:
                continue
            found.add(execution["run_id"])
            for relative, meta in execution["artifacts"].items():
                path = Path(execution["output_dir"]) / relative
                if not path.is_file() or path.is_symlink() or file_digest(path) != meta["sha256"]:
                    return False
        for event in self.events:
            if event['event'] != 'visual_review_finished' or event['details']['candidate_digest'] != self.candidate_digest:
                continue
            for relative, expected in event['details'].get('artifacts', {}).items():
                path = self.root/relative
                if not path.is_file() or path.is_symlink() or file_digest(path) != expected:
                    return False
        return found == set(run_ids)

    @serialized
    def evaluate_stage(self, stage, extension=None):
        self._check_authority()
        self._refresh_candidate()
        key = (self.candidate_digest, stage)
        if extension is None and key in self.cache and self._raw_records_valid(self.cache_runs[key]):
            self.record("evidence_reused", {"stage": stage, "candidate_digest": self.candidate_digest})
            return self.cache[key]
        bundle = self._execute(stage, extension)
        return self._evaluate_selected_bundle(stage, bundle)

    def _evaluate_selected_bundle(self, stage, bundle):
        from . import protocol_records
        # Re-extraction changes normalized evidence identity, not raw run identity.
        for selected in self.bundles:
            protocol_records.observations(self, selected)
        key = (self.candidate_digest, stage)
        combined = self._combined_bundle()
        checking_started = time.monotonic()
        try:
            readiness = self._mapping_report().get('native_readiness')
            semantics = readiness['check_semantics'] if readiness and readiness['ready'] else None
            report = evaluate_checks(self.instance, combined, self.current_mapping, stage, semantic_bindings=semantics)
        finally:
            self.checking_seconds += time.monotonic() - checking_started
        self._run_auxiliary_visual(report, bundle)
        findings = [finding for event in self.events if event['event'] == 'visual_review_finished'
                    and event['details']['candidate_digest'] == self.candidate_digest
                    for finding in event['details'].get('findings', [])]
        if findings:
            checking_started = time.monotonic()
            try:
                report = evaluate_checks(self.instance, combined, self.current_mapping, stage,
                                         visual_findings=findings, semantic_bindings=semantics)
            finally:
                self.checking_seconds += time.monotonic() - checking_started
        if readiness is not None:
            report['native_readiness'] = readiness
        if bundle.get("execution_error"):
            report["execution_error"] = bundle["execution_error"]
            report["summary"].update(stage_pass=False, final_accepted=False, execution_status="ERROR")
        report_dir = self.root / "checks" / ("{:03d}-{}".format(len(self.reports), stage))
        write_check_reports(report_dir, combined, report)
        self.reports.append(report)
        from . import protocol_records
        protocol_records.checks(self, report)
        self.cache[key] = report
        self.cache_runs[key] = [b["run_id"] for b in self.bundles]
        if report["summary"]["stage_pass"]:
            permit = {"stage": stage, "candidate_digest": self.candidate_digest,
                      "engine_digest": self.engine_digest,
                      "treatment_digest": self.treatment_digest,
                      "instance_digest": self.instance["instance_digest"], "report_digest": digest(report),
                      "run_ids": self.cache_runs[key]}
            self.permits[stage] = permit
            self.ledger.permit(stage, self.candidate_digest, permit)
            immutable_json(report_dir / "stage_permit.json", permit)
        self.record("stage_checked", {"report_digest": digest(report), "summary": report["summary"]})
        return report

    def _run_auxiliary_visual(self, report, bundle):
        """Auxiliary reviews share agent budgets; never call the solver again.

        No reviewer is required for numerical acceptance. Missing views and
        unavailable reviewers are recorded, not fabricated as successful reviews.
        A candidate/rule is attempted once, including failed renders/reviews.
        """
        from . import visual_workflow
        policy = self.plan.get('visual_auxiliary')
        if not policy or bundle.get('execution_error') or bundle.get('errors'):
            return
        for rule in policy['rules']:
            if not visual_workflow.triggered(rule, report):
                continue
            key = {'candidate_digest': self.candidate_digest, 'rule_id': rule['rule_id']}
            if any(e['event'] == 'visual_review_started' and all(e['details'][k] == v for k,v in key.items()) for e in self.events):
                continue
            self.record('visual_review_started', dict(key, run_id=bundle['run_id'], trigger=rule['trigger']))
            index = sum(e['event'] == 'visual_review_started' for e in self.events)
            directory = self.root/'visuals'/str(index)
            details = dict(key, status='UNAVAILABLE', findings=[], render_seconds=0., review_seconds=0.,
                           solver_executions_added=0, repair_attempts_added=0)
            before = fingerprint_inputs(self.files)
            execution = next(e for e in self.executions if e['run_id'] == bundle['run_id'])
            try:
                request = visual_workflow.prepare(rule, self.instance, self.current_mapping, bundle, execution, directory)
                details['request_digest'] = digest(request)
                spent = sum(e['details'].get('render_seconds', 0.) for e in self.events if e['event'] == 'visual_review_finished')
                remaining = policy['max_render_seconds']-spent
                if remaining <= 0:
                    raise ValueError('auxiliary render budget exhausted')
                receipt = visual_workflow.render(directory/'request.json', remaining)
                details.update(receipt)
                if receipt['status'] != 'RENDERED':
                    raise ValueError('auxiliary rendering did not complete: '+receipt['status'])
                render_hashes = {str(p): file_digest(p) for p in directory.rglob('*') if p.is_file()}
                provider = getattr(self, '_visual_provider', None)
                if provider is None:
                    details['status'] = 'RENDERED_NOT_REVIEWED'
                else:
                    if self.agent_calls >= self.budgets['max_agent_calls'] or self.agent_seconds >= self.budgets['max_agent_seconds']:
                        raise ValueError('shared agent budget exhausted; auxiliary review not called')
                    self.agent_calls += 1
                    self.record('visual_provider_called', dict(key, agent_call=self.agent_calls))
                    started = time.monotonic()
                    try:
                        response = provider({'request': copy.deepcopy(request), 'image_root': str(directory/'images'),
                            'remaining_seconds': self.budgets['max_agent_seconds']-self.agent_seconds,
                            'instruction': 'Report specific visible facts and invisible parts. No PASS or repair authority.'})
                    finally:
                        details['review_seconds'] = time.monotonic()-started
                        self.agent_seconds += details['review_seconds']
                    if self.agent_seconds > self.budgets['max_agent_seconds']:
                        raise ValueError('visual provider exceeded shared agent time; response not admitted')
                    if any(not Path(p).is_file() or Path(p).is_symlink() or file_digest(p) != h for p,h in render_hashes.items()):
                        raise ValueError('visual provider modified render provenance; response not admitted')
                    details['findings'] = visual_workflow.validate_findings(response, request, directory/'images', self.instance)
                    details['status'] = 'AUXILIARY_REVIEWED'
            except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
                details.update(status='UNAVAILABLE', reason='{}: {}'.format(type(exc).__name__, exc), findings=[])
            finally:
                details['artifacts'] = {p.relative_to(self.root).as_posix(): file_digest(p)
                                        for p in sorted(directory.rglob('*')) if p.is_file() and not p.is_symlink()}
                self.record('visual_review_finished', details)
            self._check_authority()
            if before != fingerprint_inputs(self.files) or not self._raw_records_valid([bundle['run_id']]):
                raise ValueError('visual review modified candidate inputs or original raw evidence')
            if 'request_digest' in details and digest(json.loads((directory/'request.json').read_text())) != details['request_digest']:
                raise ValueError('visual reviewer modified frozen render request')

    def recover_observations(self, stage, report):
        """Add preapproved sources from ONE unchanged execution; never replace
        bad evidence, concatenate runs, change inputs, or invoke a model.
        """
        from .evidence_recovery import recovery_needs
        needs = recovery_needs(report, stage)
        sources = self.plan["stages"][stage].get("reextract_sources", [])
        if not needs or not sources:
            return report
        self._check_authority()
        self._freeze_execution_plan()
        self._refresh_candidate()
        if (not self.reports or digest(report) != digest(self.reports[-1]) or
                report["candidate_digest"] != self.candidate_digest):
            raise ValueError("recovery requires the latest report for the same candidate")
        selected = next((b for b in self.bundles if b["stage"] == stage), None)
        if selected is None or selected.get("execution_error") or selected["errors"]:
            return report
        key = (self.candidate_digest, stage, selected["run_id"])
        if key in self.reextraction_attempts:
            return report
        policy = self.plan["observation_recovery"]
        if self.reextractions >= policy["max_reextractions"] or self.reextraction_seconds >= policy["max_seconds"]:
            self.record("observation_recovery_skipped", {"reason": "re-extraction budget exhausted", "stage": stage})
            return report
        execution = next(e for e in self.executions if e["run_id"] == selected["run_id"])
        stored = self.root / "execution_records" / (execution["run_id"] + ".json")
        if (json.loads(stored.read_text()) != execution or not self._raw_records_valid([execution["run_id"]]) or
                execution["returncode"] != 0 or not execution["inputs_unchanged"]):
            raise ValueError("recovery raw execution is missing, changed or unsuccessful")
        self.reextraction_attempts.add(key)
        self.reextractions += 1
        additions = [s for s in sources if digest(s) not in {digest(old) for old in selected["selected_sources"]}]
        definitions = selected["selected_sources"] + additions
        self.record("observation_recovery_started", {"stage": stage, "run_id": execution["run_id"],
                    "check_ids": needs, "reextraction": self.reextractions, "before_bundle_digest": digest(selected),
                    "source_definition_digest": digest(definitions), "solver_executions_added": 0, "repair_attempts_added": 0})
        before = fingerprint_inputs(self.files)
        started = time.monotonic()
        try:
            bundle = extract_observations(self.instance, self.current_mapping, execution, execution["output_dir"], definitions)
        finally:
            elapsed = time.monotonic() - started
            self.reextraction_seconds += elapsed
            self.observation_seconds += elapsed
        self._check_authority()
        if before != fingerprint_inputs(self.files) or not self._raw_records_valid([execution["run_id"]]):
            raise ValueError("recovery changed inputs or raw artifacts")
        bundle.update(stage=stage, selected_sources=copy.deepcopy(definitions))
        immutable_json(self.root / "observation_recovery" / (str(self.reextractions)+".json"),
                       {"source_definition_digest": digest(definitions), "elapsed_seconds": elapsed, "bundle": bundle})
        if self.reextraction_seconds > policy["max_seconds"]:
            raise BudgetExhausted("observation re-extraction time budget exceeded; result not admitted")
        # Append-only source selection: all previously observed records/errors
        # remain represented, including contradictions exposed by new sources.
        self.bundles = [bundle if b["stage"] == stage else b for b in self.bundles]
        for later in STAGES[STAGES.index(stage):]:
            self.permits.pop(later, None)
            self.cache.pop((self.candidate_digest, later), None)
        recovered = self._evaluate_selected_bundle(stage, bundle)
        self.record("observation_recovery_finished", {"run_id": execution["run_id"], "stage": stage,
                    "report_digest": digest(recovered), "summary": recovered["summary"],
                    "remaining_evidence_check_ids": recovery_needs(recovered, stage)})
        return recovered

    def _initialization_feedback(self, report):
        from .state_diagnostics import describe
        from .initialization_repair import diagnose
        diagnostics = describe(report,self.bundles,self.executions,self.repository_root)
        repair = None if report.get('execution_error') or any(b.get('errors') for b in self.bundles) else diagnose(
            report,diagnostics,self.plan.get('repair_policy',{}),self.files,self.instance,self.repository_root)
        return diagnostics,repair

    def _propose(self, provider, feedback, selections, proposal_feedback=None, investigation_only=False, service_retry=None):
        if self.agent_calls >= self.budgets["max_agent_calls"] or self.agent_seconds >= self.budgets["max_agent_seconds"]:
            raise BudgetExhausted("agent investigation budget exhausted")
        self.agent_calls += 1
        started = time.monotonic()
        from ..agent_run import build_scene_agent_context
        from ..proposal_access import source_inventory
        context = dict(build_scene_agent_context(self.instance, self.current_mapping, feedback, selections,
                       skill_mode=self.skill_mode, repair_policy=self.plan.get("repair_policy", {})), **{
                   "feedback": feedback,
                   "procedures": selections, "remaining_repair_attempts": 3 - self.attempts,
                   "input_inventory": copy.deepcopy(self.files), "repository_root": str(self.repository_root),
                   "source_inventory": source_inventory(self.files),
                   "agent_call_timeout_seconds": self.budgets["max_agent_seconds"] - self.agent_seconds,
                   "instruction": "investigate cause; return evidence-backed proposal, never PASS; no direct writes"})
        from ..capability_graph.operations import contract_context
        context['capability_contract'] = contract_context()
        from .diagnosis import hypothesis_contract
        context['hypothesis_contract'] = hypothesis_contract()
        if feedback.get('initialization_repair'):
            from .initialization_repair import proposal_contract
            # This is an observed physical FAIL, so use the existing repair
            # budget lane; the subtype grants no new provider/call allowance.
            context['task_type'] = 'diagnostic_scene_repair'
            context['repair_kind'] = 'initialization_restoration'
            context['proposal_contract'] = proposal_contract()
            context['instruction'] = ('Investigate bounded actual native-state differences and reviewed driver consumers. '
                'Return an exact frozen-reference initialization restoration or investigation. '
                'No parameter tuning, new code, checker changes, direct writes, or PASS claims. '
                'A reference restoration is a hypothesis until full fresh-process regression passes.')
        if feedback.get('execution_repair'):
            from .execution_repair import proposal_contract
            context['task_type'] = 'execution_input_repair'
            context['proposal_contract'] = proposal_contract()
            context['instruction'] = ('Investigate the real input exception using current source and registered assets. '
                'Return a bounded path-restoration proposal or investigation, never a physical FAIL/PASS. '
                'No new assets, code changes, physics changes or direct writes.')
        from .observer_registry import native_mapping_context
        native = native_mapping_context(self.plan, self.repository_root)
        if native:
            from ..capability_graph.native_binding import native_binding_contract
            context['native_binding_contract'] = native_binding_contract(native['profile'], native['observer'])
        if feedback.get('initialization_repair'):
            from .initialization_repair import bounded_context
            context = bounded_context(context,self.plan.get('repair_policy',{}))
        context['proposal_feedback'] = proposal_feedback
        context['investigation_only'] = investigation_only
        if investigation_only:
            context['instruction'] = ('Read-only capability investigation only. Return type investigation with '
                'source evidence and gaps. No patch is authorized. New capability bindings require '
                'a separately admitted candidate; do not claim this run passed.')
        if self.skill_mode == "on" and context["skill"]["bundle_digest"] != self.skill_identity["bundle_digest"]:
            raise ValueError("Skill changed during the current session")
        immutable_json(self.root / "agent_contexts" / ("call_{}.json".format(self.agent_calls)), context)
        self.agent_context_digests.append(digest(context))
        if self.skill_mode == "on":
            self.skill_context_digests.append(digest(context))
        self.record("skill_context_supplied" if self.skill_mode == "on" else "agent_context_supplied",
                                             {"agent_call": self.agent_calls, "context_digest": digest(context),
                                              "skill_mode": self.skill_mode,
                                              "skill_bundle_digest": self.skill_identity["bundle_digest"] if self.skill_identity else None,
                                              "loaded_resources": context["skill"]["loaded_resource_paths"] if context["skill"] else [],
                                              "meaning": "provider input supplied, not proof of model use"})
        before = fingerprint_inputs(self.files)
        service_error=None
        key='native_proposal_'+digest({'root':str(self.root),'call':self.agent_calls})
        try:
            if service_retry is not None:
                key=service_retry['key']
                proposal=provider.invoke(copy.deepcopy(context),key,retry_of=service_retry['previous_key'])
            elif hasattr(provider,'next_service_retry'):
                proposal=provider.invoke(copy.deepcopy(context),key)
            else:
                proposal = provider(copy.deepcopy(context))
        except ProviderServiceError as exc:
            service_error=exc
            self.record('proposal_service_unavailable',{'provider_key':key,'diagnostic':exc.diagnostic,
                'agent_call':self.agent_calls,'candidate_unchanged':True})
        finally:
            self.agent_seconds += time.monotonic() - started
            self._check_authority()
            if fingerprint_inputs(self.files) != before:
                raise ValueError("agent directly changed inputs; only harness-applied proposals are allowed")
            if self.agent_seconds > self.budgets["max_agent_seconds"]:
                raise BudgetExhausted("agent time budget exceeded")
        if service_error is not None:
            plan=provider.next_service_retry(key) if hasattr(provider,'next_service_retry') else {'allowed':False}
            if not plan['allowed']: raise service_error
            return self._propose(provider,feedback,selections,proposal_feedback,investigation_only,plan)
        if isinstance(proposal, dict) and proposal.get('type') == 'investigation' and 'hypotheses' in proposal:
            from .diagnosis import assess_hypotheses
            diagnosis_started = time.monotonic()
            try:
                if not self._raw_records_valid([b['run_id'] for b in self.bundles]):
                    raise ValueError('raw evidence changed before hypothesis query')
                assessment = assess_hypotheses(proposal['hypotheses'], self.candidate_digest,
                    feedback['check_report_digest'], self.files, self._combined_bundle()['observations'])
            except (ValueError, TypeError, KeyError) as exc:
                # A malformed hypothesis is not a refuted physical cause and
                # must not bypass charging the enclosing patch submission.
                assessment = {'schema_version': 'diagnostic-hypotheses-v1', 'status': 'ERROR',
                              'reason': str(exc), 'candidate_digest': self.candidate_digest,
                              'check_report_digest': feedback['check_report_digest']}
            assessment['diagnostic_seconds'] = time.monotonic() - diagnosis_started
            immutable_json(self.root/'diagnoses'/('call_{}.json'.format(self.agent_calls)), assessment)
            self.record('hypotheses_assessed', assessment)
        return proposal

    @serialized
    def attempt_repair(self, proposal, feedback, selections):
        # Every completed repair submission is charged BEFORE shape/semantic
        # validation. Only an exact replay of a durable request is free.
        from ..contracts.strict_io import validate_data
        rejection = None
        try:
            validate_data(proposal)
        except ValueError as exc:
            rejection = str(exc)
            proposal = {"invalid_submission_type": type(proposal).__name__, "reason": rejection}
        request_key = proposal.get("idempotency_key", uuid.uuid4().hex) if isinstance(proposal, dict) else uuid.uuid4().hex
        if not isinstance(request_key, str) or not request_key or len(request_key) > 256:
            rejection = "bounded nonempty idempotency key required"
            request_key = uuid.uuid4().hex
        try:
            try:
                reservation = self.ledger.reserve(request_key, proposal, self.candidate_digest)
            except ValueError as exc:
                # Reusing a key for DIFFERENT bytes is a rejected submission,
                # not an unmetered retry channel.
                rejection = str(exc)
                reservation = self.ledger.reserve(uuid.uuid4().hex, proposal, self.candidate_digest)
        except LedgerBudgetExhausted as exc:
            raise BudgetExhausted(str(exc))
        self.attempts = self.ledger.count
        if reservation["replayed"]:
            receipt = reservation["receipt"]
            if receipt is None:
                raise ValueError("interrupted reservation requires explicit session resume")
            return receipt["applied"]
        attempt = reservation["number"]
        try:
            self._check_authority()
        except (ValueError, OSError) as exc:
            # A stale worker must not overwrite the newer event/checkpoint
            # stream. Its syntactically valid submission still spends a slot.
            self.ledger.finish(attempt, "REJECTED", {"applied": False, "reason": str(exc)})
            return False
        self.record("repair_attempt_started", {"attempt_id": attempt, "proposal": proposal})
        try:
            if rejection:
                raise ValueError(rejection)
            if feedback.get('initialization_repair'):
                from .initialization_repair import validate_shape
                validate_shape(proposal)
            if (not isinstance(proposal, dict) or proposal.get("type") != "patch" or
                    not isinstance(proposal.get("candidate_digest"), str) or
                    not isinstance(proposal.get("check_report_digest"), str) or not isinstance(proposal.get("operations"), list)):
                raise ValueError("malformed repair submission")
            if proposal.get("candidate_digest") != self.ledger.head():
                raise ValueError("stale candidate base")
            if 'hypotheses' in proposal or self.plan.get('repair_policy', {}).get('require_hypotheses'):
                from .diagnosis import assess_hypotheses
                if not self._raw_records_valid([b['run_id'] for b in self.bundles]):
                    raise ValueError('raw evidence changed before hypothesis query')
                diagnosis_started = time.monotonic()
                assessment = assess_hypotheses(proposal.get('hypotheses'), self.candidate_digest,
                    feedback['check_report_digest'], self.files, self._combined_bundle()['observations'])
                assessment['diagnostic_seconds'] = time.monotonic() - diagnosis_started
                immutable_json(self.root/'diagnoses'/('attempt_{}.json'.format(attempt)), assessment)
                self.record('hypotheses_assessed', assessment)
                selected = next((h for h in assessment['hypotheses']
                                 if h['hypothesis_id'] == proposal.get('selected_hypothesis_id')), None)
                if not selected or selected['status'] != 'supported':
                    raise ValueError('patch needs a selected evidence-supported hypothesis; invalid tests are not refutations')
            if feedback.get('initialization_repair'):
                from .initialization_repair import validate_patch as validate_initialization_patch
                if (feedback.get('execution_repair') or not self.reports or
                        feedback['check_report_digest'] != digest(self.reports[-1]) or
                        not self._raw_records_valid([b['run_id'] for b in self.bundles])):
                    raise ValueError('initialization repair diagnosis is stale or evidence changed')
                diagnostics,diagnosis = self._initialization_feedback(self.reports[-1])
                if diagnostics != feedback.get('state_diagnostics') or diagnosis != feedback['initialization_repair']:
                    raise ValueError('initialization repair not established by current native evidence')
                patch = validate_initialization_patch(proposal,feedback,self.plan.get('repair_policy',{}),
                                                      self.files,self.instance,self.repository_root)
            elif feedback.get('execution_repair'):
                from .execution_repair import diagnose, validate_patch as validate_execution_patch
                execution = self.executions[-1] if self.executions else {}
                if (execution.get('candidate_digest') != self.candidate_digest or
                        not self.reports or feedback['check_report_digest'] != digest(self.reports[-1]) or
                        not self._raw_records_valid([execution['run_id']]) or
                        diagnose(execution,self.plan.get('repair_policy',{}),self.files,self.instance,self.repository_root)
                        != feedback['execution_repair']):
                    raise ValueError('execution repair diagnosis is stale or not established by current raw evidence')
                patch = validate_execution_patch(proposal,feedback,self.plan.get('repair_policy',{}),
                                                 self.files,self.instance,self.repository_root)
            else:
                patch = validate_patch(proposal, feedback, selections, self.files,
                                       self.plan.get("repair_policy", {}), self.repository_root, skill_mode=self.skill_mode,
                                       frozen_instance=self.instance, mapping=self.current_mapping)
            immutable_json(self.root / "repairs" / ("attempt_{}.json".format(attempt)), patch)
            if patch["status"] == "NO_OP":
                self.ledger.finish(attempt, "NO_OP", {"applied": False})
                self.record("repair_no_op", {"attempt_id": attempt})
                return False
            self.ledger.journal(attempt, patch["changes"])
            # Validate every original byte again before the first write.
            for change in patch["changes"]:
                if Path(change["path"]).read_text(encoding="utf-8") != change["before"]:
                    raise ValueError("input changed after patch validation")
            applied = []
            try:
                for change in patch["changes"]:
                    atomic_projection(change["path"], change["after"])
                    applied.append(change)
                # No edited driver/reader may silently invalidate its source,
                # build or profile and leave a rejected mutation on disk.
                # Offline re-audit must provide a new registered identity;
                # the model cannot update authority metadata to approve itself.
                self._validate_plan()
                if not self._mapping_report()['valid']:
                    raise ValueError('patch invalidates source/semantic binding; offline re-audit required')
            except (ValueError,TypeError,KeyError,IndexError,OSError,AttributeError):
                for change in reversed(applied):
                    atomic_projection(change["path"], change["before"])
                raise
            self._refresh_candidate()
            self.ledger.finish(attempt, "APPLIED", {"applied": True, "candidate_digest": self.candidate_digest})
            self.record("repair_applied", {"attempt_id": attempt, "candidate_digest": self.candidate_digest,
                                            "recheck_ids": [c["check_id"] for c in self.instance["checks"]]})
            return True
        except (ValueError, TypeError, KeyError, IndexError, OSError, AttributeError) as exc:
            self.ledger.finish(attempt, "REJECTED", {"applied": False, "reason": str(exc)})
            details = {"attempt_id": attempt, "reason": str(exc)}
            if getattr(exc,'diagnostic',None) is not None:
                details['proposal_validation'] = exc.diagnostic
            self.record("repair_rejected", details)
            return False

    @serialized
    def run(self, proposal_provider=None, visual_provider=None):
        # Provider identity is an invocation concern, never executable metadata
        # in the frozen plan. On resume it must be explicitly supplied again.
        self._visual_provider = visual_provider
        outcome, reason, stage = "UNAVAILABLE", "not_started", "loaded"
        try:
            self._validate_plan()
            binding = self._mapping_report()
            self.record("mapping_validated", binding)
            if not binding["valid"]:
                return self.finish("UNAVAILABLE", "mapping_binding_gap", stage, binding)
            while True:
                report = self.evaluate_stage(stage)
                # Recover existing raw data first. Only then consider an
                # owner-approved new run for missing evidence, never for a
                # complete observed violation or parser/execution failure.
                from .evidence_recovery import recovery_needs
                report = self.recover_observations(stage, report)
                key = (self.candidate_digest, stage)
                extensions = self.plan["stages"][stage].get("extensions", [])
                extension_index = self.extension_counts.get(key, 0)
                while recovery_needs(report, stage) and extension_index < len(extensions):
                    config = extensions[extension_index]
                    if config.get("restart_mode") != "from_start":
                        raise ValueError("resume requires a solver-specific checkpoint adapter")
                    self.extension_counts[key] = extension_index + 1
                    self.record("coverage_extension", {"stage": stage, "extension_index": extension_index, "restart_mode": "from_start"})
                    report = self.evaluate_stage(stage, config)
                    report = self.recover_observations(stage, report)
                    extension_index += 1
                if report["summary"]["stage_pass"]:
                    if stage == "formal":
                        return self.finish("ACCEPTED", "all_formal_requirements_satisfied", stage)
                    stage = STAGES[STAGES.index(stage) + 1]
                    continue
                feedback = build_diagnostic_feedback(report)
                diagnostics,initialization = self._initialization_feedback(report)
                if diagnostics['details']:
                    feedback['state_diagnostics'] = diagnostics
                    self.record('state_difference_diagnosed',diagnostics)
                if initialization:
                    feedback['initialization_repair'] = initialization
                selections = select_procedures(feedback, self.current_mapping) if self.skill_mode == "on" else []
                repairable = repairable_check_ids(feedback)
                investigative = set(repairable)
                from ..capability_graph.operations import repair_capability_check_ids
                repairable &= repair_capability_check_ids(feedback, self.current_mapping)
                if self.skill_mode == "on":
                    repairable &= {s["check_id"] for s in selections if s["eligible"]}
                self.record("skill_routing" if self.skill_mode == "on" else "baseline_repair_routing",
                            {"feedback": feedback, "selections": selections, "repairable_check_ids": sorted(repairable)})
                if initialization:
                    selections = []
                    repairable = {c for f in initialization['fields'] for c in f['check_ids']}
                    self.record('initialization_repair_routing',{'feedback':feedback,
                        'scope':'owner-reviewed exact restoration, independent of Skill; full native regression required'})
                if report.get("execution_error"):
                    from .execution_repair import diagnose
                    diagnosis = (diagnose(self.executions[-1],self.plan.get('repair_policy',{}),
                                         self.files,self.instance,self.repository_root) if self.executions else None)
                    if not proposal_provider or diagnosis is None:
                        return self.finish("ERROR", "solver_execution_error", stage)
                    feedback['execution_repair'] = diagnosis
                    selections = []
                    # A separate execution lane: do not invent a physical
                    # FAIL or let an UNAVAILABLE check authorize a patch.
                    repairable = {'execution_input_repair'}
                    self.record('execution_repair_routing',{'feedback':feedback,
                        'scope':'registered asset path only; physical check statuses unchanged'})
                if not proposal_provider or not repairable:
                    if proposal_provider and investigative:
                        # Missing metadata permits one bounded read-only answer,
                        # never a blind write or self-authorized capability tag.
                        from ..proposal_protocol import ProposalFormatError
                        rejected = None
                        while True:
                            try:
                                finding = self._propose(proposal_provider, feedback, selections, rejected, True)
                                self.record('capability_investigation', {'proposal': finding,
                                    'accepted_as_investigation': isinstance(finding, dict) and finding.get('type') == 'investigation',
                                    'inputs_modified': False, 'requires_new_admitted_binding': True})
                                break
                            except ProposalFormatError as exc:
                                rejected = exc.feedback()
                                self.record('proposal_format_rejected', rejected)
                    outcome = "FAIL" if any(r["mandatory"] and r["status"] == "FAIL" for r in report["checks"]) else "UNAVAILABLE"
                    return self.finish(outcome, "needs_observation_capability_or_bounded_investigation", stage)
                # Invalid/no-op proposals consume attempts without rerunning solver.
                proposal_feedback = None
                while self.attempts < 3:
                    from ..proposal_protocol import ProposalFormatError
                    try:
                        proposal = self._propose(proposal_provider, feedback, selections, proposal_feedback)
                    except ProposalFormatError as exc:
                        proposal_feedback = exc.feedback()
                        self.attempt_repair({"type": "completed_format_error",
                            "idempotency_key": "format-error-call-{}".format(self.agent_calls),
                            "diagnostic": proposal_feedback}, feedback, selections)
                        self.record('proposal_format_rejected', proposal_feedback)
                        continue
                    if isinstance(proposal, dict) and proposal.get("type") == "investigation":
                        self.record("investigation_only", proposal)
                        proposal_feedback = {'status': 'INVESTIGATION_ONLY', 'findings': proposal}
                        continue
                    if self.attempt_repair(proposal, feedback, selections):
                        stage = "loaded"  # conservative full regression, shared budget
                        break
                    proposal_feedback = {'status': 'PATCH_NOT_APPLIED', 'details': self.events[-1]}
                else:
                    raise BudgetExhausted("three repair attempts exhausted")
        except (BudgetExhausted, WorkflowBudgetExceeded) as exc:
            outcome, reason = "BUDGET_EXHAUSTED", str(exc)
        except Exception as exc:
            outcome, reason = "ERROR", "{}: {}".format(type(exc).__name__, exc)
        return self.finish(outcome, reason, stage)

    def finish(self, status, reason, stage, extra=None):
        from .states import run_axes
        reliable = []
        for item in STAGES:
            permit = self.permits.get(item)
            try:
                valid = (permit and permit['candidate_digest'] == self.candidate_digest and
                         self.ledger.has_permit(item, self.candidate_digest, permit) and
                         self._raw_records_valid(permit['run_ids']))
            except (ValueError, OSError):
                valid = False
            if not valid:
                break
            reliable.append(item)
        summary = {"status": status, "reason": reason, "stage": stage, "candidate_digest": self.candidate_digest,
                   "last_reliable_completed_stage": reliable[-1] if reliable else None,
                   "last_reliable_stage_scope": "contiguous current-candidate permits with unchanged raw artifacts; not merely a returned process",
                   "instance_digest": self.instance["instance_digest"], "package_id": self.instance["package_id"],
                   "package_version": self.instance["package_version"], "repair_attempts": self.attempts,
                   "repair_accounting": self.lineage_identity.get("repair_accounting", "legacy-v1"),
                   "solver_executions": self.solver_executions, "solver_seconds": self.solver_seconds,
                   "agent_calls": self.agent_calls, "agent_seconds": self.agent_seconds,
                   "scene_mapping_skill": self.skill_identity, "skill_context_calls": self.initial_skill_calls + len(self.skill_context_digests),
                   "skill_mode": self.skill_mode, "skill_treatment": self.treatment,
                   "treatment_digest": self.treatment_digest, "checker_code_digest": self.engine_digest,
                   "agent_context_calls": self.initial_agent_calls + len(self.agent_context_digests),
                   "construction_agent_calls": self.initial_agent_calls, "construction_agent_seconds": self.initial_agent_seconds,
                   "skill_usage_claim": "context delivery only; model adherence and solver effectiveness not inferred",
                   "observation_seconds": self.observation_seconds, "checking_seconds": self.checking_seconds,
                   "observation_reextractions": self.reextractions, "observation_reextraction_seconds": self.reextraction_seconds,
                   "diagnostic_seconds": sum(e['details'].get('diagnostic_seconds', 0) for e in self.events
                                             if e['event'] == 'hypotheses_assessed'),
                   "diagnosis_records": len([e for e in self.events if e['event'] == 'hypotheses_assessed']),
                   "diagnosis_refs": [{'path': p.relative_to(self.root).as_posix(), 'sha256': file_digest(p)}
                                      for p in sorted((self.root/'diagnoses').glob('*.json'))],
                   "visual_reviews": [e['details'] for e in self.events if e['event'] == 'visual_review_finished'],
                   "render_seconds": sum(e['details'].get('render_seconds', 0.) for e in self.events if e['event'] == 'visual_review_finished'),
                   "visual_review_seconds": sum(e['details'].get('review_seconds', 0.) for e in self.events if e['event'] == 'visual_review_finished'),
                   "observation_recovery_budget": self.plan.get("observation_recovery"),
                   "timing_scope": {"solver_seconds": "subprocess wall time including startup, solver-side export/IO; not pure kernel time",
                                    "observation_seconds": "raw observation extraction", "checking_seconds": "predicate evaluation and its version binding",
                                    "agent_seconds": "proposal/investigation provider wall time including initial construction",
                                    "elapsed_seconds": "SceneSession only; excludes preceding initial construction",
                                    "rendering": "render_seconds is bounded auxiliary render subprocess wall time; visual review is separately reported and included in agent_seconds",
                                    "other_overhead": "included in elapsed_seconds, not attributed to solver"},
                   "execution_environment": self.plan.get("execution_environment", {"status": "synthetic_not_a_benchmark"}),
                   "observer_identity": self.executions[-1].get('observer_identity') if self.executions else None,
                   "backend_receipts": [e.get('backend_receipt') for e in self.executions],
                   "elapsed_seconds": time.monotonic() - self.started, "budgets": self.budgets,
                   "evidence_basis": self.plan.get("evidence_basis"), "extra": extra,
                   "latest_check_summary": self.reports[-1]["summary"] if self.reports else None,
                   "remaining_check_ids": [c["check_id"] for c in self.instance["checks"] if c["mandatory"] and
                                            (status != "ACCEPTED" and STAGES.index(c["stage"]) >= STAGES.index(stage))]}
        summary["state_axes_version"] = "1.0"
        summary["protocol_record_refs"] = self.protocol_refs
        summary["state_axes"] = run_axes(status, [r for r in self.reports if r["candidate_digest"] == self.candidate_digest],
                                        [e for e in self.executions if e["candidate_digest"] == self.candidate_digest])
        immutable_json(self.root / "run_card.json", summary)
        self.record("terminated", summary)
        return summary


def reparse_execution(instance, mapping, execution, sources, output):
    """Versioned re-audit of immutable raw output; not a new simulation/repair."""
    executions = execution if isinstance(execution, list) else [execution]
    if not executions or len({e["stage"] for e in executions}) != len(executions):
        raise ValueError("select exactly one explicit execution per stage for a candidate re-audit")
    bundles = [extract_observations(instance, mapping, e, e["output_dir"], sources[e["stage"]] if isinstance(sources, dict) else sources) for e in executions]
    bundle = dict(bundles[0], observations=[row for b in bundles for row in b["observations"]], errors=[err for b in bundles for err in b["errors"]])
    stage = max((e["stage"] for e in executions), key=STAGES.index)
    report = evaluate_checks(instance, bundle, mapping, stage)
    execution_errors = [e["run_id"] for e in executions if e.get("returncode") != 0 or not e.get("inputs_unchanged")]
    if execution_errors:
        report["summary"].update(stage_pass=False, final_accepted=False, execution_errors=execution_errors)
    write_check_reports(output, bundle, report)
    write_json(Path(output) / "reaudit_provenance.json", {"basis": "raw_output_replay", "new_solver_executions": 0,
               "execution_digest": digest(execution), "adapter_definition_digest": digest(sources)})
    return report
