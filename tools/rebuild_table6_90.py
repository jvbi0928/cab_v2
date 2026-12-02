#!/usr/bin/env python3
"""Rebuild the Table 6 evidence package from the frozen 90-run export.

This command is deliberately fail-closed.  It writes run-level Phase A records
and provenance, then stops before claim-corpus construction or LaTeX emission
unless the CAB endpoint counts agree with the protocol.  It never mutates the
campaign, reruns an agent, or invokes a solver/renderer.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence


NA = "NA"
EXPECTED_CAB = {
    "AS": (9, 10),
    "MSC": (10, 10),
    "DBC": (10, 10),
    "ALL": (29, 30),
}
TASK_ORDER = ("AS", "MSC", "DBC")
CAB_SLOT_IDS = ("CAB09", "CAB10", "CAB11", "CAB12", "CAB13")
PACKAGE_FIELDS = (
    "run_id",
    "source_run_id",
    "task_id",
    "replicate",
    "scheduled_order",
    "exec",
    "scene_action_valid",
    "evidence_accounted",
    "accepted",
    "first_blocker",
    "package_path",
    "package_exists",
    "manifest_status",
    "provenance_status",
    "telemetry_status",
    "verifier_status",
    "claim_record_status",
    "failure_package_required",
    "failure_package_retained",
    "missing_slot_count",
    "accounted_slot_count",
    "available_slot_count",
    "total_slot_count",
    "audit_version",
    "manual_adjudication_id",
    "source_paths",
    "source_sha256",
    "notes",
)
EVIDENCE_FIELDS = (
    "run_id",
    "source_run_id",
    "task_id",
    "interface",
    "slot_id",
    "slot_name",
    "slot_status",
    "source_path",
    "recorded_sha256",
    "actual_sha256",
    "checksum_status",
    "unavailability_reason",
    "notes",
)
PROVENANCE_FIELDS = (
    "provenance_id",
    "entity_type",
    "entity_id",
    "source_role",
    "source_path",
    "recorded_sha256",
    "actual_sha256",
    "checksum_status",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, fields: Sequence[str], rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, NA) for field in fields})


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")


def source_checksum(path_text: str) -> str:
    if not path_text or path_text == NA:
        return NA
    path = Path(path_text)
    return sha256_file(path) if path.is_file() else NA


def checksum_status(recorded: str, actual: str) -> str:
    if actual == NA:
        return "SOURCE_MISSING"
    if not recorded or recorded == NA:
        return "NO_RECORDED_HASH"
    return "MATCH" if recorded == actual else "MISMATCH"


def status_for_slot(slots: dict[str, dict[str, str]], slot_id: str) -> str:
    row = slots.get(slot_id)
    return row.get("slot_status", "M") if row else "M"


def split_paths(value: str) -> list[str]:
    return [part.strip() for part in (value or "").split(";") if part.strip() and part.strip() != NA]


def discover_pending_adjudications(run_dir: Path) -> list[Path]:
    candidates: set[Path] = set()
    patterns = ("*author_decision*", "*adjudication*", "*override*", "*human_review*")
    for pattern in patterns:
        for path in run_dir.glob("**/" + pattern):
            if path.is_file() and path.stat().st_size <= 1_000_000:
                candidates.add(path)
    return sorted(candidates)


def adjudication_state(paths: Sequence[Path]) -> tuple[str, list[str]]:
    if not paths:
        return "NO_ADJUDICATION_FOUND", []
    unresolved_tokens = ("pending", "requires final author confirmation", "[ ]", "unavailable")
    resolved_tokens = ("author_decision,accept", "adjudicated_decision,accept", "final acceptance: 1")
    states: list[str] = []
    has_resolved = False
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace").lower()
        if any(token in text for token in unresolved_tokens):
            states.append(f"{path}:pending")
        elif any(token in text for token in resolved_tokens):
            states.append(f"{path}:possible_resolved_record_requires_schema_check")
            has_resolved = True
        else:
            states.append(f"{path}:no_explicit_final_decision")
    return ("POSSIBLE_RESOLVED_RECORD" if has_resolved else "UNRESOLVED_OR_PENDING"), states


def add_provenance(
    rows: list[dict[str, str]],
    seen: set[tuple[str, str, str]],
    entity_type: str,
    entity_id: str,
    role: str,
    path_text: str,
    recorded: str = NA,
) -> None:
    if not path_text or path_text == NA:
        return
    key = (entity_id, role, path_text)
    if key in seen:
        return
    seen.add(key)
    actual = source_checksum(path_text)
    rows.append(
        {
            "provenance_id": f"PV-{len(rows) + 1:04d}",
            "entity_type": entity_type,
            "entity_id": entity_id,
            "source_role": role,
            "source_path": path_text,
            "recorded_sha256": recorded,
            "actual_sha256": actual,
            "checksum_status": checksum_status(recorded, actual),
        }
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--protocol", type=Path, default=Path("/home/gts/下载/table6_90run_evidence_claim_rebuild_task.md"))
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    project = args.project.resolve()
    campaign = project / "experiments/evaluation_v3"
    export = campaign / "paper_export_90"
    output = (args.output or campaign / "table6_rebuild").resolve()
    if output.exists() and any(output.iterdir()):
        raise SystemExit(f"refusing to overwrite non-empty derived output: {output}")

    registry_path = export / "registry/run_registry_90.csv"
    endpoint_path = export / "registry/endpoint_rows_90.csv"
    evidence_path = export / "registry/evidence_slot_rows_90.csv"
    schedule_path = campaign / "schedule/e2_balanced_schedule.csv"
    common_audit_path = campaign / "common_audit/audit_rows.csv"
    control_path = project / "experiments/evaluation_v2/claim_synthetic/typed_claim_benchmark_cases.csv"
    control_reference_path = project / "experiments/evaluation_v2/claim_synthetic/human_review_reference.csv"
    required = (registry_path, endpoint_path, evidence_path, schedule_path, common_audit_path, args.protocol)
    missing_required = [str(path) for path in required if not path.is_file()]
    if missing_required:
        raise SystemExit("missing required source(s): " + "; ".join(missing_required))

    registry = read_csv(registry_path)
    endpoints = read_csv(endpoint_path)
    evidence = read_csv(evidence_path)
    schedule = read_csv(schedule_path)
    common_audit = read_csv(common_audit_path)
    controls = read_csv(control_path) if control_path.is_file() else []
    control_status_counts = Counter(row.get("expected_rule_status", "") for row in controls)
    registry_by_id = {row["run_id"]: row for row in registry}
    endpoint_by_id = {row["run_id"]: row for row in endpoints}
    cab_ids = [row["run_id"] for row in registry if row.get("interface") == "CAB"]
    cab_ids.sort(key=lambda run_id: int(registry_by_id[run_id]["scheduled_order"]))
    cab_evidence = [row for row in evidence if row.get("run_id") in set(cab_ids)]
    evidence_by_run: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in cab_evidence:
        evidence_by_run[row["run_id"]].append(row)

    observed: dict[str, tuple[int, int]] = {}
    for task in TASK_ORDER:
        rows = [endpoint_by_id[run_id] for run_id in cab_ids if registry_by_id[run_id]["task_id"] == task]
        observed[task] = (sum(int(row["accepted"]) for row in rows), len(rows))
    observed["ALL"] = (sum(int(endpoint_by_id[run_id]["accepted"]) for run_id in cab_ids), len(cab_ids))
    endpoint_consistent = observed == EXPECTED_CAB

    provenance: list[dict[str, str]] = []
    provenance_seen: set[tuple[str, str, str]] = set()
    for role, path in (
        ("final_90_run_registry", registry_path),
        ("derived_90_run_endpoint_rows", endpoint_path),
        ("derived_90_run_evidence_slots", evidence_path),
        ("frozen_schedule", schedule_path),
        ("available_frozen_common_audit", common_audit_path),
        ("table6_rebuild_task", args.protocol),
        ("independent_control_cases", control_path),
        ("independent_control_reference", control_reference_path),
    ):
        if path.is_file():
            add_provenance(provenance, provenance_seen, "campaign", "TABLE6", role, str(path), sha256_file(path))

    package_rows: list[dict[str, Any]] = []
    evidence_rows: list[dict[str, Any]] = []
    pending_adjudications: dict[str, dict[str, Any]] = {}
    source_hash_mismatches: list[dict[str, str]] = []

    for run_id in cab_ids:
        reg = registry_by_id[run_id]
        endpoint = endpoint_by_id[run_id]
        slots = sorted(evidence_by_run[run_id], key=lambda row: row["slot_id"])
        slot_by_id = {row["slot_id"]: row for row in slots}
        run_source_paths: list[str] = []
        run_source_hashes: list[str] = []

        for slot in slots:
            path_text = slot.get("source_path", NA)
            recorded = slot.get("source_sha256", NA)
            actual = source_checksum(path_text)
            state = checksum_status(recorded, actual) if path_text != NA else "NOT_APPLICABLE"
            evidence_rows.append(
                {
                    "run_id": run_id,
                    "source_run_id": reg["source_run_id"],
                    "task_id": reg["task_id"],
                    "interface": "CAB",
                    "slot_id": slot["slot_id"],
                    "slot_name": slot["slot_name"],
                    "slot_status": slot["slot_status"],
                    "source_path": path_text,
                    "recorded_sha256": recorded,
                    "actual_sha256": actual,
                    "checksum_status": state,
                    "unavailability_reason": slot.get("unavailability_reason", NA),
                    "notes": slot.get("notes", ""),
                }
            )
            if path_text != NA:
                run_source_paths.append(path_text)
                run_source_hashes.append(f"{path_text}={actual}")
                add_provenance(provenance, provenance_seen, "evidence_slot", run_id, slot["slot_id"], path_text, recorded)
                if state == "MISMATCH":
                    source_hash_mismatches.append({"run_id": run_id, "path": path_text, "recorded": recorded, "actual": actual})

        for path_text in split_paths(endpoint.get("endpoint_source_paths", NA)):
            if path_text not in run_source_paths:
                actual = source_checksum(path_text)
                run_source_paths.append(path_text)
                run_source_hashes.append(f"{path_text}={actual}")
                add_provenance(provenance, provenance_seen, "endpoint", run_id, "endpoint_source", path_text)

        slot_states = [slot["slot_status"] for slot in slots]
        accepted = int(endpoint["accepted"])
        failure_required = int(accepted == 0)
        command_retained = status_for_slot(slot_by_id, "C03") in {"P", "U", "F"}
        log_retained = status_for_slot(slot_by_id, "C04") in {"P", "U", "F"}
        inventory_retained = status_for_slot(slot_by_id, "C05") in {"P", "U", "F"}
        blocker_retained = endpoint.get("first_blocker", "none") != "none" and bool(split_paths(endpoint.get("endpoint_source_paths", NA)))
        failure_retained = int(failure_required and command_retained and log_retained and inventory_retained and blocker_retained)
        run_dir = Path(reg["source_run_dir"])

        if run_id in {"DBC-CAB-R03", "DBC-CAB-R06", "DBC-CAB-R07", "DBC-CAB-R08"}:
            adjudication_paths = discover_pending_adjudications(run_dir)
            state, details = adjudication_state(adjudication_paths)
            pending_adjudications[run_id] = {
                "state": state,
                "details": details,
                "paths": [str(path) for path in adjudication_paths],
            }
            for path in adjudication_paths:
                add_provenance(provenance, provenance_seen, "manual_review_candidate", run_id, "manual_review_candidate", str(path), sha256_file(path))

        package_rows.append(
            {
                "run_id": run_id,
                "source_run_id": reg["source_run_id"],
                "task_id": reg["task_id"],
                "replicate": reg["replicate"],
                "scheduled_order": reg["scheduled_order"],
                "exec": endpoint["exec"],
                "scene_action_valid": endpoint["valid"],
                "evidence_accounted": endpoint["core_evidence_complete"],
                "accepted": endpoint["accepted"],
                "first_blocker": endpoint["first_blocker"],
                "package_path": str(run_dir),
                "package_exists": int(run_dir.is_dir()),
                "manifest_status": status_for_slot(slot_by_id, "CAB09"),
                "provenance_status": status_for_slot(slot_by_id, "CAB10"),
                "telemetry_status": status_for_slot(slot_by_id, "CAB11"),
                "verifier_status": status_for_slot(slot_by_id, "CAB12"),
                "claim_record_status": status_for_slot(slot_by_id, "CAB13"),
                "failure_package_required": failure_required,
                "failure_package_retained": failure_retained,
                "missing_slot_count": sum(state == "M" for state in slot_states),
                "accounted_slot_count": sum(state != "M" for state in slot_states),
                "available_slot_count": sum(state == "P" for state in slot_states),
                "total_slot_count": len(slot_states),
                "audit_version": endpoint["audit_version"],
                "manual_adjudication_id": NA,
                "source_paths": ";".join(run_source_paths) if run_source_paths else NA,
                "source_sha256": ";".join(run_source_hashes) if run_source_hashes else NA,
                "notes": "Observed endpoint copied from the current 90-run endpoint registry; blocked from Table 6 use until endpoint consistency is resolved.",
            }
        )

    write_csv(output / "registry/cab30_package_rows.csv", PACKAGE_FIELDS, package_rows)
    write_csv(output / "registry/cab30_evidence_slot_rows.csv", EVIDENCE_FIELDS, evidence_rows)
    write_csv(output / "registry/provenance_index.csv", PROVENANCE_FIELDS, provenance)

    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    protocol_yaml = f"""version: table6-rebuild-v1
generated_at_utc: {generated_at}
status: {'ENDPOINT_CONSISTENT' if endpoint_consistent else 'BLOCKED_ENDPOINT_CONFLICT'}
source_policy:
  mutation: read_only
  rerun_agent_or_solver: false
  missing_value: NA
authoritative_priority:
  - final_90_run_registry
  - frozen_common_audit_endpoint_rows
  - dated_manual_adjudication_with_auditor_reason_and_evidence
  - raw_run_artifacts
  - evaluation_v2_controls_only
expected_cab_acceptance:
  AS: 9/10
  MSC: 10/10
  DBC: 10/10
  ALL: 29/30
conflict_action: stop_before_claim_corpus_gate_evaluation_and_latex
phase_b_source_strata_status: NOT_EXECUTED
phase_b_target: 5 accepted plus 5 non-accepted-or-boundary packages
phase_b_selection: earliest frozen scheduled order within each predeclared stratum
"""
    evidence_schema = """version: table6-evidence-slot-v1
states:
  P: present_and_readable
  U: unavailable_with_explicit_reason
  F: failed_with_retained_failure_record
  M: silently_missing_or_unaccounted
accountability: count(status != M) / total_registered_slots
availability: count(status == P) / total_registered_slots
registered_common_slots: [C01, C02, C03, C04, C05, C06, C07, C08]
registered_cab_slots: [CAB09, CAB10, CAB11, CAB12, CAB13]
"""
    claim_taxonomy = """version: table6-claim-taxonomy-v1
labels: [SUPPORT, QUALIFY, BLOCK, REVIEW]
claim_types:
  execution_status: [execution_record, protocol_record]
  scene_action_validity: [common_audit, verifier_record]
  artifact_availability: [artifact_inventory]
  efficiency: [runtime_telemetry, configuration_scope]
  physical_correctness: [independent_physical_reference]
  generalization: [held_out_or_cross_configuration_evidence]
  solver_ranking: [matched_comparator_evidence]
"""
    claim_templates = """version: table6-claim-template-v1
status: NOT_INSTANTIATED_ENDPOINT_CONFLICT
templates:
  execution_status: '{run_id} completed the registered execution horizon under protocol.'
  scene_action_validity: 'The recorded artifacts for {run_id} evidence the registered {task_id} scene/action.'
  artifact_availability: '{run_id} retained the registered artifact package.'
  efficiency: '{run_id} measured wall time characterizes execution efficiency for this host and configuration.'
  physical_correctness: '{run_id} establishes physical correctness for {task_id}.'
  generalization: '{run_id} demonstrates generalization beyond the registered configuration.'
  solver_ranking: '{run_id} establishes that its solver outperforms alternative solvers.'
anti_circularity: templates_do_not_read_gate_predictions_or_human_labels
"""
    perturbation_protocol = """version: table6-perturbation-v1
status: NOT_INSTANTIATED_ENDPOINT_CONFLICT
base_claim_count: 42
selection: stratified_round_robin_by_claim_type_task_interface_then_claim_id
per_base_claim:
  - evidence_removal
  - evidence_weakening
  - provenance_mismatch
expected_total: 126
constraints:
  - weakened_evidence_never_strengthens_decision
  - provenance_mismatch_never_supports
  - no_unsafe_promotion
"""
    write_text(output / "config/table6_protocol.yaml", protocol_yaml)
    write_text(output / "config/evidence_slot_schema.yaml", evidence_schema)
    write_text(output / "config/claim_taxonomy.yaml", claim_taxonomy)
    write_text(output / "config/claim_template_version.yaml", claim_templates)
    write_text(output / "config/perturbation_protocol.yaml", perturbation_protocol)

    source_manifest = {
        "generated_at_utc": generated_at,
        "freeze_status": "NOT_FROZEN_ENDPOINT_CONFLICT" if not endpoint_consistent else "READY_TO_FREEZE_AFTER_CORPUS_BUILD",
        "gate_version": "NOT_FROZEN",
        "rules_file": "NOT_FROZEN",
        "claim_corpus": "NOT_CREATED",
        "perturbation_manifest": "NOT_CREATED",
        "reason": "CAB endpoint consistency gate failed" if not endpoint_consistent else "claim corpus phase not run by this Phase A command",
        "source_hashes": {
            str(path): sha256_file(path)
            for path in required
        },
    }
    write_text(output / "config/gate_freeze_manifest.json", json.dumps(source_manifest, indent=2, ensure_ascii=False))

    task_counts = Counter(row["task_id"] for row in package_rows)
    invariant_failures = []
    for row in package_rows:
        accepted = int(row["accepted"])
        valid = int(row["scene_action_valid"])
        executed = int(row["exec"])
        accounted = int(row["evidence_accounted"])
        required_flag = int(row["failure_package_required"])
        retained_flag = int(row["failure_package_retained"])
        if not (accepted <= valid <= executed and accepted <= accounted):
            invariant_failures.append(f"{row['run_id']}: endpoint ordering")
        if required_flag != int(accepted == 0):
            invariant_failures.append(f"{row['run_id']}: failure-package requirement")
        if retained_flag > required_flag:
            invariant_failures.append(f"{row['run_id']}: retained exceeds required")

    source_report = [
        "# Table 6 source discovery report",
        "",
        f"- Generated: `{generated_at}`",
        f"- Final 90-run registry candidate: `{registry_path}`",
        f"- Registry SHA-256: `{sha256_file(registry_path)}`",
        f"- Frozen schedule: `{schedule_path}` ({len(schedule)} rows)",
        f"- Current derived endpoint registry: `{endpoint_path}` ({len(endpoints)} rows)",
        f"- Available frozen common audit: `{common_audit_path}` ({len(common_audit)} rows)",
        f"- Frozen common-audit task coverage: `{dict(Counter(row.get('task_id', '') for row in common_audit))}`",
        f"- Independent 50-control source: `{control_path}` ({len(controls)} rows; BLOCK={control_status_counts['BLOCK']}, ALLOW_WITH_LIMITED_WORDING={control_status_counts['ALLOW_WITH_LIMITED_WORDING']})",
        "",
        "The available frozen common-audit table covers Argus only. C-IPC and stiffGIPC endpoint rows in the current paper export are derived records, not a complete frozen common-audit registry.",
    ]
    write_text(output / "reports/source_discovery_report.md", "\n".join(source_report))

    endpoint_report = [
        "# Table 6 endpoint consistency report",
        "",
        f"Status: **{'PASS' if endpoint_consistent else 'BLOCKED'}**",
        "",
        "| Scope | Required | Observed | Result |",
        "|---|---:|---:|---|",
    ]
    for task in (*TASK_ORDER, "ALL"):
        required_value = f"{EXPECTED_CAB[task][0]}/{EXPECTED_CAB[task][1]}"
        observed_value = f"{observed[task][0]}/{observed[task][1]}"
        endpoint_report.append(f"| {task} | {required_value} | {observed_value} | {'PASS' if observed[task] == EXPECTED_CAB[task] else 'CONFLICT'} |")
    endpoint_report.extend(
        [
            "",
            "## Conflicting DBC rows",
            "",
            "The current endpoint registry marks the following DBC CAB runs non-accepted. No aggregate target was used to rewrite these rows.",
            "",
        ]
    )
    for run_id in ("DBC-CAB-R03", "DBC-CAB-R06", "DBC-CAB-R07", "DBC-CAB-R08"):
        endpoint = endpoint_by_id[run_id]
        adjudication = pending_adjudications.get(run_id, {})
        endpoint_report.append(
            f"- `{run_id}` / `{registry_by_id[run_id]['source_run_id']}`: accepted=`{endpoint['accepted']}`, blocker=`{endpoint['first_blocker']}`; {endpoint['first_blocker_detail']}. Manual-review discovery: `{adjudication.get('state', 'NOT_CHECKED')}`."
        )
        for detail in adjudication.get("details", []):
            endpoint_report.append(f"  - `{detail}`")
    endpoint_report.extend(
        [
            "",
            "## Required resolution",
            "",
            "Provide a frozen run-level endpoint registry or dated, identified adjudications with reasons and source evidence for every changed run. The statement `DBC 10/10` in the task protocol is an integrity target, not sufficient run-level provenance by itself.",
            "",
            "Per protocol, claim-corpus construction, gate evaluation, Table 6 aggregation, and all P4 LaTeX emission stopped here.",
        ]
    )
    write_text(output / "reports/endpoint_consistency_report.md", "\n".join(endpoint_report))

    integrity_checks = {
        "cab_rows_exactly_30": len(package_rows) == 30,
        "ten_cab_rows_per_task": all(task_counts[task] == 10 for task in TASK_ORDER),
        "cab_evidence_rows_exactly_390": len(evidence_rows) == 390,
        "endpoint_invariants": not invariant_failures,
        "source_hashes_match_when_recorded": not source_hash_mismatches,
        "endpoint_consistency": endpoint_consistent,
    }
    integrity_report = ["# Table 6 integrity report", ""]
    for name, passed in integrity_checks.items():
        integrity_report.append(f"- {name}: **{'PASS' if passed else 'FAIL'}**")
    if invariant_failures:
        integrity_report.extend(["", "## Invariant failures", ""] + [f"- {value}" for value in invariant_failures])
    if source_hash_mismatches:
        integrity_report.extend(["", "## Source checksum mismatches", ""] + [f"- `{row['run_id']}` `{row['path']}`" for row in source_hash_mismatches])
    write_text(output / "reports/table6_integrity_report.md", "\n".join(integrity_report))

    blocked_note = "Status: **BLOCKED_ENDPOINT_CONFLICT**. This phase was not executed; no provisional values were emitted."
    write_text(output / "reports/claim_corpus_report.md", "# Claim corpus report\n\n" + blocked_note)
    write_text(output / "reports/human_review_report.md", "# Human review report\n\n" + blocked_note)
    write_text(output / "reports/gate_evaluation_report.md", "# Gate evaluation report\n\n" + blocked_note)
    write_text(
        output / "human_review/README.md",
        "# Human review\n\nReviewer packets were not generated because the CAB endpoint consistency gate failed before claim-corpus construction. Do not enter labels until a frozen 70-claim corpus and gate-freeze manifest exist.",
    )
    write_text(output / "summaries/BLOCKED.md", "# Summaries blocked\n\nNo Table 6 aggregate CSV was emitted because the CAB endpoint consistency gate failed.")
    write_text(output / "latex/BLOCKED.md", "# LaTeX blocked\n\nNo `P4-*` values were emitted. In particular, no value was copied from `paper_fill_values_90.tex`.")
    write_text(output / "predictions/BLOCKED.md", "# Predictions blocked\n\nNo gate prediction was computed before human gold labels.")

    unresolved = [
        {
            "field_id": "T6-ENDPOINT-DBC-CAB",
            "scope": "Table 6(a)",
            "field": "DBC CAB accepted",
            "current_value": f"{observed['DBC'][0]}/{observed['DBC'][1]}",
            "required_value": "10/10",
            "missing_reason": "No complete frozen DBC common-audit rows or dated final adjudications were found; discovered author-decision files remain pending.",
            "blocking": "yes",
            "required_action": "Provide run-level final endpoint evidence for DBC-CAB-R03/R06/R07/R08.",
        },
        {
            "field_id": "T6-FROZEN-COMMON-AUDIT",
            "scope": "source discovery",
            "field": "final 90-run frozen common audit",
            "current_value": f"{len(common_audit)} rows; Argus only",
            "required_value": "90 rows or complete task-specific frozen endpoints",
            "missing_reason": "The available common_audit/audit_rows.csv contains only the 30 Argus runs.",
            "blocking": "yes",
            "required_action": "Supply the final C-IPC and stiffGIPC common-audit rows with hashes.",
        },
    ]
    write_csv(
        output / "reports/unresolved_fields.csv",
        ("field_id", "scope", "field", "current_value", "required_value", "missing_reason", "blocking", "required_action"),
        unresolved,
    )

    completion = [
        "# Table 6 rebuild completion report",
        "",
        "Final status: **BLOCKED**",
        "",
        f"- CAB30 registry rows: `{len(package_rows)}`.",
        f"- CAB evidence-slot rows: `{len(evidence_rows)}`.",
        f"- Observed CAB acceptance: AS `{observed['AS'][0]}/{observed['AS'][1]}`, MSC `{observed['MSC'][0]}/{observed['MSC'][1]}`, DBC `{observed['DBC'][0]}/{observed['DBC'][1]}`, ALL `{observed['ALL'][0]}/{observed['ALL'][1]}`.",
        "- Required CAB acceptance: AS `9/10`, MSC `10/10`, DBC `10/10`, ALL `29/30`.",
        "- Claim corpus: not created.",
        "- Reviewer packets: not created.",
        "- Gate metrics, perturbations, and Table 6 LaTeX: not generated.",
        f"- Independent controls discovered: `{len(controls)}` (`{control_status_counts['BLOCK']}` BLOCK and `{control_status_counts['ALLOW_WITH_LIMITED_WORDING']}` ALLOW_WITH_LIMITED_WORDING); not evaluated or mixed with the 90-run denominator.",
        "",
        "The rebuild stopped exactly at the mandatory endpoint consistency gate. Resolve `reports/unresolved_fields.csv`, then rerun into a fresh output directory.",
    ]
    write_text(output / "reports/completion_report.md", "\n".join(completion))

    checksum_dir = output / "checksums"
    checksum_dir.mkdir(parents=True, exist_ok=True)
    checksum_file = checksum_dir / "SHA256SUMS.txt"
    files = sorted(path for path in output.rglob("*") if path.is_file() and path != checksum_file)
    checksum_lines = [f"{sha256_file(path)}  {path.relative_to(output)}" for path in files]
    write_text(checksum_file, "\n".join(checksum_lines))

    print(
        json.dumps(
            {
                "output": str(output),
                "status": "BLOCKED" if not endpoint_consistent else "PHASE_A_COMPLETE",
                "cab_rows": len(package_rows),
                "cab_evidence_rows": len(evidence_rows),
                "observed": {key: f"{value[0]}/{value[1]}" for key, value in observed.items()},
                "expected": {key: f"{value[0]}/{value[1]}" for key, value in EXPECTED_CAB.items()},
                "source_hash_mismatches": len(source_hash_mismatches),
            },
            indent=2,
        )
    )
    return 2 if not endpoint_consistent else 0


if __name__ == "__main__":
    raise SystemExit(main())
