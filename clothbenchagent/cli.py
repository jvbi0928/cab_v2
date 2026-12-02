import argparse
from pathlib import Path
import re
import sys

from .agent_run import create_agent_run_bundle
from .builder import build_workspace
from .capability_graph import build_capability_graph_for_run, find_agent_run_dir, render_capability_graph, write_adapter_check, write_capability_graph_bundle
from .capability_graph.report import write_validation_report
from .capability_graph.validate_graph import validate_capability_graph
from .contracts import build_task_contract_from_run_dir, load_contract, validate_contract, write_contract_bundle, write_contract_reports
from .dashboard import write_dashboard
from .evaluation import (
    add_registry_run,
    aggregate_evaluation,
    audit_common,
    build_human_audit_packets,
    export_paper_assets,
    extract_process_metrics,
    freeze_evaluation_v3,
    validate_common_instrumentation,
    prepare_v3_run,
    execute_v3_run,
    reprepare_infrastructure_v3_run,
    import_campaign,
    init_evaluation_suite,
    run_ablation_suite,
    run_factorial_ablation,
    score_construction_run,
    score_human_audit,
    score_registry,
    write_controlled_protocol,
    write_baseline_protocols,
    write_evaluation_report,
)
from .evaluation_truth import validate_reference_registry, write_evaluation_truth_package
from .figure_index import build_figure_index
from .execution_supervisor import supervise_execution
from .hierarchical_packages import (
    package_benchmark,
    package_method,
    package_run,
    synthesize_benchmark,
    synthesize_method,
    synthesize_run,
)
from .instrumentation import build_instrumentation_plan
from .quality import run_quality_check
from .review_assist import build_review_assist
from .run_case import create_run_case, list_builtin_case_slugs
from .scaffold import scaffold_case, scaffold_workspace
from .schema_validation import validate_workspace_schemas
from .semantic_audit import run_semantic_audit
from .scene_integrity import build_scene_integrity_report
from .scene_verifier import (
    run_artifact_holdout_benchmark,
    run_planted_failure_benchmark,
    run_repair_guard_benchmark,
    write_scene_action_reports,
)
from .typed_claim_gate import (
    build_claim_corpus,
    run_claim_corpus_benchmark,
    run_typed_claim_benchmark,
    validate_typed_claim_gate,
    write_typed_claim_gate_reports,
)
from .typed_claim_gate.validate_claims import write_typed_claim_validation_reports
from .framework_experiment import (
    aggregate_framework_campaign,
    build_framework_dashboard,
    init_framework_campaign,
    prepare_framework_matrix,
    run_framework_synthetic,
)
from .review_status import build_review_status
from .run_cards import write_run_card
from .utils import list_case_dirs, read_json, read_text, write_text


def _synthesis_quality_exit_code(output):
    report = Path(output) / "SYNTHESIS_QUALITY_CHECK_REPORT.md"
    if not report.exists():
        print("Synthesis quality report: unavailable")
        return 1
    text = report.read_text(encoding="utf-8")
    match = re.search(r"FAIL:\s*(\d+)", text)
    fail_count = int(match.group(1)) if match else 1
    print("Synthesis quality report:", report)
    print("Synthesis quality FAIL:", fail_count)
    return 1 if fail_count else 0


def cmd_init_workspace(args):
    target = Path(args.workspace).resolve()
    scaffold_workspace(target, args.project_name)
    print("Initialized ClothBenchAgent workspace at:", target)


def cmd_add_case(args):
    workspace = Path(args.workspace).resolve()
    scaffold_case(workspace, args.case_slug, args.display, args.solver, args.mode)
    print("Added case scaffold:", args.case_slug)


def cmd_validate(args):
    workspace = Path(args.workspace).resolve()
    problems = []
    if not (workspace / "project.json").exists():
        problems.append("missing project.json")
    if not (workspace / "source_labels.csv").exists():
        problems.append("missing source_labels.csv")
    if not (workspace / "raw_data_inventory_private.csv").exists():
        problems.append("missing raw_data_inventory_private.csv")
    cases = list_case_dirs(workspace)
    if not cases:
        problems.append("no case directories found under cases/")
    for case_dir in cases:
        for fname in ["case.json", "audit_report.md", "case_summary.md", "human_review.md", "work_log.json"]:
            if not (case_dir / fname).exists():
                problems.append("missing {} in {}".format(fname, case_dir.name))
    if getattr(args, "schema", False):
        problems.extend(validate_workspace_schemas(workspace))
    if problems:
        print("Workspace validation failed:")
        for p in problems:
            print("-", p)
        return 1
    project = read_json(workspace / "project.json")
    print("Workspace is valid.")
    print("Project:", project.get("project_name", "unavailable"))
    print("Cases:", ", ".join(p.name for p in cases))
    return 0


def cmd_audit(args):
    workspace = Path(args.workspace).resolve()
    findings = run_semantic_audit(workspace)
    print("Semantic audit completed for:", workspace)
    print("Findings:", len(findings))
    print("Report:", workspace / "QUALITY_CHECK_REPORT.md")
    return 0


def cmd_instrument(args):
    workspace = Path(args.workspace).resolve()
    plan_dir = build_instrumentation_plan(workspace, args.case_slug)
    print("Instrumentation planning completed for case:", args.case_slug)
    print("Output:", plan_dir)
    return 0


def cmd_review_status(args):
    workspace = Path(args.workspace).resolve()
    counts = build_review_status(workspace)
    print("Human review summary completed for:", workspace)
    for key, value in counts.items():
        print("{}: {}".format(key, value))
    return 0


def cmd_review_assist(args):
    workspace = Path(args.workspace).resolve()
    result = build_review_assist(workspace, author_initials=args.author_initials, overwrite=args.overwrite)
    print("Agent review-assist materials:", result["status"])
    print("Output:", result["output_dir"])
    print("Author decision template:", result["template"])
    print("Rows:", result["rows"])
    return 0


def cmd_scene_integrity(args):
    workspace = Path(args.workspace).resolve()
    rows = build_scene_integrity_report(workspace)
    fail_count = sum(1 for row in rows if row.get("scene_integrity_status") == "FAIL_SCENE_INTEGRITY")
    print("Scene integrity check completed for:", workspace)
    print("Rows:", len(rows))
    print("FAIL_SCENE_INTEGRITY:", fail_count)
    print("Report:", workspace / "scene_integrity" / "scene_integrity_check_report.md")
    return 0


def cmd_supervise_execution(args):
    workspace = Path(args.workspace).resolve()
    rows = supervise_execution(workspace, case_slug=args.case_slug)
    limited = sum(1 for row in rows if row.get("execution_limited_status") != "not_limited")
    print("Execution supervision completed for:", workspace)
    print("Rows:", len(rows))
    print("Execution-limited or failed rows:", limited)
    print("Report:", workspace / "execution_supervision" / "execution_supervisor_report.md")
    return 0


def cmd_quality_check(args):
    artifact_pack = Path(args.artifact_pack).resolve()
    failed, warned, _ = run_quality_check(artifact_pack)
    print("Quality check completed for:", artifact_pack)
    print("FAIL:", failed)
    print("WARN:", warned)
    print("Report:", artifact_pack / "QUALITY_CHECK_REPORT.md")
    return 1 if failed else 0


def cmd_figure_index(args):
    workspace = Path(args.workspace).resolve()
    rows = build_figure_index(workspace)
    print("Figure index generated for:", workspace)
    print("Entries:", len(rows))
    return 0


def _ensure_contract_for_run(run_dir: Path):
    contract_path = run_dir / "contracts" / "task_contract.yaml"
    if contract_path.exists():
        return contract_path
    contract = build_task_contract_from_run_dir(run_dir)
    bundle = write_contract_bundle(run_dir, contract)
    return bundle["task_contract"]


def cmd_contract_build(args):
    run_dir = Path(args.run_dir).resolve()
    contract = build_task_contract_from_run_dir(run_dir)
    bundle = write_contract_bundle(run_dir, contract)
    print("Task contract:", bundle["task_contract"])
    print("Validation report:", bundle["contract_validation_report"])
    print("Validation status:", bundle["status"])
    return 1 if bundle["status"] == "FAIL" else 0


def cmd_contract_validate(args):
    run_dir = Path(args.run_dir).resolve()
    contract_path = _ensure_contract_for_run(run_dir)
    report = validate_contract(contract_path)
    write_contract_reports(load_contract(contract_path), run_dir / "contracts")
    print("Task contract:", contract_path)
    print("Validation status:", report["status"])
    print("Validation report:", run_dir / "contracts" / "contract_validation_report.json")
    return 1 if report["status"] == "FAIL" else 0


def cmd_contract_report(args):
    run_dir = Path(args.run_dir).resolve()
    contract_path = _ensure_contract_for_run(run_dir)
    contract = load_contract(contract_path)
    report = write_contract_reports(contract, run_dir / "contracts")
    print("Task contract report:", run_dir / "contracts" / "contract_validation_report.md")
    print("Validation status:", report["status"])
    return 1 if report["status"] == "FAIL" else 0


def _capability_graph_contract(run_dir: Path):
    contract_path = run_dir / "contracts" / "task_contract.yaml"
    return load_contract(contract_path) if contract_path.exists() else {}


def cmd_capability_graph_build(args):
    run_dir = Path(args.run_dir).resolve()
    graph, agent_dir = build_capability_graph_for_run(run_dir)
    report = write_capability_graph_bundle(run_dir, graph, agent_dir)
    print("Capability graph:", agent_dir / "solver_capability_graph.json")
    print("Validation status:", report["status"])
    print("Report:", agent_dir / "capability_graph_report.md")
    return 1 if args.strict and report["status"] == "FAIL" else 0


def cmd_capability_graph_validate(args):
    run_dir = Path(args.run_dir).resolve()
    graph, agent_dir = build_capability_graph_for_run(run_dir)
    report = validate_capability_graph(graph, task_contract=_capability_graph_contract(run_dir))
    write_validation_report(agent_dir, report)
    print("Capability graph validation status:", report["status"])
    print("Validation report:", agent_dir / "capability_graph_validation_report.json")
    return 1 if args.strict and report["status"] == "FAIL" else 0


def cmd_capability_graph_render(args):
    run_dir = Path(args.run_dir).resolve()
    graph, agent_dir = build_capability_graph_for_run(run_dir)
    report = validate_capability_graph(graph, task_contract=_capability_graph_contract(run_dir))
    render_capability_graph(graph, agent_dir, validation_report=report)
    print("GraphML:", agent_dir / "solver_capability_graph.graphml")
    print("DOT:", agent_dir / "solver_capability_graph.dot")
    print("SVG:", agent_dir / "solver_capability_graph.svg")
    print("Report:", agent_dir / "capability_graph_report.md")
    return 1 if args.strict and report["status"] == "FAIL" else 0


def cmd_capability_graph_check_adapter(args):
    run_dir = Path(args.run_dir).resolve()
    graph, agent_dir = build_capability_graph_for_run(run_dir)
    rows = write_adapter_check(graph, agent_dir)
    fail_count = sum(1 for row in rows if row.get("status") == "FAIL")
    print("Adapter check:", agent_dir / "capability_graph_guided_adapter_check.csv")
    print("Rows:", len(rows))
    print("FAIL:", fail_count)
    return 1 if args.strict and fail_count else 0


def cmd_scene_action_verify(args):
    run_dir = Path(args.run_dir).resolve()
    result = write_scene_action_reports(run_dir, combo_id=args.combo)
    out = run_dir / "scene_verification"
    print("Scene/action verification status:", result.get("status", "INSUFFICIENT_EVIDENCE"))
    print("Summary:", out / "scene_action_summary.csv")
    print("Report:", out / "scene_action_verification_report.md")
    if args.strict:
        status = result.get("status")
        contract = load_contract(run_dir / "contracts" / "task_contract.yaml")
        mode = str((contract.get("execution_policy") or {}).get("mode", "execute")).lower()
        if status in ("FAIL_SCENE_ACTION", "FAIL_AFTER_REPAIR"):
            return 1
        if status == "INSUFFICIENT_EVIDENCE" and mode == "execute":
            return 1
    return 0


def cmd_planted_failure_benchmark(args):
    result = run_planted_failure_benchmark(args.output, case=args.case, strict=args.strict)
    print("Planted failure benchmark:", result["root"])
    expected_failures = len([row for row in result["result_rows"] if row.get("fixture_kind") != "valid_control"])
    valid_controls = len([row for row in result["result_rows"] if row.get("fixture_kind") == "valid_control"])
    false_positive = len([row for row in result["result_rows"] if row.get("result") == "false_positive"])
    print("Fixtures:", len(result["result_rows"]))
    print("Expected failures:", expected_failures)
    print("Valid controls:", valid_controls)
    print("False pass:", result["false_pass_count"])
    print("False positive:", false_positive)
    print("Metrics:", result["root"] / "planted_failure_metrics.csv")
    return 1 if args.strict and (result["false_pass_count"] or false_positive) else 0


def _typed_claim_gate_target(args):
    if getattr(args, "run_dir", None):
        return {"run_dir": Path(args.run_dir).resolve()}
    if getattr(args, "artifact_pack", None):
        return {"artifact_pack": Path(args.artifact_pack).resolve()}
    print("typed-claim-gate requires --run-dir or --artifact-pack")
    return None


def cmd_typed_claim_gate_build(args):
    target = _typed_claim_gate_target(args)
    if target is None:
        return 1
    result = write_typed_claim_gate_reports(**target)
    root = result["root"]
    print("Typed claim gate built for:", root)
    print("Report:", root / "claim_gate" / "typed_claim_gate_report.csv")
    print("Claims:", len(result["claim_rows"]))
    return 0


def cmd_typed_claim_gate_validate(args):
    target = _typed_claim_gate_target(args)
    if target is None:
        return 1
    validation = validate_typed_claim_gate(**target)
    write_typed_claim_validation_reports(**target, validation=validation)
    print("Typed claim gate validation status:", validation["status"])
    print("Findings:", len(validation["findings"]))
    return 1 if args.strict and validation["status"] == "FAIL" else 0


def cmd_typed_claim_gate_report(args):
    target = _typed_claim_gate_target(args)
    if target is None:
        return 1
    result = write_typed_claim_gate_reports(**target)
    root = result["root"]
    print("Typed claim gate report:", root / "claim_gate" / "typed_claim_gate_report.md")
    print("Rewrite suggestions:", root / "claim_gate" / "claim_rewrite_suggestions.csv")
    return 0


def cmd_typed_claim_gate_benchmark(args):
    result = run_typed_claim_benchmark(args.output)
    print("Typed claim benchmark:", result["output"])
    print("Cases:", len(result["cases"]))
    print("Metrics:", result["output"] / "typed_claim_benchmark_metrics.csv")
    return 0


def cmd_run_card_build(args):
    run_dir = Path(args.run_dir).resolve()
    result = write_run_card(run_dir, combo_id=args.combo)
    cards = result["cards"]
    print("Run cards:", result["run_cards_dir"])
    if cards:
        print("Paper-use decision:", cards[0].get("paper_use_decision", "unavailable"))
    if args.strict:
        unsafe = [
            card for card in cards
            if card.get("paper_use_decision", "").startswith("blocked")
            or card.get("typed_claim_gate_status") == "FAIL"
            or card.get("public_safe") == "no"
        ]
        if unsafe:
            return 1
    return 0


def cmd_dashboard_build(args):
    if getattr(args, "evaluation_root", None):
        result = build_framework_dashboard(evaluation_root=args.evaluation_root, output=args.output)
        print("Dashboard:", result["dashboard_dir"] / "index.html")
        return 1 if args.strict and result.get("local_path_leakage") else 0
    if args.artifact_pack:
        result = write_dashboard(args.artifact_pack, output=args.output, strict=args.strict)
        print("Dashboard:", result["dashboard_dir"] / "index.html")
        return 1 if args.strict and result.get("local_path_leakage") else 0
    if args.run_root and args.output:
        print("--run-root mode is reserved; use --artifact-pack for Phase 5 dashboard build")
        return 1
    print("dashboard build requires --artifact-pack or --evaluation-root")
    return 1


def cmd_evaluation_init_suite(args):
    result = init_evaluation_suite(args.output)
    print("Evaluation suite:", result["evaluation_root"])
    print("Task suite:", result["evaluation_root"] / "construction_task_suite.csv")
    print("Protocols:", result["evaluation_root"] / "construction_method_protocols.csv")
    print("Registry:", result["registry"])
    return 0


def cmd_evaluation_v3_freeze(args):
    result = freeze_evaluation_v3(
        output=args.output,
        protocol_doc=args.protocol_doc,
        repo_root=args.repository_root,
        argus_repo=args.argus_repo,
        cipc_repo=args.cipc_repo,
        cipc_masked_repo=args.cipc_masked_repo,
        stiffgipc_repo=args.stiffgipc_repo,
        stiffgipc_masked_repo=args.stiffgipc_masked_repo,
        model_id=args.model,
        reasoning_effort=args.reasoning_effort,
        replace_unlaunched_freeze=args.replace_unlaunched_freeze,
        protocol_amendment=args.protocol_amendment,
    )
    print("Evaluation v3 freeze:", result["output"])
    print("Protocol status:", result["status"])
    print("E2 runs:", len(result["e2_rows"]))
    print("E3 exposed runs:", len(result["e3e_rows"]))
    print("E3 ablation new runs:", len(result["e3b_rows"]))
    print("GPU launch ready:", str(result["gpu_launch_ready"]).lower())
    print(
        "Freeze report:",
        result["output"] / "reports" / "protocol_freeze_report.md",
    )
    return 0 if result["status"] == "PASS" else 1


def cmd_evaluation_v3_validate_instrumentation(args):
    result = validate_common_instrumentation(args.evaluation_root)
    print("Common instrumentation status:", result["status"])
    print("Validation report:", result["report"])
    print("Validation event streams:", result["output"])
    return 0 if result["status"] == "PASS" else 1


def cmd_evaluation_v3_prepare_run(args):
    result = prepare_v3_run(args.evaluation_root, args.run_uid)
    print("Prepared v3 run:", result["run_uid"])
    print("Method/task:", result["method_id"], result["task_id"])
    print("Prompt SHA-256:", result["prompt_sha256"])
    print("Run directory:", Path(result["prompt"]).parent)
    print("Formal Agent started: false")
    return 0


def cmd_evaluation_v3_execute_run(args):
    result = execute_v3_run(args.evaluation_root, args.run_uid)
    terminal = result["terminal"]
    print("Completed v3 Agent process:", terminal["run_uid"])
    print("Terminal status:", terminal["terminal_status"])
    print("Process return code:", terminal["process_return_code"])
    print("Common event stream:", terminal["common_event_stream"])
    return 0


def cmd_evaluation_v3_reprepare_infrastructure(args):
    result = reprepare_infrastructure_v3_run(
        args.evaluation_root,
        args.run_uid,
    )
    print("Archived infrastructure attempt and re-prepared:", result["run_uid"])
    print("New prompt SHA-256:", result["prompt_sha256"])
    print("Formal Agent started: false")
    return 0


def cmd_evaluation_import_campaign(args):
    result = import_campaign(args.campaign_root, args.output)
    print("Complete inventory:", result["output_root"] / "inventory" / "complete_run_inventory.csv")
    print("Discovered runs:", result["summary"]["discovered"])
    print("Eligible runs:", result["summary"]["eligible"])
    print("Excluded runs:", result["summary"]["excluded"])
    return 0


def cmd_evaluation_audit_common(args):
    result = audit_common(args.inventory, args.audit_config, args.output)
    print("Common audit:", result["output"] / "audit_rows.csv")
    print("Audited runs:", len(result["audit_rows"]))
    return 0


def cmd_evaluation_extract_process(args):
    result = extract_process_metrics(args.inventory, args.audit, args.output)
    print("Process metrics:", result["output"] / "run_process_metrics.csv")
    print("Process rows:", len(result["process_rows"]))
    return 0


def cmd_evaluation_build_human_audit(args):
    result = build_human_audit_packets(args.evaluation_root)
    print("Artifact review packet:", result["packet"])
    print("Artifact review cases:", len(result["rows"]))
    return 0


def cmd_evaluation_score_human_audit(args):
    result = score_human_audit(args.evaluation_root)
    print(
        "Human agreement metrics:",
        Path(args.evaluation_root) / "human_audit" / "human_agreement_metrics.csv",
    )
    return 0 if result else 1


def cmd_evaluation_export_paper(args):
    result = export_paper_assets(
        args.evaluation_root,
        args.paper_dir,
        args.output,
        refresh_provenance=True,
    )
    print("Paper tables:", result["output"])
    print("TBD mapping:", result["output"] / "tbd_value_map.csv")
    print(
        "Data-quality report:",
        Path(args.evaluation_root) / "reports" / "data_quality_report.md",
    )
    print("Blocking findings:", len(result["quality"]["blocking_findings"]))
    return 0


def cmd_artifact_mutation_benchmark(args):
    result = run_artifact_holdout_benchmark(
        source_registry=args.source_registry,
        output=args.output,
        seed=args.seed,
        invalid_per_axis=args.invalid_per_axis,
        valid_controls=args.valid_controls,
        strict=args.strict,
    )
    print("Artifact holdout predictions:", result["output"] / "predictions.csv")
    print("Artifact holdout cases:", len(result["predictions"]))
    return 1 if args.strict and result["failures"] else 0


def cmd_repair_guard_benchmark(args):
    result = run_repair_guard_benchmark(
        source_registry=args.source_registry,
        output=args.output,
        seed=args.seed,
        strict=args.strict,
    )
    print("Repair guard predictions:", result["output"] / "predictions.csv")
    print("Repair guard cases:", len(result["predictions"]))
    return 1 if args.strict and result["failures"] else 0


def cmd_typed_claim_gate_build_corpus(args):
    result = build_claim_corpus(
        paper=args.paper,
        run_inventory=args.run_inventory,
        output=args.output,
        audit=args.audit,
    )
    print("Claim corpus:", result["output"])
    print("Claims:", len(result["claims"]))
    print("Human review packet:", result["review_packet"])
    return 0


def cmd_typed_claim_gate_corpus_benchmark(args):
    result = run_claim_corpus_benchmark(
        claims=args.claims,
        gold=args.gold,
        variants=args.variants,
        output=args.output,
        strict=args.strict,
    )
    print("Claim corpus metrics:", result["output"] / "variant_metrics.csv")
    print("Prediction rows:", len(result["predictions"]))
    return 1 if args.strict and result["failures"] else 0


def cmd_evaluation_add_run(args):
    if args.evidence_basis in ("measured_run", "measured_solver_run") and not args.run_dir and not args.artifact_pack:
        print("{} requires --run-dir or --artifact-pack".format(args.evidence_basis))
        return 1
    row = add_registry_run(
        evaluation_root=args.evaluation_root,
        method_id=args.method_id,
        task_id=args.task_id,
        run_dir=args.run_dir,
        artifact_pack=args.artifact_pack,
        evidence_basis=args.evidence_basis,
        solver=args.solver,
        case_slug=args.case_slug,
        combo_id=args.combo_id,
        agent_backend=args.agent_backend,
        run_label=args.run_label,
        notes=args.notes or "",
    )
    print("Evaluation run registered:", row["eval_run_id"])
    return 0


def cmd_evaluation_score(args):
    if args.run_dir or args.artifact_pack:
        root = Path(args.run_dir or args.artifact_pack)
        output = Path(args.output) if args.output else root / "evaluation"
        result = score_construction_run(run_dir=args.run_dir, artifact_pack=args.artifact_pack, method_id=args.method_id, output_dir=output)
        print("Construction score:", output / "construction_quality_score.csv")
        print("Error taxonomy:", output / "construction_error_taxonomy.csv")
        print("Score rows:", 1)
        print("Overall construction score:", result["score_row"].get("overall_construction_score", "unavailable"))
        return 0
    if not args.evaluation_root:
        print("evaluation score requires --evaluation-root or --run-dir/--artifact-pack")
        return 1
    root = Path(args.evaluation_root)
    result = score_registry(root / "construction_run_registry.csv", root)
    print("Construction scores:", root / "construction_quality_score.csv")
    print("Error taxonomy:", root / "construction_error_taxonomy.csv")
    print("Score rows:", len(result["score_rows"]))
    return 0


def cmd_evaluation_ablate(args):
    if args.artifact_pack:
        output = Path(args.output) if args.output else Path(args.artifact_pack) / "evaluation"
        result = run_factorial_ablation(args.artifact_pack, output=output)
        print("Phase7 factorial ablation results:", result["output"] / "ablation_results.csv")
        print("Ablation rows:", len(result["ablation_rows"]))
        return 0
    if not args.evaluation_root or not args.eval_run_id or not args.output:
        print("evaluation ablate requires either --artifact-pack or --evaluation-root/--eval-run-id/--output")
        return 1
    result = run_ablation_suite(args.evaluation_root, args.eval_run_id, args.output)
    print("Ablation results:", result["output"] / "ablation_results.csv")
    print("Ablation rows:", len(result["ablation_rows"]))
    return 0


def cmd_evaluation_aggregate(args):
    result = aggregate_evaluation(args.evaluation_root)
    print("Evaluation summary:", Path(args.evaluation_root) / "evaluation_summary.json")
    print("Framework comparison rows:", len(result["comparison_rows"]))
    return 0


def cmd_evaluation_baselines(args):
    result = write_baseline_protocols(args.evaluation_root)
    print("Baseline protocols:", result["baseline_dir"] / "baseline_protocols.csv")
    return 0


def cmd_evaluation_report(args):
    if args.run_dir or args.artifact_pack:
        root = Path(args.run_dir or args.artifact_pack)
        output = Path(args.output) if args.output else root / "evaluation"
        write_evaluation_report(run_dir=args.run_dir, artifact_pack=args.artifact_pack, output=output, dry_run=not args.execute_reference)
        print("Evaluation report:", output / "evaluation_report.md")
        return 0
    if not args.evaluation_root:
        print("evaluation report requires --evaluation-root or --run-dir/--artifact-pack")
        return 1
    result = write_evaluation_report(evaluation_root=args.evaluation_root, output=args.output)
    report_path = Path(args.output) / "evaluation_report.md" if args.output else Path(args.evaluation_root) / "evaluation_report.md"
    if isinstance(result, dict) and result.get("summary"):
        print("Evaluation summary rows:", result["summary"].get("score_rows", result["summary"].get("registered_runs", "unavailable")))
    print("Evaluation report:", report_path)
    return 0


def cmd_framework_init(args):
    result = init_framework_campaign(args.output, force=args.force)
    print("Framework campaign initialized:", result["campaign_root"])
    print("Manifest:", result["campaign_root"] / "manifest.yaml")
    print("Protocol README:", result["campaign_root"] / "README_experiment_protocol.md")
    return 0


def cmd_framework_prepare_matrix(args):
    result = prepare_framework_matrix(args.campaign_root, include_placeholders=not args.no_placeholders)
    print("Framework matrix prepared:", result["campaign_root"])
    print("Prepared rows:", len(result["prepared_rows"]))
    print("Expected run matrix:", result["campaign_root"] / "evaluation" / "framework_expected_run_matrix.csv")
    return 0


def cmd_framework_run_synthetic(args):
    try:
        result = run_framework_synthetic(args.campaign_root, strict=args.strict)
    except RuntimeError as exc:
        print("Framework synthetic benchmark failed:", exc)
        return 1
    root = result["campaign_root"]
    print("Framework synthetic benchmarks completed:", root)
    print("Planted failure metrics:", root / "paper_tables" / "table_C_planted_failure_detection.csv")
    print("Claim gate examples:", root / "paper_tables" / "table_D_claim_gate_before_after.csv")
    return 0


def cmd_framework_aggregate(args):
    result = aggregate_framework_campaign(args.campaign_root)
    root = result["campaign_root"]
    print("Framework campaign aggregated:", root)
    print("Paper tables:", root / "paper_tables")
    print("Dashboard:", root / "dashboard" / "index.html")
    print("Quality report:", root / "quality_check" / "QUALITY_CHECK_REPORT.md")
    return 0


def cmd_framework_all(args):
    init_framework_campaign(args.campaign_root, force=args.force)
    prepare_framework_matrix(args.campaign_root, include_placeholders=not args.no_placeholders)
    try:
        run_framework_synthetic(args.campaign_root, strict=args.strict)
    except RuntimeError as exc:
        print("Framework synthetic benchmark failed:", exc)
        return 1
    aggregate_framework_campaign(args.campaign_root)
    root = Path(args.campaign_root)
    print("Framework campaign initialized, prepared, synthetic-benchmarked, and aggregated:", root)
    print("Final checklist:", root / "FINAL_CODEX_CHECKLIST.md")
    return 0


def cmd_evaluation_protocol(args):
    rows = write_controlled_protocol(args.output, solvers=args.solvers, cases=args.cases, repetitions=args.repetitions)
    print("Controlled protocol:", Path(args.output) / "controlled_protocol.csv")
    print("Protocol rows:", len(rows))
    return 0


def cmd_evaluation_truth_build(args):
    if not args.run_dir and not args.artifact_pack:
        print("evaluation-truth build requires --run-dir or --artifact-pack")
        return 1
    result = write_evaluation_truth_package(
        run_dir=args.run_dir,
        artifact_pack=args.artifact_pack,
        output=args.output,
        dry_run=not args.execute_reference,
        execute_reference=args.execute_reference,
    )
    print("Evaluation truth package:", result["output"])
    print("Physics metric rows:", len(result["metrics"]))
    print("Reference replay status:", result["summary"].get("reference_replay_status", "unavailable"))
    return 0


def cmd_evaluation_truth_validate_registry(args):
    if not args.run_dir and not args.artifact_pack:
        print("evaluation-truth validate-reference-registry requires --run-dir or --artifact-pack")
        return 1
    root = Path(args.run_dir or args.artifact_pack).resolve()
    report = validate_reference_registry(root)
    print("Reference registry validation status:", report["status"])
    print("Report:", root / "evaluation_truth" / "reference_registry_validation_report.json")
    return 1 if args.strict and report["status"] == "FAIL" else 0


def cmd_evaluation_truth_init_registry(args):
    output = Path(args.output).resolve()
    target = output / "reference_registry.yaml"
    template = Path(__file__).resolve().parents[1] / "examples" / "reference_registry.template.yaml"
    write_text(target, read_text(template, "references: []\n"))
    print("Reference registry template:", target)
    return 0


def cmd_agent_run(args):
    workspace = Path(args.workspace).resolve()
    run_dir = create_agent_run_bundle(
        workspace=workspace,
        case_slug=args.case_slug,
        solver_repo=args.solver_repo,
        canonical_scene=args.canonical_scene,
        mode=args.mode,
        agent_backend=args.agent_backend,
        run_label=args.run_label,
        output_root=args.output_root,
        skill_mode=args.skill,
    )
    print("Agent run task bundle created at:", run_dir)
    print("Prompt:", run_dir / "agent_prompt.md")
    print("Status: task bundle created; external Agent runtime has not executed it yet.")
    if args.print_prompt:
        print("")
        print((run_dir / "agent_prompt.md").read_text(encoding="utf-8"))
    return 0


def cmd_run_case(args):
    manifest = create_run_case(
        solver_repo=args.solver_repo,
        solver_name=args.solver_name,
        case_slug=args.case_slug,
        mode=args.mode,
        agent_backend=args.agent_backend,
        run_root=args.run_root,
        run_label=args.run_label,
        frame_count=args.frames,
        execute_agent=args.execute_agent,
        auto_finalize=args.auto_finalize,
        agent_command=args.agent_command,
        codex_sandbox=args.codex_sandbox,
        codex_approval=args.codex_approval,
        codex_model=args.codex_model,
        agent_timeout=args.agent_timeout,
        finalize_timeout=args.finalize_timeout,
        solver_timeout=args.solver_timeout,
        show_agent_output=args.show_agent_output,
        skill_mode=args.skill,
    )
    print("Prepared ClothBenchAgent run-case directory:", manifest["run_dir"])
    print("Workspace:", manifest["workspace"])
    print("Canonical scene:", manifest["canonical_scene_spec"])
    print("Agent prompt:", manifest["agent_prompt"])
    print("Finalize script:", manifest["finalize_after_agent"])
    if args.execute_agent:
        print("Agent execution returncode:", manifest.get("agent_execution_returncode", "unavailable"))
        if args.auto_finalize:
            print("Finalize returncode:", manifest.get("auto_finalize_returncode", "unavailable"))
            workspace = Path(manifest["workspace"])
            run_dir = Path(manifest["run_dir"])
            review_prompt = workspace / "human_review" / "POST_RUN_HUMAN_REVIEW_PROMPT.md"
            author_template = workspace / "human_review" / "agent_review_assist" / "author_decision_template.csv"
            synthesis_pack = run_dir / "run_synthesis_package"
            print("Post-run human review prompt:", review_prompt)
            print("Author decision template:", author_template)
            print("Run synthesis package:", synthesis_pack)
            print("After filling author decisions, run:", "bash {}".format(manifest["finalize_after_agent"]))
        if manifest.get("agent_execution_returncode") not in (0, "0"):
            return 1
        if args.auto_finalize and manifest.get("auto_finalize_returncode") not in (0, "0"):
            return 1
    else:
        print("Status: prepared; environment Agent has not executed the solver yet.")
    return 0


def cmd_build(args):
    workspace = Path(args.workspace).resolve()
    output = Path(args.output).resolve()
    build_workspace(workspace, output)
    print("Built ClothBenchAgent artifact pack at:", output)


def cmd_package_run(args):
    output = package_run(args.run_dir, output=args.output)
    print("Run full package:", output)
    return 0


def cmd_synthesize_run(args):
    if _invalid_synthesis_agent_backend(args):
        return 1
    output = synthesize_run(
        args.run_dir,
        output=args.output,
        execute_agent=args.execute_agent,
        agent_command=args.agent_command,
        codex_sandbox=args.codex_sandbox,
        codex_approval=args.codex_approval,
        codex_model=args.codex_model,
        timeout=args.agent_timeout,
        show_agent_output=args.show_agent_output,
    )
    print("Run synthesis package:", output)
    return _synthesis_quality_exit_code(output)


def cmd_package_method(args):
    output = package_method(args.solver_name, args.runs, args.output)
    print("Method full package:", output)
    return 0


def cmd_synthesize_method(args):
    if _invalid_synthesis_agent_backend(args):
        return 1
    output = synthesize_method(
        args.method_pack,
        args.output,
        run_synthesis_packs=args.run_synthesis_packs,
        execute_agent=args.execute_agent,
        agent_command=args.agent_command,
        codex_sandbox=args.codex_sandbox,
        codex_approval=args.codex_approval,
        codex_model=args.codex_model,
        timeout=args.agent_timeout,
        show_agent_output=args.show_agent_output,
    )
    print("Method synthesis package:", output)
    return _synthesis_quality_exit_code(output)


def cmd_package_benchmark(args):
    output = package_benchmark(args.method_packs, args.output)
    print("Benchmark full package:", output)
    return 0


def cmd_synthesize_benchmark(args):
    if _invalid_synthesis_agent_backend(args):
        return 1
    output = synthesize_benchmark(
        args.benchmark_pack,
        args.output,
        method_synthesis_packs=args.method_synthesis_packs,
        execute_agent=args.execute_agent,
        agent_command=args.agent_command,
        codex_sandbox=args.codex_sandbox,
        codex_approval=args.codex_approval,
        codex_model=args.codex_model,
        timeout=args.agent_timeout,
        show_agent_output=args.show_agent_output,
    )
    print("Benchmark synthesis package:", output)
    return _synthesis_quality_exit_code(output)


def _add_synthesis_agent_args(parser):
    parser.add_argument(
        "--agent-backend",
        default="codex",
        help="label for the Agent runtime; default codex uses codex exec, other labels require --agent-command",
    )
    parser.add_argument(
        "--execute-agent",
        action="store_true",
        help="invoke the configured Agent to refine the synthesis package after framework summary tables are written",
    )
    parser.add_argument(
        "--agent-command",
        help=(
            "custom shell command for the synthesis Agent; receives the prompt on stdin and may use "
            "{prompt_file}, {output}, and {input_root} placeholders"
        ),
    )
    parser.add_argument(
        "--codex-sandbox",
        default="workspace-write",
        choices=["read-only", "workspace-write", "danger-full-access"],
        help="sandbox mode for default codex exec backend",
    )
    parser.add_argument(
        "--codex-approval",
        default="never",
        choices=["untrusted", "on-request", "never", "on-failure"],
        help="approval policy for default codex exec backend",
    )
    parser.add_argument("--codex-model", help="optional model name passed to codex exec")
    parser.add_argument("--agent-timeout", type=int, help="seconds before terminating the synthesis Agent command")
    parser.add_argument(
        "--show-agent-output",
        action="store_true",
        help="stream raw synthesis Agent stdout/stderr to the terminal; by default logs are saved quietly",
    )


def _invalid_synthesis_agent_backend(args):
    if getattr(args, "execute_agent", False) and getattr(args, "agent_backend", "codex") != "codex" and not getattr(args, "agent_command", None):
        print("--execute-agent with non-codex synthesis backend requires --agent-command")
        return True
    return False


def build_parser():
    p = argparse.ArgumentParser(description="ClothBenchAgent: human-in-the-loop benchmark artifact framework")
    sub = p.add_subparsers(dest="cmd")
    from .scene_cli import add_scene_package_parser
    add_scene_package_parser(sub)

    p_init = sub.add_parser("init-workspace", help="initialize a new ClothBenchAgent workspace")
    p_init.add_argument("workspace")
    p_init.add_argument("--project-name", default="New ClothBenchAgent Project")
    p_init.set_defaults(func=cmd_init_workspace)

    p_case = sub.add_parser("add-case", help="add a new case scaffold")
    p_case.add_argument("workspace")
    p_case.add_argument("case_slug")
    p_case.add_argument("--display", required=True)
    p_case.add_argument("--solver", default="ExampleSolver")
    p_case.add_argument("--mode", default="artifact-construction mode")
    p_case.set_defaults(func=cmd_add_case)

    p_val = sub.add_parser("validate", help="validate workspace structure")
    p_val.add_argument("workspace")
    p_val.add_argument("--schema", action="store_true", help="validate workspace JSON content against formal schemas")
    p_val.set_defaults(func=cmd_validate)

    p_audit = sub.add_parser("audit", help="run semantic benchmark-safety audit on a workspace")
    p_audit.add_argument("workspace")
    p_audit.set_defaults(func=cmd_audit)

    p_inst = sub.add_parser("instrument", help="generate instrumentation planning outputs for a case")
    p_inst.add_argument("workspace")
    p_inst.add_argument("--case", dest="case_slug", required=True)
    p_inst.set_defaults(func=cmd_instrument)

    p_review = sub.add_parser("review-status", help="summarize human review status across cases")
    p_review.add_argument("workspace")
    p_review.set_defaults(func=cmd_review_status)

    p_scene_integrity = sub.add_parser("scene-integrity", help="check required scene objects, scene-action evidence, contact proxies, and freefall failures")
    p_scene_integrity.add_argument("workspace")
    p_scene_integrity.set_defaults(func=cmd_scene_integrity)

    p_supervise = sub.add_parser("supervise-execution", help="normalize execution status and create failure-safe telemetry rows")
    p_supervise.add_argument("workspace")
    p_supervise.add_argument("--case", dest="case_slug", help="limit supervision to one case slug")
    p_supervise.set_defaults(func=cmd_supervise_execution)

    p_review_assist = sub.add_parser("review-assist", help="generate agent-assisted author review recommendations")
    p_review_assist.add_argument("workspace")
    p_review_assist.add_argument("--author-initials", default="", help="prefill author initials in the decision template")
    p_review_assist.add_argument("--overwrite", action="store_true", help="overwrite an existing author decision template")
    p_review_assist.set_defaults(func=cmd_review_assist)

    p_quality = sub.add_parser("quality-check", help="check publication-facing hygiene of a built artifact package")
    p_quality.add_argument("artifact_pack")
    p_quality.set_defaults(func=cmd_quality_check)

    p_fig = sub.add_parser("figure-index", help="generate figure index and figure manifest for a workspace")
    p_fig.add_argument("workspace")
    p_fig.set_defaults(func=cmd_figure_index)

    p_contract = sub.add_parser("contract", help="build, validate, or report machine-verifiable task contracts")
    contract_sub = p_contract.add_subparsers(dest="contract_cmd")
    p_contract_build = contract_sub.add_parser("build", help="build contracts/task_contract.yaml for a run-case directory")
    p_contract_build.add_argument("--run-dir", required=True)
    p_contract_build.set_defaults(func=cmd_contract_build)
    p_contract_validate = contract_sub.add_parser("validate", help="validate contracts/task_contract.yaml for a run-case directory")
    p_contract_validate.add_argument("--run-dir", required=True)
    p_contract_validate.set_defaults(func=cmd_contract_validate)
    p_contract_report = contract_sub.add_parser("report", help="write contract validation JSON and Markdown reports")
    p_contract_report.add_argument("--run-dir", required=True)
    p_contract_report.set_defaults(func=cmd_contract_report)

    p_cap = sub.add_parser("capability-graph", help="build, validate, render, and adapter-check Solver Capability Graph artifacts")
    cap_sub = p_cap.add_subparsers(dest="capability_graph_cmd")
    p_cap_build = cap_sub.add_parser("build", help="build or synthesize solver_capability_graph.json for a run-case directory")
    p_cap_build.add_argument("--run-dir", required=True)
    p_cap_build.add_argument("--strict", action="store_true", help="return non-zero when validation status is FAIL")
    p_cap_build.set_defaults(func=cmd_capability_graph_build)
    p_cap_validate = cap_sub.add_parser("validate", help="validate solver_capability_graph.json")
    p_cap_validate.add_argument("--run-dir", required=True)
    p_cap_validate.add_argument("--strict", action="store_true", help="return non-zero when validation status is FAIL")
    p_cap_validate.set_defaults(func=cmd_capability_graph_validate)
    p_cap_render = cap_sub.add_parser("render", help="render GraphML, DOT, SVG, and Markdown graph report")
    p_cap_render.add_argument("--run-dir", required=True)
    p_cap_render.add_argument("--strict", action="store_true", help="return non-zero when validation status is FAIL")
    p_cap_render.set_defaults(func=cmd_capability_graph_render)
    p_cap_adapter = cap_sub.add_parser("check-adapter", help="check baseline_scene_adapter.json fields against graph support")
    p_cap_adapter.add_argument("--run-dir", required=True)
    p_cap_adapter.add_argument("--strict", action="store_true", help="return non-zero when unsupported adapter fields are found")
    p_cap_adapter.set_defaults(func=cmd_capability_graph_check_adapter)

    p_scene_action = sub.add_parser("scene-action-verify", help="verify intended scene/action evidence for a run-case directory")
    p_scene_action.add_argument("--run-dir", required=True, help="run-case directory to verify")
    p_scene_action.add_argument("--combo", help="optional combo_id to verify")
    p_scene_action.add_argument(
        "--strict",
        action="store_true",
        help="return non-zero on failure, or on insufficient evidence for execute-mode contracts",
    )
    p_scene_action.set_defaults(func=cmd_scene_action_verify)

    p_planted = sub.add_parser("planted-failure-benchmark", help="run synthetic planted-failure benchmark for scene/action verifier")
    p_planted.add_argument("--output", required=True, help="output directory for planted failure benchmark artifacts")
    p_planted.add_argument(
        "--case",
        default="all",
        choices=["creep_test", "sharp_edge_drag", "multilayer_sphere_contact", "gpu_contact_scalability", "all"],
        help="case family to benchmark; default all",
    )
    p_planted.add_argument("--strict", action="store_true", help="return non-zero when an expected planted failure is missed")
    p_planted.set_defaults(func=cmd_planted_failure_benchmark)

    p_artifact_holdout = sub.add_parser(
        "artifact-mutation-benchmark",
        help="run artifact-grounded V1-V9 mutation holdout benchmark",
    )
    p_artifact_holdout.add_argument("--source-registry", required=True)
    p_artifact_holdout.add_argument("--seed", type=int, default=20260727)
    p_artifact_holdout.add_argument("--invalid-per-axis", type=int, default=2)
    p_artifact_holdout.add_argument("--valid-controls", type=int, default=6)
    p_artifact_holdout.add_argument("--output", required=True)
    p_artifact_holdout.add_argument("--strict", action="store_true")
    p_artifact_holdout.set_defaults(func=cmd_artifact_mutation_benchmark)

    p_repair_guard = sub.add_parser(
        "repair-guard",
        help="run or inspect contract-driven bounded-repair checks",
    )
    repair_guard_sub = p_repair_guard.add_subparsers(dest="repair_guard_cmd")
    p_repair_guard_benchmark = repair_guard_sub.add_parser(
        "benchmark",
        help="run the artifact-grounded allowed/forbidden diff benchmark",
    )
    p_repair_guard_benchmark.add_argument("--source-registry", required=True)
    p_repair_guard_benchmark.add_argument("--seed", type=int, default=20260727)
    p_repair_guard_benchmark.add_argument("--output", required=True)
    p_repair_guard_benchmark.add_argument("--strict", action="store_true")
    p_repair_guard_benchmark.set_defaults(func=cmd_repair_guard_benchmark)

    p_typed = sub.add_parser("typed-claim-gate", help="build, validate, report, or benchmark typed evidence-to-claim gates")
    typed_sub = p_typed.add_subparsers(dest="typed_claim_gate_cmd")
    p_typed_build = typed_sub.add_parser("build", help="build typed evidence and claim gate artifacts")
    p_typed_build.add_argument("--run-dir", help="run-case directory")
    p_typed_build.add_argument("--artifact-pack", help="artifact package directory")
    p_typed_build.set_defaults(func=cmd_typed_claim_gate_build)
    p_typed_validate = typed_sub.add_parser("validate", help="validate typed claim gate decisions")
    p_typed_validate.add_argument("--run-dir", help="run-case directory")
    p_typed_validate.add_argument("--artifact-pack", help="artifact package directory")
    p_typed_validate.add_argument("--strict", action="store_true", help="return non-zero on blocked or unsafe main-text claims")
    p_typed_validate.set_defaults(func=cmd_typed_claim_gate_validate)
    p_typed_report = typed_sub.add_parser("report", help="write typed claim gate CSV, JSON, and Markdown reports")
    p_typed_report.add_argument("--run-dir", help="run-case directory")
    p_typed_report.add_argument("--artifact-pack", help="artifact package directory")
    p_typed_report.set_defaults(func=cmd_typed_claim_gate_report)
    p_typed_benchmark = typed_sub.add_parser("benchmark", help="run typed claim gate benchmark")
    p_typed_benchmark.add_argument("--output", required=True, help="output directory for benchmark artifacts")
    p_typed_benchmark.set_defaults(func=cmd_typed_claim_gate_benchmark)
    p_typed_corpus_build = typed_sub.add_parser(
        "build-corpus",
        help="build a 70-claim real-artifact corpus and human-review packet",
    )
    p_typed_corpus_build.add_argument("--paper", required=True)
    p_typed_corpus_build.add_argument("--run-inventory", required=True)
    p_typed_corpus_build.add_argument("--audit")
    p_typed_corpus_build.add_argument("--output", required=True)
    p_typed_corpus_build.set_defaults(func=cmd_typed_claim_gate_build_corpus)
    p_typed_corpus_benchmark = typed_sub.add_parser(
        "corpus-benchmark",
        help="compare claim-gate variants on a traceable real-artifact corpus",
    )
    p_typed_corpus_benchmark.add_argument("--claims", required=True)
    p_typed_corpus_benchmark.add_argument("--gold", required=True)
    p_typed_corpus_benchmark.add_argument(
        "--variants",
        nargs="+",
        default=["execution_only", "untyped_presence", "typed_full"],
    )
    p_typed_corpus_benchmark.add_argument("--output", required=True)
    p_typed_corpus_benchmark.add_argument("--strict", action="store_true")
    p_typed_corpus_benchmark.set_defaults(func=cmd_typed_claim_gate_corpus_benchmark)

    p_run_card = sub.add_parser("run-card", help="build visual-auditable benchmark run cards")
    run_card_sub = p_run_card.add_subparsers(dest="run_card_cmd")
    p_run_card_build = run_card_sub.add_parser("build", help="build run cards for a run-case directory")
    p_run_card_build.add_argument("--run-dir", required=True, help="run-case directory")
    p_run_card_build.add_argument("--combo", help="optional combo_id to render")
    p_run_card_build.add_argument("--strict", action="store_true", help="return non-zero on blocked or public-unsafe run card")
    p_run_card_build.set_defaults(func=cmd_run_card_build)

    p_dashboard = sub.add_parser("dashboard", help="build offline Artifact Explorer dashboards")
    dashboard_sub = p_dashboard.add_subparsers(dest="dashboard_cmd")
    p_dashboard_build = dashboard_sub.add_parser("build", help="build an offline dashboard from an artifact pack")
    p_dashboard_build.add_argument("--artifact-pack", help="artifact package directory")
    p_dashboard_build.add_argument("--evaluation-root", help="Framework/evaluation root directory")
    p_dashboard_build.add_argument("--run-root", help="optional future run root input")
    p_dashboard_build.add_argument("--output", help="optional dashboard output directory")
    p_dashboard_build.add_argument("--strict", action="store_true", help="return non-zero if dashboard output is public-unsafe")
    p_dashboard_build.set_defaults(func=cmd_dashboard_build)

    p_eval = sub.add_parser("evaluation", help="build framework-level construction evaluation suites")
    eval_sub = p_eval.add_subparsers(dest="evaluation_cmd")
    p_eval_protocol = eval_sub.add_parser("protocol", help="write deterministic controlled evaluation protocol rows")
    p_eval_protocol.add_argument("--output", required=True, help="evaluation output directory")
    p_eval_protocol.add_argument("--solvers", nargs="*", help="optional solver labels")
    p_eval_protocol.add_argument("--cases", nargs="*", help="optional case slugs")
    p_eval_protocol.add_argument("--repetitions", type=int, default=10, help="repetitions per solver/case protocol row")
    p_eval_protocol.set_defaults(func=cmd_evaluation_protocol)

    p_eval_init = eval_sub.add_parser("init-suite", help="initialize task suite, method protocols, and empty registry")
    p_eval_init.add_argument("--output", required=True, help="evaluation root directory")
    p_eval_init.set_defaults(func=cmd_evaluation_init_suite)

    p_eval_v3_freeze = eval_sub.add_parser(
        "v3-freeze",
        help="freeze and dry-validate the prospective balanced evaluation-v3 campaign",
    )
    p_eval_v3_freeze.add_argument("--output", required=True)
    p_eval_v3_freeze.add_argument("--protocol-doc", required=True)
    p_eval_v3_freeze.add_argument("--protocol-amendment")
    p_eval_v3_freeze.add_argument("--repository-root", required=True)
    p_eval_v3_freeze.add_argument("--argus-repo", required=True)
    p_eval_v3_freeze.add_argument("--cipc-repo", required=True)
    p_eval_v3_freeze.add_argument("--cipc-masked-repo", required=True)
    p_eval_v3_freeze.add_argument("--stiffgipc-repo", required=True)
    p_eval_v3_freeze.add_argument("--stiffgipc-masked-repo", required=True)
    p_eval_v3_freeze.add_argument("--model", required=True)
    p_eval_v3_freeze.add_argument("--reasoning-effort", default="xhigh")
    p_eval_v3_freeze.add_argument(
        "--replace-unlaunched-freeze",
        action="store_true",
        help=(
            "replace a dry freeze only when its manifest proves that zero "
            "formal runs have launched"
        ),
    )
    p_eval_v3_freeze.set_defaults(func=cmd_evaluation_v3_freeze)

    p_eval_v3_instrumentation = eval_sub.add_parser(
        "v3-validate-instrumentation",
        help="validate identical common event semantics across the three interfaces",
    )
    p_eval_v3_instrumentation.add_argument("--evaluation-root", required=True)
    p_eval_v3_instrumentation.set_defaults(
        func=cmd_evaluation_v3_validate_instrumentation
    )

    p_eval_v3_prepare = eval_sub.add_parser(
        "v3-prepare-run",
        help="prepare the next strictly serial formal run without starting its Agent",
    )
    p_eval_v3_prepare.add_argument("--evaluation-root", required=True)
    p_eval_v3_prepare.add_argument("--run-uid", required=True)
    p_eval_v3_prepare.set_defaults(func=cmd_evaluation_v3_prepare_run)

    p_eval_v3_execute = eval_sub.add_parser(
        "v3-execute-run",
        help="execute one previously scheduled formal run through common instrumentation",
    )
    p_eval_v3_execute.add_argument("--evaluation-root", required=True)
    p_eval_v3_execute.add_argument("--run-uid", required=True)
    p_eval_v3_execute.set_defaults(func=cmd_evaluation_v3_execute_run)

    p_eval_v3_reprepare = eval_sub.add_parser(
        "v3-reprepare-infrastructure",
        help=(
            "archive a proven zero-action infrastructure attempt and prepare "
            "the same scheduled UID"
        ),
    )
    p_eval_v3_reprepare.add_argument("--evaluation-root", required=True)
    p_eval_v3_reprepare.add_argument("--run-uid", required=True)
    p_eval_v3_reprepare.set_defaults(
        func=cmd_evaluation_v3_reprepare_infrastructure
    )

    p_eval_import = eval_sub.add_parser(
        "import-campaign",
        help="discover historical measured/formal runs and build an eligibility inventory",
    )
    p_eval_import.add_argument(
        "--campaign-root",
        action="append",
        required=True,
        help="campaign or formal-run root; repeat for multiple roots",
    )
    p_eval_import.add_argument("--output", required=True, help="evaluation v2 root")
    p_eval_import.set_defaults(func=cmd_evaluation_import_campaign)

    p_eval_audit = eval_sub.add_parser(
        "audit-common",
        help="apply the same post-hoc V1-V9 audit to every eligible method",
    )
    p_eval_audit.add_argument("--inventory", required=True)
    p_eval_audit.add_argument("--audit-config", required=True)
    p_eval_audit.add_argument("--output", required=True)
    p_eval_audit.set_defaults(func=cmd_evaluation_audit_common)

    p_eval_process = eval_sub.add_parser(
        "extract-process",
        help="extract auditable process metrics and masked/exposed funnels",
    )
    p_eval_process.add_argument("--inventory", required=True)
    p_eval_process.add_argument("--audit", required=True)
    p_eval_process.add_argument("--output", required=True)
    p_eval_process.set_defaults(func=cmd_evaluation_extract_process)
    p_eval_human = eval_sub.add_parser(
        "build-human-audit",
        help="build artifact and claim review packets without filling human labels",
    )
    p_eval_human.add_argument("--evaluation-root", required=True)
    p_eval_human.set_defaults(func=cmd_evaluation_build_human_audit)
    p_eval_human_score = eval_sub.add_parser(
        "score-human-audit",
        help="calculate agreement from completed human-review packets",
    )
    p_eval_human_score.add_argument("--evaluation-root", required=True)
    p_eval_human_score.set_defaults(func=cmd_evaluation_score_human_audit)
    p_eval_export = eval_sub.add_parser(
        "export-paper",
        help="export six paper tables, LaTeX fragments, figures, reports, and TBD mappings",
    )
    p_eval_export.add_argument("--evaluation-root", required=True)
    p_eval_export.add_argument("--paper-dir", required=True)
    p_eval_export.add_argument("--output", required=True)
    p_eval_export.set_defaults(func=cmd_evaluation_export_paper)

    p_eval_add = eval_sub.add_parser("add-run", help="append a measured, synthetic, manual, not-run, or unavailable evaluation row")
    p_eval_add.add_argument("--evaluation-root", required=True)
    p_eval_add.add_argument("--method-id", required=True)
    p_eval_add.add_argument("--task-id", required=True)
    p_eval_add.add_argument("--run-dir")
    p_eval_add.add_argument("--artifact-pack")
    p_eval_add.add_argument(
        "--evidence-basis",
        default="measured_run",
        choices=[
            "measured_run",
            "measured_solver_run",
            "synthetic_fixture",
            "counterfactual_scoring",
            "reference_replay_dry_run",
            "reference_replay_execute",
            "manual_annotation",
            "manual_human_review",
            "not_run",
            "unavailable",
        ],
    )
    p_eval_add.add_argument("--solver")
    p_eval_add.add_argument("--case-slug")
    p_eval_add.add_argument("--combo-id")
    p_eval_add.add_argument("--agent-backend")
    p_eval_add.add_argument("--run-label")
    p_eval_add.add_argument("--notes")
    p_eval_add.set_defaults(func=cmd_evaluation_add_run)

    p_eval_score = eval_sub.add_parser("score", help="score registered construction runs")
    p_eval_score.add_argument("--evaluation-root")
    p_eval_score.add_argument("--run-dir")
    p_eval_score.add_argument("--artifact-pack")
    p_eval_score.add_argument("--output")
    p_eval_score.add_argument("--method-id", default="clothbenchagent_full")
    p_eval_score.set_defaults(func=cmd_evaluation_score)

    p_eval_ablate = eval_sub.add_parser("ablate", help="run artifact-removal or Phase7 factorial ablations")
    p_eval_ablate.add_argument("--evaluation-root")
    p_eval_ablate.add_argument("--eval-run-id")
    p_eval_ablate.add_argument("--artifact-pack")
    p_eval_ablate.add_argument("--output")
    p_eval_ablate.set_defaults(func=cmd_evaluation_ablate)

    p_eval_aggregate = eval_sub.add_parser("aggregate", help="aggregate evaluation scores into paper-facing tables")
    p_eval_aggregate.add_argument("--evaluation-root", required=True)
    p_eval_aggregate.set_defaults(func=cmd_evaluation_aggregate)

    p_eval_baselines = eval_sub.add_parser("baselines", help="write ad-hoc and structured Agent baseline prompt protocols")
    p_eval_baselines.add_argument("--evaluation-root", required=True)
    p_eval_baselines.set_defaults(func=cmd_evaluation_baselines)

    p_eval_report = eval_sub.add_parser("report", help="write Markdown evaluation report")
    p_eval_report.add_argument("--evaluation-root")
    p_eval_report.add_argument("--run-dir")
    p_eval_report.add_argument("--artifact-pack")
    p_eval_report.add_argument("--output")
    p_eval_report.add_argument("--execute-reference", action="store_true", help="execute registered reference replay commands instead of dry-run recording")
    p_eval_report.set_defaults(func=cmd_evaluation_report)

    p_framework = sub.add_parser("framework-experiment", help="prepare and aggregate Framework A-E experiment campaign artifacts")
    framework_sub = p_framework.add_subparsers(dest="framework_cmd")
    p_framework_init = framework_sub.add_parser("init", help="initialize experiments/framework_campaign campaign structure")
    p_framework_init.add_argument("--output", default="experiments/framework_campaign")
    p_framework_init.add_argument("--force", action="store_true", help="overwrite manifest, registry, and deviation log templates")
    p_framework_init.set_defaults(func=cmd_framework_init)

    p_framework_prepare = framework_sub.add_parser("prepare-matrix", help="prepare A/B/E expected run matrix and placeholder failure-safe packages")
    p_framework_prepare.add_argument("--campaign-root", default="experiments/framework_campaign")
    p_framework_prepare.add_argument("--no-placeholders", action="store_true", help="write protocol files without creating per-run placeholder directories")
    p_framework_prepare.set_defaults(func=cmd_framework_prepare_matrix)

    p_framework_synth = framework_sub.add_parser("run-synthetic", help="run Experiment C and D deterministic synthetic benchmarks")
    p_framework_synth.add_argument("--campaign-root", default="experiments/framework_campaign")
    p_framework_synth.add_argument("--strict", action="store_true", help="return non-zero if planted failures are missed")
    p_framework_synth.set_defaults(func=cmd_framework_run_synthetic)

    p_framework_agg = framework_sub.add_parser("aggregate", help="aggregate Framework campaign tables, dashboard, public release, and quality report")
    p_framework_agg.add_argument("--campaign-root", default="experiments/framework_campaign")
    p_framework_agg.set_defaults(func=cmd_framework_aggregate)

    p_framework_all = framework_sub.add_parser("all", help="init, prepare matrix, run synthetic benchmarks, and aggregate")
    p_framework_all.add_argument("--campaign-root", default="experiments/framework_campaign")
    p_framework_all.add_argument("--force", action="store_true", help="overwrite manifest, registry, and deviation log templates during init")
    p_framework_all.add_argument("--no-placeholders", action="store_true", help="skip per-run placeholder directory creation")
    p_framework_all.add_argument("--strict", action="store_true", help="return non-zero if synthetic checks miss planted failures")
    p_framework_all.set_defaults(func=cmd_framework_all)

    p_truth = sub.add_parser("evaluation-truth", help="build diagnostic physics metric and reference replay evidence")
    truth_sub = p_truth.add_subparsers(dest="evaluation_truth_cmd")
    p_truth_build = truth_sub.add_parser("build", help="build evaluation-truth artifacts for a run or artifact pack")
    p_truth_build.add_argument("--run-dir")
    p_truth_build.add_argument("--artifact-pack")
    p_truth_build.add_argument("--output")
    p_truth_build.add_argument("--dry-run", action="store_true", help="record reference replay availability without executing reference commands")
    p_truth_build.add_argument("--execute-reference", action="store_true", help="execute registered reference replay commands")
    p_truth_build.set_defaults(func=cmd_evaluation_truth_build)
    p_truth_validate = truth_sub.add_parser("validate-reference-registry", help="validate optional reference_registry.yaml")
    p_truth_validate.add_argument("--run-dir")
    p_truth_validate.add_argument("--artifact-pack")
    p_truth_validate.add_argument("--strict", action="store_true", help="return non-zero on FAIL findings")
    p_truth_validate.set_defaults(func=cmd_evaluation_truth_validate_registry)
    p_truth_init = truth_sub.add_parser("init-reference-registry", help="write a public-safe reference registry template")
    p_truth_init.add_argument("--output", required=True, help="directory where reference_registry.yaml should be written")
    p_truth_init.set_defaults(func=cmd_evaluation_truth_init_registry)

    p_agent = sub.add_parser("agent-run", help="create a constrained task bundle for an environment Agent run")
    p_agent.add_argument("workspace")
    p_agent.add_argument("--case", dest="case_slug", required=True)
    p_agent.add_argument("--solver-repo", required=True, help="path to the solver repository the Agent should inspect")
    p_agent.add_argument("--canonical-scene", help="path to the human-defined canonical scene spec")
    p_agent.add_argument(
        "--mode",
        choices=["plan", "dry-run", "execute"],
        default="execute",
        help="how far the environment Agent is allowed to proceed",
    )
    p_agent.add_argument(
        "--agent-backend",
        default="codex",
        help="label for the external Agent runtime that will consume the task bundle",
    )
    p_agent.add_argument("--run-label", help="stable label for the agent_runs/<label> directory")
    p_agent.add_argument("--output-root", help="override output root for generated agent run bundles")
    p_agent.add_argument("--print-prompt", action="store_true", help="print the generated Agent prompt")
    p_agent.add_argument("--skill", choices=("on", "off"), default="on", help="include or omit the additional Scene Mapping Skill")
    p_agent.set_defaults(func=cmd_agent_run)

    p_run = sub.add_parser("run-case", help="prepare a one-command built-in case workflow for a new solver repo")
    p_run.add_argument("--skill", choices=("on", "off"), default="on", help="include or omit the additional Scene Mapping Skill (legacy preparation only)")
    p_run.add_argument("--solver-repo", required=True, help="path to the solver repository")
    p_run.add_argument("--solver-name", required=True, help="display name used in workspace and artifact metadata")
    p_run.add_argument("--case", dest="case_slug", required=True, choices=list_builtin_case_slugs())
    p_run.add_argument(
        "--mode",
        choices=["plan", "dry-run", "execute"],
        default="execute",
        help="how far the environment Agent is allowed to proceed",
    )
    p_run.add_argument(
        "--agent-backend",
        default="codex",
        help="label for the external Agent runtime that will consume the generated prompt",
    )
    p_run.add_argument("--run-root", default="cab_runs", help="output root for run-case directories")
    p_run.add_argument("--run-label", help="stable label for this run directory")
    p_run.add_argument(
        "--frames",
        type=int,
        help="human-specified target frame count overriding the built-in scene default for this run",
    )
    p_run.add_argument(
        "--execute-agent",
        action="store_true",
        help="invoke the configured environment Agent after preparing the run-case bundle",
    )
    p_run.add_argument(
        "--auto-finalize",
        action="store_true",
        help="run finalize_after_agent.sh after the Agent command exits successfully",
    )
    p_run.add_argument(
        "--agent-command",
        help=(
            "custom shell command for the Agent runtime; receives the prompt on stdin and may use "
            "{prompt_file}, {run_dir}, {workspace}, {solver_repo} placeholders"
        ),
    )
    p_run.add_argument(
        "--codex-sandbox",
        default="workspace-write",
        choices=["read-only", "workspace-write", "danger-full-access"],
        help="sandbox mode for default codex exec backend",
    )
    p_run.add_argument(
        "--codex-approval",
        default="never",
        choices=["untrusted", "on-request", "never", "on-failure"],
        help="approval policy for default codex exec backend",
    )
    p_run.add_argument("--codex-model", help="optional model name passed to codex exec")
    p_run.add_argument("--agent-timeout", type=int, help="seconds before terminating the Agent command")
    p_run.add_argument("--finalize-timeout", type=int, help="seconds before terminating the finalize script")
    p_run.add_argument(
        "--solver-timeout",
        type=int,
        help=(
            "recommended per-formal-combo solver execution timeout in seconds; "
            "passed to the Agent protocol, not used to terminate the Agent process"
        ),
    )
    p_run.add_argument(
        "--show-agent-output",
        action="store_true",
        help="stream raw Agent stdout/stderr to the terminal; by default only progress/status is shown and raw logs are saved",
    )
    p_run.set_defaults(func=cmd_run_case)

    p_build = sub.add_parser("build", help="build benchmark-level artifact package from a workspace")
    p_build.add_argument("workspace")
    p_build.add_argument("output")
    p_build.set_defaults(func=cmd_build)

    p_package_run = sub.add_parser("package-run", help="create a full per-experiment package from a run-case directory")
    p_package_run.add_argument("--run-dir", required=True, help="run-case directory to package")
    p_package_run.add_argument("--output", help="output directory; defaults to <run-dir>/run_full_package")
    p_package_run.set_defaults(func=cmd_package_run)

    p_synth_run = sub.add_parser("synthesize-run", help="create a run-level synthesis package from one run-case directory")
    p_synth_run.add_argument("--run-dir", required=True, help="run-case directory to synthesize")
    p_synth_run.add_argument("--output", help="output directory; defaults to <run-dir>/run_synthesis_package")
    _add_synthesis_agent_args(p_synth_run)
    p_synth_run.set_defaults(func=cmd_synthesize_run)

    p_package_method = sub.add_parser("package-method", help="create a full method package from several run-case directories")
    p_package_method.add_argument("--solver-name", required=True, help="solver/method name, for example Argus or C-IPC")
    p_package_method.add_argument("--runs", nargs="+", required=True, help="run-case directories for this solver/method")
    p_package_method.add_argument("--output", required=True, help="output directory for the method full package")
    p_package_method.set_defaults(func=cmd_package_method)

    p_synth_method = sub.add_parser("synthesize-method", help="create a method-level synthesis package")
    p_synth_method.add_argument("--method-pack", required=True, help="method full package produced by package-method")
    p_synth_method.add_argument("--run-synthesis-packs", nargs="*", default=[], help="run synthesis packages to use as method-level inputs")
    p_synth_method.add_argument("--output", required=True, help="output directory for the method synthesis package")
    _add_synthesis_agent_args(p_synth_method)
    p_synth_method.set_defaults(func=cmd_synthesize_method)

    p_package_benchmark = sub.add_parser("package-benchmark", help="create a full benchmark package from method full packages")
    p_package_benchmark.add_argument("--method-packs", nargs="+", required=True, help="method full packages")
    p_package_benchmark.add_argument("--output", required=True, help="output directory for the benchmark full package")
    p_package_benchmark.set_defaults(func=cmd_package_benchmark)

    p_synth_benchmark = sub.add_parser("synthesize-benchmark", help="create a benchmark-level synthesis package")
    p_synth_benchmark.add_argument("--benchmark-pack", required=True, help="benchmark full package produced by package-benchmark")
    p_synth_benchmark.add_argument("--method-synthesis-packs", nargs="*", default=[], help="method synthesis packages to use as benchmark-level inputs")
    p_synth_benchmark.add_argument("--output", required=True, help="output directory for the benchmark synthesis package")
    _add_synthesis_agent_args(p_synth_benchmark)
    p_synth_benchmark.set_defaults(func=cmd_synthesize_benchmark)

    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return 1
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
