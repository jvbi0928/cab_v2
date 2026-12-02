import copy
import pytest
from clothbenchagent.contracts.scene_package import digest, file_digest
from clothbenchagent.evaluation.campaign_v1 import validate_campaign, summarize_campaign, CampaignRegistry, audit_access_manifest
from tests.test_scene_package_pipeline import tmp_path


def campaign_fixture():
    arm = {"model": "synthetic_test", "budget_digest": "fixture", "asset_access_digest": "same",
           "skill_mode": "off", "skill_digest": None, "feedback": "generic", "organization": "none",
           "knowledge_content_digest": None, "tool_profile_digest": "fixture"}
    planned = [{"trial_id": "one", "package_id": "fixture", "task_digest": "task", "family": "family", "lineage": "lineage",
                "asset_source": "source", "semantic_combination": "combination", "repository": "fixture_repo", "profile_digest": "profile",
                "environment_digest": "env", "arm": "baseline", "repeat": 0, "seed": 11, "split": "test", "pair_id": "pair",
                "initial_candidate_digest": "shared-failure", "run_directory": "runs/one"}]
    planned.append(dict(planned[0], trial_id="two", arm="skill", run_directory="runs/two"))
    return {"schema_version": "campaign-v1", "campaign_id": "fixture", "version": "1.0", "experiment": "E4",
            "arms": {"baseline": arm, "skill": dict(arm, skill_mode="on", skill_digest="frozen", organization="conditional")},
            "planned": planned, "split_keys": ["family"],
            "statistics": {"cluster_key": "family", "bootstrap_replicates": 100, "seed": 0, "confidence": .95},
            "shared_evaluation_code": ["explicitly shared lower-level geometry; independent labels supplied separately"], "access_policy_digest": "fixture"}


def test_X22_family_split_and_controlled_pairs():
    manifest = campaign_fixture()
    assert validate_campaign(manifest)["planned_runs"] == 2
    manifest["planned"][1]["split"] = "development"
    with pytest.raises(ValueError, match="leakage"):
        validate_campaign(manifest)
    manifest = campaign_fixture()
    manifest["planned"][1]["initial_candidate_digest"] = "different"
    with pytest.raises(ValueError, match="same|share"):
        validate_campaign(manifest)
    manifest = campaign_fixture()
    manifest["arms"]["skill"]["model"] = "stronger"
    with pytest.raises(ValueError, match="model"):
        validate_campaign(manifest)


def test_X24_X25_full_planned_denominator_and_missing_cost_not_zero():
    manifest = campaign_fixture()
    result = {"trial_id": "one", "task_digest": "task", "status": "TIMEOUT", "predicted": "UNRESOLVED", "repair_attempts": 2,
              "costs": {"solver_seconds": 5}, "metrics": {"penetration": {"value": None, "availability": "unavailable", "reason": "no signed distance basis", "unit": "m", "definition": "not estimated from open-surface unsigned distance"}},
              "artifact_refs": [], "human_intervention": None, "completed_physical_time": .2}
    label = {"trial_id": "one", "label_version": "fixture-v1", "reviewer": "fixture", "basis": "analytic_test_fixture", "source_refs": ["independent fixture"],
             "initial_conformance": "violated", "final_conformance": "unresolved", "behavior": "unresolved", "truth": "UNRESOLVED", "new_violations": []}
    summary = summarize_campaign(manifest, [result], [label])
    assert summary["counts"]["planned_runs"] == 2 and summary["counts"]["attempted_runs"] == 1
    assert summary["rows"][1]["status"] == "NOT_RUN"
    assert summary["metrics"]["execution_rate"]["value"] == .5
    assert summary["costs"]["solver_seconds"] == {"total": None, "observed_subtotal": 5, "available_runs": 1, "planned_runs": 2}
    assert summary["costs"]["agent_tokens"]["total"] is None
    assert summary["conformance_interval"]["independent_clusters"] == 1
    label["basis"] = "online_checker"
    with pytest.raises(ValueError, match="independent"):
        summarize_campaign(manifest, [result], [label])


def test_X23_masked_copy_and_symlink_cannot_enter_declared_access(tmp_path):
    source = tmp_path/"renamed-answer.txt"
    source.write_text("masked answer fixture")
    entry = {"path": source.name, "sha256": file_digest(source), "kind": "cache"}
    with pytest.raises(ValueError, match="masked"):
        audit_access_manifest(tmp_path, [entry], [entry["sha256"]])
    link = tmp_path/"alias.txt"
    link.symlink_to(source)
    with pytest.raises(ValueError, match="symlink"):
        audit_access_manifest(tmp_path, [dict(entry, path=link.name)], [])


def test_planned_lineage_admission_rejects_renamed_fourth_attempt(tmp_path):
    manifest = campaign_fixture()
    registry = CampaignRegistry(tmp_path/"campaign", manifest)
    assert registry.admit("one", registry.root/"runs/one", "task", "off", digest(manifest))["trial_id"] == "one"
    with pytest.raises(ValueError, match="directory"):
        registry.admit("one", registry.root/"new-root", "task", "off", digest(manifest))
    with pytest.raises(ValueError, match="task/treatment"):
        registry.admit("one", registry.root/"runs/one", "new-task", "off", digest(manifest))
