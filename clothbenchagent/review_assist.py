from collections import defaultdict
from datetime import date
from pathlib import Path

from .utils import ensure_dir, list_case_dirs, read_csv, read_json, read_text, write_csv, write_json, write_text


REVIEW_ASSIST_FIELDS = [
    "case_name",
    "solver",
    "review_item",
    "combo_id",
    "evidence_artifact",
    "agent_recommendation",
    "recommended_final_status",
    "evidence_summary",
    "allowed_claim",
    "blocked_claim",
    "human_confirmation_required",
    "author_decision",
    "final_status",
    "paper_use_level",
    "author_notes",
    "author_initials",
    "date",
]


def _case_agent_run_dir(workspace, slug):
    preferred = workspace / "agent_runs" / ("agent_" + slug)
    if preferred.exists():
        return preferred
    root = workspace / "agent_runs"
    if not root.exists():
        return None
    candidates = sorted(root.glob("*/run_manifest.json"))
    for manifest in candidates:
        try:
            data = read_json(manifest)
        except Exception:
            continue
        if data.get("case_slug") == slug:
            return manifest.parent
    return candidates[0].parent if candidates else None


def _target_frame_count(case_meta):
    run_case = case_meta.get("canonical_scene_spec", {}).get("run_case_execution", {})
    value = run_case.get("effective_frame_count", case_meta.get("default_frame_count", "unavailable"))
    try:
        return int(value)
    except Exception:
        return None


def _int_or_none(value):
    try:
        return int(float(value))
    except Exception:
        return None


def _combo_target_frame_count(case_meta, combo_id, fallback_target):
    scene_meta = case_meta.get("canonical_scene_spec", {})
    if not isinstance(scene_meta, dict):
        scene_meta = {}
    run_case = scene_meta.get("run_case_execution", {})
    if run_case.get("frame_count_source") == "human_cli_parameter":
        return fallback_target
    combo = str(combo_id or "")
    for item in case_meta.get("experiment_plan", []):
        plan_combo = str(item.get("combo_id", ""))
        if not plan_combo:
            continue
        if combo == plan_combo or combo.startswith(plan_combo + "_"):
            for field in ("target_steps", "frame_count", "frames"):
                target = _int_or_none(item.get(field))
                if target is not None:
                    return target
    return fallback_target


def _first_existing(*paths):
    for path in paths:
        if path and Path(path).exists():
            return Path(path)
    return None


def _rel(path, base):
    if path is None:
        return "unavailable"
    try:
        return Path(path).relative_to(base).as_posix()
    except Exception:
        return Path(path).name


def _artifact_presence(agent_dir, workspace, filenames):
    if agent_dir is None:
        return False, "unavailable", "agent run directory unavailable"
    missing = []
    present = []
    for filename in filenames:
        path = agent_dir / filename
        if path.exists():
            present.append(_rel(path, workspace))
        else:
            missing.append(filename)
    if missing:
        return False, "; ".join(present) if present else _rel(agent_dir, workspace), "missing: " + "; ".join(missing)
    return True, "; ".join(present), "present: " + "; ".join(filenames)


def _repair_summary_status(agent_dir, workspace):
    if agent_dir is None:
        return "requires final author confirmation", "unavailable", "agent run directory unavailable"
    path = agent_dir / "scene_repair_summary.csv"
    rows = read_csv(path)
    if not rows:
        return "requires final author confirmation", _rel(path, workspace), "scene_repair_summary.csv unavailable or empty"
    statuses = [str(row.get("final_scene_action_status", "")).strip() for row in rows]
    physical_flags = [str(row.get("physical_logic_modified", "")).strip().lower() for row in rows]
    if any(flag and not flag.startswith("no") for flag in physical_flags):
        recommendation = "requires final author confirmation"
    elif any(status == "FAIL_AFTER_REPAIR" or status.startswith("FAIL") for status in statuses):
        recommendation = "not used in main text"
    else:
        recommendation = "accepted with wording revision"
    summary = "rows={}; final_scene_action_status={}; physical_logic_modified={}".format(
        len(rows),
        "|".join(statuses) if statuses else "unavailable",
        "|".join(physical_flags) if physical_flags else "unavailable",
    )
    return recommendation, _rel(path, workspace), summary


def _execution_limited_summary(agent_dir, workspace):
    if agent_dir is None:
        return None, []
    path = agent_dir / "execution_limited_summary.csv"
    rows = read_csv(path)
    return (path if rows else None), rows


def _execution_limited_recommendation(row):
    status = str(row.get("execution_limited_status", "")).strip().lower()
    formal_allowed = str(row.get("formal_execution_allowed", "")).strip().lower()
    final_status = str(row.get("recommended_final_status", "")).strip()
    if final_status in {
        "accepted",
        "accepted with wording revision",
        "not used in main text",
        "rejected",
        "requires final author confirmation",
    }:
        return final_status
    if status in {"", "unavailable", "not recorded"}:
        return "requires final author confirmation"
    if status in {"not_limited", "completed", "success"} and formal_allowed not in {"no", "false"}:
        return "accepted with wording revision"
    return "not used in main text"


def _telemetry_rows(agent_dir, slug):
    if agent_dir is None:
        return None, []
    path = _first_existing(agent_dir / ("normalized_telemetry_" + slug + ".csv"))
    if path is None:
        candidates = sorted(agent_dir.glob("normalized_telemetry*.csv"))
        path = candidates[0] if candidates else None
    return path, read_csv(path) if path else []


def _scene_integrity_rows(workspace, slug):
    path = workspace / "paper_tables" / "table_scene_integrity_check.csv"
    rows = [row for row in read_csv(path) if row.get("case_slug") == slug]
    return path if rows else None, rows


def _scene_integrity_by_combo(rows):
    return {row.get("combo_id", "case_level"): row for row in rows}


def _integrity_row_for_combo(by_combo, combo):
    if combo in by_combo:
        return by_combo[combo]
    for key, row in by_combo.items():
        if combo.startswith(key + "_") or key.startswith(combo + "_"):
            return row
    return None


def _physical_logic_status(agent_dir):
    if agent_dir is None:
        return "requires author verification", "execution_provenance.json unavailable"
    path = agent_dir / "execution_provenance.json"
    if not path.exists():
        return "requires author verification", "execution_provenance.json unavailable"
    try:
        data = read_json(path)
    except Exception:
        return "requires author verification", "execution_provenance.json unreadable"
    forbidden = data.get("forbidden_physical_modifications", {})
    if isinstance(forbidden, dict) and forbidden:
        values = [str(value).strip().lower() for value in forbidden.values()]
        if all(value in {"not modified", "no", "false"} for value in values):
            return "no", "forbidden physical modifications recorded as not modified"
    return (
        data.get("physical_logic_modified", "requires author verification"),
        data.get("physical_logic_modification_note", "not recorded"),
    )


def _is_no_physical_logic_modified(value):
    lowered = str(value).strip().lower()
    return lowered in ("no", "false") or lowered.startswith("no ")


def _combo_key(row):
    return (
        row.get("combo_run_id")
        or row.get("combo_id")
        or row.get("combo")
        or row.get("case_variant")
        or "case_level"
    )


def _field_values(rows, field):
    values = []
    for row in rows:
        value = row.get(field, "")
        if value not in ("", "unavailable", "not recorded"):
            values.append(value)
    return values


def _max_int(rows, field):
    values = []
    for row in rows:
        try:
            values.append(int(float(row.get(field, ""))))
        except Exception:
            pass
    return max(values) if values else None


def _min_int(rows, field):
    values = []
    for row in rows:
        try:
            values.append(int(float(row.get(field, ""))))
        except Exception:
            pass
    return min(values) if values else None


def _status_from_rows(rows, target_frames):
    statuses = set(_field_values(rows, "status_flag"))
    max_frame = _max_int(rows, "frame")
    lowered = {status.lower() for status in statuses}
    if any(token in status for status in lowered for token in ["timeout", "fail", "error", "skipped", "partial"]):
        return "not used in main text"
    if target_frames is not None and max_frame is not None and max_frame >= target_frames:
        return "accepted with wording revision"
    if max_frame is not None:
        return "not used in main text"
    return "requires final author confirmation"


def _paper_use_level_from_rows(rows, target_frames):
    if _status_from_rows(rows, target_frames) == "not used in main text":
        return "execution-limited evidence only"
    return "execution evidence only"


def _evidence_summary_for_combo(combo, rows, target_frames, physical_logic_modified):
    min_frame = _min_int(rows, "frame")
    max_frame = _max_int(rows, "frame")
    telemetry_fields = [key for key in rows[0].keys()] if rows else []
    status_values = sorted(set(_field_values(rows, "status_flag")))
    execution_limited = "yes" if _status_from_rows(rows, target_frames) == "not used in main text" else "no"
    return (
        "combo={combo}; rows={rows}; frame_range={frame_range}; target_frames={target}; "
        "status_values={statuses}; execution_limited={limited}; physical_logic_modified={physical}; telemetry_fields={fields}"
    ).format(
        combo=combo,
        rows=len(rows),
        frame_range="{}-{}".format(min_frame, max_frame) if min_frame is not None and max_frame is not None else "unavailable",
        target=target_frames if target_frames is not None else "unavailable",
        statuses="|".join(status_values) if status_values else "unavailable",
        limited=execution_limited,
        physical=physical_logic_modified,
        fields="|".join(telemetry_fields[:24]),
    )


def _recommendation_row(
    case_name,
    solver,
    review_item,
    combo_id,
    evidence_artifact,
    recommended_status,
    evidence_summary,
    author_initials,
    paper_use_level="execution evidence only",
):
    return {
        "case_name": case_name,
        "solver": solver,
        "review_item": review_item,
        "combo_id": combo_id,
        "evidence_artifact": evidence_artifact,
        "agent_recommendation": recommended_status,
        "recommended_final_status": recommended_status,
        "evidence_summary": evidence_summary,
        "allowed_claim": "agent orchestration, solver execution evidence, telemetry normalization, and artifact construction",
        "blocked_claim": "agent-certified physical correctness; strict physics claims; solver completion as physical correctness",
        "human_confirmation_required": "yes",
        "author_decision": "requires final author confirmation",
        "final_status": "requires final author confirmation",
        "paper_use_level": paper_use_level,
        "author_notes": "",
        "author_initials": author_initials or "",
        "date": date.today().isoformat(),
    }


def _case_rows(workspace, case_dir, author_initials):
    case_meta = read_json(case_dir / "case.json")
    slug = case_dir.name
    case_name = case_meta.get("case_name", slug)
    solver = case_meta.get("solver", "unavailable")
    default_target_frames = _target_frame_count(case_meta)
    agent_dir = _case_agent_run_dir(workspace, slug)
    telemetry_path, telemetry = _telemetry_rows(agent_dir, slug)
    integrity_path, integrity_rows = _scene_integrity_rows(workspace, slug)
    integrity_by_combo = _scene_integrity_by_combo(integrity_rows)
    execution_limited_path, execution_limited_rows = _execution_limited_summary(agent_dir, workspace)
    physical_logic_modified, physical_note = _physical_logic_status(agent_dir)
    evidence_artifact = str(agent_dir.relative_to(workspace)) if agent_dir else "unavailable"

    rows = []
    grouped = defaultdict(list)
    for row in telemetry:
        grouped[_combo_key(row)].append(row)

    discovery_ok, discovery_artifact, discovery_summary = _artifact_presence(
        agent_dir,
        workspace,
        [
            "reference_driver_discovery_report.md",
            "reference_scene_candidates.csv",
            "selected_reference_driver.md",
        ],
    )
    rows.append(
        _recommendation_row(
            case_name,
            solver,
            "native driver discovery",
            "case_level",
            discovery_artifact,
            "accepted with wording revision" if discovery_ok else "requires final author confirmation",
            discovery_summary + "; confirm scene adapter was based on native driver discovery or an explicit unavailable decision",
            author_initials,
            paper_use_level="construction evidence",
        )
    )

    code_ok, code_artifact, code_summary = _artifact_presence(
        agent_dir,
        workspace,
        [
            "solver_scene_capability_report.md",
            "solver_config_field_inventory.csv",
            "runner_parameter_inventory.csv",
            "scene_loader_capability_matrix.csv",
            "scene_adapter_design_rationale.md",
        ],
    )
    rows.append(
        _recommendation_row(
            case_name,
            solver,
            "source-code capability understanding",
            "case_level",
            code_artifact,
            "accepted with wording revision" if code_ok else "requires final author confirmation",
            code_summary + "; confirm every mapped scene field is native-example or code-supported, not guessed",
            author_initials,
            paper_use_level="construction evidence",
        )
    )

    baseline_ok, baseline_artifact, baseline_summary = _artifact_presence(
        agent_dir,
        workspace,
        [
            "baseline_scene_adapter.json",
            "baseline_placement_report.csv",
        ],
    )
    rows.append(
        _recommendation_row(
            case_name,
            solver,
            "baseline placement and scene-action relation",
            "case_level",
            baseline_artifact,
            "accepted with wording revision" if baseline_ok else "requires final author confirmation",
            baseline_summary
            + "; confirm initial normal gap, projected center relation, support/obstacle coverage, and action mapping were checked before sweeps",
            author_initials,
            paper_use_level="construction evidence",
        )
    )

    position_ok, position_artifact, position_summary = _artifact_presence(
        agent_dir,
        workspace,
        [
            "position_relation_report.csv",
            "position_invariant_diff_report.csv",
        ],
    )
    rows.append(
        _recommendation_row(
            case_name,
            solver,
            "position relation contract",
            "case_level",
            position_artifact,
            "accepted with wording revision" if position_ok else "requires final author confirmation",
            position_summary
            + "; confirm per-case anchor pairs, projected centers, gaps/clearance, coverage/contact windows, and action paths were checked",
            author_initials,
            paper_use_level="construction evidence",
        )
    )

    diff_ok, diff_artifact, diff_summary = _artifact_presence(
        agent_dir,
        workspace,
        [
            "controlled_parameter_diff_report.csv",
        ],
    )
    rows.append(
        _recommendation_row(
            case_name,
            solver,
            "controlled parameter sweep inheritance",
            "case_level",
            diff_artifact,
            "accepted with wording revision" if diff_ok else "requires final author confirmation",
            diff_summary
            + "; confirm non-declared scene-adapter fields were inherited from the accepted baseline adapter",
            author_initials,
            paper_use_level="construction evidence",
        )
    )

    repair_recommendation, repair_artifact, repair_summary = _repair_summary_status(agent_dir, workspace)
    rows.append(
        _recommendation_row(
            case_name,
            solver,
            "probe and bounded scene repair",
            "case_level",
            repair_artifact,
            repair_recommendation,
            repair_summary + "; failed probes may only trigger non-physical scene-adapter or output-infrastructure repair",
            author_initials,
            paper_use_level="scene-action gate",
        )
    )

    if execution_limited_rows:
        for limited in execution_limited_rows:
            combo = limited.get("combo_id", "case_level")
            recommendation = _execution_limited_recommendation(limited)
            rows.append(
                _recommendation_row(
                    case_name,
                    solver,
                    "execution-limited status",
                    combo,
                    _rel(execution_limited_path, workspace),
                    recommendation,
                    "execution_limited_status={}; reason={}; frames_completed={}; target_frames={}; formal_execution_allowed={}; normalized_telemetry_row_written={}".format(
                        limited.get("execution_limited_status", "unavailable"),
                        limited.get("reason", "unavailable"),
                        limited.get("frames_completed", "unavailable"),
                        limited.get("target_frames", "unavailable"),
                        limited.get("formal_execution_allowed", "unavailable"),
                        limited.get("normalized_telemetry_row_written", "unavailable"),
                    ),
                    author_initials,
                    paper_use_level=limited.get("paper_use_level", "execution-limited evidence only"),
                )
            )

    if grouped:
        for combo, combo_rows in sorted(grouped.items()):
            target_frames = _combo_target_frame_count(case_meta, combo, default_target_frames)
            status = _status_from_rows(combo_rows, target_frames)
            integrity = _integrity_row_for_combo(integrity_by_combo, combo)
            integrity_summary = ""
            if integrity:
                integrity_summary = "; scene_integrity_status={}; {}".format(
                    integrity.get("scene_integrity_status", "unavailable"),
                    integrity.get("notes", ""),
                )
                if integrity.get("scene_integrity_status") == "FAIL_SCENE_INTEGRITY":
                    status = "not used in main text"
            if not _is_no_physical_logic_modified(physical_logic_modified):
                status = "requires final author confirmation"
            rows.append(
                _recommendation_row(
                    case_name,
                    solver,
                    "execution evidence",
                    combo,
                    str(telemetry_path.relative_to(workspace)) if telemetry_path else evidence_artifact,
                    status,
                    _evidence_summary_for_combo(combo, combo_rows, target_frames, physical_logic_modified) + integrity_summary,
                    author_initials,
                    paper_use_level="scene-integrity failure evidence only"
                    if integrity and integrity.get("scene_integrity_status") == "FAIL_SCENE_INTEGRITY"
                    else _paper_use_level_from_rows(combo_rows, target_frames),
                )
            )
    else:
        rows.append(
            _recommendation_row(
                case_name,
                solver,
                "execution evidence",
                "case_level",
                evidence_artifact,
                "not used in main text",
                "normalized telemetry unavailable or empty; inspect execution_log.txt and run_manifest.json",
                author_initials,
                paper_use_level="failure or missing-telemetry evidence only",
            )
        )

    rows.append(
        _recommendation_row(
            case_name,
            solver,
            "scene mapping",
            "case_level",
            str((agent_dir / "scene_mapping_report.csv").relative_to(workspace)) if agent_dir and (agent_dir / "scene_mapping_report.csv").exists() else evidence_artifact,
            "accepted with wording revision" if grouped else "requires final author confirmation",
            "confirm adapter mapping preserves the human-defined canonical scene; physical parameter changes must remain author-reviewed",
            author_initials,
        )
    )
    if integrity_rows:
        for row in integrity_rows:
            rows.append(
                _recommendation_row(
                    case_name,
                    solver,
                    "scene integrity",
                    row.get("combo_id", "case_level"),
                    str(integrity_path.relative_to(workspace)) if integrity_path else evidence_artifact,
                    row.get("recommended_final_status", "requires final author confirmation"),
                    "scene_integrity_status={}; max_contact_proxy={}; freefall_detected={}; {}".format(
                        row.get("scene_integrity_status", "unavailable"),
                        row.get("max_contact_proxy", "unavailable"),
                        row.get("freefall_detected", "unavailable"),
                        row.get("notes", ""),
                    ),
                    author_initials,
                    paper_use_level="scene-integrity gate",
                )
            )
    rows.append(
        _recommendation_row(
            case_name,
            solver,
            "physical logic modification",
            "case_level",
            str((agent_dir / "execution_provenance.json").relative_to(workspace)) if agent_dir and (agent_dir / "execution_provenance.json").exists() else evidence_artifact,
            "accepted with wording revision" if _is_no_physical_logic_modified(physical_logic_modified) else "requires final author confirmation",
            "physical_logic_modified={}; {}".format(physical_logic_modified, physical_note),
            author_initials,
        )
    )
    rows.append(
        _recommendation_row(
            case_name,
            solver,
            "claim boundary",
            "case_level",
            str((agent_dir / "claim_gate_report.md").relative_to(workspace)) if agent_dir and (agent_dir / "claim_gate_report.md").exists() else evidence_artifact,
            "accepted with wording revision",
            "use only execution-orchestration and artifact-construction claims unless the author supplies separate physics evidence",
            author_initials,
        )
    )

    summary = {
        "case_name": case_name,
        "solver": solver,
        "target_frames": default_target_frames if default_target_frames is not None else "unavailable",
        "combo_target_frame_policy": "experiment_plan target_steps first; human CLI frame override takes precedence",
        "agent_run_dir": _rel(agent_dir, workspace),
        "telemetry_file": _rel(telemetry_path, workspace),
        "telemetry_rows": len(telemetry),
        "combination_count": len(grouped),
        "native_driver_discovery_complete": "yes" if discovery_ok else "no",
        "source_code_capability_understanding_complete": "yes" if code_ok else "no",
        "baseline_placement_complete": "yes" if baseline_ok else "no",
        "position_relation_contract_complete": "yes" if position_ok else "no",
        "controlled_parameter_diff_complete": "yes" if diff_ok else "no",
        "scene_repair_summary_status": repair_recommendation,
        "execution_limited_rows": len(execution_limited_rows),
        "physical_logic_modified": physical_logic_modified,
        "scene_integrity_rows": len(integrity_rows),
    }
    return rows, summary


def build_review_assist(workspace: Path, author_initials="", overwrite=False):
    workspace = Path(workspace)
    out = ensure_dir(workspace / "human_review" / "agent_review_assist")
    template_path = out / "author_decision_template.csv"
    if template_path.exists() and not overwrite:
        existing_rows = read_csv(template_path)
        return {
            "output_dir": str(out),
            "template": str(template_path),
            "status": "existing template preserved",
            "rows": len(existing_rows),
        }

    rows = []
    summaries = []
    for case_dir in list_case_dirs(workspace):
        case_rows, summary = _case_rows(workspace, case_dir, author_initials)
        rows.extend(case_rows)
        summaries.append(summary)

    write_csv(out / "agent_review_recommendation.csv", REVIEW_ASSIST_FIELDS, rows)
    write_csv(template_path, REVIEW_ASSIST_FIELDS, rows)
    write_json(out / "evidence_summary.json", {"workspace": "workspace", "cases": summaries})

    md_lines = [
        "# Agent Review Assist",
        "",
        "This file summarizes evidence for author review. The Agent may recommend a review status, but the author must make the final manuscript decision.",
        "",
        "## What To Read",
        "- `agent_review_recommendation.csv`: Agent-generated recommendation rows.",
        "- `author_decision_template.csv`: fill the author decision columns here.",
        "- `evidence_summary.json`: machine-readable evidence summary.",
        "- Case evidence files listed in `evidence_artifact`.",
        "",
        "## What The Author Fills",
        "- `author_decision`: final author decision.",
        "- `author_notes`: reason, limitation, or manuscript boundary.",
        "- `author_initials`: author initials; may already be prefilled by CLI.",
        "- `date`: generated automatically; edit only if needed.",
        "",
        "## Recommended Status Values",
        "- `accepted`",
        "- `accepted with wording revision`",
        "- `not used in main text`",
        "- `rejected`",
        "- `requires final author confirmation`",
        "",
        "## After Filling",
        "Run the run directory finalizer again, or run:",
        "",
        "```bash",
        "python3 -m clothbenchagent review-status <workspace>",
        "python3 -m clothbenchagent build <workspace> <artifact_pack>",
        "python3 -m clothbenchagent quality-check <artifact_pack>",
        "```",
        "",
        "The final publication-facing files are written under `paper_tables/` and the rebuilt `artifact_pack/`.",
        "",
        "## Boundary",
        "A filled author decision confirms paper-use wording and evidence status. It does not make the Agent a physical-validity judge.",
    ]
    write_text(out / "agent_review_recommendation.md", "\n".join(md_lines) + "\n")

    prompt_lines = [
        "# POST-RUN HUMAN REVIEW PROMPT",
        "",
        "The solver run and artifact finalization have produced review-assist materials.",
        "",
        "1. Read `human_review/agent_review_assist/agent_review_recommendation.md`.",
        "2. Inspect the evidence files referenced by `evidence_artifact` in `author_decision_template.csv`.",
        "3. Fill `author_decision`, `author_notes`, and `author_initials` in `human_review/agent_review_assist/author_decision_template.csv`.",
        "4. Leave `date` as generated unless you intentionally need a different confirmation date.",
        "5. Re-run `finalize_after_agent.sh` from the run directory, or run review-status/build/quality-check manually.",
        "",
        "Use conservative wording: execution success supports workflow evidence, not autonomous physical-correctness certification.",
    ]
    write_text(workspace / "human_review" / "POST_RUN_HUMAN_REVIEW_PROMPT.md", "\n".join(prompt_lines) + "\n")

    return {
        "output_dir": str(out),
        "template": str(template_path),
        "status": "created",
        "rows": len(rows),
    }
