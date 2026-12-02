"""Read-only handoff inventory and historical acquisition replay. No model/solver launch."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import confined, load
from clothbenchagent.evaluation.experiment_export import read_contract, replay_scene
from clothbenchagent.evaluation.paper_costs import replay_costs
from clothbenchagent.evaluation.paper_terminal import load_reference
from tools.build_handoff_evidence import code_lock


# Candidate integration locations, not declarations of completed acquisition.
PRODUCERS = {
    "requests": ("scene_production.py", "validate_proposal", "request.json; original independent reference still required"),
    "requirements": ("scene_production.py", "audit_intent", "existing intent is not the new independent reference registry"),
    "scenario_inventory": ("contracts/scene_package.py", "register_scene_package", "registration_receipt.json; independent audit missing"),
    "assets": ("scene_production.py", "SceneProduction", "production_result.json, artifacts/; license/access mapping pending"),
    "coverage": ("capability_graph/adapter_check.py", "validate_mapping_bindings", "capabilities.json; three-axis paper matrix pending"),
    "tasks": ("contracts/scene_package.py", "instantiate_task", "frozen_task_instance.json"),
    "checks": ("scene_verifier/checks.py", "evaluate_checks", "frozen_task_instance.json/checks"),
    "assignments": ("evaluation/campaign_v1.py", "CampaignRegistry", "E1-E7 registry is not EC2 assignment registration"),
    "trials": ("evaluation/campaign_v1.py", "CampaignRegistry", "planned/admission; new EA-EH conditions not yet connected"),
    "candidates": ("scene_verifier/session.py", "_refresh_candidate", "candidates/*.json plus input_blobs/"),
    "stage_events": ("scene_verifier/session.py", "record", "events/*.json; legacy clock fields unavailable"),
    "executions": ("scene_verifier/session.py", "_accept_execution", "execution_records/*.json, child_result.json"),
    "objects": ("native_cipc.py", "snapshot_rows", "native_snapshot and components; not config declarations"),
    "constraints": ("native_cipc.py", "snapshot_rows", "native_snapshot.constraints and stable node mapping"),
    "frames": ("native_cipc.py", "validate_snapshot_clock", "native step/clock and object state JSONL"),
    "observations": ("scene_verifier/observations.py", "extract_observations", "checks/*/observations.json; source-kind mapping pending"),
    "contact_series": ("native_cipc.py", "snapshot_rows", "native pair activity is not a signed penetration measurement"),
    "native_traces": ("native_cipc.py", "snapshot_rows", "actual step metadata; residual definition cannot be invented"),
    "evidence": ("scene_verifier/session.py", "_accept_execution", "execution receipt artifacts and checks evidence_refs"),
    "checker_cases": ("evaluation/campaign_v1.py", "validate_campaign", "new EB case/variant/view registry pending"),
    "evidence_views": ("proposal_access.py", "materialize_source_view", "existing access isolation; EB per-condition view/labels pending"),
    "independent_labels": ("evaluation/campaign_v1.py", "summarize_campaign", "explicit independent labels required; do not copy online PASS"),
    "verdicts": ("scene_verifier/checks.py", "evaluate_checks", "checks/*/check_results.json; online only"),
    "repair_starts": ("evaluation/campaign_v1.py", "validate_campaign", "existing same-candidate pairing; ED five-arm pool pending"),
    "repair_events": ("scene_verifier/session.py", "attempt_repair", "repair ledger/events; actual diff guard in skill_handoff.validate_patch"),
    "patch_cases": ("scene_verifier/skill_handoff.py", "validate_patch", "existing fixed patch tests; independent EE registration pending"),
    "evidence_changes": ("scene_verifier/session.py", "invalidate_evidence", "conservative invalidation; selective reuse not presumed"),
    "cost_events": ("execution_budget.py", "ExecutionBudget", "leaf work receipts; not repeated parent/child sums"),
    "human_work": (None, None, "no prospective human active-time registry; never infer from chat"),
    "transfer_cases": ("evaluation/campaign_v1.py", "validate_campaign", "new-family/combination/repository registration pending"),
    "outcomes": ("evaluation/campaign_v1.py", "summarize_campaign", "new independent initial/final/budget endpoints pending"),
    "analysis_metrics": ("evaluation/campaign_v1.py", "summarize_campaign", "new M01-M31 definitions and paired hierarchy need integration"),
    "figure_assets": ("evaluation/figure_provenance.py", None, "existing figure provenance; new panels need registered sources"),
    "calibrations": ("scene_verifier/contact_checks.py", None, "development calibration artifacts exist; paper registry mapping pending"),
    "bindings": ("capability_graph/adapter_check.py", "validate_mapping_bindings", "mapping_plan.json and verified consumer source"),
    "recipe_operations": ("scene_production.py", "SceneProduction", "proposal.json/recipe and production logs"),
    "tool_calls": ("scene_production.py", "SceneProduction", "invocation/process receipts; nested-call mapping pending"),
    "model_calls": ("proposal_provider.py", "IsolatedProposalCommand", "provider ledger, actual prompts/events/usage; do not infer seed"),
    "solver_timing": ("process_receipt.py", None, "wrapper wall_seconds; no invented setup/advance split"),
}


def msc_reference_draft(bundle, output):
    """Prepare source-anchored proposals; never freeze historical numbers by inference."""
    validate_bundle(bundle)
    bundle, output = Path(bundle).absolute(), Path(output).absolute()
    if output.exists() or any(p.is_symlink() for p in (output,) + tuple(output.parents)):
        raise ValueError("new nonredirected reference directory required")
    source_path = bundle / "01_实验执行总方案.md"
    lines = source_path.read_text(encoding="utf-8").splitlines()
    # These are task obligations from handoff section 16, not online check IDs.
    proposals = [
        ("cloth_identity", "布层身份", "setup", "loaded", "一个固定底布、五个自由层；用实际组件和单元归属证明", "冻结对象角色、原生组件/单元映射及合法合并存储判据"),
        ("mechanical_independence", "机械独立性", "setup", "loaded", "五个自由层机械独立", "核验共享顶点、DOF、焊接和约束关联；不能按文件数判断"),
        ("elastic_ball", "弹性球", "setup", "loaded", "球为参与求解的体积弹性体", "体单元、有效材料和密度/质量及求解参与证据，不以外观替代"),
        ("initial_layout", "初始布局", "setup", "loaded", "布局满足选定版本的层序、间距、旋转和加载区域", "从独立批准的请求冻结单位、轴、中心定义、几何资产、允许离散化及数值公差；不能从候选倒推"),
        ("base_constraints", "底布固定", "setup", "loaded", "底布全部规定自由度固定，选择范围无遗漏", "注册 expected_required/allowed DOF；静态等价表示另行批准对应判据"),
        ("free_constraints", "自由层与球", "setup", "loaded", "自由布层和球不被额外约束或规定运动替代", "冻结 DOF/动作证据语义，核对实际约束和运动集合"),
        ("base_hold", "固定保持", "quality", "final", "底布在规定时间内保持固定", "逐对应点最大偏移；冻结时间窗、采样覆盖及误差，不只比较质心"),
        ("ball_motion", "球运动", "quality", "probe", "球有实际自由动力学运动", "冻结参考点和任务轴、接触前观察窗口；回弹不自动失败，不将顶点均值冒充质量质心"),
        ("ball_cloth_contact", "球布接触", "quality", "final", "要求的球布对象对交互单独核验", "冻结目标层对、原生接触字段语义、出现/缺失的方向性证据与时间窗"),
        ("interlayer_interaction", "层间交互", "quality", "final", "层间交互与球布交互分开记录和判断", "明确哪些对要求发生，哪些只要求完整观测或为诊断；不擅自升级历史诊断项为硬门槛"),
        ("completion_quality", "完成与质量", "quality", "final", "实际完成时间和质量独立记录", "冻结物理末时刻、终止原因、规定输出及有测量依据的质量判据；无符号距离不能冒充穿透"),
    ]
    requirements = []
    for name, title, cls, stage, description, pending in proposals:
        matches = [(i+1, line) for i, line in enumerate(lines) if line.startswith("| " + title + " |")]
        if len(matches) != 1:
            raise ValueError("ambiguous handoff source anchor")
        number, quote = matches[0]
        requirements.append({"requirement_id": "MSC-REF-" + name, "description": description,
            "subjects": [], "mandatory": True, "obligation_class": cls, "stage": stage,
            "applicable": None if name == "interlayer_interaction" else True,
            "applicability_reason": "MSC 场景参考草案；强制/诊断分类尚未正式审核" if name == "interlayer_interaction" else "交接方案第 16 节当前 MSC 定义",
            "criterion_frozen": False, "criterion": {"id": "msc-offline-" + name, "version": "draft-1", "pending": pending},
            "allowed_variation": "以独立批准协议为准；本草案不批准新增替代表示或参数变化",
            "source_anchor": {"path": "source_protocol.md", "sha256": file_digest(source_path),
                "source_kind": "approved_protocol", "line_start": number, "line_end": number, "quote": quote}})
    reference = {"schema_version": "paper-independent-reference-v1", "state": "DEVELOPMENT_UNREVIEWED",
        "request_id": "msc-paper-physical-reference-draft-20261008", "derivation": "original_sources_not_candidate",
        "requirements": requirements, "evaluators": [],
        "scope": "MSC physical-obligation draft only, not the complete EA authoring reference or formal acceptance",
        "review": {"human_reviewers": [], "note": "由当前工程助手按原始交接方案整理，未虚构独立人工审核；所有判据尚未冻结"}}
    output.mkdir(parents=True)
    with (output / "source_protocol.md").open("xb") as stream:
        stream.write(source_path.read_bytes())
    immutable_json(output / "reference.json", reference)
    result = load_reference(output, "reference.json", file_digest(output / "reference.json"))
    immutable_json(output / "registration.json", {k: v for k, v in result.items() if k != "reference"})
    return {"state": reference["state"], "requirements": len(requirements), "formal_ready": False,
            "reference_sha256": result["file_sha256"], "reference_digest": result["reference_digest"],
            "frozen_criteria": 0, "registered_evaluators": 0}


def validate_bundle(bundle):
    bundle = Path(bundle).absolute()
    manifest = load(confined(bundle, "package_manifest.json"))
    seen = set()
    for row in manifest["files"]:
        path = confined(bundle, row["path"])
        if row["path"] in seen or file_digest(path) != row["sha256"] or path.stat().st_size != row["bytes"]:
            raise ValueError("handoff file changed/duplicated: " + row["path"])
        seen.add(row["path"])
    actual = {p.relative_to(bundle).as_posix() for p in bundle.rglob("*") if p.is_file()}
    if actual != seen | {"package_manifest.json"}:
        raise ValueError("handoff contains unmanifested or missing files")
    tables = read_contract(bundle / "export_contract.json")
    for name, table in tables.items():
        with confined(bundle, "templates/" + name + ".csv").open(encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            if next(reader) != [r["field"] for r in table["fields"]] or list(reader):
                raise ValueError("handoff template changed or contains sample data")
    return {"verified_files": len(seen), "manifest_sha256": file_digest(bundle / "package_manifest.json"),
            "tables": len(tables), "fields": sum(len(t["fields"]) for t in tables.values())}


def inventory(bundle, output):
    bundle, output = Path(bundle).absolute(), Path(output).absolute()
    verified = validate_bundle(bundle)
    if output.exists() or any(p.is_symlink() for p in (output,) + tuple(output.parents)):
        raise ValueError("new nonredirected inventory directory required")
    tables = read_contract(bundle / "export_contract.json")
    rows = []
    for name, table in tables.items():
        module, symbol, source = PRODUCERS[name]
        path = ROOT / "clothbenchagent" / module if module else None
        text = path.read_text(encoding="utf-8") if path and path.is_file() else ""
        lines = [i for i, line in enumerate(text.splitlines(), 1)
                 if symbol and ("def " + symbol + "(" in line or "class " + symbol in line)]
        for field in table["fields"]:
            rows.append({"table": name, "field": field["field"], "type": field["type"],
                "obligation": field["obligation"], "contract_source": field["source"],
                "meaning": field["meaning"], "producer_file": str(path.relative_to(ROOT)) if path else None,
                "producer_symbol": symbol, "symbol_lines": lines, "source_artifact_or_gap": source,
                "status": "INTEGRATION_LOCATION_IDENTIFIED" if text and (not symbol or lines) else "UNRESOLVED_LOCATION",
                "field_mapping_validated": False,
                "note": "location inventory only; actual acquired fields are separately listed in replay provenance"})
    output.mkdir(parents=True)
    immutable_json(output / "handoff_integrity.json", verified)
    immutable_json(output / "field_mapping_inventory.json", rows)
    immutable_json(output / "code_lock.json", code_lock(ROOT))
    git = {"commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT)).decode().strip(),
           "status_porcelain": subprocess.check_output(["git", "status", "--porcelain=v1", "--untracked-files=all"], cwd=str(ROOT)).decode(),
           "note": "pre-existing dirty worktree preserved; source hashes identify working implementation"}
    immutable_json(output / "checkout.json", git)
    for name, extra in (("working_tree.diff", []), ("index.diff", ["--cached"])):
        data = subprocess.check_output(["git", "diff"] + extra + ["--binary", "--", "clothbenchagent", "clothagentbench", "tests", "tools", "docs", "setup.py", "pyproject.toml"], cwd=str(ROOT))
        with (output / name).open("xb") as stream:
            stream.write(data)
    draft = load(bundle / "campaign_template.json")
    def unresolved(value, prefix=""):
        if isinstance(value, dict):
            return [p for k, v in value.items() for p in unresolved(v, prefix + "." + k if prefix else k)]
        return [prefix] if value is None else []
    immutable_json(output / "pending_freeze.json", {"status": "DRAFT_NOT_EXECUTABLE",
        "unresolved_fields": unresolved(draft), "formal_authorized": False,
        "note": "prepare sourced proposals during development; no guessed thresholds, reviewers or budgets"})
    return verified


# Exact assertions, not test-name-prefix guesses. All remain partial E00
# evidence until the separately registered native/independent-evaluation path.
E00_TESTS = {
    "A011": [("test_scene_package_pipeline.py", "test_T19_real_subprocess_fixture_first_pass_no_repair"),
             ("test_scene_package_extended.py", "test_failure_evidence_reused_without_second_process")],
    "A013": [("test_capability_operations.py", "test_required_operation_gap_is_reported_before_build_and_can_be_resubmitted")],
    "A014": [("test_check_optimization.py", "test_occurrence_needs_a_witness_but_absence_needs_coverage")],
    "A015": [("test_scene_package_pipeline.py", "test_T20_three_noops_rejected_fourth_and_no_extra_execution"),
             ("test_scene_package_pipeline.py", "test_protected_patch_rejected_and_counted_without_solver")],
    "A016": [("test_scene_package_pipeline.py", "test_third_attempt_can_pass_with_fresh_fixture_outputs")],
    "A017": [("test_scene_package_extended.py", "test_nested_parent_replace_cannot_hide_protected_fields")],
    "A018": [("test_scene_package_pipeline.py", "test_T21_changed_source_or_config_invalidates_permit"),
             ("test_scene_package_extended.py", "test_changed_checker_cannot_reuse_cached_pass")],
    "A019": [("test_scene_package_extended.py", "test_parser_reaudit_of_all_stages_uses_no_new_process")],
    "A020": [("test_scene_package_pipeline.py", "test_T21_cross_combo_and_candidate_blocked")],
}


def acceptance_progress(original, suite):
    rows = []
    for item in original:
        row = dict(item, status="NOT_RUN", evidence_level="not_run", closure=False,
                   actual=None, expected=item["requirement"], evidence=[], missing_assertions=[])
        for filename, name in E00_TESTS.get(item["item_id"], []):
            hits = [c for c in suite["cases"] if Path(c["file"]).name == filename and c["test"].split("[", 1)[0] == name]
            if not hits:
                row["missing_assertions"].append(filename + "::" + name)
            row["evidence"].extend(hits)
        if row["evidence"]:
            outcomes = {c["result"] for c in row["evidence"]}
            row["status"] = ("TEST_FAILED" if "FAIL" in outcomes else "UNIT_TEST_PASSED_PARTIAL"
                             if outcomes == {"PASS"} and not row["missing_assertions"] else "INCOMPLETE_TEST_EVIDENCE")
            row["evidence_level"] = "synthetic_control_tests_not_native_experiment"
            row["actual"] = {state: sum(c["result"] == state for c in row["evidence"]) for state in sorted(outcomes)}
        rows.append(row)
    return rows


def report_batch(bundle, junit_path, lock_path, replays, output):
    from tools.build_handoff_evidence import junit_cases
    lock = load(lock_path)
    if code_lock(ROOT)["digest"] != lock["digest"]:
        raise ValueError("code changed after declared final test lock")
    suite = junit_cases(junit_path)
    with (Path(bundle) / "registry/acceptance_checklist.csv").open(encoding="utf-8-sig", newline="") as f:
        progress = acceptance_progress(list(csv.DictReader(f)), suite)
    summaries = []
    for root in replays:
        root = Path(root)
        manifest = load(root / "export_manifest.json")
        if manifest["evidence_level"] != "historical_replay" or manifest["formal_ready"]:
            raise ValueError("unexpected evidence level")
        for row in manifest["tables"].values():
            if file_digest(confined(root, row["path"])) != row["sha256"]:
                raise ValueError("export table changed")
        for name in ("source_manifest", "row_provenance"):
            if file_digest(root / (name + ".json")) != manifest[name + "_sha256"]:
                raise ValueError("export provenance changed")
        summaries.append({"path": str(root.absolute()), "sha256": file_digest(root / "export_manifest.json"),
                          "rows": {k: v["rows"] for k, v in manifest["tables"].items()},
                          "missing_cells": manifest["missing_cells"], "formal_ready": False})
    result = {"schema_version": "paper-stage-a-progress-v1", "stage": "A_IN_PROGRESS",
              "e00_passed": False, "formal_experiments_started": False,
              "source_lock_digest": lock["digest"], "test_suite": {k:v for k,v in suite.items() if k != "cases"},
              "acceptance": progress, "historical_acquisition_replays": summaries,
              "new_framework_model_calls": 0, "new_native_solver_experiments": 0,
              "scope": "partial acquisition and control verification; test subprocesses are synthetic, native data are historical",
              "next": "finish independent-reference/terminal evaluation and cost acquisition, then new-version E00 development run",
              "remaining": ["new campaign and independent reference/labels not frozen",
                            "29 tables and partial fields of 10 tables still need acquisition work",
                            "new EA/EB/EC/ED treatments not yet admitted",
                            "well-formed patch rejection/no-op covered; broader apply-failure/source/parser edit matrix still needed"]}
    immutable_json(Path(output).absolute(), result)
    return {"stage": result["stage"], "e00_passed": False, "test_summary": suite["summary"],
            "registered_acceptance_items": len(progress), "partially_tested_items": sum(bool(r["evidence"]) for r in progress)}


def evaluation_report(junit, lock_path, cost_roots, reference_root, output):
    """Report this incremental batch, without upgrading any E00 acceptance item."""
    from tools.build_handoff_evidence import junit_cases
    lock = load(lock_path)
    if code_lock(ROOT)["digest"] != lock["digest"]:
        raise ValueError("code changed after declared test lock")
    suite = junit_cases(junit)
    costs = []
    for root in cost_roots:
        root = Path(root)
        manifest = load(root / "export_manifest.json")
        source = load(root / "source_manifest.json")
        summary = load(root / "cost_summary.json")
        if manifest["formal_ready"] or manifest["evidence_level"] != "historical_replay":
            raise ValueError("historical cost replay cannot become formal evidence")
        for name in ("source_manifest", "row_provenance"):
            if file_digest(root / (name + ".json")) != manifest[name + "_sha256"]:
                raise ValueError("cost export provenance changed")
        if source["cost_summary"] != summary or summary["collector_sha256"] != lock["files"]["clothbenchagent/evaluation/paper_costs.py"]:
            raise ValueError("cost summary or collector version changed")
        for row in manifest["tables"].values():
            if file_digest(confined(root, row["path"])) != row["sha256"]:
                raise ValueError("cost export table changed")
        for row in source["files"]:
            path = confined(source["root"], row["path"])
            if file_digest(path) != row["sha256"] or path.stat().st_size != row["bytes"]:
                raise ValueError("historical cost source changed")
        costs.append({"root": str(root.absolute()), "manifest_sha256": file_digest(root / "export_manifest.json"),
                      "summary": {k: v for k, v in summary.items() if k != "work_details"}})
    registration = load(Path(reference_root) / "registration.json")
    reference = load_reference(reference_root, "reference.json", registration["file_sha256"])
    if reference["reference_digest"] != registration["reference_digest"]:
        raise ValueError("reference changed")
    result = {"schema_version": "paper-stage-a-evaluation-progress-v1", "stage": "A_IN_PROGRESS",
        "code_lock_digest": lock["digest"], "e00_passed": False, "formal_experiments_started": False,
        "test_suite": {k: v for k, v in suite.items() if k != "cases"}, "cost_replays": costs,
        "reference_draft": {"path": str(Path(reference_root).absolute()), "sha256": registration["file_sha256"],
                            "requirements": len(reference["reference"]["requirements"]), "state": "DEVELOPMENT_UNREVIEWED"},
        "new_framework_model_calls": 0, "new_native_solver_experiments": 0,
        "implemented": ["original-source anchored development reference validation",
                        "reference-first, identity/version/evidence-bound terminal aggregation",
                        "read-only leaf cost acquisition, raw usage replay, shared-cost deduplication and explicit unknowns"],
        "not_completed": ["independent MSC native physical measurement implementations and calibrated complete criteria",
                          "independent evaluator private process/view wiring and labels/outcomes export",
                          "internal per-provider model request messages, tool schema and request IDs",
                          "new-version E00 controlled native workflow and repair/permission matrix",
                          "formal trial manifests, reference approval, sample size and resource limits"],
        "next": "complete independent raw MSC obligations and private evaluator access controls, then bounded new-version E00",
        "note": "unit controls and historical replay are not new physical trials or scientific acceptance"}
    immutable_json(Path(output).absolute(), result)
    return {"stage": result["stage"], "tests": suite["summary"], "cost_replays": len(costs), "e00_passed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    inspect = commands.add_parser("inventory")
    inspect.add_argument("--bundle", required=True)
    inspect.add_argument("--output", required=True)
    replay = commands.add_parser("replay")
    replay.add_argument("--contract", required=True)
    replay.add_argument("--scene", required=True)
    replay.add_argument("--output", required=True)
    replay.add_argument("--campaign-id", required=True)
    replay.add_argument("--trial-id", required=True)
    report = commands.add_parser("report")
    for name in ("bundle", "junit", "code-lock", "output"):
        report.add_argument("--" + name, required=True)
    report.add_argument("--replay", action="append", default=[])
    cost = commands.add_parser("cost-replay")
    for name in ("root", "contract", "campaign-id", "trial-id", "output"):
        cost.add_argument("--" + name, required=True)
    reference = commands.add_parser("msc-reference-draft")
    for name in ("bundle", "output"):
        reference.add_argument("--" + name, required=True)
    evaluation = commands.add_parser("evaluation-report")
    for name in ("junit", "code-lock", "reference", "output"):
        evaluation.add_argument("--" + name, required=True)
    evaluation.add_argument("--cost-replay", action="append", required=True)
    args = parser.parse_args()
    if args.command == "inventory":
        result = inventory(args.bundle, args.output)
    elif args.command == "replay":
        views, source = replay_scene(args.scene, args.contract, args.campaign_id, args.trial_id)
        result = views.write(args.output, source)
        result = {"formal_ready": result["formal_ready"], "evidence_level": result["evidence_level"],
                  "rows": {k: v["rows"] for k, v in result["tables"].items() if v["rows"]},
                  "missing_cells": result["missing_cells"]}
    elif args.command == "report":
        result = report_batch(args.bundle, args.junit, args.code_lock, args.replay, args.output)
    elif args.command == "cost-replay":
        views, source, result = replay_costs(args.root, args.contract, args.campaign_id, args.trial_id)
        source["cost_summary"] = result  # bound by export_manifest source_manifest hash
        views.write(args.output, source)
        immutable_json(Path(args.output) / "cost_summary.json", result)
        result = {k: v for k, v in result.items() if k != "work_details"}
    elif args.command == "msc-reference-draft":
        result = msc_reference_draft(args.bundle, args.output)
    elif args.command == "evaluation-report":
        result = evaluation_report(args.junit, args.code_lock, args.cost_replay, args.reference, args.output)
    else:
        parser.error("choose a Stage A subcommand")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
