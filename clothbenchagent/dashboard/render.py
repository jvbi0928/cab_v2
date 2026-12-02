import html


def _esc(value):
    return html.escape(str(value or "unavailable"))


def _status_class(value):
    text = str(value or "").lower()
    if "fail" in text or "blocked" in text:
        return "status-fail"
    if "pending" in text or "requires" in text:
        return "status-pending"
    if "missing" in text or "unavailable" in text:
        return "status-missing"
    if "warn" in text:
        return "status-warn"
    return "status-pass"


def _table(headers, rows):
    head = "".join("<th>{}</th>".format(_esc(h)) for h in headers)
    body = []
    for row in rows:
        cells = []
        for h in headers:
            val = row.get(h, "")
            cells.append("<td class=\"{}\">{}</td>".format(_status_class(val), _esc(val)))
        body.append("<tr>{}</tr>".format("".join(cells)))
    return "<table><thead><tr>{}</tr></thead><tbody>{}</tbody></table>".format(head, "".join(body))


def dashboard_html(data):
    summary = data["summary"]
    matrix = data["solver_case_matrix"]
    risks = data["claim_risk_summary"]
    coverage = data["evidence_coverage_matrix"]
    paper = data["paper_use_decision_matrix"]
    physics = data.get("physics_metric_matrix", [])
    reference = data.get("reference_replay_matrix", [])
    ablations = data.get("ablation_summary_matrix", [])
    framework = data.get("framework_comparison_matrix", [])
    run_links = []
    for row in matrix:
        link = row.get("run_card_link", "unavailable")
        label = "{} / {} / {}".format(row.get("solver"), row.get("case_slug"), row.get("combo_id"))
        if link and link != "unavailable":
            run_links.append("<li><a href=\"../{}\">{}</a></li>".format(_esc(link), _esc(label)))
        else:
            run_links.append("<li>{} (run card unavailable)</li>".format(_esc(label)))
    return """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>ClothBenchAgent Artifact Explorer Dashboard</title>
<style>
body {{ font-family: Arial, sans-serif; margin: 24px; color: #1f2933; background: #f7fafc; }}
h1, h2 {{ color: #102a43; }}
.cards {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }}
.card {{ background: white; border: 1px solid #d9e2ec; padding: 12px; }}
table {{ border-collapse: collapse; width: 100%; background: white; margin: 12px 0 24px; }}
th, td {{ border: 1px solid #d9e2ec; padding: 6px; text-align: left; font-size: 13px; }}
th {{ background: #eef2f7; }}
.status-pass {{ background: #e6fffa; }}
.status-warn {{ background: #fffbea; }}
.status-fail, .status-blocked {{ background: #fff5f5; }}
.status-missing {{ background: #edf2f7; }}
.status-pending {{ background: #fefcbf; }}
footer {{ margin-top: 32px; color: #52616b; }}
</style>
</head>
<body>
<h1>ClothBenchAgent Artifact Explorer Dashboard</h1>
<p><strong>Artifact package:</strong> {pack}</p>
<p><strong>Boundary:</strong> This dashboard exposes benchmark-construction evidence and claim boundaries for human inspection. It does not certify physical correctness, strict non-penetration, exact friction validity, or solver superiority.</p>

<h2>Overall Status Cards</h2>
<section class="cards">
<div class="card status-pass">Total runs/cards<br><strong>{total}</strong></div>
<div class="card status-pass">Completed<br><strong>{completed}</strong></div>
<div class="card status-warn">Timeout/manual setup/failure<br><strong>{limited}</strong></div>
<div class="card status-fail">Scene/action failures<br><strong>{scene_fail}</strong></div>
<div class="card status-pending">Pending human review<br><strong>{pending}</strong></div>
<div class="card status-blocked">Blocked main claims<br><strong>{blocked}</strong></div>
</section>

<h2>Evaluation Truth Summary</h2>
<section class="cards">
<div class="card status-pass">Physics metrics measured<br><strong>{physics_measured}</strong></div>
<div class="card status-missing">Physics metrics unavailable<br><strong>{physics_unavailable}</strong></div>
<div class="card status-pass">Reference replay available<br><strong>{reference_available}</strong></div>
<div class="card status-pass">Reference replay executed<br><strong>{reference_executed}</strong></div>
<div class="card status-pass">Trajectory comparisons performed<br><strong>{comparison_compared}</strong></div>
<div class="card status-warn">Counterfactual ablation rows<br><strong>{counterfactual_rows}</strong></div>
</section>
<p><strong>Physics Metric Coverage:</strong> Physics metrics are diagnostic proxies. Reference replay availability does not imply physical correctness. Counterfactual ablations do not constitute controlled user studies or solver-performance comparisons.</p>

<h2>Solver x Case Matrix</h2>
{matrix}

<h2>Claim Risk Summary</h2>
{risks}

<h2>Evidence Coverage Table</h2>
{coverage}

<h2>Paper-Use Decision Matrix</h2>
{paper}

<h2>Evaluation Truth: Physics Metric Matrix</h2>
{physics}

<h2>Reference Replay Status</h2>
{reference}

<h2>Evaluation: Ablation Summary Matrix</h2>
{ablations}

<h2>Ablation Boundary</h2>
<p>Counterfactual ablation rows are construction-quality scoring rows unless measured_reexecution is explicitly yes. They are not measured physical re-executions.</p>

<h2>Evaluation: Framework Comparison Matrix</h2>
{framework}

<h2>Run Card Links</h2>
<ul>{links}</ul>

<h2>Limitations Panel</h2>
<p>Missing evidence and pending author-decision rows are shown as status-missing or status-pending. Visual evidence is not fabricated.</p>

<footer>Generated by ClothBenchAgent. Static offline HTML. No external dependencies. No physical correctness certification.</footer>
</body>
</html>
""".format(
        pack=_esc(summary.get("artifact_pack")),
        total=_esc(summary.get("total_runs")),
        completed=_esc(summary.get("completed")),
        limited=_esc(summary.get("limited_or_failed")),
        scene_fail=_esc(summary.get("scene_action_failures")),
        pending=_esc(summary.get("pending_human_review")),
        blocked=_esc(summary.get("blocked_main_claims")),
        physics_measured=_esc(summary.get("physics_metrics_measured_count")),
        physics_unavailable=_esc(summary.get("physics_metrics_unavailable_count")),
        reference_available=_esc(summary.get("reference_replay_available_count")),
        reference_executed=_esc(summary.get("reference_replay_executed_count")),
        comparison_compared=_esc(summary.get("trajectory_comparison_compared_count")),
        counterfactual_rows=_esc(summary.get("counterfactual_ablation_rows")),
        matrix=_table([
            "solver",
            "case_slug",
            "combo_id",
            "contract_status",
            "capability_graph_status",
            "scene_action_status",
            "execution_status",
            "telemetry_status",
            "typed_claim_gate_status",
            "human_review_status",
            "paper_use_decision",
        ], matrix),
        risks=_table(["risk_type", "count", "affected_claim_ids", "affected_cases", "recommended_action"], risks),
        coverage=_table([
            "solver",
            "case_slug",
            "combo_id",
            "contract_present",
            "capability_graph_present",
            "scene_action_present",
            "execution_present",
            "telemetry_present",
            "typed_claim_gate_present",
            "human_review_present",
            "public_release_present",
            "evidence_completeness_score",
        ], coverage),
        paper=_table(["solver", "case_slug", "combo_id", "paper_use_decision", "reason", "recommended_action"], paper),
        physics=_table(["solver", "case_slug", "combo_id", "metric_name", "metric_status", "metric_value", "evidence_artifact"], physics),
        reference=_table(["reference_id", "solver", "case_slug", "combo_id", "availability_status", "execution_status", "reference_execution_attempted", "reference_command_enabled", "reference_trajectory_available", "comparison_eligible", "trajectory_artifact"], reference),
        ablations=_table(["ablation_id", "ablation_mode", "measured_reexecution", "counterfactual_only", "contract_enabled", "capability_graph_enabled", "scene_verifier_enabled", "typed_claim_gate_enabled", "overall_construction_score", "primary_failure_mode"], ablations),
        framework=_table(["method_id", "num_tasks_measured", "mean_artifact_completeness_score", "mean_claim_safety_score", "mean_overall_construction_score", "primary_limitation", "evidence_basis_summary"], framework),
        links="\n".join(run_links),
    )
