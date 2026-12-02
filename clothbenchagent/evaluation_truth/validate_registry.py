from pathlib import Path

from .replay_registry import load_reference_registry
from ..utils import LOCAL_PATH_TOKENS, ensure_dir, read_text, write_json, write_text


REQUIRED_REFERENCE_FIELDS = [
    "reference_id",
    "solver",
    "case_slug",
    "combo_id",
    "backend",
    "enabled",
    "expected_trajectory",
]


def _candidate_paths(root):
    root = Path(root)
    return [
        root / "evaluation_truth" / "reference_registry.yaml",
        root / "reference_registry.yaml",
        root / "evaluation" / "reference_registry.yaml",
    ]


def _registry_path(root):
    for path in _candidate_paths(root):
        if path.exists():
            return path
    return _candidate_paths(root)[0]


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "enabled"}


def _resolve(root, value):
    if not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = Path(root) / path
    return path


def _public_label(path, root):
    if path is None:
        return "unavailable"
    try:
        return Path(path).relative_to(root).as_posix()
    except Exception:
        return Path(path).name


def _add(findings, severity, code, reference_id, detail, action):
    findings.append(
        {
            "severity": severity,
            "code": code,
            "reference_id": reference_id or "registry",
            "detail": detail,
            "recommended_action": action,
        }
    )


def _sanitize(text):
    value = str(text or "")
    for token in LOCAL_PATH_TOKENS:
        value = value.replace(token, "local_path_redacted")
    return value


def _markdown(report):
    lines = [
        "# Reference Registry Validation Report",
        "",
        "- status: {}".format(report["status"]),
        "- registry_present: {}".format(report["registry_present"]),
        "- reference_count: {}".format(report["reference_count"]),
        "",
        "This report validates registry structure and availability boundaries. It does not validate physical correctness.",
        "",
        "## Findings",
    ]
    if not report["findings"]:
        lines.append("- PASS: no findings")
    for finding in report["findings"]:
        lines.append(
            "- {severity}: {code} ({reference_id}) - {detail}; action: {recommended_action}".format(**finding)
        )
    return _sanitize("\n".join(lines) + "\n")


def validate_reference_registry(root):
    root = Path(root)
    out = ensure_dir(root / "evaluation_truth")
    path = _registry_path(root)
    findings = []
    refs = []
    if not path.exists():
        _add(findings, "WARN", "REFERENCE_REGISTRY_MISSING", "registry", "reference registry is not present", "create evaluation_truth/reference_registry.yaml when reference comparison is needed")
    else:
        raw = read_text(path, "")
        if "references:" not in raw:
            _add(findings, "FAIL", "REFERENCES_LIST_MISSING", "registry", "top-level references list is missing", "add references: [] or reference entries")
        refs = load_reference_registry(root)
        if "references:" in raw and not refs:
            _add(findings, "WARN", "REFERENCES_LIST_EMPTY_OR_UNREADABLE", "registry", "references list is empty or could not be parsed", "check YAML syntax and add reference entries when available")
    for idx, ref in enumerate(refs):
        reference_id = ref.get("reference_id") or "reference_{}".format(idx)
        enabled = _as_bool(ref.get("enabled"))
        for field in REQUIRED_REFERENCE_FIELDS:
            if field not in ref or str(ref.get(field, "")).strip() == "":
                severity = "FAIL" if field not in {"expected_trajectory"} else "WARN"
                _add(findings, severity, "REFERENCE_REQUIRED_FIELD_MISSING", reference_id, "{} is missing".format(field), "fill required registry fields or mark reference unavailable")
        command = str(ref.get("command", "")).strip()
        if enabled and (not command or command == "unavailable"):
            _add(findings, "FAIL", "ENABLED_REFERENCE_COMMAND_MISSING", reference_id, "enabled reference has no command", "disable the reference or provide a command")
        cwd = _resolve(root, ref.get("cwd") or ".")
        if enabled and cwd is not None and not cwd.exists():
            _add(findings, "WARN", "ENABLED_REFERENCE_CWD_MISSING", reference_id, "cwd does not exist: {}".format(_public_label(cwd, root)), "create the working directory or mark manual setup required")
        expected = _resolve(root, ref.get("expected_trajectory"))
        if expected is None or not expected.exists():
            _add(findings, "WARN", "EXPECTED_TRAJECTORY_MISSING", reference_id, "expected trajectory is missing", "record unavailable comparison or generate the reference trajectory")
    status = "FAIL" if any(row["severity"] == "FAIL" for row in findings) else "WARN" if findings else "PASS"
    report = {
        "status": status,
        "registry_present": "yes" if path.exists() else "no",
        "registry_path": _public_label(path, root),
        "reference_count": len(refs),
        "findings": findings,
        "boundary": "reference registry validates optional diagnostic replay inputs only; no physical correctness certification",
    }
    write_json(out / "reference_registry_validation_report.json", report)
    write_text(out / "reference_registry_validation_report.md", _markdown(report))
    return report
