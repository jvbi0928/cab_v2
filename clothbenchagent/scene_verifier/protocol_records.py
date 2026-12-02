"""Emit and consume typed sidecars without rewriting legacy input identities."""
from ..contracts.records import RecordStore, seal, artifact_reference
from ..contracts.scene_package import digest, immutable_json


def _artifact(value, profile):
    return artifact_reference(digest(value), "application/cba-"+profile+"+canonical-json")


def _put(owner, kind, record_id, payload):
    return owner.record_store.put(seal(kind, record_id, payload, "execution-owner", ["frozen-owner-inputs"]))


def initialize(owner):
    owner.record_store = RecordStore(owner.root/"protocol_records")
    # Legacy tasks have no upstream production audit. Explicit nulls preserve
    # that gap; importing history does not fabricate generator conformance.
    payload = {"package_ref": artifact_reference(owner.instance["package_digest"], "application/cba-scene-package+canonical-json"),
               "production_ref": None, "intent_audit_ref": None,
               "extensions": {"origin": "legacy_frozen_instance_import", "upstream_intent_status": "not_recorded"}}
    if owner.plan.get("production_binding"):
        from ..scene_production import verified_production_binding
        upstream = verified_production_binding(owner.plan["production_binding"], owner.instance)
        payload.update(production_ref=artifact_reference(upstream["production_sha256"], "application/cba-production-result+json"),
                       intent_audit_ref=artifact_reference(upstream["intent_sha256"], "application/cba-independent-intent+json"),
                       extensions={"origin": "verified_scene_production", "upstream_intent_status": upstream["status"],
                                   "reviewer": upstream["reviewer"], "independent_human_review_inferred": False})
    package = _put(owner, "S", owner.instance["package_id"]+"@"+owner.instance["package_version"], payload)
    task = _put(owner, "T", owner.instance["instance_digest"], {"instance_ref": _artifact(owner.instance, "frozen-task"),
                "package_ref": package, "parameter_provenance": owner.instance["parameter_provenance"]})
    environment = {"environment_digest": digest(owner.base_environment), "declared_cohort": owner.plan.get("execution_environment")}
    immutable_json(owner.root/"environment_identity.json", environment)
    execution = _put(owner, "X", digest(owner.lineage_identity), {"task_ref": task, "profile_ref": _artifact(owner.plan, "execution-plan"),
                "treatment": owner.treatment, "budgets": owner.budgets, "permissions": {"repair_policy": owner.plan.get("repair_policy", {}),
                "isolation": "external_OS_boundary_required"}, "environment_ref": _artifact(environment, "environment-identity"),
                "access_ref": _artifact(owner.instance["access"], "access-contract")})
    owner.protocol_refs = {"S": package, "T": task, "X": execution}


def candidate(owner, records):
    parent = owner.protocol_refs.get("C")
    for key in list(owner.protocol_refs):
        if key.startswith(("O_", "R_", "Q_")):
            del owner.protocol_refs[key]
    inputs = {key:{"category":entry["category"], "sha256":entry["sha256"]} for key,entry in records.items()}
    owner.protocol_refs["C"] = _put(owner, "C", owner.candidate_digest,
        {"execution_ref": owner.protocol_refs["X"], "inputs": inputs, "parent_ref": parent,
         "extensions": {"legacy_candidate_digest": owner.candidate_digest}})


def execution(owner, record, argv):
    owner.protocol_refs["R_"+record["run_id"]] = _put(owner, "R", record["run_id"],
        {"candidate_ref": owner.protocol_refs["C"], "stage": record["stage"], "argv": argv,
         "environment_ref": owner.record_store.get(owner.protocol_refs["X"])["payload"]["environment_ref"],
         "execution_status": "timeout" if record["timed_out"] else "completed" if record["returncode"] == 0 and not record.get('error') and record.get('inputs_unchanged') is not False else "failed",
         "raw": record["artifacts"],
         "extensions": {"observer_identity": record.get('observer_identity'),
                        "backend_receipt": record.get('backend_receipt'),
                        "execution_error": record.get('error')}})


def observations(owner, bundle):
    owner.protocol_refs["O_"+bundle["stage"]] = _put(owner, "O", digest(bundle),
        {"run_ref": owner.protocol_refs["R_"+bundle["run_id"]], "candidate_ref": owner.protocol_refs["C"], "stage": bundle["stage"],
         "source_kind": "mixed_normalized", "parser_ref": artifact_reference(owner.engine_digest, "application/cba-parser-code-manifest"),
         "raw_refs": [ref for row in bundle["observations"] for ref in row["raw_refs"]], "observations": bundle["observations"],
         "extensions": {"errors": bundle["errors"]}})


def checks(owner, report):
    for row in report["checks"]:
        ref = owner.protocol_refs.get("O_"+row["stage"])
        owner.protocol_refs["Q_"+row["check_id"]] = _put(owner, "Q", digest(row),
            {"task_ref": owner.protocol_refs["T"], "candidate_ref": owner.protocol_refs["C"], "observation_ref": ref,
             "predicate_ref": _artifact({"id":row["predicate_id"], "version":row["predicate_version"], "code":owner.engine_digest}, "predicate"),
             "axes": row["state_axes"], "evidence_refs": row["evidence_refs"],
             "extensions": {"check_id": row["check_id"], "expected": row["expected"], "observed": row["observed"],
                            "reason": row["reason"], "native_semantic_binding": row.get('native_semantic_binding'),
                            "applicability": row.get('applicability'), "legacy_report_digest": digest(report)}})
    owner.record_store.verify_graph(list(owner.protocol_refs.values()))
