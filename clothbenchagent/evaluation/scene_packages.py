"""Keep definition coverage, execution, acceptance and performance denominators distinct."""
import json
from pathlib import Path

from ..contracts.scene_package import digest, validate_scene_package


def package_index(registry):
    rows = []
    for path in sorted(Path(registry).glob("*/*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            package = record["package"]
            validation = validate_scene_package(package)
            rows.append({"package_id": package["package_id"], "package_version": package["package_version"],
                         "digest_valid": digest(package) == record["package_digest"], "definition_status": package["definition_status"],
                         "parameter_domain": package["parameters"], "roles": package["roles"],
                         "required_observations": sorted({e for c in package["checks"] for e in c["evidence_requirements"]}),
                         "predicate_ids": sorted({c["predicate_id"] for c in package["checks"]}), "metrics": package["metrics"],
                         "validated_repositories": package.get("validated_repositories", []), "gaps": validation["issues"],
                         "simulation_validity": "not_implied_by_registration"})
        except (ValueError, KeyError, TypeError) as exc:
            rows.append({"path": str(path), "status": "ERROR", "reason": str(exc)})
    return rows


def summarize_scene_runs(run_dirs):
    rows, reports = [], []
    seen = set()
    for directory in run_dirs:
        root = Path(directory).resolve()
        if root in seen:
            raise ValueError("duplicate run directory would inflate denominator")
        seen.add(root)
        card = json.loads((root / "run_card.json").read_text(encoding="utf-8"))
        if "skill_mode" in card:
            treatment = card.get("skill_treatment")
            if (card["skill_mode"] not in ("on", "off") or not isinstance(treatment, dict) or
                    treatment.get("skill_mode") != card["skill_mode"] or digest(treatment) != card.get("treatment_digest")):
                raise ValueError("inconsistent Skill treatment metadata; cannot assign an ablation group")
        mapping = json.loads((root / "mapping_plan.json").read_text(encoding="utf-8"))
        paths = sorted((root / "checks").glob("*/check_results.json"))
        report = None
        if paths:
            report = json.loads(paths[-1].read_text(encoding="utf-8"))
            reports.append(report)
        native_coverage = None
        if (root/'frozen_task_instance.json').is_file():
            from .native_coverage import observation_coverage
            instance = json.loads((root/'frozen_task_instance.json').read_text(encoding='utf-8'))
            executions = [json.loads(p.read_text(encoding='utf-8')) for p in sorted((root/'execution_records').glob('*.json'))]
            native_coverage = observation_coverage(instance,report,executions,card['candidate_digest'])
        contact_sampling = [item.get("coverage_complete", False) for check in (report or {}).get("checks", [])
                            if check["predicate_id"] == "interaction.contact_occurrence" and check["predicate_version"] == "1.1"
                            for item in check.get("observed") or []
                            if item.get("pair_status") == "PASS" and item.get("witness_time") is not None]
        # NA is a frozen applicability determination, never an observation.
        # Preserve the historical observation-only statistic; expose a separate
        # coverage value that accounts for formally excluded requirements.
        def established(c):
            return ((c['status'] in ('PASS', 'FAIL') and c['sufficiency'] == 'sufficient') or
                    (c['status'] == 'NOT_APPLICABLE' and c.get('applicability') and
                     c.get('reason') == 'frozen_requirement_outside_registered_predicate_domain'))
        current_final = bool(report and report["summary"]["stage"] == "formal" and
                        report["candidate_digest"] == card["candidate_digest"] and
                        not report.get("execution_error"))
        complete = bool(current_final and
                        all(c["status"] in ("PASS", "FAIL") and c["sufficiency"] == "sufficient"
                            for c in report["checks"] if c["mandatory"]))
        rows.append(dict(card, run_dir=str(root), repository_version=mapping.get("repository_version"),
                         native_observation_coverage=native_coverage,
                         combo_id=mapping.get("combo_id"), complete_final_observations=complete,
                         complete_final_required_decisions=bool(current_final and all(established(c) for c in report['checks'] if c['mandatory'])),
                         frozen_inapplicable_checks=sum(c['mandatory'] and c['status'] == 'NOT_APPLICABLE'
                                                       for c in (report or {}).get('checks', [])),
                         sparse_contact_witness_used=any(value is False for value in contact_sampling)))
    cohorts = {}
    for basis in sorted({r["evidence_basis"] for r in rows}):
        cohort = [r for r in rows if r["evidence_basis"] == basis]
        cohorts[basis] = {"scene_packages": len({r["package_id"] for r in cohort}),
                          "parameter_instances": len({r["instance_digest"] for r in cohort}),
                          "repository_combinations": len({(r["instance_digest"], r["repository_version"], r["combo_id"]) for r in cohort}),
                          "runs": len(cohort), "solver_executions": sum(r["solver_executions"] for r in cohort),
                          "accepted": sum(r["status"] == "ACCEPTED" for r in cohort),
                          "complete_final_observations": sum(r["complete_final_observations"] for r in cohort),
                          "complete_final_required_decisions": sum(r['complete_final_required_decisions'] for r in cohort),
                          "frozen_inapplicable_checks": sum(r['frozen_inapplicable_checks'] for r in cohort),
                          "status_counts": {s: sum(r["status"] == s for r in cohort) for s in sorted({r["status"] for r in cohort})},
                          "solver_seconds": sum(r["solver_seconds"] for r in cohort),
                          "agent_seconds": sum(r["agent_seconds"] for r in cohort)}
        cohorts[basis]["sparse_contact_witness_runs"] = sum(r["sparse_contact_witness_used"] for r in cohort)
        for key in ("observation_seconds", "checking_seconds", "observation_reextractions", "observation_reextraction_seconds"):
            cohorts[basis][key] = sum(r[key] for r in cohort) if all(key in r for r in cohort) else None
        # Keep old/unrecorded runs separate; never infer treatment from success,
        # a directory label or zero Skill calls (an on-arm can pass first time).
        groups = {}
        for row in cohort:
            mode = row.get("skill_mode", "unrecorded")
            identity = row.get("treatment_digest", "unrecorded")
            key = mode + ":" + identity
            group = groups.setdefault(key, {"skill_mode": mode, "treatment_digest": identity,
                                           "runs": 0, "accepted": 0, "agent_calls": 0,
                                           "solver_executions": 0, "repair_attempts": 0, "status_counts": {},
                                           "run_dirs": [], "skill_context_calls": [], "agent_seconds": 0., "solver_seconds": 0.})
            for field in ("agent_calls", "solver_executions", "repair_attempts", "agent_seconds", "solver_seconds"):
                group[field] = group[field] + row[field] if group[field] is not None and row.get(field) is not None else None
            group["runs"] += 1
            group["accepted"] += int(row["status"] == "ACCEPTED")
            group["status_counts"][row["status"]] = group["status_counts"].get(row["status"], 0) + 1
            group["run_dirs"].append(row["run_dir"])
            group["skill_context_calls"].append(row.get("skill_context_calls"))
        cohorts[basis]["skill_treatments"] = groups
    return {"cohorts": cohorts, "runs": rows, "independent_scene_count_rule": "package ID, not resolution/frame count",
            "complete_final_observations_definition": "sufficient evidence for all mandatory formal-task checks; NOT proof of full-window sampling. Sparse contact witnesses are separately reported.",
            "complete_final_required_decisions_definition": "all mandatory applicable checks sufficiently observed, other checks excluded only by frozen applicability; NA is not measured evidence or PASS",
            "ablation_policy": "descriptive groups only; matching tasks/model/budgets/materials and isolated fresh agent sessions require a separate reviewed experiment protocol",
            "metrics_policy": "missing metrics are unavailable, not zero; retain poor solver results and native units",
            "check_counts_not_independent_experiments": {s: sum(c["status"] == s for r in reports for c in r["checks"] if c["mandatory"])
                for s in ("PASS", "FAIL", "UNAVAILABLE", "UNSUPPORTED", "ERROR", "NOT_APPLICABLE")}}


def score_independent_labels(predictions, labels):
    """Labels must be independently supplied; unknown is neither PASS nor a detection."""
    p = {row["case_id"]: row for row in predictions}
    if len(p) != len(predictions) or len({r["case_id"] for r in labels}) != len(labels):
        raise ValueError("duplicate case IDs")
    results = []
    for label in labels:
        if not label.get("reviewer") or label["truth"] not in ("PASS", "FAIL", "UNAVAILABLE"):
            raise ValueError("independent reviewer and explicit label required")
        results.append({"case_id": label["case_id"], "truth": label["truth"],
                        "predicted": p.get(label["case_id"], {}).get("status", "UNAVAILABLE")})
    negatives = [r for r in results if r["truth"] == "FAIL"]
    positives = [r for r in results if r["truth"] == "PASS"]
    def ratio(numerator, denominator):
        return {"numerator": numerator, "denominator": denominator, "value": numerator / denominator if denominator else None}
    return {"rows": results, "unlabeled_prediction_ids": sorted(set(p) - {r["case_id"] for r in labels}),
            "false_pass": ratio(sum(r["predicted"] == "PASS" for r in negatives), len(negatives)),
            "false_reject": ratio(sum(r["predicted"] == "FAIL" for r in positives), len(positives)),
            "normal_not_accepted": ratio(sum(r["predicted"] != "PASS" for r in positives), len(positives)),
            "normal_unavailable": ratio(sum(r["predicted"] == "UNAVAILABLE" for r in positives), len(positives)),
            "normal_unsupported": ratio(sum(r["predicted"] == "UNSUPPORTED" for r in positives), len(positives)),
            "normal_check_error": ratio(sum(r["predicted"] == "ERROR" for r in positives), len(positives)),
            "failure_detection": ratio(sum(r["predicted"] == "FAIL" for r in negatives), len(negatives)),
            "decidable_coverage": ratio(sum(r["predicted"] in ("PASS", "FAIL") for r in results), len(results)),
            "status_counts": {s: sum(r["predicted"] == s for r in results) for s in ("PASS", "FAIL", "UNAVAILABLE", "UNSUPPORTED", "ERROR")}}
