from pathlib import Path

from .templates import (
    DEFAULT_CASE,
    DEFAULT_PROJECT,
    DEFAULT_WORK_LOG,
    FORBIDDEN_PHYSICAL_MODIFICATIONS,
    audit_report_template,
    case_summary_template,
    human_review_template,
    json_text,
)
from .utils import ensure_dir, slugify, write_text


SOURCE_LABELS_HEADER = "source_label,artifact_label,artifact_type,purpose\n"
RAW_INDEX_HEADER = "case_name,source_label,path,file_type,role,traceability_note\n"


def scaffold_workspace(target: Path, project_name: str):
    ensure_dir(target)
    project = dict(DEFAULT_PROJECT)
    project["project_name"] = project_name
    write_text(target / "project.json", json_text(project))
    write_text(target / "source_labels.csv", SOURCE_LABELS_HEADER)
    write_text(target / "raw_data_inventory_private.csv", RAW_INDEX_HEADER)
    ensure_dir(target / "cases")
    ensure_dir(target / "notes")
    ensure_dir(target / "paper_tables")
    ensure_dir(target / "human_review")
    ensure_dir(target / "figures_source")
    ensure_dir(target / "normalized_telemetry")
    write_text(
        target / "README.md",
        "# ClothBenchAgent workspace\n\n"
        "This workspace is the editable project input for the ClothBenchAgent builder.\n"
        "Fill `project.json`, `source_labels.csv`, `raw_data_inventory_private.csv`, and the case folders under `cases/`, then run the builder.\n",
    )


def scaffold_case(workspace: Path, case_slug: str, display_name: str, solver: str, mode: str):
    slug = slugify(case_slug)
    case_dir = workspace / "cases" / slug
    ensure_dir(case_dir)
    case = dict(DEFAULT_CASE)
    case["case_name"] = display_name
    case["task_id"] = "case_" + slug
    case["solver"] = solver
    case["mode"] = mode
    write_text(case_dir / "case.json", json_text(case))
    write_text(case_dir / "audit_report.md", audit_report_template(display_name))
    write_text(case_dir / "case_summary.md", case_summary_template(display_name))
    write_text(case_dir / "human_review.md", human_review_template(display_name))
    work_log = dict(DEFAULT_WORK_LOG)
    work_log["task_id"] = "case_" + slug
    work_log["case_name"] = display_name
    write_text(case_dir / "work_log.json", json_text(work_log))
