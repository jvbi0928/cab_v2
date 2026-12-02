def evaluation_markdown(summary, comparison_rows, ablation_rows, benchmark_rows):
    lines = [
        "# ClothBenchAgent Evaluation Report",
        "",
        "## Boundary",
        "",
        "This evaluation scores benchmark-construction quality only. It does not certify physical correctness, strict non-penetration, friction-law validity, or solver superiority.",
        "",
        "## Summary",
        "",
        "- Registered runs: {}".format(summary.get("registered_runs", "0")),
        "- Measured runs: {}".format(summary.get("measured_runs", "0")),
        "- Synthetic fixtures: {}".format(summary.get("synthetic_fixtures", "0")),
        "- Not-run rows: {}".format(summary.get("not_run_rows", "0")),
        "",
        "## Framework-Level Comparison",
        "",
    ]
    if comparison_rows:
        for row in comparison_rows:
            lines.append(
                "- `{method_id}`: measured={num_tasks_measured}, mean_overall={mean_overall_construction_score}, limitation={primary_limitation}".format(**row)
            )
    else:
        lines.append("- unavailable")
    lines.extend(["", "## Ablation Summary", ""])
    if ablation_rows:
        for row in ablation_rows:
            lines.append(
                "- `{ablation_id}` on `{base_eval_run_id}`: delta={score_delta}, degraded={primary_degraded_component}".format(**row)
            )
    else:
        lines.append("- unavailable")
    lines.extend(["", "## Claim and Scene Benchmark Summary", ""])
    if benchmark_rows:
        for row in benchmark_rows:
            lines.append(
                "- `{benchmark_name}`: cases={num_cases}, accuracy={accuracy}, detection_rate={detection_rate}".format(**row)
            )
    else:
        lines.append("- unavailable")
    lines.extend(
        [
            "",
            "## Evidence Basis Policy",
            "",
            "`measured_run`, `synthetic_fixture`, `manual_annotation`, `not_run`, and `unavailable` are kept separate. Synthetic fixtures may validate framework checks, but they are not real solver execution evidence.",
            "",
            "## No-Fabrication Policy",
            "",
            "Missing values remain `missing`, `unavailable`, or `not_run`. The report does not invent baseline success rates, human correction turns, or Agent execution logs.",
            "",
        ]
    )
    return "\n".join(lines)
