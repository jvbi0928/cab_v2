"""Strict, evidence-bound repository semantics for native solver adapters.

Profiles describe what a particular repository/source identity is known to do.
They are not execution receipts and cannot turn source claims into run evidence.
Registration is immutable and is allowed only after both the definition and all
locally referenced source/evidence hashes have been verified.
"""
import json
import re
import subprocess
from pathlib import Path

from . import strict_io
from .scene_package import file_digest, immutable_json


SCHEMA_VERSION = "repository-profile-v1"
PROFILE_LIMIT = 8 * 1024**2
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def load_repository_profile(value):
    if isinstance(value, dict):
        strict_io.validate_data(value)
        return value
    return strict_io.load(value, max_bytes=PROFILE_LIMIT)


def _schema():
    path = Path(__file__).resolve().parents[1] / "schemas" / "repository_profile.schema.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _shape_issues(profile):
    try:
        import jsonschema
    except ImportError:
        return [{"field": "schema", "category": "definition",
                 "reason": "jsonschema dependency unavailable"}]
    validator = (jsonschema.Draft7Validator(_schema()) if hasattr(jsonschema, "Draft7Validator")
                 else jsonschema.Draft4Validator(_schema()))
    errors = sorted(validator.iter_errors(profile),
                    key=lambda item: tuple(str(part) for part in item.absolute_path))
    return [{"field": ".".join(str(part) for part in error.absolute_path) or "profile",
             "category": "definition", "reason": error.message} for error in errors]


def _semantic_issues(profile):
    issues = []
    source_refs = profile["source_refs"]
    artifacts = profile["artifacts"]
    gaps = profile["gaps"]

    def issue(field, reason):
        issues.append({"field": field, "category": "definition", "reason": reason})

    def refs_exist(values, available, field, kind):
        for value in values:
            if value not in available:
                issue(field, "unknown {} reference: {}".format(kind, value))

    repository = profile["repository"]
    refs_exist(repository["source_refs"], source_refs, "repository.source_refs", "source")
    identity = repository["version_identity"]
    manifest_id = identity["manifest_artifact_id"]
    if identity["kind"] == "source_manifest":
        if (len(identity["value"]) != 64 or identity["file_count"] is None or
                manifest_id is None or identity["records_key"] is None or
                identity["path_mode"] == "not_applicable"):
            issue("repository.version_identity", "source_manifest requires a SHA-256, file count, manifest, records key and path mode")
        elif manifest_id not in artifacts:
            issue("repository.version_identity.manifest_artifact_id", "unknown artifact reference: " + manifest_id)
        if identity["dirty_state"] != "not_available":
            issue("repository.version_identity.dirty_state", "source manifests do not establish git clean/dirty state")
    else:
        if (identity["file_count"] is not None or manifest_id is not None or
                identity["records_key"] is not None or identity["path_mode"] != "not_applicable"):
            issue("repository.version_identity", "git_commit must not carry source-manifest fields")
        if identity["dirty_state"] == "not_available":
            issue("repository.version_identity.dirty_state", "git identity requires an explicit clean or modified state")

    collections = (
        ("builds", profile["builds"]),
        ("interfaces", profile["interfaces"]),
        ("metrics", profile["metrics"]),
        ("observers", profile["observers"]),
    )
    for collection_name, collection in collections:
        for item_id, item in collection.items():
            field = collection_name + "." + item_id
            refs_exist(item.get("source_refs", []), source_refs, field + ".source_refs", "source")
            refs_exist(item.get("validation_artifact_ids", []), artifacts,
                       field + ".validation_artifact_ids", "artifact")
            if item["status"] == "verified":
                if not item.get("source_refs"):
                    issue(field, "verified entry requires source references")
                if not item.get("validation_artifact_ids"):
                    issue(field, "verified entry requires validation artifacts")
            if item["status"] == "unsupported" and not item.get("source_refs"):
                issue(field, "unsupported is a conclusion and requires source evidence")

    for example_id, example in profile["native_examples"].items():
        field = "native_examples." + example_id
        if example["entry_source_ref"] not in source_refs:
            issue(field + ".entry_source_ref", "unknown source reference: " + example["entry_source_ref"])
        refs_exist(example["related_source_refs"], source_refs, field + ".related_source_refs", "source")
        refs_exist(example["validation_artifact_ids"], artifacts,
                   field + ".validation_artifact_ids", "artifact")
        if example["status"] == "verified" and not example["validation_artifact_ids"]:
            issue(field, "verified entry requires validation artifacts")
        if example["status"] == "unsupported" and example["entry_source_ref"] not in source_refs:
            issue(field, "unsupported is a conclusion and requires source evidence")

    readers = {observer["reader_id"]: observer["status"]
               for observer in profile["observers"].values()}
    from ..scene_verifier.predicates import predicate_versions
    available_predicates = predicate_versions()
    repository_version = identity["value"]
    for observer_id, observer in profile["observers"].items():
        field = "observers." + observer_id
        if repository_version not in observer["repository_version_values"]:
            issue(field + ".repository_version_values", "observer is not bound to this repository identity")
    for metric_id, metric in profile["metrics"].items():
        field = "metrics." + metric_id
        if metric["reader_id"] not in readers:
            issue(field + ".reader_id", "reader is not supplied by a profile observer")
        elif metric["status"] == "verified" and readers[metric["reader_id"]] != "verified":
            issue(field + ".reader_id", "verified metric requires a verified observer reader")
        if metric["check_use"] == "predicate_evidence":
            if metric["status"] != "verified" or not metric["supported_predicates"]:
                issue(field, "predicate evidence requires a verified metric and registered predicate IDs")
            for predicate_ref in metric["supported_predicates"]:
                if "@" not in predicate_ref:
                    issue(field + ".supported_predicates", "predicate reference must include @version: " + predicate_ref)
                    continue
                predicate_id, version = predicate_ref.rsplit("@", 1)
                if version not in available_predicates.get(predicate_id, []):
                    issue(field + ".supported_predicates", "predicate/version is not registered: " + predicate_ref)
                if predicate_id == "interaction.contact_occurrence" and (
                        metric["unit"] != "1" or metric["object_scope"] != "object_pair" or
                        metric["observation_kind"] != "contact" or
                        metric["quantity_kind"] in ("force", "impulse")):
                    issue(field, "contact occurrence requires a dimensionless native object-pair contact metric")
        elif metric["supported_predicates"]:
            issue(field + ".supported_predicates", "only predicate_evidence may name supported predicates")

    for interface_id, interface in profile["interfaces"].items():
        if interface["status"] in ("unsupported", "unknown") and interface["supports_requirements"]:
            issue("interfaces." + interface_id + ".supports_requirements",
                  "unsupported or unknown interfaces cannot advertise requirement support")

    for build_id, build in profile["builds"].items():
        if 'state_contract' in build['backend']:
            from ..scene_verifier.native_state import validate_state_reference
            try:
                validate_state_reference(build['backend']['state_contract'],profile,build['backend']['actual'])
            except (ValueError,KeyError,TypeError) as exc:
                issue('builds.'+build_id+'.backend.state_contract',str(exc))
        if build["status"] == "verified":
            artifact_hashes = {artifacts[key]["sha256"] for key in build["validation_artifact_ids"]
                               if key in artifacts}
            if build["binary"]["sha256"] not in artifact_hashes:
                issue("builds." + build_id + ".binary.sha256",
                      "verified binary must be one of the validation artifacts")
        if build["backend"]["actual"] == "unknown" and build["status"] == "verified":
            issue("builds." + build_id + ".backend.actual", "verified build requires an actual backend")

    for axis_name, axis in profile["readiness"].items():
        field = "readiness." + axis_name
        refs_exist(axis["source_refs"], source_refs, field + ".source_refs", "source")
        refs_exist(axis["validation_artifact_ids"], artifacts,
                   field + ".validation_artifact_ids", "artifact")
        refs_exist(axis["gaps"], gaps, field + ".gaps", "gap")
        if axis["status"] == "verified":
            if axis["gaps"]:
                issue(field, "verified readiness cannot retain gaps")
            if not axis["source_refs"] or not axis["validation_artifact_ids"]:
                issue(field, "verified readiness requires source and run evidence")
        if axis["status"] in ("partial", "unsupported", "unknown") and not axis["gaps"]:
            issue(field, "non-verified readiness must identify its gaps")

    for gap_id, gap in gaps.items():
        field = "gaps." + gap_id
        refs_exist(gap["source_refs"], source_refs, field + ".source_refs", "source")
        refs_exist(gap["artifact_refs"], artifacts, field + ".artifact_refs", "artifact")
        if gap["status"] == "resolved" and any(gap_id in axis["gaps"] for axis in profile["readiness"].values()):
            issue(field, "resolved gap remains attached to readiness")

    qualification = profile.get('adapter_qualification')
    if qualification is not None:
        refs_exist([qualification['validation_artifact_id']], artifacts, 'adapter_qualification', 'artifact')
        trial = qualification['trial']
        admitted = sorted(k for k,v in qualification['capability_states'].items() if v=='TRIAL_ADMITTED')
        if trial is not None:
            refs_exist([trial['request_artifact_id']], artifacts, 'adapter_qualification.trial', 'artifact')
            if sorted(trial['capabilities']) != admitted:
                issue('adapter_qualification.trial', 'trial scope differs from admitted capabilities')
        elif admitted:
            issue('adapter_qualification.trial', 'admitted capabilities require an integration-bound trial request')

    return issues


def _normalized_roots(roots):
    if not isinstance(roots, dict) or not roots:
        raise ValueError("nonempty named root mapping required")
    result = {}
    for key, value in roots.items():
        if not isinstance(key, str) or not key or not isinstance(value, (str, Path)):
            raise ValueError("named filesystem roots must map strings to paths")
        root = Path(value).absolute()
        if root.is_symlink() or not root.is_dir():
            raise ValueError("missing or redirected evidence root: " + key)
        result[key] = root
    return result


def _evidence_issues(profile, roots):
    issues = []
    roots = _normalized_roots(roots)

    def issue(field, reason):
        issues.append({"field": field, "category": "evidence", "reason": reason})

    def resolve(root_id, relative, field):
        if root_id not in roots:
            issue(field, "unavailable root: " + root_id)
            return None
        try:
            return strict_io.confined(roots[root_id], relative, must_exist=True)
        except ValueError as exc:
            issue(field, str(exc))
            return None

    artifact_paths = {}
    for artifact_id, artifact in profile["artifacts"].items():
        field = "artifacts." + artifact_id
        path = resolve(artifact["root"], artifact["path"], field + ".path")
        if path is not None:
            artifact_paths[artifact_id] = path
            if file_digest(path) != artifact["sha256"]:
                issue(field + ".sha256", "artifact content changed")

    for source_id, source in profile["source_refs"].items():
        field = "source_refs." + source_id
        path = resolve(source["root"], source["path"], field + ".path")
        if path is None:
            continue
        if file_digest(path) != source["sha256"]:
            issue(field + ".sha256", "source content changed")
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            issue(field + ".path", "source anchor is not UTF-8 text")
            continue
        line = source["line"]
        if line > len(lines) or source["symbol"] not in lines[line - 1]:
            issue(field + ".line", "pinned line no longer contains the source symbol")

    identity = profile["repository"]["version_identity"]
    repository_root_id = profile["repository"]["source_root"]
    repository_root = roots.get(repository_root_id)
    if repository_root is None:
        issue("repository.source_root", "unavailable root: " + repository_root_id)
        return issues
    if identity["kind"] == "source_manifest":
        manifest_id = identity["manifest_artifact_id"]
        manifest_path = artifact_paths.get(manifest_id)
        if manifest_path is not None:
            try:
                manifest = strict_io.load(manifest_path, max_bytes=PROFILE_LIMIT)
                records = manifest[identity["records_key"]]
                if not isinstance(records, dict) or not records:
                    raise ValueError("manifest records must be a nonempty mapping")
            except (ValueError, KeyError, TypeError) as exc:
                issue("repository.version_identity", "cannot read source manifest: " + str(exc))
                records = None
            if records is not None:
                normalized = {}
                for raw_path, expected in records.items():
                    try:
                        if (not isinstance(raw_path, str) or not isinstance(expected, str) or
                                not HEX64.fullmatch(expected)):
                            raise ValueError("manifest path/hash entry is malformed")
                        if identity["path_mode"] == "absolute_under_repository":
                            candidate = Path(raw_path)
                            if not candidate.is_absolute():
                                raise ValueError("absolute source-manifest path required")
                            relative = candidate.resolve().relative_to(repository_root.resolve()).as_posix()
                        else:
                            relative = raw_path
                        path = strict_io.confined(repository_root, relative, must_exist=True)
                        if relative in normalized:
                            raise ValueError("duplicate normalized source-manifest path")
                        normalized[relative] = expected
                        if file_digest(path) != expected:
                            issue("repository.version_identity", "manifest source changed: " + relative)
                    except (ValueError, OSError) as exc:
                        issue("repository.version_identity", "invalid manifest source {}: {}".format(raw_path, exc))
                if len(normalized) != identity["file_count"]:
                    issue("repository.version_identity.file_count", "source-manifest file count changed")
                if strict_io.content_hash(normalized) != identity["value"]:
                    issue("repository.version_identity.value", "normalized source-manifest identity changed")
    else:
        git_dir = repository_root / ".git"
        if not git_dir.exists():
            issue("repository.version_identity", "git metadata unavailable")
        else:
            try:
                head = subprocess.check_output(
                    ["git", "-C", str(repository_root), "rev-parse", "HEAD"],
                    stderr=subprocess.STDOUT, universal_newlines=True).strip()
                dirty = bool(subprocess.check_output(
                    ["git", "-C", str(repository_root), "status", "--porcelain", "--untracked-files=no"],
                    stderr=subprocess.STDOUT, universal_newlines=True).strip())
            except (OSError, subprocess.CalledProcessError) as exc:
                issue("repository.version_identity", "cannot verify git identity: " + str(exc))
            else:
                if not head.startswith(identity["value"]):
                    issue("repository.version_identity.value", "git commit changed")
                expected_dirty = identity["dirty_state"] == "modified"
                if dirty != expected_dirty:
                    issue("repository.version_identity.dirty_state", "tracked git worktree state changed")
    return issues


def validate_repository_profile(value, roots=None):
    """Validate definition semantics and, when roots are supplied, real evidence."""
    try:
        profile = load_repository_profile(value)
    except (ValueError, OSError, UnicodeError) as exc:
        return {"schema_version": SCHEMA_VERSION, "definition_valid": False,
                "evidence_verified": False if roots is not None else None,
                "registration_ready": False, "profile_digest": None,
                "definition_status": "invalid",
                "issues": [{"field": "profile", "category": "definition", "reason": str(exc)}]}
    issues = _shape_issues(profile)
    if not issues:
        issues.extend(_semantic_issues(profile))
    definition_valid = not any(item["category"] == "definition" for item in issues)
    if roots is not None and definition_valid:
        try:
            issues.extend(_evidence_issues(profile, roots))
            if profile.get('adapter_qualification') is not None:
                from ..repository_onboarding import verify_profile_qualification
                verify_profile_qualification(profile, roots)
        except (ValueError, KeyError, OSError, TypeError) as exc:
            issues.append({"field": "roots", "category": "evidence", "reason": str(exc)})
    evidence_verified = (None if roots is None else
                         definition_valid and not any(item["category"] == "evidence" for item in issues))
    profile_digest = strict_io.content_hash(profile) if definition_valid else None
    return {
        "schema_version": SCHEMA_VERSION,
        "definition_valid": definition_valid,
        "evidence_verified": evidence_verified,
        "registration_ready": bool(definition_valid and evidence_verified and
                                   profile.get("definition_status") == "confirmed"),
        "profile_digest": profile_digest,
        "definition_status": profile.get("definition_status", "invalid") if isinstance(profile, dict) else "invalid",
        "readiness": profile.get("readiness") if definition_valid else None,
        "issues": issues,
    }


def register_repository_profile(value, registry_root, roots):
    """Write an immutable profile and verification receipt into a local registry."""
    profile = load_repository_profile(value)
    report = validate_repository_profile(profile, roots=roots)
    if not report["registration_ready"]:
        reasons = "; ".join(item["field"] + ": " + item["reason"] for item in report["issues"])
        if profile.get("definition_status") != "confirmed":
            reasons = (reasons + "; " if reasons else "") + "definition_status: confirmed required"
        raise ValueError("repository profile is not registration-ready: " + reasons)
    root = Path(registry_root).absolute()
    root.mkdir(parents=True, exist_ok=True)
    relative = profile["profile_id"] + "/" + profile["profile_version"]
    profile_path = strict_io.confined(root, relative + "/profile.json", must_exist=False)
    receipt_path = strict_io.confined(root, relative + "/registration.json", must_exist=False)
    immutable_json(profile_path, profile)
    receipt = {
        "schema_version": "repository-profile-registration-v1",
        "profile_id": profile["profile_id"],
        "profile_version": profile["profile_version"],
        "profile_digest": report["profile_digest"],
        "repository_id": profile["repository"]["repository_id"],
        "repository_version_kind": profile["repository"]["version_identity"]["kind"],
        "repository_version_value": profile["repository"]["version_identity"]["value"],
        "verified_source_hashes": {key: item["sha256"] for key, item in profile["source_refs"].items()},
        "verified_artifact_hashes": {key: item["sha256"] for key, item in profile["artifacts"].items()},
    }
    immutable_json(receipt_path, receipt)
    return {"profile_path": str(profile_path), "registration_path": str(receipt_path),
            "profile_digest": report["profile_digest"]}


def load_registered_repository_profile(registry_root, profile_id, profile_version, roots):
    root = Path(registry_root).absolute()
    relative = profile_id + "/" + profile_version
    profile_path = strict_io.confined(root, relative + "/profile.json", must_exist=True)
    receipt_path = strict_io.confined(root, relative + "/registration.json", must_exist=True)
    profile = load_repository_profile(profile_path)
    receipt = strict_io.load(receipt_path, max_bytes=PROFILE_LIMIT)
    if set(receipt) != {
            "schema_version", "profile_id", "profile_version", "profile_digest", "repository_id",
            "repository_version_kind", "repository_version_value", "verified_source_hashes",
            "verified_artifact_hashes"}:
        raise ValueError("unknown or missing registration receipt fields")
    if (receipt["schema_version"] != "repository-profile-registration-v1" or
            receipt["profile_id"] != profile_id or receipt["profile_version"] != profile_version or
            profile.get("profile_id") != profile_id or profile.get("profile_version") != profile_version or
            receipt['repository_id'] != profile['repository']['repository_id'] or
            receipt['repository_version_kind'] != profile['repository']['version_identity']['kind'] or
            receipt['repository_version_value'] != profile['repository']['version_identity']['value'] or
            receipt["profile_digest"] != strict_io.content_hash(profile) or
            receipt["verified_source_hashes"] != {key: item["sha256"] for key, item in profile["source_refs"].items()} or
            receipt["verified_artifact_hashes"] != {key: item["sha256"] for key, item in profile["artifacts"].items()}):
        raise ValueError("registered profile identity mismatch")
    report = validate_repository_profile(profile, roots=roots)
    if not report["registration_ready"]:
        raise ValueError("registered repository evidence is no longer valid")
    return profile
