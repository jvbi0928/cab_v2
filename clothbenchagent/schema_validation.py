from pathlib import Path

from .schema_defs import (
    CASE_SCHEMA,
    HUMAN_REVIEW_SCHEMA,
    PROJECT_SCHEMA,
)
from .contracts import validate_contract
from .utils import LOCAL_PATH_TOKENS, ensure_dir, list_case_dirs, read_json, write_csv


TYPE_MAP = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "boolean": bool,
}


SCHEMA_RESULT_FIELDS = [
    "file_path",
    "schema_name",
    "valid",
    "missing_fields",
    "invalid_fields",
    "notes",
]


ARTIFACT_LABEL_FIELDS = [
    "input_labels",
    "required_outputs",
    "agent_output_label",
    "required_benchmark_artifacts",
]


def _validate_value(value, schema, path, missing, invalid):
    expected_type = schema.get("type")
    if expected_type:
        py_type = TYPE_MAP.get(expected_type)
        if py_type and not isinstance(value, py_type):
            invalid.append("{} expected {}, got {}".format(path, expected_type, type(value).__name__))
            return

    required = schema.get("required", [])
    if isinstance(value, dict):
        for key in required:
            if key not in value:
                missing.append("{}.{}".format(path, key))
        props = schema.get("properties", {})
        for key, subschema in props.items():
            if key in value:
                _validate_value(value[key], subschema, "{}.{}".format(path, key), missing, invalid)

    if isinstance(value, list):
        item_schema = schema.get("items")
        if item_schema:
            for idx, item in enumerate(value):
                _validate_value(item, item_schema, "{}[{}]".format(path, idx), missing, invalid)

    enum = schema.get("enum")
    if enum and value not in enum:
        invalid.append("{} value '{}' not in enum {}".format(path, value, enum))


def _artifact_label_path_issues(case_data, path_prefix):
    issues = []
    for field in ARTIFACT_LABEL_FIELDS:
        value = case_data.get(field)
        values = value if isinstance(value, list) else [value]
        for idx, item in enumerate(values):
            text = str(item or "")
            for token in LOCAL_PATH_TOKENS:
                if token in text:
                    suffix = "[{}]".format(idx) if isinstance(value, list) else ""
                    issues.append("{}.{}{} contains local/private token '{}'".format(path_prefix, field, suffix, token))
    return issues


def _schema_row(file_path, schema_name, missing, invalid, notes):
    return {
        "file_path": file_path,
        "schema_name": schema_name,
        "valid": "yes" if not missing and not invalid else "no",
        "missing_fields": "; ".join(missing) if missing else "",
        "invalid_fields": "; ".join(invalid) if invalid else "",
        "notes": notes,
    }


def _problem_lines(row):
    problems = []
    if row["missing_fields"]:
        problems.append("{}: missing fields: {}".format(row["file_path"], row["missing_fields"]))
    if row["invalid_fields"]:
        problems.append("{}: invalid fields: {}".format(row["file_path"], row["invalid_fields"]))
    return problems


def _workspace_relative_label(path: Path, workspace: Path):
    try:
        return path.relative_to(workspace).as_posix()
    except Exception:
        pass
    try:
        return "../" + path.relative_to(workspace.parent).as_posix()
    except Exception:
        return path.name


def validate_workspace_schemas(workspace: Path):
    rows = []

    project_path = workspace / "project.json"
    if project_path.exists():
        missing = []
        invalid = []
        _validate_value(read_json(project_path), PROJECT_SCHEMA, "project.json", missing, invalid)
        rows.append(_schema_row("project.json", "project.schema.json", missing, invalid, "project metadata"))
    else:
        rows.append(
            _schema_row(
                "project.json",
                "project.schema.json",
                ["project.json"],
                [],
                "missing project metadata file",
            )
        )

    for case_dir in list_case_dirs(workspace):
        case_path = case_dir / "case.json"
        rel_case_path = "cases/{}/case.json".format(case_dir.name)
        if case_path.exists():
            case_data = read_json(case_path)
            missing = []
            invalid = []
            _validate_value(case_data, CASE_SCHEMA, "cases/{}".format(case_dir.name), missing, invalid)
            invalid.extend(_artifact_label_path_issues(case_data, "cases/{}".format(case_dir.name)))
            rows.append(_schema_row(rel_case_path, "case.schema.json", missing, invalid, "case metadata"))

            for idx, item in enumerate(case_data.get("human_review_outcomes", [])):
                review_missing = []
                review_invalid = []
                review_path = "{}:human_review_outcomes[{}]".format(rel_case_path, idx)
                _validate_value(
                    item,
                    HUMAN_REVIEW_SCHEMA,
                    "cases/{}.human_review_outcomes[{}]".format(case_dir.name, idx),
                    review_missing,
                    review_invalid,
                )
                rows.append(
                    _schema_row(
                        review_path,
                        "human_review.schema.json",
                        review_missing,
                        review_invalid,
                        "case-level human review outcome",
                    )
                )
        else:
            rows.append(
                _schema_row(
                    rel_case_path,
                    "case.schema.json",
                    [rel_case_path],
                    [],
                    "missing case metadata file",
                )
            )

    contract_candidates = []
    run_contract = workspace.parent / "contracts" / "task_contract.yaml"
    if run_contract.exists():
        contract_candidates.append(run_contract)
    agent_runs = workspace / "agent_runs"
    if agent_runs.exists():
        for candidate in sorted(agent_runs.glob("*/task_contract.yaml")):
            contract_candidates.append(candidate)
    seen_contracts = set()
    for contract_path in contract_candidates:
        key = str(contract_path.resolve())
        if key in seen_contracts:
            continue
        seen_contracts.add(key)
        report = validate_contract(contract_path)
        rel = _workspace_relative_label(contract_path, workspace)
        missing = []
        invalid = []
        for finding in report.get("findings", []):
            if finding.get("severity") == "FAIL":
                invalid.append("{}: {}".format(finding.get("field"), finding.get("message")))
        rows.append(
            _schema_row(
                rel,
                "task_contract.schema.json",
                missing,
                invalid,
                "machine-verifiable task contract",
            )
        )

    ensure_dir(workspace / "paper_tables")
    write_csv(workspace / "paper_tables" / "table_schema_validation_results.csv", SCHEMA_RESULT_FIELDS, rows)

    problems = []
    for row in rows:
        problems.extend(_problem_lines(row))
    return problems
