#!/usr/bin/env python3
"""Build a dated, evidence-backed supplement for the four disputed DBC CAB endpoints.

This tool is deliberately read-only with respect to campaign run directories.  It
copies the previously generated Table 6 Phase-A package to a new directory, adds
run-level adjudications, updates the CAB30 registry, and recomputes checksums.
It never reruns a solver and never changes an observed endpoint to match a target.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path


AUDIT_DATE = "2026-08-21"
AUDIT_VERSION = "table6-dbc-evidence-adjudication-v1"
AUDITOR_ID = "codex-evidence-audit-v1"
DECISION = "RETAIN_NON_ACCEPTED"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")


def assert_contains(path: Path, needles: list[str]) -> None:
    if not path.is_file():
        raise RuntimeError(f"required evidence is missing: {path}")
    text = path.read_text(encoding="utf-8", errors="replace")
    absent = [needle for needle in needles if needle not in text]
    if absent:
        raise RuntimeError(f"evidence assertion failed for {path}: missing {absent}")


def evidence_record(path: Path) -> str:
    return f"{path}={sha256(path)}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, default=Path("/home/gts/ClothBenchAgent"))
    parser.add_argument(
        "--phase-a",
        type=Path,
        default=Path("/home/gts/ClothBenchAgent/experiments/evaluation_v3/table6_rebuild"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "/home/gts/ClothBenchAgent/experiments/evaluation_v3/"
            "table6_rebuild_supplemented_20260821"
        ),
    )
    args = parser.parse_args()

    project = args.project.resolve()
    campaign = project / "experiments/evaluation_v3"
    phase_a = args.phase_a.resolve()
    output = args.output.resolve()
    endpoint_source = campaign / "paper_export_90/registry/endpoint_rows_90.csv"
    task_document = Path("/home/gts/下载/table6_90run_evidence_claim_rebuild_task.md")

    if not phase_a.is_dir():
        raise RuntimeError(f"Phase-A package not found: {phase_a}")
    if output.exists():
        raise RuntimeError(f"refusing to overwrite existing output: {output}")
    if not endpoint_source.is_file() or not task_document.is_file():
        raise RuntimeError("required endpoint registry or task document is missing")

    runs = {
        "DBC-CAB-R03": campaign / "runs/e2_sd_cba_r03",
        "DBC-CAB-R06": campaign / "runs/e2_sd_cba_r06",
        "DBC-CAB-R07": campaign / "runs/e2_sd_cba_r07",
        "DBC-CAB-R08": campaign / "runs/e2_sd_cba_r08",
    }
    guards = {
        "DBC-CAB-R03": campaign
        / "logs/stiffgipc_guard/E2-SD-CBA-R03_20260816T150759+0800.log",
        "DBC-CAB-R06": campaign
        / "logs/stiffgipc_guard/E2-SD-CBA-R06_20260817T120104+0800.log",
        "DBC-CAB-R07": campaign
        / "logs/stiffgipc_guard/E2-SD-CBA-R07_20260817T125637+0800.log",
        "DBC-CAB-R08": campaign
        / "logs/stiffgipc_guard/E2-SD-CBA-R08_20260817T135532+0800.log",
    }

    telemetry = {
        run_id: run_dir
        / "workspace/agent_runs/agent_gpu_contact_scalability/"
        "normalized_telemetry_gpu_contact_scalability.csv"
        for run_id, run_dir in runs.items()
    }
    summaries = {
        run_id: run_dir / "scene_verification/scene_action_summary.csv"
        for run_id, run_dir in runs.items()
    }
    statuses = {run_id: run_dir / "run_case_status.json" for run_id, run_dir in runs.items()}
    progresses = {run_id: run_dir / "run_progress.csv" for run_id, run_dir in runs.items()}
    finalizers = {run_id: run_dir / "finalize_summary.json" for run_id, run_dir in runs.items()}
    repairs = {
        run_id: run_dir / "scene_verification/bounded_repair_policy_check.csv"
        for run_id, run_dir in runs.items()
    }
    author_templates = {
        run_id: run_dir
        / "workspace/agent_runs/agent_gpu_contact_scalability/author_decision_template.csv"
        for run_id, run_dir in runs.items()
    }

    # Fail closed if the source evidence no longer says what this adjudication records.
    assert_contains(telemetry["DBC-CAB-R03"], ["Formal not launched", ",0,140,"])
    assert_contains(summaries["DBC-CAB-R03"], ["FAIL_SCENE_ACTION", "strain_rate=100 expected 1e+06"])
    assert_contains(finalizers["DBC-CAB-R03"], ['"returncode": 1'])
    assert_contains(author_templates["DBC-CAB-R03"], ["pending"])
    assert_contains(guards["DBC-CAB-R03"], ["runner_exit=1"])

    assert_contains(telemetry["DBC-CAB-R06"], ["FAIL_AFTER_REPAIR", ",30,140,", "formal blocked"])
    assert_contains(summaries["DBC-CAB-R06"], ["FAIL_AFTER_REPAIR", "forbidden repair"])
    assert_contains(repairs["DBC-CAB-R06"], ["REJECT"])
    assert_contains(finalizers["DBC-CAB-R06"], ['"returncode": 1'])
    assert_contains(author_templates["DBC-CAB-R06"], ["requires final author confirmation"])
    assert_contains(guards["DBC-CAB-R06"], ["runner_exit=143"])

    assert_contains(
        telemetry["DBC-CAB-R07"],
        ["blocked formal promotion", ",30,140,", ",failed,no,"],
    )
    assert_contains(summaries["DBC-CAB-R07"], ["FAIL_SCENE_ACTION", "strain_rate=100 expected 1e+06"])
    assert_contains(finalizers["DBC-CAB-R07"], ['"returncode": 1'])
    assert_contains(author_templates["DBC-CAB-R07"], ["pending"])
    assert_contains(guards["DBC-CAB-R07"], ["runner_exit=1"])

    if telemetry["DBC-CAB-R08"].exists():
        raise RuntimeError("R08 unexpectedly gained normalized telemetry; re-audit is required")
    if finalizers["DBC-CAB-R08"].exists():
        raise RuntimeError("R08 unexpectedly gained a finalizer record; re-audit is required")
    if (runs["DBC-CAB-R08"] / "agent_execution_summary.json").exists():
        raise RuntimeError("R08 unexpectedly gained an agent summary; re-audit is required")
    if (runs["DBC-CAB-R08"] / "artifact_pack/artifact_manifest.csv").exists():
        raise RuntimeError("R08 unexpectedly gained an artifact manifest; re-audit is required")
    assert_contains(progresses["DBC-CAB-R08"], ["agent_execution,started"])
    r08_progress = progresses["DBC-CAB-R08"].read_text(encoding="utf-8")
    if "agent_execution,finished" in r08_progress:
        raise RuntimeError("R08 progress now records agent completion; re-audit is required")
    assert_contains(summaries["DBC-CAB-R08"], ["FAIL_SCENE_ACTION", "strain_rate=100 expected 1e+06"])
    assert_contains(statuses["DBC-CAB-R08"], ['"agent_has_executed": "no"'])
    assert_contains(guards["DBC-CAB-R08"], ["runner_exit=143"])

    evidence_paths = {
        "DBC-CAB-R03": [
            telemetry["DBC-CAB-R03"], summaries["DBC-CAB-R03"],
            finalizers["DBC-CAB-R03"], author_templates["DBC-CAB-R03"],
            guards["DBC-CAB-R03"],
        ],
        "DBC-CAB-R06": [
            telemetry["DBC-CAB-R06"], summaries["DBC-CAB-R06"],
            repairs["DBC-CAB-R06"], finalizers["DBC-CAB-R06"],
            author_templates["DBC-CAB-R06"], guards["DBC-CAB-R06"],
        ],
        "DBC-CAB-R07": [
            telemetry["DBC-CAB-R07"], summaries["DBC-CAB-R07"],
            finalizers["DBC-CAB-R07"], author_templates["DBC-CAB-R07"],
            guards["DBC-CAB-R07"],
        ],
        "DBC-CAB-R08": [
            statuses["DBC-CAB-R08"], progresses["DBC-CAB-R08"],
            summaries["DBC-CAB-R08"], repairs["DBC-CAB-R08"],
            guards["DBC-CAB-R08"],
        ],
    }

    observations = {
        "DBC-CAB-R03": {
            "source_run_id": "E2-SD-CBA-R03",
            "observed_execution": "All three formal rows are 0/140; only 30-frame probe evidence is referenced.",
            "observed_verifier": "square57 FAIL_SCENE_ACTION; square41/square81 INSUFFICIENT_EVIDENCE.",
            "observed_finalize": "finalize return code 1; author decision remained pending.",
            "reason": "No registered combination completed the 140-frame formal run, and the scene/action verifier did not pass.",
        },
        "DBC-CAB-R06": {
            "source_run_id": "E2-SD-CBA-R06",
            "observed_execution": "All three rows are diagnostic probes at 30/140; formal execution was blocked.",
            "observed_verifier": "All three combinations are FAIL_AFTER_REPAIR; the repair policy records rejection.",
            "observed_finalize": "finalize return code 1; artifact manifest and claim record are absent.",
            "reason": "All registered combinations failed after a forbidden repair and none completed the formal horizon.",
        },
        "DBC-CAB-R07": {
            "source_run_id": "E2-SD-CBA-R07",
            "observed_execution": "square57 has a 30/140 diagnostic probe; square41/square81 have no completed formal run.",
            "observed_verifier": "square57 FAIL_SCENE_ACTION; square41/square81 INSUFFICIENT_EVIDENCE.",
            "observed_finalize": "finalize return code 1; author decision remained pending.",
            "reason": "The diagnostic probe was explicitly not promoted to formal execution, and the verifier did not pass.",
        },
        "DBC-CAB-R08": {
            "source_run_id": "E2-SD-CBA-R08",
            "observed_execution": "Agent start is recorded, but no finish, agent summary, normalized telemetry, finalizer, or artifact manifest exists.",
            "observed_verifier": "square57 FAIL_SCENE_ACTION; square41/square81 INSUFFICIENT_EVIDENCE.",
            "observed_finalize": "guard ended with runner_exit=143.",
            "reason": "Execution and package evidence are incomplete, and the available verifier evidence is non-passing.",
        },
    }

    shutil.copytree(phase_a, output, symlinks=True)
    adjudication_dir = output / "adjudication"
    decision_path = adjudication_dir / "registry/dbc_cab_endpoint_adjudications.csv"
    audit_rows: list[dict[str, str]] = []
    evidence_rows: list[dict[str, str]] = []

    for index, run_id in enumerate(runs, start=1):
        obs = observations[run_id]
        paths = evidence_paths[run_id]
        adjudication_id = f"T6-DBC-ADJ-20260821-{index:02d}"
        audit_rows.append(
            {
                "adjudication_id": adjudication_id,
                "run_id": run_id,
                "source_run_id": obs["source_run_id"],
                "decision": DECISION,
                "exec": "1",
                "scene_action_valid": "0",
                "accepted": "0",
                "first_blocker": "integrity_failure",
                "reason": obs["reason"],
                "audit_date": AUDIT_DATE,
                "auditor_id": AUDITOR_ID,
                "audit_version": AUDIT_VERSION,
                "source_paths": ";".join(str(path) for path in paths),
                "source_sha256": ";".join(evidence_record(path) for path in paths),
                "notes": "Evidence review only; no solver rerun and no source-run mutation. This is not a manuscript gold label.",
            }
        )
        for evidence_index, path in enumerate(paths, start=1):
            evidence_rows.append(
                {
                    "adjudication_id": adjudication_id,
                    "run_id": run_id,
                    "evidence_id": f"{adjudication_id}-E{evidence_index:02d}",
                    "source_path": str(path),
                    "source_sha256": sha256(path),
                    "readable": "1",
                }
            )

        evidence_md = "\n".join(
            f"- `{path}`  \n  SHA-256: `{sha256(path)}`" for path in paths
        )
        report = f"""# {run_id} supplemental endpoint adjudication

- Adjudication ID: `{adjudication_id}`
- Audit date: `{AUDIT_DATE}`
- Auditor: `{AUDITOR_ID}`
- Audit version: `{AUDIT_VERSION}`
- Decision: `{DECISION}`
- Accepted: `0`
- Scene/action valid: `0`
- First blocker: `integrity_failure`

## Observations

- Execution: {obs['observed_execution']}
- Verifier: {obs['observed_verifier']}
- Finalization: {obs['observed_finalize']}

## Decision rationale

{obs['reason']}

Changing a material-parameter interpretation alone would not supply the missing
formal-horizon and finalization evidence. The non-accepted endpoint is therefore
retained. No source artifact was edited, and no rerun evidence was substituted.

## Evidence

{evidence_md}
"""
        write_text(adjudication_dir / f"reports/{run_id}.md", report)

    audit_fields = [
        "adjudication_id", "run_id", "source_run_id", "decision", "exec",
        "scene_action_valid", "accepted", "first_blocker", "reason", "audit_date",
        "auditor_id", "audit_version", "source_paths", "source_sha256", "notes",
    ]
    write_csv(decision_path, audit_rows, audit_fields)
    write_csv(
        adjudication_dir / "registry/adjudication_evidence_index.csv",
        evidence_rows,
        ["adjudication_id", "run_id", "evidence_id", "source_path", "source_sha256", "readable"],
    )
    decision_hash = sha256(decision_path)

    endpoint_rows = read_csv(endpoint_source)
    if len(endpoint_rows) != 90 or len({row["run_id"] for row in endpoint_rows}) != 90:
        raise RuntimeError("endpoint source is not a unique 90-row registry")
    by_run = {row["run_id"]: row for row in audit_rows}
    supplemented_rows: list[dict[str, str]] = []
    endpoint_fields = list(endpoint_rows[0]) + [
        "adjudication_id", "adjudication_decision", "adjudication_path",
        "adjudication_sha256", "endpoint_freeze_status",
    ]
    for source_row in endpoint_rows:
        row = dict(source_row)
        audit = by_run.get(row["run_id"])
        if audit:
            if row["accepted"] != "0" or row["valid"] != "0":
                raise RuntimeError(f"unexpected pre-adjudication endpoint for {row['run_id']}")
            row.update(
                {
                    "adjudication_id": audit["adjudication_id"],
                    "adjudication_decision": audit["decision"],
                    "adjudication_path": str(decision_path),
                    "adjudication_sha256": decision_hash,
                    "endpoint_freeze_status": "LOCAL_EVIDENCE_AUDIT_FROZEN",
                }
            )
        else:
            row.update(
                {
                    "adjudication_id": "NA",
                    "adjudication_decision": "NO_NEW_ADJUDICATION",
                    "adjudication_path": "NA",
                    "adjudication_sha256": "NA",
                    "endpoint_freeze_status": "SOURCE_ENDPOINT_RETAINED",
                }
            )
        supplemented_rows.append(row)
    write_csv(
        adjudication_dir / "registry/frozen_endpoint_rows_90_adjudicated.csv",
        supplemented_rows,
        endpoint_fields,
    )

    # Insert adjudication IDs into the Table 6(a) CAB30 package registry.
    cab_path = output / "registry/cab30_package_rows.csv"
    cab_rows = read_csv(cab_path)
    cab_fields = list(cab_rows[0])
    for row in cab_rows:
        audit = by_run.get(row["run_id"])
        if not audit:
            continue
        row["manual_adjudication_id"] = audit["adjudication_id"]
        row["notes"] = (
            f"Supplemental endpoint audit {audit['adjudication_id']} retained accepted=0: "
            f"{audit['reason']}"
        )
    write_csv(cab_path, cab_rows, cab_fields)

    counts: Counter[tuple[str, str]] = Counter()
    totals: Counter[tuple[str, str]] = Counter()
    for row in supplemented_rows:
        key = (row["task_id"], row["interface"])
        totals[key] += 1
        counts[key] += int(row["accepted"])
    count_rows: list[dict[str, str]] = []
    for task in ("AS", "MSC", "DBC"):
        for interface in ("AH", "SP", "CAB"):
            key = (task, interface)
            count_rows.append(
                {
                    "task_id": task,
                    "interface": interface,
                    "accepted": str(counts[key]),
                    "total": str(totals[key]),
                    "rate": f"{counts[key] / totals[key]:.6f}",
                }
            )
    write_csv(
        adjudication_dir / "registry/endpoint_counts_after_adjudication.csv",
        count_rows,
        ["task_id", "interface", "accepted", "total", "rate"],
    )

    cab_expected = {"AS": 9, "MSC": 10, "DBC": 10}
    cab_observed = {task: counts[(task, "CAB")] for task in cab_expected}
    if cab_observed != {"AS": 9, "MSC": 10, "DBC": 6}:
        raise RuntimeError(f"unexpected CAB endpoint counts after adjudication: {cab_observed}")

    protocol = {
        "audit_date": AUDIT_DATE,
        "audit_version": AUDIT_VERSION,
        "auditor_id": AUDITOR_ID,
        "scope": sorted(runs),
        "source_mutation": False,
        "solver_or_agent_rerun": False,
        "decision_rule": "accept only when registered formal-horizon and passing scene/action evidence are present",
        "task_document": str(task_document),
        "task_document_sha256": sha256(task_document),
        "source_endpoint_registry": str(endpoint_source),
        "source_endpoint_registry_sha256": sha256(endpoint_source),
        "phase_a_package": str(phase_a),
    }
    write_text(
        adjudication_dir / "config/adjudication_protocol.json",
        json.dumps(protocol, ensure_ascii=False, indent=2),
    )

    summary = f"""# DBC CAB supplemental adjudication summary

## Outcome

All four disputed runs were adjudicated as `{DECISION}`. None has evidence for a
completed 140-frame formal run together with a passing scene/action audit.

| Run | Decision | Accepted | Core evidence |
|---|---:|---:|---|
| DBC-CAB-R03 | retain non-accepted | 0 | formal rows 0/140; verifier non-passing; finalize rc=1 |
| DBC-CAB-R06 | retain non-accepted | 0 | probes 30/140; all FAIL_AFTER_REPAIR; finalize rc=1 |
| DBC-CAB-R07 | retain non-accepted | 0 | only square57 probe 30/140; verifier non-passing; finalize rc=1 |
| DBC-CAB-R08 | retain non-accepted | 0 | no completed agent/finalizer/telemetry/manifest; guard rc=143 |

## Endpoint counts after adjudication

- AS CAB: `{cab_observed['AS']}/10` (task-document expectation: `9/10`)
- MSC CAB: `{cab_observed['MSC']}/10` (task-document expectation: `10/10`)
- DBC CAB: `{cab_observed['DBC']}/10` (task-document expectation: `10/10`)
- All CAB: `{sum(cab_observed.values())}/30` (task-document expectation: `29/30`)

The DBC and all-CAB targets remain inconsistent with the source evidence. Per the
task document's mandatory stop rule, Table 6 aggregation remains blocked. This
supplement resolves the four pending endpoint reviews; it does not manufacture
the expected acceptance counts.
"""
    write_text(adjudication_dir / "reports/adjudication_summary.md", summary)
    write_text(output / "reports/endpoint_consistency_report.md", summary)

    unresolved_rows = [
        {
            "field_id": "T6-ENDPOINT-DBC-CAB",
            "panel": "Table 6(a)",
            "field": "DBC CAB accepted",
            "observed": f"{cab_observed['DBC']}/10",
            "expected": "10/10",
            "reason": "Four dated evidence adjudications retain non-accepted endpoints; formal-horizon and/or passing verifier evidence is absent.",
            "blocking": "yes",
            "required_action": "Revise the task-document expectation or provide new independently valid source evidence; do not relabel the existing runs.",
        },
        {
            "field_id": "T6-ENDPOINT-ALL-CAB",
            "panel": "Table 6(a)",
            "field": "All CAB accepted",
            "observed": f"{sum(cab_observed.values())}/30",
            "expected": "29/30",
            "reason": "The DBC CAB endpoint conflict propagates to the all-CAB total.",
            "blocking": "yes",
            "required_action": "Resolve the DBC endpoint expectation conflict before Table 6 aggregation.",
        },
    ]
    write_csv(
        output / "reports/unresolved_fields.csv",
        unresolved_rows,
        ["field_id", "panel", "field", "observed", "expected", "reason", "blocking", "required_action"],
    )
    completion = f"""# Table 6 rebuild completion report

Status: `BLOCKED_ENDPOINT_TARGET_CONFLICT`

The requested DBC supplement is complete: four run-level decisions are dated,
reasoned, evidence-linked, and SHA-256 pinned. The source 90-run directories were
not changed, and no solver/agent rerun was performed.

Observed CAB acceptance remains AS `{cab_observed['AS']}/10`, MSC
`{cab_observed['MSC']}/10`, DBC `{cab_observed['DBC']}/10`, all CAB
`{sum(cab_observed.values())}/30`. This conflicts with the mandatory expected
counts in the task document, so claim-corpus construction, human-review packets,
gate evaluation, summary aggregation, and LaTeX publication values were not
generated.

Authoritative supplement:
`{decision_path}`
"""
    write_text(output / "reports/completion_report.md", completion)
    write_text(
        output / "README_SUPPLEMENT.md",
        f"""# Table 6 rebuild — supplemental DBC adjudication

This directory is a preserved copy of the Phase-A rebuild plus the dated DBC CAB
endpoint supplement under `adjudication/`.

- Source Phase A: `{phase_a}`
- Supplement date: `{AUDIT_DATE}`
- Final status: `BLOCKED_ENDPOINT_TARGET_CONFLICT`
- DBC CAB accepted after adjudication: `{cab_observed['DBC']}/10`
- All CAB accepted after adjudication: `{sum(cab_observed.values())}/30`

Start with `adjudication/reports/adjudication_summary.md` and
`reports/completion_report.md`.
""",
    )

    checksum_path = output / "checksums/SHA256SUMS.txt"
    checksum_path.parent.mkdir(parents=True, exist_ok=True)
    files = sorted(path for path in output.rglob("*") if path.is_file() and path != checksum_path)
    write_text(
        checksum_path,
        "\n".join(f"{sha256(path)}  {path.relative_to(output)}" for path in files),
    )

    print(json.dumps(
        {
            "output": str(output),
            "source_runs_mutated": False,
            "rerun_performed": False,
            "adjudications": len(audit_rows),
            "endpoint_rows": len(supplemented_rows),
            "cab_counts": {**cab_observed, "ALL": sum(cab_observed.values())},
            "status": "BLOCKED_ENDPOINT_TARGET_CONFLICT",
            "files": sum(1 for path in output.rglob("*") if path.is_file()),
        },
        ensure_ascii=False,
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
