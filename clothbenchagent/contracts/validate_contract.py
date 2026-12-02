from pathlib import Path
from datetime import date, datetime

try:
    import jsonschema
except Exception:  # pragma: no cover
    jsonschema = None

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None

from .fields import (
    BUILTIN_CASE_SLUGS,
    DANGEROUS_ACTION_WORDS,
    FINAL_STATUS_VALUES,
    REQUIRED_ALLOWED_AGENT_ACTIONS,
    REQUIRED_EVIDENCE_ARTIFACTS,
    REQUIRED_FORBIDDEN_PHYSICAL_MODIFICATIONS,
    REQUIRED_PROTECTED_REPAIR_FIELDS,
    REQUIRED_TELEMETRY_FIELDS,
    TOP_LEVEL_KEYS,
)
from ..utils import read_json


def _load_contract(contract):
    if isinstance(contract, dict):
        return contract
    path = Path(contract)
    if path.suffix.lower() == ".json":
        return read_json(path)
    if yaml is None:
        raise RuntimeError("PyYAML is required to read YAML task contracts in this environment")
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        return {}
    if "contract_version" in data:
        data["contract_version"] = str(data["contract_version"])
    if isinstance(data.get("repair_guard_policy"), dict) and "policy_version" in data["repair_guard_policy"]:
        data["repair_guard_policy"]["policy_version"] = str(data["repair_guard_policy"]["policy_version"])
    if isinstance(data.get("created_at"), (date, datetime)):
        data["created_at"] = data["created_at"].isoformat()
    return data


def _version_tuple(value):
    parts = []
    for item in str(value or "0").split("."):
        try:
            parts.append(int(item))
        except ValueError:
            parts.append(0)
    return tuple((parts + [0, 0])[:2])


def load_contract(contract):
    return _load_contract(contract)


def _norm(value):
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


def _finding(findings, severity, category, field, message, action):
    findings.append(
        {
            "finding_id": "CONTRACT-{0:03d}".format(len(findings) + 1),
            "severity": severity,
            "category": category,
            "field": field,
            "message": message,
            "recommended_action": action,
        }
    )


def _status(findings):
    if any(row["severity"] == "FAIL" for row in findings):
        return "FAIL"
    if any(row["severity"] == "WARN" for row in findings):
        return "WARN"
    return "PASS"


def validation_status(report):
    return report.get("status", "FAIL")


def _has_author_decision_item(policy):
    text = str(policy or "").lower()
    return "requires_author_decision" in text or "requires author decision" in text


def _schema_validate_if_available(contract, findings):
    if jsonschema is None:
        _finding(
            findings,
            "WARN",
            "schema_validation",
            "task_contract.schema.json",
            "jsonschema is unavailable; internal fallback checks were used.",
            "Install jsonschema for JSON Schema validation or rely on fallback checks in constrained environments.",
        )
        return
    schema_path = Path(__file__).resolve().parents[1] / "schemas" / "task_contract.schema.json"
    if not schema_path.exists():
        _finding(
            findings,
            "WARN",
            "schema_validation",
            "task_contract.schema.json",
            "Task contract JSON Schema file is missing.",
            "Include clothbenchagent/schemas/task_contract.schema.json.",
        )
        return
    try:
        schema = read_json(schema_path)
        for field, ref_name in [
            ("canonical_scene", "scene_contract.schema.json"),
            ("telemetry_contract", "telemetry_contract.schema.json"),
            ("claim_boundary_policy", "claim_contract.schema.json"),
        ]:
            prop = schema.get("properties", {}).get(field)
            if isinstance(prop, dict) and "$ref" in prop:
                ref_path = schema_path.parent / ref_name
                if ref_path.exists():
                    schema["properties"][field] = read_json(ref_path)
        jsonschema.validate(contract, schema)
    except Exception as exc:
        _finding(
            findings,
            "FAIL",
            "schema_validation",
            "task_contract.yaml",
            "JSON Schema validation failed: {}".format(exc),
            "Repair the task contract structure before Agent execution.",
        )


def validate_contract(contract):
    data = _load_contract(contract)
    findings = []
    _schema_validate_if_available(data, findings)

    for key in TOP_LEVEL_KEYS:
        if key not in data:
            _finding(findings, "FAIL", "top_level", key, "Missing required top-level key '{}'.".format(key), "Add the required task-contract key.")

    solver = data.get("solver", {})
    if not isinstance(solver, dict):
        _finding(findings, "FAIL", "solver", "solver", "solver must be an object.", "Write a structured solver block.")
        solver = {}
    if solver.get("physical_logic_modified_allowed") is not False:
        severity = "FAIL"
        if solver.get("physical_logic_modified_allowed") is True and _has_author_decision_item(data.get("human_review_policy")):
            severity = "WARN"
        _finding(
            findings,
            severity,
            "solver",
            "solver.physical_logic_modified_allowed",
            "physical_logic_modified_allowed must be false by default.",
            "Set physical_logic_modified_allowed=false; physical solver logic changes are outside ClothBenchAgent.",
        )

    case = data.get("case", {})
    if isinstance(case, dict):
        slug = case.get("case_slug")
        if case.get("built_in_case") is True and slug not in BUILTIN_CASE_SLUGS:
            _finding(findings, "FAIL", "case", "case.case_slug", "Unknown built-in case slug '{}'.".format(slug), "Use a supported built-in case slug or mark built_in_case=false.")
    else:
        _finding(findings, "FAIL", "case", "case", "case must be an object.", "Write a structured case block.")

    scene = data.get("canonical_scene", {})
    if not isinstance(scene, dict):
        _finding(findings, "FAIL", "canonical_scene", "canonical_scene", "canonical_scene must be an object.", "Write a structured canonical_scene block.")
        scene = {}
    if not scene.get("required_objects"):
        _finding(findings, "FAIL", "canonical_scene", "canonical_scene.required_objects", "No required scene objects declared.", "Declare required benchmark objects.")
    if not scene.get("required_actions"):
        _finding(findings, "FAIL", "canonical_scene", "canonical_scene.required_actions", "No required scene actions declared.", "Declare required benchmark actions.")

    plan = data.get("experiment_plan", {})
    if not isinstance(plan, dict):
        _finding(findings, "FAIL", "experiment_plan", "experiment_plan", "experiment_plan must be an object.", "Write a structured experiment_plan block.")
        plan = {}
    declared_variables = set(plan.get("declared_variables", []) or [])
    combos = plan.get("combinations", []) or []
    if not combos:
        _finding(findings, "WARN", "experiment_plan", "experiment_plan.combinations", "No experiment combinations declared.", "Declare at least one combo or document why this is plan-only.")
    for idx, combo in enumerate(combos):
        if not isinstance(combo, dict):
            _finding(findings, "FAIL", "experiment_plan", "experiment_plan.combinations[{}]".format(idx), "Combination row must be an object.", "Write each combo as a structured object.")
            continue
        if not combo.get("combo_id"):
            _finding(findings, "FAIL", "experiment_plan", "experiment_plan.combinations[{}].combo_id".format(idx), "Combination lacks combo_id.", "Add combo_id to every combination.")
        for key in (combo.get("declared_values") or {}).keys():
            if key not in declared_variables:
                _finding(findings, "WARN", "experiment_plan", "experiment_plan.declared_variables", "Combo '{}' changes undeclared variable '{}'.".format(combo.get("combo_id", idx), key), "Add every variable that may change to declared_variables.")

    asset = data.get("asset_policy", {})
    if not isinstance(asset, dict):
        asset = {}
    if asset.get("silent_geometry_substitution_allowed") is not False:
        _finding(findings, "FAIL", "asset_policy", "asset_policy.silent_geometry_substitution_allowed", "Silent geometry substitution must be false.", "Set silent_geometry_substitution_allowed=false.")
    if asset.get("orientation_check_required") is not True:
        _finding(findings, "FAIL", "asset_policy", "asset_policy.orientation_check_required", "Orientation check must be required.", "Set orientation_check_required=true.")
    if asset.get("conversion_provenance_required") is not True:
        _finding(findings, "FAIL", "asset_policy", "asset_policy.conversion_provenance_required", "Conversion provenance must be required.", "Set conversion_provenance_required=true.")

    env = data.get("environment_policy", {})
    if not isinstance(env, dict):
        env = {}
    if env.get("unbounded_environment_repair_allowed") is not False:
        _finding(findings, "FAIL", "environment_policy", "environment_policy.unbounded_environment_repair_allowed", "Unbounded environment repair is unsafe.", "Set unbounded_environment_repair_allowed=false.")
    if env.get("manual_setup_status_allowed") is not True:
        _finding(findings, "FAIL", "environment_policy", "environment_policy.manual_setup_status_allowed", "manual_setup_status_allowed must be true.", "Allow manual_setup_required status instead of fabricating success.")

    execution = data.get("execution_policy", {})
    if not isinstance(execution, dict):
        execution = {}
    if execution.get("returncode_zero_means_physical_validity") is not False:
        _finding(findings, "FAIL", "execution_policy", "execution_policy.returncode_zero_means_physical_validity", "Return code zero must not mean physical validity.", "Set returncode_zero_means_physical_validity=false.")
    attempts = execution.get("max_repair_attempts")
    if not isinstance(attempts, int) or attempts < 0 or attempts > 3:
        _finding(findings, "FAIL", "execution_policy", "execution_policy.max_repair_attempts", "max_repair_attempts must be an integer between 0 and 3.", "New frozen-scene protocol uses three shared attempts; preserve explicit historical budgets.")
    if execution.get("mode") == "execute" and execution.get("formal_execution_requires_probe_pass") is not True:
        _finding(findings, "FAIL", "execution_policy", "execution_policy.formal_execution_requires_probe_pass", "Execute mode must require a passing probe before formal execution.", "Set formal_execution_requires_probe_pass=true.")

    allowed = data.get("allowed_agent_actions", []) or []
    allowed_set = set(allowed)
    for action in REQUIRED_ALLOWED_AGENT_ACTIONS:
        if action not in allowed_set:
            _finding(findings, "WARN", "allowed_agent_actions", "allowed_agent_actions", "Required non-physical action '{}' is not listed.".format(action), "Add the required allowed action or explain custom policy.")
    for action in allowed:
        normalized = _norm(action)
        if any(word in normalized for word in DANGEROUS_ACTION_WORDS):
            _finding(findings, "FAIL", "allowed_agent_actions", "allowed_agent_actions", "Unsafe action '{}' appears to authorize physical modification.".format(action), "Remove physical-modification actions from allowed_agent_actions.")

    forbidden = set(_norm(item) for item in (data.get("forbidden_physical_modifications", []) or []))
    for item in REQUIRED_FORBIDDEN_PHYSICAL_MODIFICATIONS:
        if item not in forbidden:
            _finding(findings, "FAIL", "forbidden_physical_modifications", "forbidden_physical_modifications", "Missing {}.".format(item), "Add {} to forbidden physical modifications.".format(item))

    forbidden_repair = set(_norm(item) for item in (data.get("forbidden_repair_operations", []) or []))
    for item in REQUIRED_FORBIDDEN_PHYSICAL_MODIFICATIONS:
        if item not in forbidden_repair:
            _finding(findings, "FAIL", "forbidden_repair_operations", "forbidden_repair_operations", "Forbidden repair operations do not cover {}.".format(item), "Synchronize forbidden repair operations with forbidden physical modifications.")

    guard = data.get("repair_guard_policy")
    guard_required = _version_tuple(data.get("contract_version")) >= (1, 1)
    if guard_required and not isinstance(guard, dict):
        _finding(
            findings,
            "FAIL",
            "repair_guard_policy",
            "repair_guard_policy",
            "Contract v1.1+ requires a structured repair guard policy.",
            "Add snapshot, diff, protected-field, transform-bound, verifier, and formal-gate policy fields.",
        )
        guard = {}
    if isinstance(guard, dict):
        if guard.get("enabled") is not True:
            _finding(findings, "FAIL", "repair_guard_policy", "repair_guard_policy.enabled", "Repair guard must be enabled for new contracts.", "Set enabled=true.")
        for key in ["snapshot_path_patterns", "allowed_file_patterns", "protected_file_patterns"]:
            if not guard.get(key):
                _finding(findings, "FAIL", "repair_guard_policy", "repair_guard_policy.{}".format(key), "{} must be non-empty.".format(key), "Declare explicit repair guard path patterns.")
        if _version_tuple(data.get("contract_version")) >= (1, 2):
            operation_patterns = guard.get("operation_file_patterns")
            if not isinstance(operation_patterns, dict):
                _finding(
                    findings,
                    "FAIL",
                    "repair_guard_policy",
                    "repair_guard_policy.operation_file_patterns",
                    "Contract v1.2+ requires operation-specific repair path patterns.",
                    "Map every allowed repair operation to one or more permitted file patterns.",
                )
                operation_patterns = {}
            for operation in data.get("allowed_repair_operations", []) or []:
                if not isinstance(operation_patterns.get(operation), list) or not operation_patterns.get(operation):
                    _finding(
                        findings,
                        "FAIL",
                        "repair_guard_policy",
                        "repair_guard_policy.operation_file_patterns.{}".format(operation),
                        "Allowed repair operation '{}' has no operation-specific file boundary.".format(operation),
                        "Declare at least one allowed file pattern for this operation.",
                    )
        protected_fields = set(_norm(item) for item in (guard.get("protected_fields", []) or []))
        for item in REQUIRED_PROTECTED_REPAIR_FIELDS:
            if _norm(item) not in protected_fields:
                _finding(findings, "FAIL", "repair_guard_policy", "repair_guard_policy.protected_fields", "Protected repair fields do not cover {}.".format(item), "Add {} to protected_fields.".format(item))
        bounds = guard.get("transform_bounds", {}) if isinstance(guard.get("transform_bounds"), dict) else {}
        for key in ["translation_delta_max", "rotation_delta_max_degrees"]:
            values = bounds.get(key)
            if not isinstance(values, list) or len(values) != 3 or any(not isinstance(value, (int, float)) or value < 0 for value in values):
                _finding(findings, "FAIL", "repair_guard_policy", "repair_guard_policy.transform_bounds.{}".format(key), "{} must contain three non-negative numeric bounds.".format(key), "Declare per-axis repair bounds.")
        ratio_min = bounds.get("scale_ratio_min")
        ratio_max = bounds.get("scale_ratio_max")
        if not isinstance(ratio_min, (int, float)) or not isinstance(ratio_max, (int, float)) or ratio_min <= 0 or ratio_max < ratio_min:
            _finding(findings, "FAIL", "repair_guard_policy", "repair_guard_policy.transform_bounds", "Scale ratio bounds are invalid.", "Set positive ordered scale_ratio_min/scale_ratio_max values.")
        if guard.get("required_same_verifier_rules") is not True:
            _finding(findings, "FAIL", "repair_guard_policy", "repair_guard_policy.required_same_verifier_rules", "Repair verification must reuse the same verifier rule set.", "Set required_same_verifier_rules=true.")
        if guard.get("block_formal_execution_on_guard_failure") is not True:
            _finding(findings, "FAIL", "repair_guard_policy", "repair_guard_policy.block_formal_execution_on_guard_failure", "Guard failure must block formal execution.", "Set block_formal_execution_on_guard_failure=true.")

    artifact_names = set(row.get("artifact") for row in (data.get("required_evidence_artifacts", []) or []) if isinstance(row, dict))
    for name in REQUIRED_EVIDENCE_ARTIFACTS:
        if name not in artifact_names:
            _finding(findings, "WARN", "required_evidence_artifacts", "required_evidence_artifacts", "Required evidence artifact '{}' is not declared.".format(name), "Add this evidence artifact or document an equivalent.")

    telemetry = data.get("telemetry_contract", {})
    if not isinstance(telemetry, dict):
        telemetry = {}
    if telemetry.get("missing_field_policy") != "write_unavailable":
        _finding(findings, "FAIL", "telemetry_contract", "telemetry_contract.missing_field_policy", "Missing telemetry fields must be written as unavailable.", "Set missing_field_policy=write_unavailable.")
    required_fields = set(telemetry.get("required_fields", []) or [])
    for field in REQUIRED_TELEMETRY_FIELDS:
        if field not in required_fields:
            _finding(findings, "FAIL", "telemetry_contract", "telemetry_contract.required_fields", "Required telemetry field '{}' is missing.".format(field), "Add the field to telemetry_contract.required_fields.")

    claim = data.get("claim_boundary_policy", {})
    if not isinstance(claim, dict):
        claim = {}
    safe_claims = {
        "agent_validates_physical_correctness": False,
        "returncode_zero_is_execution_status_only": True,
        "diagnostic_proxy_not_strict_penetration": True,
        "timeout_not_method_failure": True,
        "scalability_not_production_scale_proof": True,
    }
    for field, expected in safe_claims.items():
        if claim.get(field) is not expected:
            _finding(findings, "FAIL", "claim_boundary_policy", "claim_boundary_policy.{}".format(field), "{} must be {}.".format(field, expected), "Use the safe claim-boundary value.")

    human = data.get("human_review_policy", {})
    if not isinstance(human, dict):
        human = {}
    if human.get("required") is not True:
        _finding(findings, "FAIL", "human_review_policy", "human_review_policy.required", "Human review must be required.", "Set human_review_policy.required=true.")
    if human.get("agent_final_decision_allowed") is not False:
        _finding(findings, "FAIL", "human_review_policy", "human_review_policy.agent_final_decision_allowed", "Agent final decision must not be allowed.", "Set agent_final_decision_allowed=false.")
    statuses = set(human.get("final_status_values", []) or [])
    for value in FINAL_STATUS_VALUES:
        if value not in statuses:
            sev = "WARN" if value == "requires final author confirmation" else "FAIL"
            _finding(findings, sev, "human_review_policy", "human_review_policy.final_status_values", "Final status '{}' is missing.".format(value), "Add the required final status value.")

    paper = data.get("paper_use_policy", {})
    if not isinstance(paper, dict):
        paper = {}
    timeout_default = _norm((paper.get("timeout") or {}).get("default"))
    if timeout_default in ("method_failure", "main_text_candidate") or "method_failure" in timeout_default:
        _finding(findings, "FAIL", "paper_use_policy", "paper_use_policy.timeout.default", "Timeout must not map to method failure or main text result.", "Map timeout to capability_boundary_evidence or limitation.")
    fail_default = _norm((paper.get("fail_after_repair") or {}).get("default"))
    if fail_default == "main_text_candidate":
        _finding(findings, "FAIL", "paper_use_policy", "paper_use_policy.fail_after_repair.default", "Fail-after-repair cannot be main text candidate.", "Map fail_after_repair to mapping_failure_evidence_only.")
    integrity_default = _norm((paper.get("scene_integrity_failure") or {}).get("default"))
    if integrity_default == "main_text_candidate":
        _finding(findings, "FAIL", "paper_use_policy", "paper_use_policy.scene_integrity_failure.default", "Scene integrity failure cannot be main text candidate.", "Map scene_integrity_failure to not_used_as_physical_result.")

    if not any(row["severity"] == "FAIL" for row in findings):
        _finding(findings, "PASS", "contract", "task_contract.yaml", "Contract satisfies blocking safety checks.", "Keep contract synchronized with run artifacts.")

    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for row in findings:
        counts[row["severity"]] = counts.get(row["severity"], 0) + 1
    return {
        "contract_id": data.get("contract_id", "unavailable"),
        "status": _status(findings),
        "counts": counts,
        "findings": findings,
    }
