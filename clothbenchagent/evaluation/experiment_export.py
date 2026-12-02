"""October paper-handoff acquisition views, NOT an independent evaluator.

Historical SceneSession runs can be replayed into the proposed 39-table
contract. Missing fields remain null with per-cell explanations. Online
verdicts never become independent labels/outcomes, and this reader cannot
admit a formal campaign. Existing source files are never changed.
"""
import copy
import csv
import hashlib
import json
from pathlib import Path

from ..contracts.scene_package import digest, file_digest, immutable_json
from ..contracts.strict_io import confined, load, loads, validate_data
from ..native_cipc import validate_snapshot_clock


EXPORT_VERSION = "paper-acquisition-replay-v1"
CONTRACT_SHA256 = "bd81cd7616441eba5b6e1f1991f89536caeb43e58fd083044a957e2ae8998c50"
STATUS_MAP = {"PASS": "PASS", "FAIL": "FAIL", "UNAVAILABLE": "UNRESOLVED",
              "UNSUPPORTED": "UNRESOLVED", "ERROR": "TOOL_ERROR"}
STAGES = {"loaded": "loaded", "probe": "probe", "formal": "final"}


def read_contract(path):
    if file_digest(path) != CONTRACT_SHA256:
        raise ValueError("unregistered export contract version")
    data = load(path)
    tables = {t["name"]: t for t in data["tables"]}
    if len(tables) != len(data["tables"]) or len(tables) != 39:
        raise ValueError("duplicate or missing contract tables")
    for table in tables.values():
        fields = {f["field"]: f for f in table["fields"]}
        if len(fields) != len(table["fields"]) or not set(table["primary_key"]) <= set(fields):
            raise ValueError("ambiguous table definition")
    return tables


class AcquisitionViews:
    """Typed partial views. Every populated cell has an explicit source locator.

    A metadata provenance entry describes a transformation, not independent
    physical truth. Structural checks below are not a full relational or
    scientific validation of the handoff contract.
    """
    def __init__(self, tables, campaign_id, evidence_level):
        if evidence_level not in ("historical_replay", "synthetic"):
            raise ValueError("this exporter is not a formal experiment runner")
        self.tables = tables
        self.campaign_id = campaign_id
        self.evidence_level = evidence_level
        self.rows = {name: [] for name in tables}
        self.keys = {name: set() for name in tables}
        self.provenance = []

    def add(self, table, values, origin, missing=None):
        spec = self.tables[table]
        fields = {f["field"]: f for f in spec["fields"]}
        if set(values) - set(fields):
            raise ValueError("unknown export field: " + table)
        if not origin or not origin.get("path") or not origin.get("sha256") or not origin.get("locator"):
            raise ValueError("source path, hash and locator required")
        row = {key: copy.deepcopy(values.get(key)) for key in fields}
        validate_data(row)
        for key, val in row.items():
            if val is None:
                continue
            kind = fields[key]["type"]
            valid = ((kind == "string" and type(val) is str and bool(val)) or
                     (kind == "integer" and type(val) is int) or
                     (kind == "number" and type(val) in (int, float)) or
                     (kind == "boolean" and type(val) is bool) or kind == "json")
            if not valid:
                raise ValueError("incorrect field type: " + table + "." + key)
        pk = tuple(row[key] for key in spec["primary_key"])
        if any(val is None for val in pk) or pk in self.keys[table]:
            raise ValueError("missing or duplicate primary key: " + table)
        omissions = {}
        for key, value in row.items():
            if value is None:
                reason = (missing or {}).get(key)
                if not reason:
                    raise ValueError("missing field needs explanation: " + table + "." + key)
                omissions[key] = {"reason": reason, "obligation": fields[key]["obligation"]}
        self.keys[table].add(pk)
        self.rows[table].append(row)
        self.provenance.append({"table": table, "primary_key": list(pk), "source": origin,
                                "populated_fields": [k for k, v in row.items() if v is not None],
                                "missing_fields": omissions})
        return row

    def add_partial(self, table, values, origin, explanations=None):
        missing = {f["field"]: "not acquired by this adapter; not inferred from online success"
                   for f in self.tables[table]["fields"] if values.get(f["field"]) is None}
        missing.update(explanations or {})
        return self.add(table, values, origin, missing)

    def write(self, root, source_manifest):
        root = Path(root).absolute()
        if root.exists() or any(p.is_symlink() for p in (root,) + tuple(root.parents)):
            raise ValueError("new nonredirected export directory required")
        root.mkdir(parents=True)
        exports = root / "exports"
        exports.mkdir()
        inventory = {}
        for name, spec in sorted(self.tables.items()):
            path = exports / (name + ".csv")
            fields = [f["field"] for f in spec["fields"]]
            types = {f["field"]: f["type"] for f in spec["fields"]}
            with path.open("x", encoding="utf-8-sig", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=fields)
                writer.writeheader()
                for row in self.rows[name]:
                    writer.writerow({k: "" if v is None else
                                     json.dumps(v, ensure_ascii=False, allow_nan=False)
                                     if types[k] == "json" or type(v) is bool else v
                                     for k, v in row.items()})
            inventory[name] = {"rows": len(self.rows[name]), "sha256": file_digest(path),
                               "path": path.relative_to(root).as_posix(),
                               "state": "PARTIAL_ACQUISITION" if self.rows[name] else "NOT_ACQUIRED"}
        immutable_json(root / "row_provenance.json", self.provenance)
        immutable_json(root / "source_manifest.json", source_manifest)
        gaps = sum(len(row["missing_fields"]) for row in self.provenance)
        report = {"schema_version": EXPORT_VERSION, "campaign_id": self.campaign_id,
                  "evidence_level": self.evidence_level, "formal_ready": False,
                  "independent_evaluation_performed": False,
                  "contract_sha256": CONTRACT_SHA256, "tables": inventory,
                  "missing_cells": gaps, "source_manifest_sha256": file_digest(root / "source_manifest.json"),
                  "row_provenance_sha256": file_digest(root / "row_provenance.json"),
                  "scope": "source-bound partial acquisition replay, not EA/EB/EC/ED results",
                  "formal_blockers": ["no new frozen campaign or planned denominator",
                                      "independent requirements/labels/terminal evaluator not supplied",
                                      "partial source mappings; empty tables are not measured zeros"]}
        immutable_json(root / "export_manifest.json", report)
        return report


class Sources:
    def __init__(self, root, anchor="run_card.json"):
        self.root = Path(root).absolute()
        confined(self.root, anchor)
        self.files = {}

    def register(self, relative, expected=None, size=None):
        path = confined(self.root, relative)
        actual = file_digest(path)
        if expected is not None and actual != expected:
            raise ValueError("source digest conflict: " + relative)
        length = path.stat().st_size
        if size is not None and length != size:
            raise ValueError("source size conflict: " + relative)
        row = {"path": relative, "sha256": actual, "bytes": length}
        if relative in self.files and row != self.files[relative]:
            raise ValueError("source changed while replaying: " + relative)
        self.files[relative] = row
        return row

    def read(self, relative, max_bytes=16*1024**2):
        ref = self.register(relative)
        path = confined(self.root, relative)
        if path.stat().st_size > max_bytes:
            raise ValueError("oversized source record")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
            raise ValueError("source changed during read")
        return loads(raw.decode("utf-8"))

    def origin(self, path, locator="/", transform="identity or explicitly named export field mapping"):
        row = self.files.get(path) or self.register(path)
        return dict(row, locator=locator, transform=transform)

    def relative(self, path):
        # Validate before resolve: symlink aliases must not be laundered.
        relative = Path(path).absolute().relative_to(self.root).as_posix()
        confined(self.root, relative)
        return relative

    def verify_unchanged(self):
        for path, row in list(self.files.items()):
            self.register(path, row["sha256"], row["bytes"])


def replay_scene(scene_root, contract_path, campaign_id, trial_id):
    """Read a SceneSession without executing Agent, solver, or current checker.

    Native snapshots are indexed, not rerendered or treated as new independent
    truth. All execution artifacts are checked against the saved receipts.
    Initial and revised task versions must be exported as separate trials.
    """
    sources = Sources(scene_root)
    views = AcquisitionViews(read_contract(contract_path), campaign_id, "historical_replay")
    task = sources.read("frozen_task_instance.json")
    from ..contracts.scene_package import validate_instance
    validate_instance(task)
    card = sources.read("run_card.json")
    if card["instance_digest"] != task["instance_digest"]:
        raise ValueError("run card/task identity conflict")
    task_id = task["instance_digest"]
    mapping = sources.read("mapping_plan.json")
    if mapping["instance_digest"] != task_id:
        raise ValueError("mapping/task identity conflict")
    checked_reports = _replay_events(sources, views, trial_id)
    views.add_partial("trials", {"trial_id": trial_id, "campaign_id": campaign_id,
        "unit_id": task_id, "input_manifest_ref": "input_inventory.json",
        "final_candidate_id": card["candidate_digest"]}, sources.origin("run_card.json"),
        {"experiment_id": "historical engineering run, not retrospectively assigned EA-EH",
         "condition_id": "old Skill flag is not a registered new experimental condition",
         "terminal_status": "online status retained in source; no independent terminal judgment",
         "repeat_id": "no repeat registered for this new experimental protocol"})
    views.add_partial("tasks", {"task_id": task_id, "package_id": task["package_id"],
        "package_version": task["package_version"], "task_sha256": task_id,
        "resolved_parameters_ref": "frozen_task_instance.json#/parameters",
        "checks_ref": "frozen_task_instance.json#/checks",
        "observation_plan_ref": "frozen_task_instance.json#/phases"}, sources.origin("frozen_task_instance.json"))
    check_defs = {c["check_id"]: c for c in task["checks"]}
    for i, check in enumerate(task["checks"]):
        views.add_partial("checks", {"task_id": task_id, "check_id": check["check_id"],
            "predicate_version": check["predicate_id"] + "@" + check["predicate_version"],
            "subjects_json": check["subjects"], "stage": STAGES[check["stage"]],
            "mandatory": check["mandatory"], "dependency_ids_json": check["dependencies"],
            "parameters_ref": "frozen_task_instance.json#/checks/{}/parameters".format(i)},
            sources.origin("frozen_task_instance.json", "/checks/{}".format(i)),
            {"requirement_ids_json": "online requirement_refs preserved in source, not independent reference IDs",
             "obligation_class": "setup/quality classification must be reviewed, not inferred from stage"})
    candidates = {}
    for path in sorted((sources.root / "candidates").glob("*.json")):
        relative = sources.relative(path)
        candidate = sources.read(relative)
        cid = candidate["candidate_digest"]
        if candidate["mapping"]["instance_digest"] != task_id or candidate["mapping"]["candidate_digest"] != cid:
            raise ValueError("candidate mapping conflict")
        if cid in candidates or path.stem != cid:
            raise ValueError("duplicate/renamed candidate")
        for entry in candidate["inputs"].values():
            sources.register("input_blobs/" + entry["sha256"], entry["sha256"])
        candidates[cid] = candidate
        views.add_partial("candidates", {"candidate_id": cid, "trial_id": trial_id,
            "task_id": task_id, "input_sha256": digest(candidate["inputs"]), "snapshot_ref": relative},
            sources.origin(relative, "/", "input_sha256=digest(inputs); NOT candidate_digest"))
    if card["candidate_digest"] not in candidates:
        raise ValueError("missing current candidate snapshot")
    evidence = {}
    execution_map = {}
    for path in sorted((sources.root / "execution_records").glob("*.json")):
        relative = sources.relative(path)
        rec = sources.read(relative)
        rid, cid = rec["run_id"], rec["candidate_digest"]
        if rec["instance_digest"] != task_id or cid not in candidates or rid in execution_map:
            raise ValueError("execution task/candidate/run identity conflict")
        if rec.get("evidence_basis") != "measured_solver_run":
            raise ValueError("synthetic or unclassified execution cannot enter real replay")
        if rec["mapping_digest"] != digest(candidates[cid]["mapping"]):
            raise ValueError("execution mapping version conflict")
        prefix = Path(rec["output_dir"]).absolute().relative_to(sources.root).as_posix()
        if prefix != "executions/" + rid:
            raise ValueError("unexpected execution output path")
        input_hash = digest(candidates[cid]["inputs"])
        for name, meta in rec["artifacts"].items():
            artifact = prefix + "/" + name
            sources.register(artifact, meta["sha256"], meta["bytes"])
            eid = digest({"trial": trial_id, "run": rid, "path": artifact, "sha256": meta["sha256"]})
            evidence[(rid, name)] = eid
            views.add_partial("evidence", {"evidence_id": eid, "trial_id": trial_id,
                "candidate_id": cid, "execution_id": rid, "path": artifact,
                "sha256": meta["sha256"], "input_sha256": input_hash},
                sources.origin(relative, "/artifacts/" + name),
                {"validity_status": "bytes match receipt; semantic freshness requires independent evaluation",
                 "access_role": "export is evaluator-side only; Agent access policy not inferred"})
        child_name = prefix + "/child_result.json"
        child = sources.read(child_name) if "child_result.json" in rec["artifacts"] else {}
        if child and (child["run_id"] != rid or child["stage"] != rec["stage"]):
            raise ValueError("child result belongs to another execution")
        binary = candidates[cid]["inputs"].get("jgsl", {}).get("sha256")
        if child and child.get("binary_sha256") != binary:
            raise ValueError("native binary differs from candidate")
        status = ("timeout" if rec.get("timed_out") else "tool_error" if rec.get("error") or not rec.get("inputs_unchanged")
                  else "solver_failed" if rec["returncode"] != 0 else None)
        if child and status is None:
            end = task["phases"][rec["stage"]]["end"]
            status = "completed" if child["actual_time"] >= end else "interrupted"
        row = {"execution_id": rid, "trial_id": trial_id, "candidate_id": cid,
               "input_sha256": input_hash, "stage": STAGES[rec["stage"]],
               "wall_seconds": rec["wall_seconds"], "exit_code": rec["returncode"],
               "execution_status": status, "raw_manifest_ref": relative + "#/artifacts",
               "physical_end_time": child.get("actual_time"), "completed_steps": child.get("completed_steps"),
               "binary_sha256": child.get("binary_sha256")}
        if "process_invocation.json" in rec["artifacts"]:
            row["command_ref"] = prefix + "/process_invocation.json"
        views.add_partial("executions", row, sources.origin(relative, "/",
            "wrapper timing/status; child_result actual clock/steps/binary (separately hash-verified)"))
        execution_map[rid] = rec
        stream_name = "observations/observations.jsonl"
        if stream_name in rec["artifacts"]:
            _native_frames(sources, views, prefix + "/" + stream_name, rec,
                           evidence[(rid, stream_name)], child)
    for path in sorted((sources.root / "checks").glob("*/check_results.json")):
        relative = sources.relative(path)
        report = sources.read(relative)
        cid = report["candidate_digest"]
        if report["instance_digest"] != task_id or cid not in candidates:
            raise ValueError("check report task/candidate conflict")
        if digest(report) not in checked_reports:
            raise ValueError("check report lacks original hash-bound stage event")
        if len({c["check_id"] for c in report["checks"]}) != len(report["checks"]):
            raise ValueError("duplicate check verdict")
        for i, check in enumerate(report["checks"]):
            definition = check_defs.get(check["check_id"])
            if definition is None or any(check[k] != definition[k] for k in ("predicate_id", "predicate_version", "mandatory", "stage")):
                raise ValueError("check criterion version conflict")
            if check["status"] == "NOT_APPLICABLE":
                continue  # No invented PASS; raw report retains applicability.
            refs = []
            for ref in check["evidence_refs"]:
                rec = execution_map.get(ref["run_id"])
                if not rec or rec["candidate_digest"] != cid:
                    raise ValueError("cross-candidate evidence in verdict")
                metadata = rec["artifacts"].get(ref["path"])
                if not metadata or metadata["sha256"] != ref["sha256"]:
                    raise ValueError("verdict evidence digest mismatch")
                refs.append(evidence[(ref["run_id"], ref["path"])])
            status = STATUS_MAP[check["status"]]
            if check["reason"].startswith("not_due_until_"):
                status = "PENDING"
            if status in ("PASS", "FAIL") and (not refs or check["sufficiency"] != "sufficient"):
                raise ValueError("definitive online verdict lacks supporting evidence")
            views.add_partial("verdicts", {"verdict_id": digest([trial_id, relative, check["check_id"]]),
                "trial_id": trial_id, "candidate_id": cid, "check_id": check["check_id"],
                "evaluator_role": "online", "verdict": status,
                "expected_ref": "frozen_task_instance.json#/checks",
                "sufficiency_reason": check["sufficiency"] + ": " + check["reason"],
                "evidence_ids_json": sorted(set(refs)), "evaluator_version": report["checker_code_digest"]},
                sources.origin(relative, "/checks/{}".format(i), "STATUS_MAP; no independent label inferred"))
    sources.verify_unchanged()
    return views, {"root": str(sources.root), "files": sources.files,
                   "read_only_replay": True, "old_online_status": card["status"],
                   "task_digest": task_id, "solver_executions_read": len(execution_map),
                   "source_unchanged": True}


def _native_frames(sources, views, name, execution, eid, child):
    """Bounded streaming: large state arrays stay in their original JSONL."""
    previous, sequence, count = None, 0, 0
    path = confined(sources.root, name)
    components_name = str(Path(name).parent.parent / "loaded_components.json")
    if "loaded_components.json" not in execution["artifacts"]:
        raise ValueError("native component source manifest missing")
    components = sources.read(components_name)
    expected = {c["object_id"]: (c["range"], c["sha256"]) for c in components}
    if len(expected) != len(components):
        raise ValueError("duplicate loaded component identity")
    with path.open("rb") as stream:
        while True:
            raw = stream.readline(32*1024**2 + 1)
            if not raw:
                break
            if len(raw) > 32*1024**2:
                raise ValueError("oversized native snapshot line")
            row = loads(raw.decode("utf-8"))
            count += 1
            if row.get("schema_version") != "cipc-native-v1" or row["run_id"] != execution["run_id"]:
                raise ValueError("native snapshot version/identity conflict")
            if row.get("coordinate_space") != "world" or row.get("length_unit") != "m":
                raise ValueError("native coordinate/unit conflict; no implicit relabeling")
            actual = {c["object_id"]: (c["range"], c["asset_sha256"]) for c in row["components"]}
            if len(actual) != len(row["components"]) or actual != expected:
                raise ValueError("native object identity/range/asset conflict")
            sequence = validate_snapshot_clock(row["native_snapshot"]["step"], row["time"], previous, sequence)
            previous = row["time"]
            if count == 1:
                ids = [c["object_id"] for c in row["components"]]
                if len(ids) != len(set(ids)):
                    raise ValueError("duplicate loaded object identity")
                for i, component in enumerate(row["components"]):
                    views.add_partial("objects", {"execution_id": execution["run_id"],
                        "object_id": component["object_id"],
                        "representation": {"cloth": "shell", "deformable": "volume"}[component["representation"]],
                        "element_mapping_ref": name + "#line:1/components/{}/range".format(i),
                        "source_evidence_id": eid}, sources.origin(name, "line:1/components/{}".format(i)),
                        {"source_asset_id": "asset hash retained in native component; global asset registry mapping pending",
                         "role": "independent role mapping not inferred from object name"})
            views.add_partial("frames", {"execution_id": execution["run_id"], "frame_id": str(sequence),
                "physical_time": row["time"], "completed_step": sequence,
                "object_state_manifest_ref": name + "#line:{}".format(count),
                "identity_mapping_ref": name + "#line:{}/components".format(count),
                "raw_evidence_id": eid, "frame_status": "available"},
                sources.origin(name, "line:{}".format(count), "native step sequence and native clock, not file-count inference"))
    if child and (count == 0 or sequence != child["completed_steps"] or previous != child["actual_time"]):
        raise ValueError("native snapshot/child clock or step disagreement")


def _replay_events(sources, views, trial_id):
    previous, checked = None, set()
    event_types = {"execution_started": "enter", "execution_finished": "stop",
                   "stage_checked": "check", "stage_permitted": "permit"}
    for sequence, path in enumerate(sorted((sources.root / "events").glob("*.json"))):
        relative = sources.relative(path)
        event = sources.read(relative)
        if event["previous_digest"] != previous or event["sequence"] != sequence:
            raise ValueError("stage event chain identity/order conflict")
        previous = digest(event)
        details = event["details"]
        if event["event"] == "stage_checked":
            checked.add(details["report_digest"])
        if event["event"] not in event_types:
            continue
        stage = details.get("stage") or details.get("summary", {}).get("stage")
        views.add_partial("stage_events", {"event_id": digest([trial_id, sequence, previous]),
            "trial_id": trial_id, "candidate_id": details.get("candidate_digest"),
            "event_type": event_types[event["event"]], "stage": STAGES.get(stage),
            "timestamp_utc": event.get("timestamp_utc"), "monotonic_ns": event.get("monotonic_ns"),
            "clock_domain_id": event.get("clock_domain_id")}, sources.origin(relative),
            {k: "historical event did not record clock metadata; filesystem mtime is not substituted"
             for k in ("timestamp_utc", "monotonic_ns", "clock_domain_id") if event.get(k) is None})
    return checked


def require_formal_export(manifest):
    # Fail closed until an actual independently evaluated campaign collector
    # exists. Changing a flag in a replay manifest cannot promote old runs.
    raise ValueError("acquisition replay is not formal data; frozen registration and independent evaluation required")
