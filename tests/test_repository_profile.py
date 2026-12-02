import copy
import json
from pathlib import Path

import pytest

from clothbenchagent.contracts.repository_profile import (
    load_registered_repository_profile,
    register_repository_profile,
    validate_repository_profile,
)
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.contracts.strict_io import content_hash


REAL_PROFILE = (Path(__file__).resolve().parents[1] / "clothbenchagent" /
                "repository_profiles" / "cipc_cpu_fresh_shell_20261105_v1_1.json")
REAL_REPOSITORY = Path("/home/gts/benchmark/projects/Codim-IPC-main")


@pytest.fixture
def tmp_path(tmpdir):
    return Path(str(tmpdir))


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")


def _fixture(tmp_path):
    repository = tmp_path / "repository"
    framework = tmp_path / "framework"
    repository.mkdir()
    framework.mkdir()
    source = repository / "code.py"
    source.write_text("def anchor():\n    return 1\n", encoding="utf-8")
    source_sha = file_digest(source)
    manifest = framework / "build_manifest.json"
    _write_json(manifest, {"source_hashes": {str(source): source_sha}})
    binary = framework / "solver.so"
    binary.write_bytes(b"reviewed-binary")
    evidence = framework / "evidence.json"
    _write_json(evidence, {"scope": "fixture", "status": "PASS"})
    identity = content_hash({"code.py": source_sha})
    profile = {
        "schema_version": "repository-profile-v1",
        "profile_id": "fixture.repository",
        "profile_version": "1.0.0",
        "definition_status": "confirmed",
        "repository": {
            "repository_id": "fixture_solver",
            "display_name": "Fixture solver",
            "source_root": "repository",
            "version_identity": {
                "kind": "source_manifest",
                "value": identity,
                "scope": "One source file used by the fixture.",
                "dirty_state": "not_available",
                "file_count": 1,
                "manifest_artifact_id": "manifest",
                "records_key": "source_hashes",
                "path_mode": "absolute_under_repository",
                "limitations": [],
            },
            "source_refs": ["anchor"],
            "limitations": [],
        },
        "source_refs": {
            "anchor": {
                "root": "repository",
                "path": "code.py",
                "sha256": source_sha,
                "symbol": "def anchor",
                "line": 1,
                "context": "Fixture source anchor.",
                "basis": "native_verified",
            }
        },
        "artifacts": {
            "manifest": {
                "root": "framework",
                "path": "build_manifest.json",
                "sha256": file_digest(manifest),
                "media_type": "application/json",
                "basis": "build",
                "claim_scope": "Fixture source inventory.",
            },
            "binary": {
                "root": "framework",
                "path": "solver.so",
                "sha256": file_digest(binary),
                "media_type": "application/x-sharedlib",
                "basis": "build",
                "claim_scope": "Fixture binary.",
            },
            "evidence": {
                "root": "framework",
                "path": "evidence.json",
                "sha256": file_digest(evidence),
                "media_type": "application/json",
                "basis": "native_run",
                "claim_scope": "Fixture native validation.",
            },
        },
        "builds": {
            "cpu": {
                "status": "verified",
                "backend": {
                    "requested": "cpu",
                    "actual": "cpu",
                    "precision": "double",
                    "state_owner": "host",
                    "completion_boundary": "synchronous return",
                    "fallback_detection": "binary identity",
                },
                "binary": {"path_label": "fixture binary", "sha256": file_digest(binary)},
                "compiler": "fixture compiler",
                "runtime": "fixture runtime",
                "dependencies": [],
                "source_refs": ["anchor"],
                "validation_artifact_ids": ["binary", "evidence"],
                "limitations": [],
            }
        },
        "interfaces": {
            "state": {
                "category": "observation",
                "status": "verified",
                "meaning": "Fixture state interface.",
                "native_binding": "anchor",
                "units": ["1"],
                "prerequisites": [],
                "sampling_stage": "completed_step",
                "source_refs": ["anchor"],
                "validation_artifact_ids": ["evidence"],
                "supports_requirements": ["fixture state"],
                "limitations": [],
            }
        },
        "native_examples": {
            "example": {
                "status": "verified",
                "purpose": "Fixture initialization order.",
                "entry_source_ref": "anchor",
                "related_source_refs": [],
                "initialization_order": ["call anchor"],
                "parameter_locations": ["code.py"],
                "prerequisites": [],
                "validation_artifact_ids": ["evidence"],
                "limitations": [],
            }
        },
        "metrics": {
            "metric": {
                "metric_version": "1.0.0",
                "status": "verified",
                "quantity_kind": "count",
                "unit": "1",
                "object_scope": "object_pair",
                "sampling_stage": "completed_step",
                "prerequisites": [],
                "meaning": "Fixture count.",
                "reader_id": "fixture_reader",
                "observation_kind": "contact",
                "check_use": "predicate_evidence",
                "supported_predicates": ["interaction.contact_occurrence@1.1"],
                "source_refs": ["anchor"],
                "validation_artifact_ids": ["evidence"],
                "limitations": [],
            }
        },
        "observers": {
            "observer": {
                "observer_version": "1.0.0",
                "status": "verified",
                "reader_id": "fixture_reader",
                "repository_version_values": [identity],
                "execution_modes": ["cpu"],
                "configuration_fields": {},
                "output_artifacts": ["evidence.json"],
                "observation_kinds": ["metric"],
                "authoritative_state": "fixture state",
                "sampling_stage": "completed_step",
                "completion_boundary": "synchronous return",
                "readback": "fixture JSON",
                "source_refs": ["anchor"],
                "validation_artifact_ids": ["evidence"],
                "limitations": [],
            }
        },
        "readiness": {
            name: {
                "status": "verified",
                "validated_scope": "Fixture-only validation.",
                "source_refs": ["anchor"],
                "validation_artifact_ids": ["evidence"],
                "gaps": [],
            }
            for name in ("capability", "adaptation", "observation")
        },
        "gaps": {},
    }
    return profile, {"repository": repository, "framework": framework}, source


def test_fixture_profile_verifies_real_files(tmp_path):
    profile, roots, _ = _fixture(tmp_path)
    report = validate_repository_profile(profile, roots=roots)
    assert report["definition_valid"] is True
    assert report["evidence_verified"] is True
    assert report["registration_ready"] is True
    assert report["issues"] == []


def test_unknown_fields_are_rejected(tmp_path):
    profile, _, _ = _fixture(tmp_path)
    profile["invented_support"] = True
    report = validate_repository_profile(profile)
    assert report["definition_valid"] is False
    assert any("Additional properties" in item["reason"] for item in report["issues"])


def test_unknown_schema_version_is_rejected(tmp_path):
    profile, _, _ = _fixture(tmp_path)
    profile["schema_version"] = "repository-profile-v2"
    report = validate_repository_profile(profile)
    assert report["definition_valid"] is False
    assert any(item["field"] == "schema_version" for item in report["issues"])


def test_source_change_invalidates_evidence(tmp_path):
    profile, roots, source = _fixture(tmp_path)
    assert validate_repository_profile(profile, roots=roots)["registration_ready"] is True
    source.write_text("def anchor():\n    return 2\n", encoding="utf-8")
    report = validate_repository_profile(profile, roots=roots)
    assert report["definition_valid"] is True
    assert report["evidence_verified"] is False
    assert report["registration_ready"] is False
    assert any("source content changed" in item["reason"] or
               "manifest source changed" in item["reason"] for item in report["issues"])


def test_observer_incompatible_repository_version_is_rejected(tmp_path):
    profile, _, _ = _fixture(tmp_path)
    profile["observers"]["observer"]["repository_version_values"] = ["0" * 64]
    report = validate_repository_profile(profile)
    assert report["definition_valid"] is False
    assert any("not bound to this repository identity" in item["reason"] for item in report["issues"])


def test_unknown_interface_cannot_advertise_support(tmp_path):
    profile, _, _ = _fixture(tmp_path)
    profile["interfaces"]["state"]["status"] = "unknown"
    report = validate_repository_profile(profile)
    assert report["definition_valid"] is False
    assert any("cannot advertise requirement support" in item["reason"] for item in report["issues"])


def test_unsupported_metric_cannot_be_predicate_evidence(tmp_path):
    profile, _, _ = _fixture(tmp_path)
    profile["metrics"]["metric"]["status"] = "unsupported"
    report = validate_repository_profile(profile)
    assert report["definition_valid"] is False
    assert any("predicate evidence requires a verified metric" in item["reason"] for item in report["issues"])


def test_unregistered_predicate_version_is_rejected(tmp_path):
    profile, _, _ = _fixture(tmp_path)
    profile["metrics"]["metric"]["supported_predicates"] = ["interaction.contact_occurrence@99.0"]
    report = validate_repository_profile(profile)
    assert report["definition_valid"] is False
    assert any("predicate/version is not registered" in item["reason"] for item in report["issues"])


def test_contact_count_cannot_be_relabelled_as_force(tmp_path):
    profile, _, _ = _fixture(tmp_path)
    profile["metrics"]["metric"]["quantity_kind"] = "force"
    profile["metrics"]["metric"]["unit"] = "N"
    report = validate_repository_profile(profile)
    assert report["definition_valid"] is False
    assert any("dimensionless native object-pair contact metric" in item["reason"]
               for item in report["issues"])


def test_registry_is_immutable_and_rechecks_evidence(tmp_path):
    profile, roots, _ = _fixture(tmp_path)
    registry = tmp_path / "registry"
    registered = register_repository_profile(profile, registry, roots)
    assert Path(registered["profile_path"]).is_file()
    loaded = load_registered_repository_profile(
        registry, profile["profile_id"], profile["profile_version"], roots)
    assert loaded == profile
    changed = copy.deepcopy(profile)
    changed["interfaces"]["state"]["meaning"] = "Changed meaning under the same version."
    with pytest.raises(ValueError, match="immutable record"):
        register_repository_profile(changed, registry, roots)


def test_draft_profile_cannot_be_registered(tmp_path):
    profile, roots, _ = _fixture(tmp_path)
    profile["definition_status"] = "draft"
    report = validate_repository_profile(profile, roots=roots)
    assert report["definition_valid"] is True
    assert report["evidence_verified"] is True
    assert report["registration_ready"] is False
    with pytest.raises(ValueError, match="confirmed required"):
        register_repository_profile(profile, tmp_path / "registry", roots)


def test_confirmed_profile_without_roots_is_not_evidence_verified(tmp_path):
    profile, _, _ = _fixture(tmp_path)
    report = validate_repository_profile(profile)
    assert report["definition_valid"] is True
    assert report["evidence_verified"] is None
    assert report["registration_ready"] is False


def test_real_cipc_profile_definition_is_portable():
    report = validate_repository_profile(REAL_PROFILE)
    assert report["definition_valid"] is True
    assert report["evidence_verified"] is None
    assert report["registration_ready"] is False
    assert report["readiness"]["capability"]["status"] == "partial"


@pytest.mark.skipif(not REAL_REPOSITORY.is_dir(), reason="local Codim-IPC source is unavailable")
def test_frozen_cipc_profile_rejects_new_census_reader_and_stage_launcher():
    report = validate_repository_profile(
        REAL_PROFILE,
        roots={"repository": REAL_REPOSITORY, "framework": REAL_PROFILE.parents[2]},
    )
    assert report["definition_valid"] is True
    # Frozen evidence must not be silently relabeled as covering a new reader.
    # New natural-language development runs bind their own actual executions;
    # this historical pure-shell certificate remains unchanged and stale.
    # Extracting shared raw storage for the sewn port also changes the state
    # reader identity; never rewrite the historical certificate to hide it.
    assert report["evidence_verified"] is False
    assert report["registration_ready"] is False
    assert {i['field'] for i in report['issues']} == {
        'source_refs.bridge.sha256','source_refs.framework_reader.sha256',
        'source_refs.framework_observation_adapter.sha256','source_refs.state_reader.sha256'}


@pytest.mark.skipif(not REAL_REPOSITORY.is_dir(), reason="local Codim-IPC source is unavailable")
def test_old_cipc_profile_is_preserved_and_cannot_certify_changed_reader():
    legacy=REAL_PROFILE.with_name('cipc_cpu_registry_20261104.json')
    report=validate_repository_profile(legacy,roots={'repository':REAL_REPOSITORY,'framework':REAL_PROFILE.parents[2]})
    assert report['definition_valid'] is True and report['evidence_verified'] is False
    assert {i['field'] for i in report['issues']}=={
        'source_refs.framework_reader.sha256','source_refs.framework_observation_adapter.sha256',
        'source_refs.framework_launcher.sha256'}


@pytest.mark.skipif(not REAL_REPOSITORY.is_dir(), reason="local Codim-IPC source is unavailable")
def test_previous_reader_profile_cannot_certify_new_launcher():
    legacy=REAL_PROFILE.with_name('cipc_cpu_reader_20261105.json')
    report=validate_repository_profile(legacy,roots={'repository':REAL_REPOSITORY,'framework':REAL_PROFILE.parents[2]})
    assert report['definition_valid'] is True and report['evidence_verified'] is False
    assert {i['field'] for i in report['issues']} == {'source_refs.framework_launcher.sha256',
        'source_refs.framework_reader.sha256','source_refs.framework_observation_adapter.sha256'}
