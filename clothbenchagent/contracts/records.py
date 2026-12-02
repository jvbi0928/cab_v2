"""Typed, immutable handoff records beside (not replacing) legacy S/T formats."""
import copy
import re
from pathlib import Path

from .strict_io import canonical, content_hash, exact_fields, confined, load, validate_data

REQUIRED = {
    "S": {"package_ref", "production_ref", "intent_audit_ref"},
    "T": {"instance_ref", "package_ref", "parameter_provenance"},
    "X": {"task_ref", "profile_ref", "treatment", "budgets", "permissions", "environment_ref", "access_ref"},
    "C": {"execution_ref", "inputs", "parent_ref"},
    "R": {"candidate_ref", "stage", "argv", "environment_ref", "execution_status", "raw"},
    "O": {"run_ref", "candidate_ref", "stage", "source_kind", "parser_ref", "raw_refs", "observations"},
    "Q": {"task_ref", "candidate_ref", "observation_ref", "predicate_ref", "axes", "evidence_refs"},
}


def artifact_reference(sha256, media_type):
    return {"reference_type": "artifact", "sha256": sha256, "media_type": media_type}


def _reference(value, nullable=False):
    if value is None and nullable:
        return
    if not isinstance(value, dict):
        raise ValueError("typed/content-addressed reference required")
    if "record_type" in value:
        exact_fields(value, {"record_type", "record_id", "content_digest"})
        if value["record_type"] not in REQUIRED or not isinstance(value["record_id"], str) or not value["record_id"]:
            raise ValueError("unknown typed reference")
        checksum = value["content_digest"]
    else:
        exact_fields(value, {"reference_type", "sha256", "media_type"})
        if value["reference_type"] != "artifact" or not isinstance(value["media_type"], str) or not value["media_type"]:
            raise ValueError("explicit artifact media type required")
        checksum = value["sha256"]
    if not isinstance(checksum, str) or not re.match(r"^[0-9a-f]{64}$", checksum):
        raise ValueError("SHA-256 reference required")


def _payload(kind, value):
    exact_fields(value, REQUIRED[kind], {"extensions"})
    for key, ref in value.items():
        if key.endswith("_ref"):
            _reference(ref, nullable=(key in ("parent_ref", "production_ref", "intent_audit_ref") or kind == "Q" and key == "observation_ref"))
    typed = {"T": {"package_ref":"S"}, "X": {"task_ref":"T"}, "C": {"execution_ref":"X", "parent_ref":"C"},
             "R": {"candidate_ref":"C"}, "O": {"run_ref":"R", "candidate_ref":"C"},
             "Q": {"task_ref":"T", "candidate_ref":"C", "observation_ref":"O"}}
    for key, expected in typed.get(kind, {}).items():
        if value[key] is not None and value[key].get("record_type") != expected:
            raise ValueError("typed reference role mismatch: " + key)
    if kind in ("R", "O") and value["stage"] not in ("loaded", "probe", "formal"):
        raise ValueError("registered stage required")
    if kind == "R":
        if not value["argv"] or not isinstance(value["argv"], list) or any(not isinstance(arg, str) for arg in value["argv"]):
            raise ValueError("explicit argv required")
        if value["execution_status"] not in ("completed", "timeout", "failed", "interrupted"):
            raise ValueError("registered execution status required")
    if kind == "O" and (value["source_kind"] not in ("loaded_state", "runtime_telemetry", "geometry_derived", "mixed_normalized") or not isinstance(value["observations"], list)):
        raise ValueError("observation provenance and array required")
    if kind == "C" and (not isinstance(value["inputs"], dict) or not value["inputs"]):
        raise ValueError("nonempty candidate input identity required")
    if kind == "X":
        if not isinstance(value["budgets"], dict) or not value["budgets"]:
            raise ValueError("frozen execution budgets required")
        for name, limit in value["budgets"].items():
            if type(limit) not in (int, float) or limit <= 0:
                raise ValueError("finite positive budget, not a boolean, required: " + name)
    if kind == "Q":
        axes = value["axes"]
        exact_fields(axes, {"execution", "verdict", "capability"})
        if axes["execution"] not in ("not_due", "not_run", "completed", "blocked_by_dependency") or axes["verdict"] not in (None, "PASS", "FAIL", "UNRESOLVED", "NOT_APPLICABLE", "TOOL_ERROR"):
            raise ValueError("registered check state axes required")
        if axes["execution"] == "completed" and value["observation_ref"] is None:
            raise ValueError("completed check requires an observation record, including explicit missing/error observations")


def reference(record):
    return {"record_type": record["record_type"], "record_id": record["record_id"], "content_digest": record["content_digest"]}


def seal(record_type, record_id, payload, created_by, source_refs, audit=None):
    """Caller supplies identity; authority must still come from its access boundary."""
    if record_type not in REQUIRED or not isinstance(record_id, str) or not record_id or not created_by:
        raise ValueError("registered record type, ID and producer required")
    _payload(record_type, payload)
    if not isinstance(source_refs, list) or not source_refs:
        raise ValueError("source references required")
    value = {"schema_version": "handoff-record-v1", "canonicalization": "python-json-sorted-v1",
             "record_type": record_type, "record_id": record_id, "created_by": created_by,
             "source_refs": copy.deepcopy(source_refs), "payload": copy.deepcopy(payload)}
    validate_data(value)
    # Transport paths/timestamps belong only in audit, not the semantic payload.
    value["content_digest"] = content_hash(value)
    value["audit"] = copy.deepcopy(audit or {})
    return value


def validate_record(record):
    exact_fields(record, {"schema_version", "canonicalization", "record_type", "record_id", "created_by",
                          "source_refs", "payload", "content_digest", "audit"})
    if record["schema_version"] != "handoff-record-v1" or record["canonicalization"] != "python-json-sorted-v1":
        raise ValueError("unknown record/canonicalization version")
    expected = seal(record["record_type"], record["record_id"], record["payload"], record["created_by"], record["source_refs"])
    if expected["content_digest"] != record["content_digest"]:
        raise ValueError("record identity changed")
    validate_data(record["audit"])
    return record


class RecordStore:
    def __init__(self, root):
        self.root = Path(root).absolute()
        if any(p.is_symlink() for p in (self.root,) + tuple(self.root.parents)):
            raise ValueError("redirected authority root")
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, record):
        validate_record(record)
        ref = reference(record)
        name = record["record_type"] + "/" + record["content_digest"] + ".json"
        path = confined(self.root, name, False)
        path.parent.mkdir(exist_ok=True)
        data = canonical(record) + b"\n"
        if len(data) > self._limit(record["record_type"]):
            raise ValueError("typed record exceeds its explicit size limit")
        try:
            with path.open("xb") as stream:
                stream.write(data)
        except FileExistsError:
            existing = validate_record(load(path, max_bytes=self._limit(record["record_type"])))
            if reference(existing) != ref:
                raise ValueError("immutable store collision")
        return ref

    def get(self, ref):
        exact_fields(ref, {"record_type", "record_id", "content_digest"})
        record = validate_record(load(confined(self.root, ref["record_type"] + "/" + ref["content_digest"] + ".json"),
                                      max_bytes=self._limit(ref["record_type"])))
        if reference(record) != ref:
            raise ValueError("typed reference mismatch")
        return record

    @staticmethod
    def _limit(kind):
        # Native observations include full material vertices/topology per time
        # sample. Keep general input limits unchanged; only O records have a
        # larger, still finite profile. Put and get must agree on that limit.
        return 512*1024**2 if kind == "O" else 16*1024**2

    def verify_graph(self, roots):
        seen = set()
        verified = {}
        def get(ref):
            key = (ref["record_type"], ref["record_id"], ref["content_digest"])
            if key not in verified:
                verified[key] = self.get(ref)
            return verified[key]
        def visit(ref):
            if ref is None or not isinstance(ref, dict) or "record_type" not in ref:
                return
            key = ref["content_digest"]
            if key in seen:
                return
            record = get(ref)
            seen.add(key)
            payload, kind = record["payload"], record["record_type"]
            for field, value in payload.items():
                if field.endswith("_ref"):
                    visit(value)
            if kind == "O":
                run = get(payload["run_ref"])
                if run["payload"]["candidate_ref"] != payload["candidate_ref"] or run["payload"]["stage"] != payload["stage"]:
                    raise ValueError("observation crosses candidate/stage execution identity")
            if kind == "Q" and payload["observation_ref"]:
                observation = get(payload["observation_ref"])
                candidate = get(payload["candidate_ref"])
                execution = get(candidate["payload"]["execution_ref"])
                if observation["payload"]["candidate_ref"] != payload["candidate_ref"] or execution["payload"]["task_ref"] != payload["task_ref"]:
                    raise ValueError("check crosses candidate/task identity")
        for ref in roots:
            visit(ref)
        return {"verified_records": len(seen)}
