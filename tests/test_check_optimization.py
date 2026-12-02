"""Witness semantics and bounded recovery; synthetic evidence, not MSC trials."""
import copy
import json
from pathlib import Path

import pytest

from .test_scene_package_pipeline import (tmp_path, package_fixture, registered, mapping_fixture,
    observations_fixture, refreeze, session_fixture, RUNTIME_FIXTURE)
from clothbenchagent.contracts.scene_package import digest, file_digest, instantiate_task, validate_scene_package
from clothbenchagent.scene_verifier.checks import evaluate_checks
from clothbenchagent.scene_verifier.evidence_recovery import recovery_needs
from clothbenchagent.scene_verifier.predicates import evaluate_predicate, predicate_versions


def occurrence_instance(version="1.1"):
    package = package_fixture()
    for check in package["checks"]:
        if check["predicate_id"] == "interaction.contact_occurrence":
            check["predicate_version"] = version
    return instantiate_task(registered(package))


def contact_row(time, value, pair=None, **extra):
    return dict(kind="contact", subjects=pair or ["ball-runtime", "cloth-runtime"], time=time, value=value, unit="1",
                metric="contact_count", basis="native_pair_metric", source_stage="probe",
                raw_refs=[{"path":"synthetic","locator":str(time)}], **extra)


def result_fixture(times, values, version="1.1", extra=None, tolerance=0):
    instance = occurrence_instance(version)
    instance["phases"]["probe"]["time_tolerance"] = tolerance
    refreeze(instance)
    mapping = mapping_fixture(instance)
    bundle = observations_fixture(instance, mapping)
    bundle["observations"] = [r for r in bundle["observations"] if not (r["kind"] == "contact" and r["source_stage"] == "probe")]
    bundle["observations"].extend(contact_row(t,v,**(extra or {})) for t,v in zip(times,values))
    return instance, mapping, bundle


def check_result(report, cid="contact"):
    return next(c for c in report["checks"] if c["check_id"] == cid)


@pytest.mark.parametrize("times,values,expected", [
    ([.5],[1],"PASS"), ([.5],[0],"UNAVAILABLE"), ([],[],"UNAVAILABLE"),
    ([0,.5,1],[0,0,0],"FAIL"), ([0,1],[0,0],"UNAVAILABLE"), ([0,1],[0,1],"PASS"),
    ([0,.5],[0,1],"PASS"), ([0,.5,1],[0,1,0],"PASS")])
def test_occurrence_needs_a_witness_but_absence_needs_coverage(times,values,expected):
    instance,mapping,bundle = result_fixture(times,values)
    result = check_result(evaluate_checks(instance,bundle,mapping,"probe"))
    assert result["status"] == expected
    assert bool(result["evidence_refs"]) == bool(times)
    if expected == "UNAVAILABLE": assert result["evidence_gaps"]


def test_old_version_and_frozen_registry_keep_original_semantics():
    assert predicate_versions()["interaction.contact_occurrence"] == ["1.0","1.1"]
    for version,expected in (("1.0","UNAVAILABLE"),("1.1","PASS")):
        instance,mapping,bundle = result_fixture([.5],[1],version)
        assert check_result(evaluate_checks(instance,bundle,mapping,"probe"))["status"] == expected
    assert validate_scene_package(package_fixture())["execution_ready"]


@pytest.mark.parametrize("times,values", [([-.005],[1]),([0,.5,1.005],[0,0,1])])
def test_time_tolerance_does_not_move_an_outside_witness_into_the_window(times,values):
    instance,mapping,bundle = result_fixture(times,values,tolerance=.01)
    assert check_result(evaluate_checks(instance,bundle,mapping,"probe"))["status"] == "UNAVAILABLE"


@pytest.mark.parametrize("corruption,expected", [("duplicate","ERROR"),("negative","ERROR"),("non_numeric","ERROR"),
    ("global_basis","UNSUPPORTED"),("wrong_pair","UNAVAILABLE"),("wrong_metric","UNAVAILABLE"),("raw_error","ERROR")])
def test_witness_never_overrides_identity_or_integrity(corruption,expected):
    instance,mapping,bundle = result_fixture([.5],[1])
    row = bundle["observations"][-1]
    if corruption == "duplicate": bundle["observations"].append(dict(row,value=0))
    elif corruption == "negative": bundle["observations"].append(dict(row,time=.6,value=-1))
    elif corruption == "non_numeric": bundle["observations"].append(dict(row,time=.6,value="NaN"))
    elif corruption == "global_basis": row["basis"] = "global_count"
    elif corruption == "wrong_pair": row["subjects"] = ["another-ball","cloth-runtime"]
    elif corruption == "wrong_metric": row["metric"] = "unrequested"
    else: bundle["errors"].append({"reason":"corrupt raw record","check_ids":["contact"]})
    assert check_result(evaluate_checks(instance,bundle,mapping,"probe"))["status"] == expected


@pytest.mark.parametrize("error,expected", [(.1,"PASS"),(1.,"UNAVAILABLE"),(2.,"UNAVAILABLE")])
def test_contact_witness_must_clear_the_threshold_with_its_error_bound(error,expected):
    instance,mapping,bundle = result_fixture([.5],[1],extra={"error_bound":error,"error_source_ref":"synthetic_measurement"})
    assert check_result(evaluate_checks(instance,bundle,mapping,"probe"))["status"] == expected


@pytest.mark.parametrize("times,values,event", [([.5],[1],None),([0,.5],[0,1],.5),([0,1],[0,1],None),([0],[1],0)])
def test_occurrence_and_first_sampled_event_are_distinct(times,values,event):
    instance,mapping,bundle = result_fixture(times,values)
    result = check_result(evaluate_checks(instance,bundle,mapping,"probe"))
    assert result["status"] == "PASS"
    assert result["observed"][0]["event_time"] == event
    assert result["observed"][0]["witness_time"] is not None


def test_missing_prefix_blocks_only_the_event_dependent_check():
    instance,mapping,bundle = result_fixture([.5],[1])
    instance["phases"]["after_contact"] = dict(instance["phases"]["probe"], start={"event_ref":"contact","offset":0})
    child = dict(copy.deepcopy(instance["checks"][2]),check_id="after",phase_ref="after_contact",dependencies=["contact"])
    instance["checks"].append(child)
    refreeze(instance)
    mapping = mapping_fixture(instance)
    bundle.update(instance_digest=instance["instance_digest"],mapping_digest=digest(mapping))
    report = evaluate_checks(instance,bundle,mapping,"probe")
    assert check_result(report)["status"] == "PASS"
    after = check_result(report,"after")
    assert after["status"] == "UNAVAILABLE" and after["evidence_gaps"][0]["code"] == "event_anchor_unresolved"
    assert recovery_needs(report,"probe") == ["after"]


def test_persistence_still_requires_full_window():
    instance,mapping,bundle = result_fixture([.5],[1])
    check = next(c for c in instance["checks"] if c["check_id"] == "contact")
    check.update(predicate_id="interaction.contact_fraction",predicate_version="1.0")
    check["parameters"]["minimum_fraction"] = .5
    refreeze(instance)
    mapping = mapping_fixture(instance)
    bundle.update(instance_digest=instance["instance_digest"],mapping_digest=digest(mapping))
    assert check_result(evaluate_checks(instance,bundle,mapping,"probe"))["status"] == "UNAVAILABLE"


@pytest.mark.parametrize("second,expected", [(None,"UNAVAILABLE"),(0,"FAIL"),(1,"PASS")])
def test_each_required_pair_needs_its_own_witness(second,expected):
    check = {"check_id":"pairs","predicate_id":"interaction.contact_occurrence","predicate_version":"1.1",
             "subjects":["ball","layers"],"parameters":{"metric":"contact_count","threshold":0,"scope":"sampled",
             "pairs":[[{"role":"ball","index":0},{"role":"layers","index":i}] for i in range(2)]}}
    bindings = {"ball":{"object_ids":["ball-runtime"]},"layers":{"object_ids":["a","b"]}}
    rows = [contact_row(.5,1,["a","ball-runtime"])]
    if second is not None: rows.extend(contact_row(t,second,["b","ball-runtime"]) for t in (0,.5,1))
    assert evaluate_predicate(check,rows,bindings,{},dict(start=0,end=1,time_tolerance=0,max_sample_gap=.5))[0] == expected


SPLIT_OUTPUT_FIXTURE = '''
import json, os, pathlib
root = pathlib.Path(os.environ['CBA_OUTPUT_DIR'])
rows = json.loads((root / 'raw.json').read_text())['observations']
contacts = [r for r in rows if r['kind'] == 'contact']
(root / 'raw.json').write_text(json.dumps({'observations':[r for r in rows if r['kind'] != 'contact']}))
(root / 'contacts.json').write_text(json.dumps({'observations':contacts}))
'''


def recovery_session(tmp_path,mode="off",tail="",late_contact=1,instance=None):
    session = session_fixture(tmp_path,instance=instance or occurrence_instance(),skill_mode=mode,late_contact=late_contact)
    script = Path(session.files["driver"]["path"])
    script.write_text(RUNTIME_FIXTURE + SPLIT_OUTPUT_FIXTURE + tail)
    for capability in session.capabilities["capabilities"]:
        capability["source_refs"][0]["sha256"] = file_digest(script)
    session.plan["observation_recovery"] = {"max_reextractions":3,"max_seconds":5}
    for stage in ("probe","formal"):
        session.plan["stages"][stage]["reextract_sources"] = [
            {"path":"contacts.json","origin":"runtime_export","adapter_id":"runtime-json-v1"}]
    return session


@pytest.mark.parametrize("mode", ["on","off"])
def test_recovery_uses_existing_output_without_model_solver_or_repair_cost(tmp_path,mode):
    session = recovery_session(tmp_path,mode)
    before = file_digest(session.files["config"]["path"])
    result = session.run(lambda c:pytest.fail("evidence recovery must not ask for scene repair"))
    assert result["status"] == "ACCEPTED",result
    assert result["solver_executions"] == 3 and result["agent_calls"] == result["repair_attempts"] == 0
    assert result["observation_reextractions"] == 2 and result["observation_reextraction_seconds"] <= result["observation_seconds"]
    assert file_digest(session.files["config"]["path"]) == before
    recovered = [r for r in session.reports if r["summary"]["stage"] == "probe"]
    assert check_result(recovered[0])["status"] == "UNAVAILABLE" and check_result(recovered[1])["status"] == "PASS"
    assert len({ref["run_id"] for ref in check_result(recovered[1])["evidence_refs"]}) == 1
    assert session.has_permit("formal")


def test_missing_recovery_artifact_is_bounded_and_not_a_scene_failure(tmp_path):
    session = recovery_session(tmp_path,tail="(root / 'contacts.json').unlink()\n")
    result = session.run(lambda c:pytest.fail("missing observations are not scene patches"))
    assert result["status"] == "UNAVAILABLE" and result["solver_executions"] == 2
    assert result["observation_reextractions"] == 1 and result["repair_attempts"] == 0
    session.recover_observations("probe",session.reports[-1])
    assert session.reextractions == 1


def test_complete_negative_recovered_evidence_does_not_trigger_another_run(tmp_path):
    session = recovery_session(tmp_path,late_contact=0)
    session.plan["stages"]["formal"]["extensions"] = [dict(copy.deepcopy(session.plan["stages"]["formal"]),restart_mode="from_start")]
    result = session.run()
    assert result["status"] == "FAIL" and result["solver_executions"] == 3 and result["observation_reextractions"] == 2


@pytest.mark.parametrize("tail", [
    "(root / 'contacts.json').write_text('{broken')\n",
    "(root / 'contacts.json').write_text(json.dumps({'observations':contacts + contacts}))\n",
    "contacts[-1]['value']=float('nan'); (root / 'contacts.json').write_text(json.dumps({'observations':contacts}))\n"])
def test_bad_recovery_data_never_gets_skipped_until_a_pass(tmp_path,tail):
    session = recovery_session(tmp_path,tail=tail)
    session.plan["stages"]["probe"]["extensions"] = [dict(copy.deepcopy(session.plan["stages"]["probe"]),restart_mode="from_start")]
    result = session.run()
    assert result["status"] != "ACCEPTED" and result["solver_executions"] == 2
    assert check_result(session.reports[-1])["status"] == "ERROR"
    assert result["observation_reextractions"] == 1 and result["repair_attempts"] == 0


def test_existing_corruption_is_not_replaced_with_a_clean_alternate_file(tmp_path):
    session = recovery_session(tmp_path,tail="(root / 'raw.json').write_text('{broken')\n")
    result = session.run()
    assert result["status"] != "ACCEPTED" and result["observation_reextractions"] == 0


def test_recovery_count_budget_does_not_reset_between_stages(tmp_path):
    session = recovery_session(tmp_path)
    session.plan["observation_recovery"]["max_reextractions"] = 1
    result = session.run()
    assert result["status"] == "UNAVAILABLE" and result["observation_reextractions"] == 1 and result["solver_executions"] == 3


def test_recovery_time_overrun_cannot_admit_a_passing_result(tmp_path):
    session = recovery_session(tmp_path)
    session.plan["observation_recovery"]["max_seconds"] = 1e-12  # intentionally impossible synthetic budget
    result = session.run()
    assert result["status"] == "BUDGET_EXHAUSTED" and result["observation_reextractions"] == 1
    assert result["solver_executions"] == 2 and not session.has_permit("probe")


@pytest.mark.parametrize("target", ["raw", "input", "manifest"])
def test_recovery_rejects_changed_raw_inputs_and_manifest(tmp_path,target):
    session = recovery_session(tmp_path)
    session.evaluate_stage("loaded")
    report = session.evaluate_stage("probe")
    execution = session.executions[-1]
    if target == "raw":
        (Path(execution["output_dir"])/"contacts.json").write_text('{"observations":[]}')
    elif target == "input":
        Path(session.files["config"]["path"]).write_text('{"offset":99}')
    else:
        (session.root/"execution_records"/(execution["run_id"]+".json")).write_text('{}')
    with pytest.raises(ValueError): session.recover_observations("probe",report)
    assert session.reextractions == 0


def test_recovery_does_not_replace_existing_samples_when_adding_new_ones(tmp_path):
    session = recovery_session(tmp_path,tail="(root / 'raw.json').write_text(json.dumps({'observations':rows + [dict(contacts[0],value=0)]}))\n")
    # Existing duplicate/contradictory timestamps are an ERROR already, so a
    # clean alternate source must never be used to erase that failure.
    result = session.run()
    assert result["status"] != "ACCEPTED" and result["observation_reextractions"] == 0


def test_contradiction_discovered_during_recovery_blocks_acceptance(tmp_path):
    session = recovery_session(tmp_path,tail="(root / 'raw.json').write_text(json.dumps({'observations':[r for r in rows if r['kind']!='contact'] + [dict(contacts[-1],time=.5,value=0)]}))\n")
    result = session.run()
    assert result["status"] != "ACCEPTED" and result["observation_reextractions"] == 1
    assert check_result(session.reports[-2])["status"] == "UNAVAILABLE"
    assert check_result(session.reports[-1])["status"] == "ERROR"


def test_cross_stage_anchor_gap_does_not_authorize_wrong_stage_recovery():
    report = {"checks":[{"check_id":"after","mandatory":True,"stage":"formal","status":"UNAVAILABLE",
        "reason":"first sampled event missing","anchor_stage":"probe","evidence_gaps":[{"code":"event_anchor_unresolved"}]}]}
    assert recovery_needs(report,"formal") == []


def test_dependency_traversal_recovers_only_evidence_gaps():
    parent = {"check_id":"parent","mandatory":True,"stage":"probe","status":"UNAVAILABLE","reason":"missing observations",
              "evidence_gaps":[{"code":"missing_observation"}]}
    child = {"check_id":"child","mandatory":True,"stage":"probe","status":"UNAVAILABLE","reason":"dependency_not_established",
             "missing_evidence":["parent"],"evidence_gaps":[{"code":"dependency_not_established"}]}
    assert recovery_needs({"checks":[parent,child]},"probe") == ["parent"]
    parent["status"] = "FAIL"
    assert recovery_needs({"checks":[parent,child]},"probe") == []


def test_recovery_plan_cannot_be_changed_after_seeing_results(tmp_path):
    session = recovery_session(tmp_path)
    session.evaluate_stage("loaded")
    session.plan["stages"]["probe"]["reextract_sources"][0]["path"] = "cherry-picked.json"
    with pytest.raises(ValueError,match="plan changed"):
        session.evaluate_stage("probe")


@pytest.mark.parametrize("bad", ["no_budget","bad_budget","absolute","escape","wrong_origin","unknown_adapter","duplicate"])
def test_recovery_policy_is_validated_before_execution(tmp_path,bad):
    session = recovery_session(tmp_path)
    source = session.plan["stages"]["probe"]["reextract_sources"][0]
    if bad == "no_budget": session.plan.pop("observation_recovery")
    elif bad == "bad_budget": session.plan["observation_recovery"]["max_reextractions"] = True
    elif bad == "absolute": source["path"] = "/outside.json"
    elif bad == "escape": source["path"] = "../outside.json"
    elif bad == "wrong_origin": source["origin"] = "config"
    elif bad == "unknown_adapter": source["adapter_id"] = "invented"
    else: session.plan["stages"]["probe"]["reextract_sources"].append(dict(source))
    result = session.run()
    assert result["status"] == "ERROR" and result["solver_executions"] == 0


def test_evidence_gap_in_parent_can_trigger_preapproved_extension(tmp_path):
    instance = occurrence_instance()
    instance["phases"]["after"] = dict(instance["phases"]["probe"],start={"event_ref":"contact","offset":.5})
    instance["checks"].append(dict(copy.deepcopy(instance["checks"][2]),check_id="after",phase_ref="after",dependencies=["contact"]))
    refreeze(instance)
    session = session_fixture(tmp_path,instance=instance,skill_mode="off")
    stage = session.plan["stages"]["probe"]
    extension = dict(copy.deepcopy(stage),restart_mode="from_start")
    exe,script = stage["argv"]
    # First run has t=.5 witness but no prefix. Second has the original full
    # sampled history. No input or frozen phase changes between attempts.
    stage["argv"] = [exe,"-c","import runpy,os,json,pathlib; runpy.run_path({!r}); p=pathlib.Path(os.environ['CBA_OUTPUT_DIR'])/'raw.json'; d=json.loads(p.read_text()); d['observations']=[r for r in d['observations'] if r['kind']!='contact' or r['time']==.5]; p.write_text(json.dumps(d))".format(script)]
    stage["extensions"] = [extension]
    result = session.run()
    assert result["status"] == "ACCEPTED",result
    assert result["solver_executions"] == 4 and result["repair_attempts"] == result["agent_calls"] == 0


def test_ad_hoc_extension_cannot_bypass_the_frozen_plan(tmp_path):
    session = session_fixture(tmp_path)
    extension = dict(copy.deepcopy(session.plan["stages"]["loaded"]),restart_mode="from_start")
    with pytest.raises(ValueError,match="not in the frozen"):
        session.evaluate_stage("loaded",extension)
    assert session.solver_executions == 0


def test_summary_does_not_claim_sparse_witnesses_are_complete_sampling(tmp_path):
    from clothbenchagent.evaluation.scene_packages import summarize_scene_runs
    session = recovery_session(tmp_path,tail="(root / 'contacts.json').write_text(json.dumps({'observations':[r for r in contacts if r['time']==.5]}))\n")
    assert session.run()["status"] == "ACCEPTED"
    summary = summarize_scene_runs([session.root])
    row = summary["runs"][0]
    assert row["complete_final_observations"] and row["sparse_contact_witness_used"]
    assert summary["cohorts"]["synthetic_fixture"]["sparse_contact_witness_runs"] == 1
    assert summary["cohorts"]["synthetic_fixture"]["observation_reextractions"] == 2


def test_normal_cases_blocked_by_missing_evidence_are_not_hidden_in_metrics():
    from clothbenchagent.evaluation.scene_packages import score_independent_labels
    # These independent labels are synthetic fixture truth, not real solver labels.
    statuses = ["PASS","FAIL","UNAVAILABLE","UNSUPPORTED","ERROR"]
    labels = [{"case_id":str(i),"truth":"PASS","reviewer":"synthetic_fixture"} for i in range(5)]
    predictions = [{"case_id":str(i),"status":s} for i,s in enumerate(statuses)]
    score = score_independent_labels(predictions,labels)
    assert score["normal_not_accepted"]["numerator"] == 4
    assert score["false_reject"]["numerator"] == 1
    assert score["normal_unavailable"]["numerator"] == score["normal_unsupported"]["numerator"] == score["normal_check_error"]["numerator"] == 1


def test_summary_does_not_count_missing_evidence_as_a_used_witness(tmp_path):
    from clothbenchagent.evaluation.scene_packages import summarize_scene_runs
    session = recovery_session(tmp_path,tail="(root / 'contacts.json').write_text(json.dumps({'observations':[dict(r,value=0) for r in contacts if r['time']==.5]}))\n")
    assert session.run()["status"] == "UNAVAILABLE"
    summary = summarize_scene_runs([session.root])
    assert not summary["runs"][0]["sparse_contact_witness_used"]
    assert not summary["runs"][0]["complete_final_observations"]
    assert summary["cohorts"]["synthetic_fixture"]["sparse_contact_witness_runs"] == 0
