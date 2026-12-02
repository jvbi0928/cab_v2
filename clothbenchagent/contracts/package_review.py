"""Read-only author review of incomplete packages, never a registration bypass.

Collect known gaps even when malformed shape prevents the full semantic audit.
The existing validator alone owns definition/execution-readiness decisions.
"""
import copy
import json


def inspect_draft_fields(package):
    """Tolerant inventory, not evidence that structurally valid fields are correct."""
    result = {"parameters": [], "requirements": [], "budgets": [], "pending_confirmations": [],
              "recorded_confirmations": [], "asset_gaps": [], "pending_metrics": [],
              "scope": "author-only inventory; not construction context or approval"}
    if not isinstance(package, dict):
        result["unreadable_sections"] = ["package must be an object"]
        return result
    def dictionaries(value):
        return value if isinstance(value, dict) else {}
    def entries(value):
        return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []
    def strings(value):
        return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []

    for name, spec in dictionaries(package.get("parameters")).items():
        if not isinstance(spec, dict):
            continue  # validator retains the precise shape error
        has_default = "default" in spec and spec["default"] is not None
        confirmation = dictionaries(spec.get("value_confirmation"))
        source_ref = confirmation.get("source_ref")
        source = dictionaries(dictionaries(package.get("sources")).get(source_ref)) if isinstance(source_ref, str) else {}
        value_confirmed = (has_default and source.get("kind") == "user_confirmation" and
                           type(confirmation.get("value")) is type(spec["default"]) and confirmation.get("value") == spec["default"])
        state = ("confirmation_pending" if spec.get("confirmation_needed") else
                 "recorded_value_confirmation" if value_confirmed else
                 "value_declared_not_approval" if has_default else
                 "runtime_input_needed" if spec.get("override_allowed") else "frozen_value_missing")
        result["parameters"].append({"parameter": name, "unit": spec.get("unit"), "type": spec.get("type"),
                                     "required": spec.get("required") is True, "has_default": has_default,
                                     "value": copy.deepcopy(spec.get("default")), "state": state,
                                     "source_refs": strings(spec.get("source_refs")),
                                     "question": spec.get("confirmation_needed"),
                                     "value_confirmation_source": source_ref if value_confirmed else None})
    checks = entries(package.get("checks"))
    for req in entries(package.get("requirements")):
        rid = req.get("requirement_id")
        matches = [c for c in checks if isinstance(rid, str) and rid in strings(c.get("requirement_refs"))]
        required = req.get("mandatory") is True
        status = ("declared_gap" if req.get("gap") else "no_check" if not matches else
                  "diagnostic_only" if required and not any(c.get("mandatory") is True for c in matches) else
                  "checks_declared_not_runtime_verified")
        result["requirements"].append({"requirement_id": rid, "mandatory": required,
                                       "check_ids": [c.get("check_id") for c in matches],
                                       "status": status, "gap": req.get("gap"),
                                       "source_refs": strings(req.get("source_refs"))})
    for name in ("max_repair_attempts", "max_solver_executions", "max_solver_seconds", "max_agent_calls", "max_agent_seconds"):
        value = dictionaries(package.get("budgets")).get(name)
        result["budgets"].append({"budget": name, "value": value,
                                 "state": "missing" if value is None else "declared_not_validated_here"})

    def pending(value, path="package"):
        if isinstance(value, dict):
            for marker in ("confirmation_needed", "required_confirmation"):
                if value.get(marker):
                    result["pending_confirmations"].append({"field": path, "question": copy.deepcopy(value[marker])})
            for key, item in value.items():
                # Historical source descriptions are evidence, not live choices.
                if path == "package" and key == "sources":
                    continue
                pending(item, path + "." + str(key))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                pending(item, path + "." + str(index))
    pending(package)
    for name, source in dictionaries(package.get("sources")).items():
        if isinstance(source, dict) and source.get("kind") == "user_confirmation":
            result["recorded_confirmations"].append({"source_ref": name, "date": source.get("confirmed_on"),
                                                    "scope": strings(source.get("scope")),
                                                    "not_confirmed": strings(source.get("not_confirmed"))})
    result["asset_gaps"] = strings(package.get("asset_gaps"))
    result["pending_metrics"] = [copy.deepcopy(m) for m in entries(package.get("metrics"))
                                 if m.get("status") == "definition_pending" or m.get("required_confirmation")]
    return result


def review_scene_package(package):
    from .scene_package import load_contract
    from .scene_package import digest, validate_scene_package
    validation = validate_scene_package(package)
    package = load_contract(package)
    fields = inspect_draft_fields(package)
    try:
        identity = digest(package)
    except (ValueError, TypeError):
        identity = None
    metadata = package if isinstance(package, dict) else {}
    return {"package_id": metadata.get("package_id"), "package_version": metadata.get("package_version"),
            "package_digest": identity, "definition_status": validation["definition_status"],
            "validation": validation, "review": fields,
            "summary": {"missing_required_values": [r["parameter"] for r in fields["parameters"] if r["required"] and not r["has_default"]],
                        "unresolved_requirements": [r["requirement_id"] for r in fields["requirements"]
                                                    if r["mandatory"] and r["status"] != "checks_declared_not_runtime_verified"],
                        "missing_budgets": [r["budget"] for r in fields["budgets"] if r["state"] == "missing"],
                        "pending_confirmation_items": len(fields["pending_confirmations"])},
            "review_notice": "Finding inventory only. No values filled, requirements removed, package registered, solver or agent launched."}


def review_markdown(report):
    states = {"confirmation_pending": "待确认", "value_declared_not_approval": "有记录值，不代表已确认",
              "recorded_value_confirmation": "已有对应取值的明确确认记录",
              "runtime_input_needed": "运行时需提供，允许域须先确认", "frozen_value_missing": "缺少待冻结值",
              "declared_gap": "明确缺口尚未解决", "no_check": "尚无检查", "diagnostic_only": "仅有诊断检查",
              "checks_declared_not_runtime_verified": "已声明检查，尚非运行验证", "missing": "未填",
              "declared_not_validated_here": "已声明，严格有效性见校验结果"}
    def cell(value):
        if value is None:
            return "未填"
        text = states.get(value, value) if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        return text.replace("|", "\\|").replace("\r", " ").replace("\n", "<br>")
    fields = report["review"]
    lines = ["# 场景包集中审阅表", "", "包：{}，版本：{}，定义状态：{}。".format(
        cell(report["package_id"]), cell(report["package_version"]), cell(report["definition_status"])), "",
        "这是制作期的缺口清单，不是确认记录、运行许可或仿真验收。字段有值或检查已声明，不等于已经核实。", "",
        "## 已记录的作者确认", ""]
    for row in fields["recorded_confirmations"]:
        lines.append("- {}（{}）：{}".format(cell(row["source_ref"]), cell(row["date"]), cell(row["scope"])))
    if not fields["recorded_confirmations"]:
        lines.append("未记录；不从默认值推断作者已确认。")
    sections = [
        ("参数与候选值", ["参数", "值", "单位", "状态", "来源"],
         [[r["parameter"], r["value"], r["unit"], r["state"], r["source_refs"]] for r in fields["parameters"]]),
        ("逐条要求去向", ["要求", "必需", "检查ID", "状态", "缺口"],
         [[r["requirement_id"], r["mandatory"], r["check_ids"], r["status"], r["gap"]] for r in fields["requirements"]]),
        ("需集中确认的事项", ["位置", "问题"], [[r["field"], r["question"]] for r in fields["pending_confirmations"]]),
        ("执行与调查预算", ["预算", "值", "状态"], [[r["budget"], r["value"], r["state"]] for r in fields["budgets"]]),
        ("严格校验发现", ["位置", "类别", "原因"], [[r["field"], r["category"], r["reason"]] for r in report["validation"]["issues"]]),
    ]
    for title, columns, rows in sections:
        lines.extend(["", "## " + title, "", "| " + " | ".join(columns) + " |", "| " + " | ".join(["---"] * len(columns)) + " |"])
        lines.extend("| " + " | ".join(cell(value) for value in row) + " |" for row in rows)
    lines.extend(["", "## 资产和测评缺口", ""])
    lines.extend("- 资产：" + cell(value) for value in fields["asset_gaps"])
    lines.extend("- 测评：" + cell(value) for value in fields["pending_metrics"])
    lines.extend(["", "execution_ready={}；制作审阅不会改变严格校验的结论。".format(report["validation"]["execution_ready"]), ""])
    return "\n".join(lines)
