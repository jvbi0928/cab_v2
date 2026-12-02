"""Exporter-encoding fixtures, not a claim that C-IPC now exports NaNs safely."""
import json

import pytest

from clothbenchagent.contracts.scene_package import digest, file_digest, instantiate_task
from clothbenchagent.scene_verifier.observations import extract_observations
from clothbenchagent.scene_verifier.checks import evaluate_checks, build_diagnostic_feedback
from tests.test_scene_package_pipeline import tmp_path, package_fixture, registered, mapping_fixture


@pytest.mark.parametrize("token,expected", [("1.25", "PASS"), ("NaN", "FAIL"), ("-inf", "FAIL"),
                                           ("bad_number", "ERROR"), ("1e999", "ERROR"), ("nan", "ERROR")])
def test_X20_native_nonfinite_and_parser_failure_remain_distinct(tmp_path, token, expected):
    package = package_fixture()
    check = dict(package["checks"][0], check_id="finite", requirement_refs=["finite"],
                 predicate_id="numerical.finite_state", subjects=["ball"], stage="probe", phase_ref="probe",
                 parameters={"fields": ["x", "y", "z"]}, evidence_requirements=["numerical_state"])
    package["checks"] = [check]
    package["requirements"] = [{"requirement_id": "finite", "mandatory": True, "source_refs": ["fixture_protocol"]}]
    instance = instantiate_task(registered(package))
    mapping = mapping_fixture(instance)
    path = tmp_path/"state.csv"
    # The nonfinite witness also survives early termination (a partial window).
    times = [0, .5, 1] if expected == "PASS" else [0]
    path.write_text("seconds,object,x,y,z\n" + "".join(
        "{},ball-runtime,{},0,0\n".format(t, token) for t in times))
    execution = {"run_id": "numeric-exporter-fixture", "stage": "probe", "instance_digest": instance["instance_digest"],
                 "candidate_digest": mapping["candidate_digest"], "combo_id": mapping["combo_id"],
                 "mapping_digest": digest(mapping), "artifacts": {path.name: {"sha256": file_digest(path)}}}
    source = {"path": path.name, "origin": "runtime_export", "adapter_id": "runtime-numeric-state-csv-v1",
              "time_unit": "s", "columns": {"time": "seconds", "subject": "object", "values": ["x", "y", "z"]},
              "native_nonfinite_tokens": ["NaN", "-inf"], "numeric_encoding_source_ref": "synthetic_exporter_contract",
              "check_ids": ["finite"]}
    bundle = extract_observations(instance, mapping, execution, tmp_path, [source])
    report = evaluate_checks(instance, bundle, mapping, "probe")
    assert report["checks"][0]["status"] == expected
    assert report["checks"][0]["state_axes"]["verdict"] == ("TOOL_ERROR" if expected == "ERROR" else expected)
    # Strict JSON remains valid even with a genuine source-encoded NaN.
    json.dumps(bundle, allow_nan=False)
    if expected == "FAIL":
        assert build_diagnostic_feedback(report)["issues"][0]["route"] == "retain_simulation_result"
        witness = report["checks"][0]["observed"][0]["failures"][0]
        assert witness["values"] == [{"field": "x", "native_token": token}]
        assert report["checks"][0]["evidence_refs"][0]["sha256"] == file_digest(path)
    if expected == "PASS":
        partial = dict(bundle, observations=bundle["observations"][:1])
        assert evaluate_checks(instance, partial, mapping, "probe")["checks"][0]["status"] == "UNAVAILABLE"
    del source["numeric_encoding_source_ref"]
    assert extract_observations(instance, mapping, execution, tmp_path, [source])["errors"]
