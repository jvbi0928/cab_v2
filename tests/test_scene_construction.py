"""Initial construction + shared-budget execution using synthetic processes."""
import copy
import json
from pathlib import Path
import sys

import pytest

from .test_scene_package_pipeline import (tmp_path, instance_fixture, mapping_fixture, RUNTIME_FIXTURE, package_fixture, registered)
from clothbenchagent.contracts.scene_package import digest, file_digest
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.scene_verifier.session import SceneSession


def build_fixture(tmp_path, skill_mode="off", calls=None):
    repository = tmp_path / "repo"
    repository.mkdir()
    exe = str(Path(sys.executable).resolve())
    policy = {"schema_version":"scene-construction-v1","candidate_namespace":"generated_candidates",
        "dependency_inventory_confirmed":True,"agent_isolation_reviewed":True,"max_generated_bytes":20000,
        "evidence_basis":"synthetic_fixture",
        "files":{"config":{"path":"config.json","category":"config"},"driver":{"path":"driver.py","category":"source"}},
        "dependencies":{"python":{"path":exe,"category":"executable","sha256":file_digest(exe)}},
        "plan":{"evidence_basis":"synthetic_fixture","dependency_inventory_confirmed":True,
            "repair_policy":{"allowed_json_fields":{"config":["/offset"]}},
            "stages":{stage:{"argv":["{input:python}","{input:driver}"],"cwd":"{candidate_dir}","timeout_seconds":5,
                "sources":[{"path":"raw.json","origin":"runtime_export","adapter_id":"runtime-json-v1"}]}
                      for stage in ("loaded","probe","formal")}}}
    instance = instance_fixture()
    if calls is not None:
        instance["budgets"]["max_agent_calls"] = calls
        instance.pop("instance_digest")
        instance["instance_digest"] = digest(instance)
    return SceneConstruction(tmp_path / "build",instance,repository,policy,skill_mode)


def construction_proposal(owner,context,offset=0):
    import hashlib
    mapping = mapping_fixture(owner.instance)
    mapping.pop("candidate_digest")
    capabilities = {"repository_version":"fixture-v1","capabilities":[
        {"capability_id":binding["capability_id"],"status":"supported","field_path":binding["field_path"],
         "data_type":binding["data_type"],"unit":"m","entrypoint":"make_observations","modes":["free_dynamics"],
         "representations":[binding["representation"]],"features":binding["verified_features"],
         "source_refs":[{"path":context["candidate_relative"]+"/driver.py","sha256":hashlib.sha256(RUNTIME_FIXTURE.encode()).hexdigest(),
                         "symbol":"make_observations","line":1}]} for binding in mapping["roles"].values()]}
    return {"type":"construction","instance_digest":owner.instance["instance_digest"],
            "files":{"config":json.dumps({"offset":offset,"speed":1,"late_contact":1}),"driver":RUNTIME_FIXTURE},
            "mapping":mapping,"capabilities":capabilities}


def test_public_mapping_contract_is_common_and_not_a_candidate_answer(tmp_path):
    from clothbenchagent.capability_graph.adapter_check import mapping_contract_context
    owner = build_fixture(tmp_path, 'off')
    context = owner.context(owner.namespace/'next')
    contract = context['mapping_contract']
    assert contract == mapping_contract_context()
    assert context['skill'] is None
    assert contract['version'] == 'scene-mapping-authoring-v1'
    assert {'object_ids','field_path','data_type','unit','entrypoint','verified_operations'}.issubset(contract['role_binding'])
    assert set(contract['source_ref']) == {'path','sha256','symbol','line','profile_source_id'}
    assert contract['source_ref']['profile_source_id'].startswith('Optional:')
    assert owner.instance['instance_digest'] not in json.dumps(contract)
    assert 'files' not in contract and 'PASS' not in json.dumps(contract)
    proposal = construction_proposal(owner, context)
    node = proposal['capabilities']['capabilities'][0]
    assert set(node).issubset(contract['capability_node'])
    assert set(proposal['mapping']['roles'][next(iter(owner.instance['roles']))]).issubset(contract['role_binding'])


def repair_proposal(context):
    path = Path(context["input_inventory"]["config"]["path"])
    source = Path(context["input_inventory"]["driver"]["path"])
    proposal = {"type":"patch","candidate_digest":context["feedback"]["candidate_digest"],
        "check_report_digest":context["feedback"]["check_report_digest"],"selection_reason":"synthetic offset binding","alternatives":[],
        "check_ids":["alignment"],"cause":"synthetic misplaced ball","causal_argument":"config offset supplies observed X coordinate",
        "cause_evidence":[{"path":source.relative_to(context["repository_root"]).as_posix(),"sha256":file_digest(source),"locator":"position assignment"}],
        "expected_effect":"zero X offset","recheck_ids":["alignment"],
        "operations":[{"operation":"json_field_replace","file_id":"config","pointer":"/offset","before":json.loads(path.read_text())["offset"],"after":0}]}
    if context["skill_mode"] == "on": proposal.update(procedure_id="mapping.world_transform",procedure_version="1.2")
    return proposal


@pytest.mark.parametrize("mode",["on","off"])
def test_build_then_execute_preserves_one_task_and_shared_calls(tmp_path,mode):
    owner = build_fixture(tmp_path,mode)
    result = owner.run(lambda c:construction_proposal(owner,c,offset=1),run_after_build=True,repair_provider=repair_proposal)
    assert result["status"] == "ACCEPTED", result
    scene = result["scene_result"]
    assert scene["construction_agent_calls"] == 1 and scene["agent_calls"] == 2
    assert scene["repair_attempts"] == 1 and scene["solver_executions"] == 4
    for key in ("agent_calls", "agent_seconds", "skill_context_calls", "repair_attempts", "solver_executions", "solver_seconds"):
        assert result[key] == scene[key]
    assert scene["skill_context_calls"] == (2 if mode == "on" else 0)
    assert scene["instance_digest"] == owner.instance["instance_digest"]
    assert (Path(result["scene_run_dir"]) / "agent_contexts/call_2.json").is_file()


def test_build_only_never_executes_generated_code(tmp_path):
    owner = build_fixture(tmp_path)
    result = owner.run(lambda c:construction_proposal(owner,c))
    assert result["status"] == "BUILT" and result["solver_executions"] == 0
    assert not (owner.root / "scene_run").exists()
    assert not list(owner.namespace.rglob("raw.json"))


def test_failed_runtime_finalization_does_not_erase_executed_work(tmp_path,monkeypatch):
    owner=build_fixture(tmp_path)
    def broken_finish(*args,**kwargs):raise ValueError('synthetic final report failure')
    monkeypatch.setattr(SceneSession,'finish',broken_finish)
    result=owner.run(lambda c:construction_proposal(owner,c),run_after_build=True)
    assert result['status']=='ERROR' and result['runtime_handoff_incomplete'] is True
    assert result['solver_executions']==3 and result['solver_seconds']>0
    assert result['agent_calls']==1 and result['repair_attempts']==0
    assert len(list((Path(result['scene_run_dir'])/'execution_records').glob('*.json')))==3
    assert not (Path(result['scene_run_dir'])/'run_card.json').exists()


def test_missing_combo_id_gets_owner_candidate_identity_before_execution(tmp_path):
    owner = build_fixture(tmp_path)
    def provider(context):
        proposal = construction_proposal(owner, context)
        proposal['mapping'].pop('combo_id')
        return proposal
    result = owner.run(provider, True)
    assert result['status'] == 'ACCEPTED', result
    scene = Path(result['scene_run_dir'])
    executions = [json.loads(p.read_text()) for p in (scene/'execution_records').glob('*.json')]
    assert len(executions) == 3
    assert all(e['combo_id'] == 'candidate-' + e['candidate_digest'] for e in executions)
    assert 'combo_id' not in json.loads((scene/'mapping_plan.json').read_text())


@pytest.mark.parametrize('value', ['', '  ', None, 17, []])
def test_invalid_explicit_combo_id_rejected_before_solver(tmp_path, value):
    owner = build_fixture(tmp_path, calls=1)
    def provider(context):
        proposal = construction_proposal(owner, context)
        proposal['mapping']['combo_id'] = value
        return proposal
    result = owner.run(provider, True)
    assert result['status'] == 'BUDGET_EXHAUSTED'
    assert result['solver_executions'] == 0
    assert 'combo_id' in json.loads((owner.root/'admissions/1.json').read_text())['reason']


def test_initial_calls_are_not_refunded_at_repair_boundary(tmp_path):
    owner = build_fixture(tmp_path,calls=1)
    result = owner.run(lambda c:construction_proposal(owner,c,offset=1),True,repair_proposal)
    assert result["status"] == "BUDGET_EXHAUSTED", result
    assert result["scene_result"]["agent_calls"] == 1 and result["scene_result"]["repair_attempts"] == 0


@pytest.mark.parametrize("bad",["extra_file","execution_plan","wrong_instance","invalid_json","invalid_source","size","bad_binding","nonobject"])
def test_bad_initial_candidates_are_rejected_with_bounded_calls(tmp_path,bad):
    owner = build_fixture(tmp_path,calls=2)
    def provider(context):
        proposal = construction_proposal(owner,context)
        if bad == "extra_file": proposal["files"]["core"] = "overwrite kernel"
        elif bad == "execution_plan": proposal["plan"] = {"argv":["arbitrary"]}
        elif bad == "wrong_instance": proposal["instance_digest"] = "old"
        elif bad == "invalid_json": proposal["files"]["config"] = "{broken"
        elif bad == "invalid_source": proposal["files"]["driver"] = "def broken("
        elif bad == "size": proposal["files"]["config"] = json.dumps({"large":"x"*25000})
        elif bad == "nonobject": return []
        else: proposal["capabilities"]["capabilities"][0]["source_refs"][0]["sha256"] = "old"
        return proposal
    result = owner.run(provider)
    assert result["status"] == "BUDGET_EXHAUSTED" and result["agent_calls"] == 2
    assert not (owner.root / "scene_run").exists()
    assert all(event["details"]["status"] == "REJECTED" for event in owner.events if event["event"] == "construction_rejected")


def test_builder_cannot_directly_write_or_edit_harness_records(tmp_path):
    owner = build_fixture(tmp_path)
    def provider(context):
        (Path(context["candidate_directory"]) / "injected.py").write_text("unapproved")
        return construction_proposal(owner,context)
    result = owner.run(provider)
    assert result["status"] == "ERROR" and "directly wrote" in result["reason"]
    assert result["agent_calls"] == 1


def test_rejected_candidate_followed_by_good_candidate_keeps_history(tmp_path):
    owner = build_fixture(tmp_path)
    calls = []
    def provider(context):
        calls.append(context)
        proposal = construction_proposal(owner,context)
        if len(calls) == 1: proposal["files"]["config"] = "bad json"
        else: assert context["construction_feedback"]["status"] == "REJECTED"
        return proposal
    result = owner.run(provider,True)
    assert result["status"] == "ACCEPTED" and result["scene_result"]["agent_calls"] == 2
    assert len(list(owner.namespace.iterdir())) == 2 and len(owner.contexts) == 2


def test_construction_usage_tampering_cannot_reset_counters(tmp_path):
    owner = build_fixture(tmp_path)
    result = owner.run(lambda c:construction_proposal(owner,c))
    admitted = result["candidate"]
    record = owner.root / "construction_record.json"
    value = json.loads(record.read_text())
    value["agent_calls"] = 0
    record.write_text(json.dumps(value))
    with pytest.raises(ValueError,match="budget debit"):
        SceneSession(tmp_path/"bad",owner.instance,admitted["input_files"],admitted["mapping"],admitted["capabilities"],admitted["plan"],
                     owner.repository,skill_mode="off",construction_record=record)


def test_missing_isolation_review_prevents_provider_call(tmp_path):
    owner = build_fixture(tmp_path)
    owner.policy["agent_isolation_reviewed"] = False
    result = owner.run(lambda c:pytest.fail("provider should not start"))
    assert result["status"] == "ERROR" and result["agent_calls"] == 0


def test_admitted_config_cannot_change_between_build_and_session(tmp_path):
    owner = build_fixture(tmp_path)
    result = owner.run(lambda c:construction_proposal(owner,c))
    admitted = result["candidate"]
    Path(admitted["input_files"]["config"]["path"]).write_text(json.dumps({"offset":99}))
    with pytest.raises(ValueError,match="inputs changed"):
        SceneSession(tmp_path/"changed",owner.instance,admitted["input_files"],admitted["mapping"],admitted["capabilities"],admitted["plan"],
                     owner.repository,skill_mode="off",construction_record=owner.root/"construction_record.json")


def test_build_cli_prepares_without_any_model_or_solver(tmp_path):
    from clothbenchagent.cli import main
    owner = build_fixture(tmp_path)
    record = tmp_path/"record.json"
    record.write_text(json.dumps(registered(package_fixture())))
    policy = owner.root/"build_policy.json"
    target = tmp_path/"cli-build"
    assert main(["scene-package","build",str(record),"--policy",str(policy),"--repository-root",str(owner.repository),
                 "--output",str(target),"--skill","off"]) == 0
    context = json.loads((target/"initial_context.json").read_text())
    assert context["task_type"] == "initial_scene_construction" and context["skill"] is None
    assert json.loads((target/"build_summary.json").read_text())["agent_calls"] == 0


@pytest.mark.parametrize("mode", ["on", "off"])
def test_external_construction_and_repair_bridge(tmp_path, monkeypatch, mode):
    from clothbenchagent.agent_run import SceneProposalCommand
    owner = build_fixture(tmp_path, mode)
    monkeypatch.setenv("CBA_SKILL_DIR", "/must-not-leak-from-another-arm")
    candidate = owner.namespace / "call_1"
    initial = construction_proposal(owner, owner.context(candidate), offset=1)
    template = tmp_path / "proposal_template.json"
    template.write_text(json.dumps(initial))
    script = tmp_path / "fixture_provider.py"
    script.write_text("""import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tests.test_scene_construction import repair_proposal
context = json.loads(Path(os.environ['CBA_CONTEXT_PATH']).read_text())
if context['skill_mode'] == 'off':
    assert 'CBA_SKILL_DIR' not in os.environ and context['skill'] is None
else:
    assert (Path(os.environ['CBA_SKILL_DIR']) / 'SKILL.md').is_file()
proposal = (json.loads(Path(sys.argv[2]).read_text()) if context['task_type'] == 'initial_scene_construction'
            else repair_proposal(context))
Path(os.environ['CBA_PROPOSAL_PATH']).write_text(json.dumps(proposal))
""")
    command = tmp_path / "argv.json"
    command.write_text(json.dumps([str(Path(sys.executable).resolve()), str(script), str(Path(__file__).resolve().parents[1]), str(template)]))
    bridge = SceneProposalCommand(command, owner.root / "agent_processes", owner.repository, owner.instance["budgets"]["max_agent_seconds"])
    result = owner.run(bridge, True, bridge)
    assert result["status"] == "ACCEPTED", result
    assert bridge.calls == result["agent_calls"] == 2 and result["repair_attempts"] == 1
    assert result["evidence_basis"] == "synthetic_fixture"
    assert len(list((owner.root / "agent_processes").glob("call_*/agent_execution.json"))) == 2


def test_skill_off_initial_builder_does_not_load_skill(tmp_path, monkeypatch):
    from .test_skill_ablation import forbid_skill_reads
    forbid_skill_reads(monkeypatch)
    owner = build_fixture(tmp_path, "off")
    result = owner.run(lambda c: construction_proposal(owner, c), True)
    assert result["status"] == "ACCEPTED" and result["skill_context_calls"] == 0
