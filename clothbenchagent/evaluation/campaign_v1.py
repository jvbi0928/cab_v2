"""Preregistered denominators, independent labels and lineage-level statistics.

No experimental runs or labels are fabricated. Unattempted planned rows remain
in every relevant denominator, and missing costs/metrics are never zero-filled.
"""
import json
import random
from pathlib import Path
import sqlite3

from ..contracts.scene_package import digest, file_digest, immutable_json, number
from ..contracts.strict_io import exact_fields, confined, load, validate_data


COST_FIELDS = ("agent_calls", "agent_tokens", "source_queries", "tool_calls", "solver_executions", "solver_seconds",
               "observation_seconds", "checking_seconds", "render_seconds", "build_seconds", "wall_seconds", "human_minutes", "cpu_seconds", "gpu_seconds")


def validate_campaign(manifest):
    validate_data(manifest)
    exact_fields(manifest, {"schema_version", "campaign_id", "version", "experiment", "arms", "planned", "split_keys", "statistics", "shared_evaluation_code", "access_policy_digest"})
    if manifest["schema_version"] != "campaign-v1" or manifest["experiment"] not in ["E"+str(i) for i in range(1,8)]:
        raise ValueError("registered E1-E7 protocol required")
    if not manifest["arms"] or not manifest["planned"] or not manifest["access_policy_digest"]:
        raise ValueError("arms, full planned denominator and frozen access policy required")
    statistics = manifest["statistics"]
    exact_fields(statistics, {"cluster_key", "bootstrap_replicates", "seed", "confidence"})
    if statistics["cluster_key"] not in ("family", "lineage") or type(statistics["bootstrap_replicates"]) is not int or not 100 <= statistics["bootstrap_replicates"] <= 100000 or type(statistics["seed"]) is not int or not 0 < number(statistics["confidence"]) < 1:
        raise ValueError("explicit lineage/family bootstrap plan required")
    if not manifest["split_keys"] or not set(manifest["split_keys"]).issubset({"family", "asset_source", "repository", "semantic_combination"}):
        raise ValueError("explicit supported split dimensions required")
    ids, slots, groups, splits = set(), set(), {}, {}
    for row in manifest["planned"]:
        exact_fields(row, {"trial_id", "package_id", "task_digest", "family", "lineage", "asset_source", "semantic_combination",
                           "repository", "profile_digest", "environment_digest", "arm", "repeat", "seed", "split", "pair_id", "initial_candidate_digest", "run_directory"})
        if row["trial_id"] in ids or not row["trial_id"] or row["arm"] not in manifest["arms"] or row["split"] not in ("development", "test"):
            raise ValueError("invalid/duplicate planned trial identity")
        if type(row["repeat"]) is not int or row["repeat"] < 0 or type(row["seed"]) is not int:
            raise ValueError("typed planned repeat and seed required")
        slot = tuple(row[k] for k in ("task_digest", "repository", "profile_digest", "environment_digest", "arm", "repeat", "seed"))
        if slot in slots:
            raise ValueError("renaming a planned trial cannot create an extra attempt")
        ids.add(row["trial_id"])
        slots.add(slot)
        for key in manifest["split_keys"]:
            identity = (key, row[key])
            if identity in splits and splits[identity] != row["split"]:
                raise ValueError("development/test leakage across frozen split key: " + key)
            splits[identity] = row["split"]
        if row["pair_id"]:
            groups.setdefault(row["pair_id"], []).append(row)
    for name, arm in manifest["arms"].items():
        exact_fields(arm, {"model", "budget_digest", "asset_access_digest", "skill_mode", "skill_digest", "feedback", "organization", "knowledge_content_digest", "tool_profile_digest"})
        if arm["skill_mode"] not in ("on", "off") or (arm["skill_mode"] == "off" and arm["skill_digest"] is not None):
            raise ValueError("invalid frozen Skill treatment")
    controlled = ("model", "budget_digest", "asset_access_digest")
    for pair_id, rows in groups.items():
        if len({r["arm"] for r in rows}) != len(rows):
            raise ValueError("paired block repeats the same arm")
        for key in ("task_digest", "repository", "profile_digest", "environment_digest", "seed"):
            if len({r[key] for r in rows}) != 1:
                raise ValueError("paired comparison changes controlled condition: " + key)
        if manifest["experiment"] == "E4" and (not rows[0]["initial_candidate_digest"] or len({r["initial_candidate_digest"] for r in rows}) != 1):
            raise ValueError("repair comparison must share the exact frozen failing candidate")
        for key in controlled:
            if len({manifest["arms"][r["arm"]][key] for r in rows}) != 1:
                raise ValueError("paired methods change model/budget/access: " + key)
        if manifest["experiment"] == "E5" and len({manifest["arms"][r["arm"]]["knowledge_content_digest"] for r in rows}) != 1:
            raise ValueError("Skill organization comparison changes knowledge content")
    return {"valid": True, "planned_runs": len(ids), "campaign_digest": digest(manifest)}


class CampaignRegistry:
    """Bind one planned slot to one persistent harness root, before execution."""
    def __init__(self, root, manifest=None):
        self.root = Path(root).absolute()
        if any(p.is_symlink() for p in (self.root,)+tuple(self.root.parents)):
            raise ValueError("redirected campaign authority")
        if manifest is not None:
            validate_campaign(manifest)
            immutable_json(self.root/"campaign.json", manifest)
        self.manifest = load(self.root/"campaign.json")
        validate_campaign(self.manifest)
        self.path = self.root/"admission.sqlite"
        if self.path.is_symlink():
            raise ValueError("redirected campaign ledger")
        db = sqlite3.connect(str(self.path))
        try:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS admission (trial_id TEXT PRIMARY KEY, run_root TEXT UNIQUE, task_digest TEXT)")
        finally:
            db.close()

    def admit(self, trial_id, run_root, task_digest, skill_mode, manifest_digest):
        if digest(self.manifest) != manifest_digest:
            raise ValueError("campaign definition changed")
        row = next((r for r in self.manifest["planned"] if r["trial_id"] == trial_id), None)
        if not row or row["task_digest"] != task_digest or self.manifest["arms"][row["arm"]]["skill_mode"] != skill_mode:
            raise ValueError("session differs from the planned task/treatment")
        path = str(Path(run_root).resolve())
        if path != str((self.root/row["run_directory"]).resolve()) or Path(row["run_directory"]).is_absolute() or ".." in Path(row["run_directory"]).parts:
            raise ValueError("session directory differs from preregistered lineage")
        db = sqlite3.connect(str(self.path), timeout=5)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                old = db.execute("SELECT run_root,task_digest FROM admission WHERE trial_id=?", (trial_id,)).fetchone()
                if old and old != (path, task_digest):
                    raise ValueError("planned repeat already owns another lineage")
                db.execute("INSERT OR IGNORE INTO admission VALUES (?,?,?)", (trial_id, path, task_digest))
        finally:
            db.close()
        return row


def _ratio(n, d):
    return {"numerator": n, "denominator": d, "value": n/d if d else None}


def clustered_interval(rows, field, plan):
    groups = {}
    for row in rows:
        groups.setdefault(row[plan["cluster_key"]], []).append(row[field])
    if not groups:
        return {"interval": None, "reason": "no independent clusters"}
    keys = sorted(groups)
    generator = random.Random(plan["seed"])
    samples = []
    for _ in range(plan["bootstrap_replicates"]):
        values = [v for _ in keys for v in groups[generator.choice(keys)]]
        samples.append(sum(values)/len(values))
    samples.sort()
    alpha = (1-plan["confidence"])/2
    return {"interval": [samples[int(alpha*(len(samples)-1))], samples[int((1-alpha)*(len(samples)-1))]],
            "independent_clusters": len(keys), "warning": "small-cluster descriptive interval" if len(keys) < 10 else None,
            "algorithm": "paired-cluster-percentile-bootstrap-v1", "plan": plan}


def summarize_campaign(manifest, results, labels):
    validate_campaign(manifest)
    expected_ids = {r["trial_id"] for r in manifest["planned"]}
    def index(values, name):
        mapping = {r["trial_id"]:r for r in values}
        if len(mapping) != len(values) or not set(mapping).issubset(expected_ids):
            raise ValueError("duplicate/unplanned " + name)
        return mapping
    outcomes, truth = index(results, "outcome"), index(labels, "independent label")
    for label in labels:
        exact_fields(label, {"trial_id", "label_version", "reviewer", "basis", "source_refs", "initial_conformance", "final_conformance", "behavior", "truth", "new_violations"})
        if label["basis"] not in ("independent_human_review", "analytic_test_fixture", "independent_implementation") or not label["reviewer"] or not label["source_refs"] or label["truth"] not in ("PASS", "FAIL", "UNRESOLVED", "TOOL_ERROR"):
            raise ValueError("independent versioned evidence label required, not online-checker self-label")
    rows = []
    for planned in manifest["planned"]:
        outcome, label = outcomes.get(planned["trial_id"]), truth.get(planned["trial_id"])
        if outcome:
            exact_fields(outcome, {"trial_id", "task_digest", "status", "predicted", "repair_attempts", "costs", "metrics", "artifact_refs", "human_intervention", "completed_physical_time"})
            if outcome["task_digest"] != planned["task_digest"] or outcome["predicted"] not in ("PASS", "FAIL", "UNRESOLVED", "TOOL_ERROR") or type(outcome["repair_attempts"]) is not int or not 0 <= outcome["repair_attempts"] <= 3:
                raise ValueError("outcome identity/status/budget mismatch")
            for metric in outcome["metrics"].values():
                exact_fields(metric, {"value", "unit", "availability", "reason", "definition"})
                if metric["availability"] not in ("available", "unavailable") or not metric["definition"] or (metric["availability"] == "unavailable" and (metric["value"] is not None or not metric["reason"])):
                    raise ValueError("missing metric must carry null plus reason")
                if metric["availability"] == "available":
                    number(metric["value"])
        row = dict(planned, attempted=outcome is not None, status=outcome["status"] if outcome else "NOT_RUN",
                   predicted=outcome["predicted"] if outcome else "UNRESOLVED", independent_label=label,
                   costs={k:(outcome or {}).get("costs", {}).get(k) for k in COST_FIELDS},
                   metrics=(outcome or {}).get("metrics", {}), artifacts=(outcome or {}).get("artifact_refs", []),
                   repair_attempts=outcome["repair_attempts"] if outcome else None,
                   initial_conformant=bool(label and label["initial_conformance"] == "conformant"),
                   final_conformant=bool(label and label["final_conformance"] == "conformant"),
                   behavior_satisfied=bool(label and label["behavior"] == "satisfied"))
        row["fully_recovered"] = bool(outcome and label and label["initial_conformance"] == "violated" and row["final_conformant"] and row["behavior_satisfied"] and not label["new_violations"])
        rows.append(row)
    negatives = [r for r in rows if r["independent_label"] and r["independent_label"]["truth"] == "FAIL"]
    positives = [r for r in rows if r["independent_label"] and r["independent_label"]["truth"] == "PASS"]
    insufficient = [r for r in rows if r["independent_label"] and r["independent_label"]["truth"] == "UNRESOLVED"]
    failed_initial = [r for r in rows if r["independent_label"] and r["independent_label"]["initial_conformance"] == "violated"]
    metrics = {"execution_rate": _ratio(sum(r["attempted"] for r in rows), len(rows)),
               "initial_conformance": _ratio(sum(r["initial_conformant"] for r in rows), len(rows)),
               "false_pass": _ratio(sum(r["predicted"] == "PASS" for r in negatives),len(negatives)),
               "false_reject": _ratio(sum(r["predicted"] == "FAIL" for r in positives),len(positives)),
               "insufficient_evidence_false_pass": _ratio(sum(r["predicted"] == "PASS" for r in insufficient),len(insufficient)),
               "decidable_coverage": _ratio(sum(r["predicted"] in ("PASS", "FAIL") for r in rows),len(rows)),
               "complete_recovery": _ratio(sum(r["fully_recovered"] for r in failed_initial),len(failed_initial)),
               "independent_label_coverage": _ratio(len(truth),len(rows))}
    costs = {}
    for key in COST_FIELDS:
        values = [number(r["costs"][key]) for r in rows if r["costs"][key] is not None]
        if any(v < 0 for v in values):
            raise ValueError("negative cost")
        costs[key] = {"total": sum(values) if len(values) == len(rows) else None, "observed_subtotal": sum(values),
                      "available_runs": len(values), "planned_runs": len(rows)}
    return {"campaign_digest": digest(manifest), "rows": rows, "metrics": metrics, "costs": costs,
            "counts": {"families": len({r["family"] for r in rows}), "packages": len({r["package_id"] for r in rows}),
                       "instances": len({r["task_digest"] for r in rows}), "planned_runs": len(rows), "attempted_runs": len(outcomes)},
            "conformance_interval": clustered_interval(rows, "initial_conformant", manifest["statistics"]),
            "shared_code_risk": manifest["shared_evaluation_code"], "no_sim_to_real_claim": True}


def audit_access_manifest(root, entries, denied_hashes):
    """Inventory declared visible files and detect copies/links of masked answers.

The result does not claim isolation from undeclared paths or OS capabilities.
"""
    result = []
    for entry in entries:
        exact_fields(entry, {"path", "sha256", "kind"})
        path = confined(root, entry["path"])
        actual = file_digest(path)
        if actual != entry["sha256"] or actual in denied_hashes:
            raise ValueError("stale or masked file exposed, including renamed copies")
        result.append(entry)
    return {"manifest_digest": digest(result), "files": result,
            "isolation_status": "file inventory verified; OS sandbox must be supplied and independently audited"}
