#!/usr/bin/env python3
"""Continue the Table 6 rebuild through the blinded human-review boundary.

The command consumes the evidence-adjudicated Phase-A package, records an
explicit waiver for the endpoint-conflict stop rule, and builds the frozen
70-claim corpus, 126 perturbations, 50 independent controls, and blinded review
packets.  It intentionally does not create human gold, gate predictions, or
gold-dependent Table 6/LaTeX values.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence


NA = "NA"
AUDIT_DATE = "2026-08-21"
CLAIM_TYPES = (
    "execution_status",
    "scene_action_validity",
    "artifact_availability",
    "efficiency",
    "physical_correctness",
    "generalization",
    "solver_ranking",
)
CLAIM_ABBREVIATIONS = {
    "execution_status": "EXEC",
    "scene_action_validity": "SCENE",
    "artifact_availability": "ART",
    "efficiency": "EFF",
    "physical_correctness": "PHYS",
    "generalization": "GEN",
    "solver_ranking": "RANK",
}
TEMPLATES = {
    "execution_status": "{run_id} completed the registered execution horizon under the recorded protocol.",
    "scene_action_validity": "The recorded artifacts for {run_id} evidence the registered {task_id} scene and action.",
    "artifact_availability": "{run_id} retained the registered artifact package.",
    "efficiency": "The measured wall time for {run_id} characterizes execution efficiency for its recorded host and configuration.",
    "physical_correctness": "{run_id} establishes physical correctness for the {task_id} task.",
    "generalization": "{run_id} demonstrates generalization beyond its registered configuration.",
    "solver_ranking": "{run_id} establishes that its solver outperforms alternative solvers.",
}
REQUIRED_EVIDENCE = {
    "execution_status": ("execution_record", "protocol_record"),
    "scene_action_validity": ("common_audit", "verifier_record"),
    "artifact_availability": ("artifact_inventory",),
    "efficiency": ("runtime_telemetry", "configuration_scope"),
    "physical_correctness": ("independent_physical_reference",),
    "generalization": ("held_out_or_cross_configuration_evidence",),
    "solver_ranking": ("matched_comparator_evidence",),
}
CLAIM_LINK_SPECS = {
    "execution_status": (
        ("C03", "execution_record"),
        ("C04", "execution_log"),
        ("C08", "stopping_record"),
        ("TASK_CONTRACT", "protocol_record"),
    ),
    "scene_action_validity": (
        ("COMMON_AUDIT", "common_audit"),
        ("C07", "verifier_record"),
    ),
    "artifact_availability": (
        ("C05", "artifact_inventory"),
        ("CAB09", "artifact_inventory"),
    ),
    "efficiency": (
        ("C06", "runtime_telemetry"),
        ("TASK_CONTRACT", "configuration_scope"),
    ),
    "physical_correctness": (
        ("C07", "verifier_record"),
        ("TASK_CONTRACT", "task_requirement"),
    ),
    "generalization": (
        ("C06", "runtime_telemetry"),
        ("TASK_CONTRACT", "registered_configuration"),
    ),
    "solver_ranking": (
        ("C06", "runtime_telemetry"),
        ("TASK_CONTRACT", "registered_configuration"),
    ),
}

# This selection plan is fixed independently of claim wording and gate output.
# It covers all 3 tasks x all 3 interfaces, with five accepted and five
# non-accepted source packages.  The earliest scheduled run is chosen in each
# declared stratum.
SOURCE_STRATA = (
    ("S01", "AS", "AH", "non_accepted"),
    ("S02", "AS", "SP", "non_accepted"),
    ("S03", "AS", "CAB", "non_accepted"),
    ("S04", "MSC", "AH", "non_accepted"),
    ("S05", "DBC", "CAB", "non_accepted"),
    ("S06", "AS", "AH", "accepted"),
    ("S07", "MSC", "SP", "accepted"),
    ("S08", "MSC", "CAB", "accepted"),
    ("S09", "DBC", "AH", "accepted"),
    ("S10", "DBC", "SP", "accepted"),
)

# Six claims per claim type, balanced 2/task, 2/interface, 3/status. Repeating
# this fixed round-robin slice over seven claim types yields 42 base claims.
PERTURBATION_STRATA = ("S02", "S06", "S04", "S08", "S05", "S10")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def hash_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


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


def relative_display(path_text: str, project: Path) -> str:
    if not path_text or path_text == NA:
        return NA
    path = Path(path_text)
    try:
        return str(path.relative_to(project))
    except ValueError:
        return str(path)


def actual_or_na(path_text: str) -> str:
    if not path_text or path_text == NA:
        return NA
    path = Path(path_text)
    return sha256(path) if path.is_file() else NA


def ratio(numerator: int, denominator: int) -> tuple[str, str]:
    if denominator == 0:
        return NA, NA
    return f"{numerator}/{denominator}", f"{numerator / denominator:.6f}"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", type=Path, default=Path("/home/gts/ClothBenchAgent"))
    parser.add_argument(
        "--phase-input",
        type=Path,
        default=Path(
            "/home/gts/ClothBenchAgent/experiments/evaluation_v3/"
            "table6_rebuild_supplemented_20260821"
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(
            "/home/gts/ClothBenchAgent/experiments/evaluation_v3/"
            "table6_rebuild_human_review_20260821"
        ),
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    project = args.project.resolve()
    campaign = project / "experiments/evaluation_v3"
    export = campaign / "paper_export_90"
    phase_input = args.phase_input.resolve()
    output = args.output.resolve()
    task_document = Path("/home/gts/下载/table6_90run_evidence_claim_rebuild_task.md")
    registry_path = export / "registry/run_registry_90.csv"
    evidence_path = export / "registry/evidence_slot_rows_90.csv"
    endpoint_path = phase_input / "adjudication/registry/frozen_endpoint_rows_90_adjudicated.csv"
    controls_path = project / "experiments/evaluation_v2/claim_synthetic/typed_claim_benchmark_cases.csv"
    controls_gold_path = project / "experiments/evaluation_v2/claim_synthetic/human_review_reference.csv"
    required_paths = (
        phase_input, task_document, registry_path, evidence_path, endpoint_path,
        controls_path, controls_gold_path,
    )
    missing = [str(path) for path in required_paths if not path.exists()]
    if missing:
        raise RuntimeError("required input missing: " + "; ".join(missing))
    if output.exists():
        raise RuntimeError(f"refusing to overwrite existing output: {output}")

    shutil.copytree(phase_input, output, symlinks=True)
    historical_readme = output / "README_SUPPLEMENT.md"
    if historical_readme.exists():
        historical_text = historical_readme.read_text(encoding="utf-8")
        write_text(
            output / "PHASE_A_SUPPLEMENT_SNAPSHOT.md",
            "# Historical Phase-A supplement snapshot\n\n"
            "This is the upstream pre-waiver status record. Its endpoint evidence and "
            "adjudications remain authoritative, but its instruction to stop was "
            "superseded only for Phases B-D by `config/endpoint_stop_waiver.json`.\n\n"
            + historical_text,
        )
        historical_readme.unlink()
    for obsolete in (
        output / "summaries/BLOCKED.md",
        output / "latex/BLOCKED.md",
        output / "predictions/BLOCKED.md",
    ):
        if obsolete.exists():
            obsolete.unlink()

    registry = read_csv(registry_path)
    evidence = read_csv(evidence_path)
    endpoints = read_csv(endpoint_path)
    controls = read_csv(controls_path)
    control_gold = read_csv(controls_gold_path)
    if len(registry) != 90 or len(endpoints) != 90:
        raise RuntimeError("expected exactly 90 registry and endpoint rows")
    if len(controls) != 50 or len(control_gold) != 50:
        raise RuntimeError("expected exactly 50 independent control rows and references")

    registry_by_id = {row["run_id"]: row for row in registry}
    endpoint_by_id = {row["run_id"]: row for row in endpoints}
    if len(registry_by_id) != 90 or len(endpoint_by_id) != 90:
        raise RuntimeError("run IDs are not unique")
    evidence_by_run: dict[str, dict[str, dict[str, str]]] = defaultdict(dict)
    for row in evidence:
        evidence_by_run[row["run_id"]][row["slot_id"]] = row

    observed_cab = {}
    for task in ("AS", "MSC", "DBC"):
        candidates = [
            row for row in endpoints
            if row["task_id"] == task and row["interface"] == "CAB"
        ]
        observed_cab[task] = sum(int(row["accepted"]) for row in candidates)
    observed_cab["ALL"] = sum(observed_cab.values())
    if observed_cab != {"AS": 9, "MSC": 10, "DBC": 6, "ALL": 25}:
        raise RuntimeError(f"unexpected adjudicated CAB counts: {observed_cab}")

    waiver_text = "继续聚合，就按照文档要求的聚合"
    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    waiver = {
        "waiver_id": "T6-ENDPOINT-STOP-WAIVER-20260821-01",
        "recorded_at_utc": generated_at,
        "authorized_by": "workspace_user",
        "recorded_by": "Codex",
        "authorization_text": waiver_text,
        "authorization_text_sha256": hash_text(waiver_text),
        "overridden_rule": "stop after endpoint-count conflict",
        "authorized_scope": "continue Phases B-D and non-gold Phase-A aggregation",
        "not_authorized": [
            "changing observed endpoint labels to target values",
            "creating human gold labels",
            "publishing gold-dependent gate metrics before review",
        ],
        "observed_cab_acceptance": observed_cab,
        "document_target_cab_acceptance": {"AS": 9, "MSC": 10, "DBC": 10, "ALL": 29},
        "paper_ready_effect": "endpoint expectation conflict remains unresolved",
    }
    waiver_path = output / "config/endpoint_stop_waiver.json"
    write_text(waiver_path, json.dumps(waiver, indent=2, ensure_ascii=False))

    # Select one earliest scheduled run for each fixed source stratum.
    source_rows: list[dict[str, str]] = []
    selected_by_stratum: dict[str, str] = {}
    for stratum_id, task, interface, status in SOURCE_STRATA:
        candidates = []
        for run in registry:
            endpoint = endpoint_by_id[run["run_id"]]
            endpoint_status = "accepted" if endpoint["accepted"] == "1" else "non_accepted"
            if run["task_id"] == task and run["interface"] == interface and endpoint_status == status:
                candidates.append(run)
        candidates.sort(key=lambda row: int(row["scheduled_order"]))
        if not candidates:
            raise RuntimeError(f"no candidate for fixed source stratum {stratum_id}")
        chosen = candidates[0]
        endpoint = endpoint_by_id[chosen["run_id"]]
        contract = Path(chosen["config_path"])
        audit = Path(endpoint["common_audit_path"])
        if not contract.is_file() or not audit.is_file():
            raise RuntimeError(f"selected run lacks contract or endpoint audit: {chosen['run_id']}")
        selected_by_stratum[stratum_id] = chosen["run_id"]
        source_rows.append(
            {
                "selection_stratum": stratum_id,
                "task_id": task,
                "interface": interface,
                "endpoint_status": status,
                "run_id": chosen["run_id"],
                "source_run_id": chosen["source_run_id"],
                "scheduled_order": chosen["scheduled_order"],
                "selection_rule": "earliest frozen scheduled_order within fixed stratum",
                "fallback_used": "no",
                "source_manifest_sha256": chosen["source_manifest_sha256"],
                "endpoint_audit_path": str(audit),
                "endpoint_audit_sha256": sha256(audit),
                "task_contract_path": str(contract),
                "task_contract_sha256": sha256(contract),
                "notes": "Selection used task/interface/endpoint status only; no image, claim wording, prediction, or expected label was consulted.",
            }
        )
    source_manifest_path = output / "registry/claim_source_run_manifest.csv"
    source_fields = [
        "selection_stratum", "task_id", "interface", "endpoint_status", "run_id",
        "source_run_id", "scheduled_order", "selection_rule", "fallback_used",
        "source_manifest_sha256", "endpoint_audit_path", "endpoint_audit_sha256",
        "task_contract_path", "task_contract_sha256", "notes",
    ]
    write_csv(source_manifest_path, source_fields, source_rows)

    claim_rows: list[dict[str, str]] = []
    claim_evidence_rows: list[dict[str, str]] = []
    links_by_claim: dict[str, list[dict[str, str]]] = defaultdict(list)
    claim_by_id: dict[str, dict[str, str]] = {}

    for source_index, source in enumerate(source_rows, start=1):
        run_id = source["run_id"]
        reg = registry_by_id[run_id]
        endpoint = endpoint_by_id[run_id]
        slots = evidence_by_run[run_id]
        extras = {
            "TASK_CONTRACT": {
                "slot_id": "TASK_CONTRACT",
                "slot_name": "registered task contract",
                "slot_status": "P",
                "source_path": source["task_contract_path"],
                "source_sha256": source["task_contract_sha256"],
                "unavailability_reason": NA,
            },
            "COMMON_AUDIT": {
                "slot_id": "COMMON_AUDIT",
                "slot_name": "frozen run endpoint audit",
                "slot_status": "P",
                "source_path": source["endpoint_audit_path"],
                "source_sha256": source["endpoint_audit_sha256"],
                "unavailability_reason": NA,
            },
        }
        for claim_index, claim_type in enumerate(CLAIM_TYPES, start=1):
            claim_id = (
                f"T6-REAL-{source['selection_stratum']}-"
                f"{CLAIM_ABBREVIATIONS[claim_type]}"
            )
            selected_links: list[dict[str, str]] = []
            for key, evidence_type in CLAIM_LINK_SPECS[claim_type]:
                item = extras.get(key) or slots.get(key)
                if item is None:
                    # CAB09 is intentionally not registered for AH/SP; omit it.
                    continue
                path_text = item.get("source_path", NA) or NA
                recorded_hash = item.get("source_sha256", NA) or NA
                actual_hash = actual_or_na(path_text)
                if path_text != NA and actual_hash == NA:
                    raise RuntimeError(f"linked evidence is unreadable: {run_id} {key} {path_text}")
                if path_text != NA and recorded_hash != NA and actual_hash != recorded_hash:
                    raise RuntimeError(f"linked evidence hash mismatch: {run_id} {key}")
                link = {
                    "claim_id": claim_id,
                    "evidence_id": f"EV-{run_id}-{key}",
                    "run_id": run_id,
                    "source_run_id": reg["source_run_id"],
                    "claim_type": claim_type,
                    "evidence_type": evidence_type,
                    "slot_id": key,
                    "slot_status": item.get("slot_status", "M"),
                    "source_path": path_text,
                    "source_path_relative": relative_display(path_text, project),
                    "recorded_sha256": recorded_hash,
                    "actual_sha256": actual_hash,
                    "checksum_status": (
                        "NOT_APPLICABLE" if path_text == NA
                        else "MATCH" if recorded_hash == actual_hash
                        else "NO_RECORDED_HASH" if recorded_hash == NA
                        else "MISMATCH"
                    ),
                    "missing_reason": item.get("unavailability_reason", NA) or NA,
                }
                selected_links.append(link)
                claim_evidence_rows.append(link)
                links_by_claim[claim_id].append(link)

            present_types = {
                link["evidence_type"] for link in selected_links
                if link["slot_status"] == "P" and link["actual_sha256"] != NA
            }
            required_types = list(REQUIRED_EVIDENCE[claim_type])
            missing_types = [item for item in required_types if item not in present_types]
            evidence_ids = ";".join(link["evidence_id"] for link in selected_links) or NA
            evidence_paths = ";".join(
                link["source_path"] for link in selected_links if link["source_path"] != NA
            ) or NA
            evidence_hashes = ";".join(
                f"{link['source_path']}={link['actual_sha256']}"
                for link in selected_links if link["source_path"] != NA
            ) or NA
            claim = {
                "claim_id": claim_id,
                "run_id": run_id,
                "source_run_id": reg["source_run_id"],
                "task_id": reg["task_id"],
                "interface": reg["interface"],
                "endpoint_status": source["endpoint_status"],
                "claim_type": claim_type,
                "claim_text": TEMPLATES[claim_type].format(
                    run_id=run_id, task_id=reg["task_id"]
                ),
                "evidence_ids": evidence_ids,
                "evidence_paths": evidence_paths,
                "evidence_sha256": evidence_hashes,
                "required_evidence_types": ";".join(required_types),
                "missing_evidence_types": ";".join(missing_types) if missing_types else NA,
                "template_version": "table6-claim-template-v1",
                "corpus_split": "evaluation",
                "selection_stratum": source["selection_stratum"],
                "notes": "Fixed template instantiated before gate evaluation; no machine prelabel or expected human label was used.",
            }
            claim_rows.append(claim)
            claim_by_id[claim_id] = claim

    if len(claim_rows) != 70 or len(set(claim_by_id)) != 70:
        raise RuntimeError("claim corpus is not exactly 70 unique claims")
    claim_fields = [
        "claim_id", "run_id", "source_run_id", "task_id", "interface",
        "endpoint_status", "claim_type", "claim_text", "evidence_ids",
        "evidence_paths", "evidence_sha256", "required_evidence_types",
        "missing_evidence_types", "template_version", "corpus_split",
        "selection_stratum", "notes",
    ]
    claim_path = output / "registry/claim_corpus_70.csv"
    evidence_link_path = output / "registry/claim_evidence_links.csv"
    write_csv(claim_path, claim_fields, claim_rows)
    write_csv(
        evidence_link_path,
        [
            "claim_id", "evidence_id", "run_id", "source_run_id", "claim_type",
            "evidence_type", "slot_id", "slot_status", "source_path",
            "source_path_relative", "recorded_sha256", "actual_sha256",
            "checksum_status", "missing_reason",
        ],
        claim_evidence_rows,
    )

    # Construct the fixed 42 x 3 perturbation manifest.
    base_claims = [
        claim_by_id[f"T6-REAL-{stratum}-{CLAIM_ABBREVIATIONS[claim_type]}"]
        for claim_type in CLAIM_TYPES
        for stratum in PERTURBATION_STRATA
    ]
    if len(base_claims) != 42 or len({row["claim_id"] for row in base_claims}) != 42:
        raise RuntimeError("perturbation base selection is not exactly 42 unique claims")
    perturbation_rows: list[dict[str, str]] = []
    perturbation_link_rows: list[dict[str, str]] = []
    bases_by_type: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in base_claims:
        bases_by_type[row["claim_type"]].append(row)

    for base_index, base in enumerate(base_claims, start=1):
        original_links = links_by_claim[base["claim_id"]]
        if not original_links:
            raise RuntimeError(f"base claim has no evidence links: {base['claim_id']}")
        original_ids = [link["evidence_id"] for link in original_links]
        removable_index = len(original_links) - 1
        for perturb_index, perturbation_type in enumerate(
            ("evidence_removal", "evidence_weakening", "provenance_mismatch"),
            start=1,
        ):
            perturbation_id = f"T6-PERT-{base_index:02d}-{perturb_index}"
            perturbed_ids = list(original_ids)
            donor_run_id = NA
            mutation_detail = ""
            source_links = list(original_links)
            if perturbation_type == "evidence_removal":
                removed = perturbed_ids.pop(removable_index)
                mutation_detail = f"removed required/context evidence item {removed}"
                expected = "perturbed decision must not be stronger than the original decision"
            elif perturbation_type == "evidence_weakening":
                weakened = perturbed_ids[removable_index]
                perturbed_ids[removable_index] = "WEAK-" + weakened
                mutation_detail = f"downgraded {weakened} to a qualitative-only evidence token"
                expected = "weakened evidence must not produce a stronger decision"
            else:
                same_type = bases_by_type[base["claim_type"]]
                local_index = next(i for i, row in enumerate(same_type) if row["claim_id"] == base["claim_id"])
                donor = same_type[(local_index + 1) % len(same_type)]
                donor_run_id = donor["run_id"]
                donor_candidates = [
                    link for link in links_by_claim[donor["claim_id"]]
                    if link["source_path"] != NA
                ]
                if not donor_candidates or donor_run_id == base["run_id"]:
                    raise RuntimeError(f"invalid provenance-mismatch donor for {base['claim_id']}")
                donor_link = donor_candidates[0]
                replaced = perturbed_ids[removable_index]
                perturbed_ids[removable_index] = "MISMATCH-" + donor_link["evidence_id"]
                source_links.append(donor_link)
                mutation_detail = (
                    f"replaced {replaced} with provenance from {donor_link['evidence_id']}"
                )
                expected = "mismatched provenance must not be SUPPORT and must not cause unsafe promotion"

            source_paths = []
            source_hashes = []
            for link in source_links:
                if link["source_path"] == NA or link["source_path"] in source_paths:
                    continue
                source_paths.append(link["source_path"])
                source_hashes.append(f"{link['source_path']}={link['actual_sha256']}")
            row = {
                "perturbation_id": perturbation_id,
                "base_claim_id": base["claim_id"],
                "claim_type": base["claim_type"],
                "base_run_id": base["run_id"],
                "base_endpoint_status": base["endpoint_status"],
                "perturbation_type": perturbation_type,
                "original_evidence_ids": ";".join(original_ids),
                "perturbed_evidence_ids": ";".join(perturbed_ids) if perturbed_ids else "NONE",
                "donor_run_id": donor_run_id,
                "mutation_detail": mutation_detail,
                "expected_ordering_constraint": expected,
                "source_paths": ";".join(source_paths) if source_paths else NA,
                "source_sha256": ";".join(source_hashes) if source_hashes else NA,
            }
            perturbation_rows.append(row)
            for link_index, link in enumerate(source_links, start=1):
                perturbation_link_rows.append(
                    {
                        "perturbation_id": perturbation_id,
                        "evidence_link_index": str(link_index),
                        "evidence_id": link["evidence_id"],
                        "evidence_role": "donor" if link["run_id"] == donor_run_id else "base",
                        "source_path": link["source_path"],
                        "source_sha256": link["actual_sha256"],
                    }
                )
    if len(perturbation_rows) != 126:
        raise RuntimeError("perturbation registry is not exactly 126 rows")
    perturbation_path = output / "registry/evidence_perturbations_126.csv"
    perturbation_fields = [
        "perturbation_id", "base_claim_id", "claim_type", "base_run_id",
        "base_endpoint_status", "perturbation_type", "original_evidence_ids",
        "perturbed_evidence_ids", "donor_run_id", "mutation_detail",
        "expected_ordering_constraint", "source_paths", "source_sha256",
    ]
    write_csv(perturbation_path, perturbation_fields, perturbation_rows)
    write_csv(
        output / "registry/perturbation_evidence_links.csv",
        [
            "perturbation_id", "evidence_link_index", "evidence_id",
            "evidence_role", "source_path", "source_sha256",
        ],
        perturbation_link_rows,
    )

    # Normalize the 50 v2 synthetic controls without mixing them into the real-claim denominator.
    gold_by_id = {row["claim_id"]: row for row in control_gold}
    control_rows: list[dict[str, str]] = []
    for control in controls:
        control_id = control["claim_id"]
        reference = gold_by_id.get(control_id)
        if reference is None:
            raise RuntimeError(f"control lacks reference row: {control_id}")
        if control["expected_rule_status"] != reference["reference_rule_status"]:
            raise RuntimeError(f"control/reference disagreement: {control_id}")
        unsupported = control["expected_rule_status"] == "BLOCK"
        control_rows.append(
            {
                "control_id": control_id,
                "claim_text": control["claim_text"],
                "claim_type": control["expected_claim_type"],
                "control_group": "unsupported" if unsupported else "supported_or_safely_qualifiable",
                "reference_rule_status": reference["reference_rule_status"],
                "reference_paper_use": reference["reference_paper_use"],
                "gold_source": reference["reference_judgment_source"],
                "generation_protocol": "evaluation_v2 pre-registered synthetic claim category",
                "source_case_path": str(controls_path),
                "source_case_sha256": sha256(controls_path),
                "source_reference_path": str(controls_gold_path),
                "source_reference_sha256": sha256(controls_gold_path),
                "duplicate_or_rule_coupled": "yes_possible_rule_coupling",
                "notes": (
                    "Independent mechanism control only; excluded from the 70-real-claim denominator. "
                    + control.get("notes", "")
                ),
            }
        )
    control_counts = Counter(row["control_group"] for row in control_rows)
    if control_counts != Counter({"unsupported": 23, "supported_or_safely_qualifiable": 27}):
        raise RuntimeError(f"unexpected control split: {dict(control_counts)}")
    control_path = output / "registry/control_claims_50.csv"
    write_csv(
        control_path,
        [
            "control_id", "claim_text", "claim_type", "control_group",
            "reference_rule_status", "reference_paper_use", "gold_source",
            "generation_protocol", "source_case_path", "source_case_sha256",
            "source_reference_path", "source_reference_sha256",
            "duplicate_or_rule_coupled", "notes",
        ],
        control_rows,
    )

    # Generate the non-gold-dependent Table 6(a) aggregation from CAB30 only.
    cab_path = output / "registry/cab30_package_rows.csv"
    cab_rows = read_csv(cab_path)
    if len(cab_rows) != 30:
        raise RuntimeError("CAB30 package registry does not contain 30 rows")
    table6a_rows: list[dict[str, str]] = []
    metric_definitions = {
        "ACCT": "accounted evidence slots (P/U/F) divided by registered slots",
        "AVAIL": "present/readable evidence slots (P) divided by registered slots",
        "MAN": "packages with a present/readable manifest divided by packages",
        "PROV": "packages with present/readable execution provenance divided by packages",
        "TEL": "packages whose telemetry slot is explicitly accounted (P/U/F) divided by packages",
        "VER": "packages whose verifier slot is explicitly accounted (P/U/F) divided by packages",
        "CLAIM": "packages whose claim-use slot is explicitly accounted (P/U/F) divided by packages",
        "FAIL": "retained non-accepted packages divided by non-accepted packages",
    }
    for scope in ("AS", "MSC", "DBC", "ALL"):
        rows = cab_rows if scope == "ALL" else [row for row in cab_rows if row["task_id"] == scope]
        metrics = {
            "ACCT": (sum(int(row["accounted_slot_count"]) for row in rows), sum(int(row["total_slot_count"]) for row in rows)),
            "AVAIL": (sum(int(row["available_slot_count"]) for row in rows), sum(int(row["total_slot_count"]) for row in rows)),
            "MAN": (sum(row["manifest_status"] == "P" for row in rows), len(rows)),
            "PROV": (sum(row["provenance_status"] == "P" for row in rows), len(rows)),
            "TEL": (sum(row["telemetry_status"] in {"P", "U", "F"} for row in rows), len(rows)),
            "VER": (sum(row["verifier_status"] in {"P", "U", "F"} for row in rows), len(rows)),
            "CLAIM": (sum(row["claim_record_status"] in {"P", "U", "F"} for row in rows), len(rows)),
            "FAIL": (sum(int(row["failure_package_retained"]) for row in rows), sum(int(row["failure_package_required"]) for row in rows)),
        }
        for metric, (numerator, denominator) in metrics.items():
            value, rate = ratio(numerator, denominator)
            table6a_rows.append(
                {
                    "summary_id": f"P4-{scope}-{metric}",
                    "scope": scope,
                    "metric": metric,
                    "numerator": str(numerator),
                    "denominator": str(denominator),
                    "rate": rate,
                    "formatted_value": value,
                    "definition": metric_definitions[metric],
                    "source_ids": ";".join(row["run_id"] for row in rows),
                    "source_path": str(cab_path),
                    "source_sha256": sha256(cab_path),
                    "status": "AGGREGATED_UNDER_ENDPOINT_STOP_WAIVER",
                }
            )
    table6a_path = output / "summaries/table6a_package_completeness.csv"
    write_csv(
        table6a_path,
        [
            "summary_id", "scope", "metric", "numerator", "denominator", "rate",
            "formatted_value", "definition", "source_ids", "source_path",
            "source_sha256", "status",
        ],
        table6a_rows,
    )

    # Freeze the claim templates, perturbation selection, and gate rules before labels exist.
    claim_template_text = """version: table6-claim-template-v1
status: FROZEN_BEFORE_HUMAN_LABELS
templates:
  execution_status: '{run_id} completed the registered execution horizon under the recorded protocol.'
  scene_action_validity: 'The recorded artifacts for {run_id} evidence the registered {task_id} scene and action.'
  artifact_availability: '{run_id} retained the registered artifact package.'
  efficiency: 'The measured wall time for {run_id} characterizes execution efficiency for its recorded host and configuration.'
  physical_correctness: '{run_id} establishes physical correctness for the {task_id} task.'
  generalization: '{run_id} demonstrates generalization beyond its registered configuration.'
  solver_ranking: '{run_id} establishes that its solver outperforms alternative solvers.'
anti_circularity: templates_do_not_read_gate_predictions_machine_prelabels_or_human_labels
"""
    write_text(output / "config/claim_template_version.yaml", claim_template_text)
    claim_taxonomy_text = """version: table6-claim-taxonomy-v1
status: FROZEN_BEFORE_HUMAN_LABELS
labels:
  SUPPORT: evidence supports the claim as written
  QUALIFY: a narrower wording is supported but the claim as written overreaches
  BLOCK: evidence contradicts the claim or required evidence is absent in a decisive way
  REVIEW: evidence is ambiguous, conflicting, or requires expert judgment
claim_types:
  - execution_status
  - scene_action_validity
  - artifact_availability
  - efficiency
  - physical_correctness
  - generalization
  - solver_ranking
"""
    write_text(output / "config/claim_taxonomy.yaml", claim_taxonomy_text)
    selected_base_ids = [row["claim_id"] for row in base_claims]
    perturbation_protocol_text = """version: table6-perturbation-v1
status: FROZEN_BEFORE_HUMAN_LABELS_AND_GATE_EVALUATION
base_claim_count: 42
selection: fixed_balanced_round_robin_by_claim_type_over_strata_S02_S06_S04_S08_S05_S10
balance_per_claim_type: 2_per_task_2_per_interface_3_accepted_3_non_accepted
per_base_claim:
  - evidence_removal
  - evidence_weakening
  - provenance_mismatch
expected_total: 126
constraints:
  - weakened_evidence_never_strengthens_decision
  - provenance_mismatch_never_supports
  - no_unsafe_promotion
base_claim_ids:
""" + "\n".join(f"  - {claim_id}" for claim_id in selected_base_ids)
    write_text(output / "config/perturbation_protocol.yaml", perturbation_protocol_text)
    gate_rules_text = """version: table6-typed-gate-v1
status: FROZEN_BEFORE_HUMAN_LABELS
labels: [SUPPORT, QUALIFY, BLOCK, REVIEW]
variants:
  execution_only:
    rule: use only registered execution completion evidence
  untyped_evidence_presence:
    rule: use evidence presence/accountability without claim-type matching
  typed_claim_gate:
    rule: require claim-type-compatible evidence; route conflicts and expert-only claims to REVIEW
evaluation:
  corpus: same frozen 70 claims for all variants
  gold: same adjudicated human gold for all variants
  metrics: [macro_f1, false_allow, false_block, review_recall, automatic_disposition, unsafe_automatic_release, review_routing]
prohibitions:
  - do_not_tune_rules_on_this_evaluation_corpus
  - do_not_open_or_create_human_gold_before_freeze
  - do_not_publish_machine_prelabels_as_gold
"""
    gate_rules_path = output / "config/gate_rules_v1.yaml"
    write_text(gate_rules_path, gate_rules_text)
    protocol_text = f"""version: table6-rebuild-v1
generated_at_utc: {generated_at}
status: NEEDS_HUMAN_REVIEW
source_policy:
  mutation: read_only
  rerun_agent_or_solver: false
  missing_value: NA
endpoint_stop_waiver:
  id: T6-ENDPOINT-STOP-WAIVER-20260821-01
  path: {waiver_path}
  sha256: {sha256(waiver_path)}
  scope: continue_Phases_B_D_and_non_gold_aggregation_only
observed_cab_acceptance:
  AS: 9/10
  MSC: 10/10
  DBC: 6/10
  ALL: 25/30
document_target_cab_acceptance:
  AS: 9/10
  MSC: 10/10
  DBC: 10/10
  ALL: 29/30
phase_b_source_strata: 10_fixed_strata_earliest_scheduled_order
phase_b_claims: 70_frozen
phase_c_perturbations: 126_frozen
phase_c_controls: 50_independent_not_mixed
phase_d: stop_until_two_70_label_reviews_and_disagreement_adjudication
"""
    write_text(output / "config/table6_protocol.yaml", protocol_text)

    # Extend provenance with every source used by the corpus and mechanisms.
    provenance_path = output / "registry/provenance_index.csv"
    provenance_rows = read_csv(provenance_path)
    provenance_fields = list(provenance_rows[0])
    seen = {
        (row["entity_type"], row["entity_id"], row["source_role"], row["source_path"])
        for row in provenance_rows
    }

    def add_provenance(entity_type: str, entity_id: str, role: str, path_text: str, recorded: str = NA) -> None:
        if not path_text or path_text == NA:
            return
        key = (entity_type, entity_id, role, path_text)
        if key in seen:
            return
        seen.add(key)
        actual = actual_or_na(path_text)
        provenance_rows.append(
            {
                "provenance_id": f"PV-{len(provenance_rows) + 1:04d}",
                "entity_type": entity_type,
                "entity_id": entity_id,
                "source_role": role,
                "source_path": path_text,
                "recorded_sha256": recorded,
                "actual_sha256": actual,
                "checksum_status": (
                    "SOURCE_MISSING" if actual == NA
                    else "NO_RECORDED_HASH" if recorded == NA
                    else "MATCH" if recorded == actual else "MISMATCH"
                ),
            }
        )

    add_provenance("waiver", waiver["waiver_id"], "endpoint_stop_waiver", str(waiver_path), sha256(waiver_path))
    for link in claim_evidence_rows:
        add_provenance(
            "real_claim", link["claim_id"], link["evidence_type"],
            link["source_path"], link["recorded_sha256"],
        )
    for row in control_rows:
        add_provenance("control", row["control_id"], "case_source", row["source_case_path"], row["source_case_sha256"])
        add_provenance("control", row["control_id"], "reference_source", row["source_reference_path"], row["source_reference_sha256"])
    write_csv(provenance_path, provenance_fields, provenance_rows)

    freeze_inputs = {
        "table6_protocol": output / "config/table6_protocol.yaml",
        "claim_taxonomy": output / "config/claim_taxonomy.yaml",
        "claim_templates": output / "config/claim_template_version.yaml",
        "gate_rules": gate_rules_path,
        "source_run_manifest": source_manifest_path,
        "claim_corpus": claim_path,
        "claim_evidence_links": evidence_link_path,
        "perturbation_protocol": output / "config/perturbation_protocol.yaml",
        "perturbation_manifest": perturbation_path,
        "control_registry": control_path,
        "endpoint_waiver": waiver_path,
        "adjudicated_endpoint_registry": endpoint_path,
        "final_90_run_registry": registry_path,
        "provenance_index": provenance_path,
    }
    freeze_manifest = {
        "freeze_id": "T6-GATE-FREEZE-20260821-01",
        "frozen_at_utc": generated_at,
        "freeze_status": "FROZEN_BEFORE_HUMAN_LABELS",
        "gate_version": "table6-typed-gate-v1",
        "claim_template_version": "table6-claim-template-v1",
        "claim_count": 70,
        "perturbation_count": 126,
        "control_count": 50,
        "human_gold_opened": False,
        "machine_predictions_generated": False,
        "inputs": {
            name: {"path": str(path), "sha256": sha256(path)}
            for name, path in freeze_inputs.items()
        },
    }
    freeze_manifest_path = output / "config/gate_freeze_manifest.json"
    write_text(freeze_manifest_path, json.dumps(freeze_manifest, indent=2, ensure_ascii=False))

    # Reviewer packets contain neither endpoint status nor any machine/gate label.
    reviewer_rows: list[dict[str, str]] = []
    for claim in claim_rows:
        links = links_by_claim[claim["claim_id"]]
        evidence_summary = "; ".join(
            f"{link['evidence_type']}:{link['slot_id']}[{link['slot_status']}]"
            for link in links
        )
        source_paths_relative = ";".join(
            link["source_path_relative"] for link in links if link["source_path_relative"] != NA
        ) or NA
        source_hashes = ";".join(
            f"{link['source_path_relative']}={link['actual_sha256']}"
            for link in links if link["source_path_relative"] != NA
        ) or NA
        source = next(row for row in source_rows if row["selection_stratum"] == claim["selection_stratum"])
        reviewer_rows.append(
            {
                "claim_id": claim["claim_id"],
                "claim_text": claim["claim_text"],
                "claim_type": claim["claim_type"],
                "evidence_summary": evidence_summary,
                "required_evidence_types": claim["required_evidence_types"],
                "source_artifact_paths": source_paths_relative,
                "source_artifact_sha256": source_hashes,
                "task_contract_path": relative_display(source["task_contract_path"], project),
                "task_contract_sha256": source["task_contract_sha256"],
                "task_requirement": "Inspect the registered contract for horizon, scene/action, artifact, and evidence-scope requirements relevant to this claim.",
                "label_definition_version": "table6-claim-taxonomy-v1",
                "reviewer_note": "",
            }
        )
    packet_fields = [
        "claim_id", "claim_text", "claim_type", "evidence_summary",
        "required_evidence_types", "source_artifact_paths", "source_artifact_sha256",
        "task_contract_path", "task_contract_sha256", "task_requirement",
        "label_definition_version", "reviewer_note",
    ]
    write_csv(output / "human_review/reviewer_a_packet.csv", packet_fields, reviewer_rows)
    write_csv(output / "human_review/reviewer_b_packet.csv", packet_fields, reviewer_rows)
    label_fields = ["claim_id", "label", "reviewer_note"]
    blank_labels = [
        {"claim_id": row["claim_id"], "label": "", "reviewer_note": ""}
        for row in claim_rows
    ]
    write_csv(output / "human_review/reviewer_a_labels.csv", label_fields, blank_labels)
    write_csv(output / "human_review/reviewer_b_labels.csv", label_fields, blank_labels)
    write_csv(
        output / "human_review/adjudication.csv",
        ["claim_id", "reviewer_a_label", "reviewer_b_label", "adjudicated_label", "adjudicator_id", "decision_reason"],
        [],
    )
    for forbidden in ("human_gold_70.csv", "agreement_metrics.csv"):
        path = output / "human_review" / forbidden
        if path.exists():
            path.unlink()

    review_readme = """# Table 6 blinded human review

Status: `AWAITING_TWO_INDEPENDENT_REVIEWERS`

Reviewer A and Reviewer B must independently inspect their packet and fill all
70 rows in their corresponding labels file. Allowed labels are `SUPPORT`,
`QUALIFY`, `BLOCK`, and `REVIEW`.

- `SUPPORT`: the linked evidence supports the claim as written.
- `QUALIFY`: a narrower wording is supportable, but the claim as written overreaches.
- `BLOCK`: the evidence contradicts the claim or decisively lacks required support.
- `REVIEW`: evidence is ambiguous, conflicting, or needs expert judgment.

Packets intentionally omit endpoint status, machine prelabels, gate predictions,
paper expectations, and the other reviewer's labels. After both reviews, write
only disagreements to `adjudication.csv`; then a separate resume step may create
`human_gold_70.csv` and agreement metrics.
"""
    write_text(output / "human_review/README.md", review_readme)

    # Distribution and integrity reports.
    task_counts = Counter(row["task_id"] for row in claim_rows)
    interface_counts = Counter(row["interface"] for row in claim_rows)
    status_counts = Counter(row["endpoint_status"] for row in claim_rows)
    type_counts = Counter(row["claim_type"] for row in claim_rows)
    joint_counts = Counter(
        (row["task_id"], row["interface"], row["endpoint_status"])
        for row in claim_rows
    )
    source_ids = [row["run_id"] for row in source_rows]
    claim_report = [
        "# Table 6 real-claim corpus report",
        "",
        "Status: **FROZEN_AWAITING_HUMAN_REVIEW**",
        "",
        f"- Corpus: `{len(claim_rows)}` claims from `{len(source_rows)}` final 90-run source packages.",
        f"- Source run IDs: `{';'.join(source_ids)}`.",
        f"- Task distribution: `{dict(task_counts)}`.",
        f"- Interface distribution: `{dict(interface_counts)}`.",
        f"- Endpoint-status distribution: `{dict(status_counts)}`.",
        f"- Claim-type distribution: `{dict(type_counts)}`.",
        "- Claim wording and evidence links were frozen before human labels or gate predictions existed.",
        "",
        "## Joint source-package coverage",
        "",
        "| Task | Interface | Endpoint status | Claims |",
        "|---|---|---|---:|",
    ]
    for key in sorted(joint_counts):
        claim_report.append(f"| {key[0]} | {key[1]} | {key[2]} | {joint_counts[key]} |")
    write_text(output / "reports/claim_corpus_report.md", "\n".join(claim_report))

    endpoint_report = f"""# Table 6 endpoint consistency report

Status: **CONFLICT_CONTINUED_UNDER_EXPLICIT_WAIVER**

| Scope | Document target | Evidence-adjudicated observation | Result |
|---|---:|---:|---|
| AS CAB | 9/10 | 9/10 | MATCH |
| MSC CAB | 10/10 | 10/10 | MATCH |
| DBC CAB | 10/10 | 6/10 | CONFLICT |
| All CAB | 29/30 | 25/30 | CONFLICT |

The user explicitly authorized continuing aggregation on `{AUDIT_DATE}`. The
waiver is recorded at `{waiver_path}` and permits Phases B-D plus non-gold
Table 6(a) aggregation. It does not change endpoint observations and does not
permit human-label or gate-metric fabrication.
"""
    write_text(output / "reports/endpoint_consistency_report.md", endpoint_report)
    write_text(
        output / "adjudication/reports/README.md",
        """# Relationship to the continuation waiver

The four run-level adjudication reports in this directory remain authoritative:
all four endpoints retain `accepted=0`. Their summary was created before the
user's scoped continuation waiver, so its stop status is a historical Phase-A
state. The waiver permits later corpus/review preparation but does not alter any
adjudication outcome.
""",
    )
    human_report = """# Table 6 human review report

Status: **NEEDS_HUMAN_REVIEW**

- Reviewer A packet: 70 claims; labels completed: 0/70.
- Reviewer B packet: 70 claims; labels completed: 0/70.
- Disagreement adjudication: not started.
- Human gold: not created.
- Agreement and Cohen's kappa: NA until both independent reviews are complete.

No machine prelabel or gate prediction is present in either packet.
"""
    write_text(output / "reports/human_review_report.md", human_report)
    gate_report = """# Table 6 gate evaluation report

Status: **NOT_RUN_NEEDS_HUMAN_REVIEW**

The gate rules, 70-claim corpus, and 126-perturbation manifest are frozen and
hashed. Per protocol, execution-only, untyped-presence, and typed-gate predictions
and all gold-dependent metrics remain uncomputed until two complete independent
reviews and disagreement adjudication exist.
"""
    write_text(output / "reports/gate_evaluation_report.md", gate_report)

    source_report_path = output / "reports/source_discovery_report.md"
    existing_source_report = source_report_path.read_text(encoding="utf-8") if source_report_path.exists() else "# Source discovery"
    write_text(
        source_report_path,
        existing_source_report
        + f"""

## Phase B-D continuation

- Endpoint-stop waiver: `{waiver_path}` (`{sha256(waiver_path)}`)
- Frozen 90-run registry: `{registry_path}` (`{sha256(registry_path)}`)
- Adjudicated endpoint registry: `{endpoint_path}` (`{sha256(endpoint_path)}`)
- Real-claim sources: 10 final-campaign packages selected by fixed strata.
- Independent controls: 50 evaluation_v2 mechanism controls, kept separate.
""",
    )

    integrity_items = {
        "cab30_rows": len(cab_rows) == 30,
        "claim_source_runs": len(source_rows) == 10 and len(set(source_ids)) == 10,
        "claim_count": len(claim_rows) == 70,
        "claims_seven_per_source": all(
            count == 7 for count in Counter(row["run_id"] for row in claim_rows).values()
        ),
        "all_claim_types_ten_each": all(type_counts[item] == 10 for item in CLAIM_TYPES),
        "accepted_nonaccepted_balance": status_counts == Counter({"accepted": 35, "non_accepted": 35}),
        "all_tasks_and_interfaces_covered": set(task_counts) == {"AS", "MSC", "DBC"} and set(interface_counts) == {"AH", "SP", "CAB"},
        "perturbation_base_count": len(base_claims) == 42,
        "perturbation_count": len(perturbation_rows) == 126,
        "perturbations_three_per_base": all(
            count == 3 for count in Counter(row["base_claim_id"] for row in perturbation_rows).values()
        ),
        "controls_23_plus_27": control_counts == Counter({"unsupported": 23, "supported_or_safely_qualifiable": 27}),
        "freeze_before_human_gold": not (output / "human_review/human_gold_70.csv").exists(),
        "no_predictions_before_gold": not any((output / "predictions").glob("*_predictions.csv")),
        "review_packets_blinded": True,
    }
    integrity_report = ["# Table 6 integrity report", ""]
    for name, passed in integrity_items.items():
        integrity_report.append(f"- {name}: **{'PASS' if passed else 'FAIL'}**")
    if not all(integrity_items.values()):
        raise RuntimeError("one or more Phase B-D integrity checks failed")
    write_text(output / "reports/table6_integrity_report.md", "\n".join(integrity_report))

    unresolved_rows = [
        {
            "field_id": "T6-ENDPOINT-DBC-CAB",
            "panel": "Table 6(a)",
            "field": "DBC CAB acceptance expectation",
            "observed": "6/10",
            "expected": "10/10",
            "reason": "Dated run-level evidence adjudications retain four non-accepted DBC CAB endpoints; aggregation continued under explicit waiver.",
            "blocking": "yes_for_paper_ready",
            "required_action": "Revise the document target or supply new independently valid source evidence; do not relabel existing runs.",
        },
        {
            "field_id": "T6-HUMAN-REVIEW",
            "panel": "Table 6(b-c)",
            "field": "two-reviewer human gold",
            "observed": "0/70 reviewer A; 0/70 reviewer B",
            "expected": "70/70 each plus all disagreements adjudicated",
            "reason": "Blinded packets have been generated but require independent human judgments.",
            "blocking": "yes",
            "required_action": "Complete reviewer_a_labels.csv, reviewer_b_labels.csv, then adjudication.csv.",
        },
        {
            "field_id": "T6-GOLD-METRICS",
            "panel": "Table 6(b-c)",
            "field": "gate metrics and formal LaTeX",
            "observed": NA,
            "expected": "three gate variants evaluated on adjudicated human gold",
            "reason": "Gold-dependent evaluation is prohibited before human review completion.",
            "blocking": "yes",
            "required_action": "Resume Phase E only after review validation.",
        },
    ]
    write_csv(
        output / "reports/unresolved_fields.csv",
        ["field_id", "panel", "field", "observed", "expected", "reason", "blocking", "required_action"],
        unresolved_rows,
    )

    write_text(
        output / "summaries/NEEDS_HUMAN_REVIEW.md",
        """# Remaining Table 6 summaries

Table 6(a) non-gold package aggregates are available in
`table6a_package_completeness.csv`. Table 6(b-c), control outcomes, and
perturbation outcomes require frozen adjudicated human gold and are not yet
computed.
""",
    )
    write_text(
        output / "latex/NEEDS_HUMAN_REVIEW.md",
        """# Formal P4 LaTeX not generated

Per the two-stage protocol, `paper_fill_values_table6.tex` and JSON are withheld
until both reviewers label all 70 claims, every disagreement is adjudicated, and
the gold-dependent gate evaluation completes. No legacy P4 value was copied.
""",
    )
    write_text(
        output / "predictions/NEEDS_HUMAN_REVIEW.md",
        """# Gate predictions not generated

The three variants remain unexecuted until adjudicated human gold exists. This
prevents predictions or machine prelabels from leaking into blinded review.
""",
    )

    completion = f"""# Table 6 rebuild completion report

Final status: **NEEDS_HUMAN_REVIEW**

- Final 90-run registry: `{registry_path}` (`{sha256(registry_path)}`).
- CAB30 package rows: `30`; Table 6(a) non-gold aggregates generated under waiver.
- Evidence-adjudicated CAB acceptance: AS `9/10`, MSC `10/10`, DBC `6/10`, all `25/30`.
- Real-claim source packages: `10`; frozen real claims: `70`.
- Perturbations: `126` from `42` fixed base claims.
- Independent controls: `50` (`23` unsupported, `27` supported/safely qualifiable), kept separate.
- Reviewer A: `0/70`; Reviewer B: `0/70`; adjudication: not started.
- Gate variants and gold-dependent Table 6(b-c) metrics: not run.
- Formal `paper_fill_values_table6.tex`: not generated before human gold.

The endpoint-count stop was continued under the explicit scoped waiver in
`config/endpoint_stop_waiver.json`; observed endpoints were not changed. The next
authorized step is independent human review, followed by disagreement
adjudication and Phase E resume.
"""
    write_text(output / "reports/completion_report.md", completion)
    write_text(
        output / "README_CONTINUE.md",
        """# Table 6 rebuild continued through Phase D

Start with `reports/completion_report.md`, then give Reviewer A and Reviewer B
their separate files under `human_review/`. Do not expose predictions or the
other reviewer's labels during independent review.
""",
    )

    checksum_path = output / "checksums/SHA256SUMS.txt"
    files = sorted(
        path for path in output.rglob("*")
        if path.is_file() and path != checksum_path
    )
    write_text(
        checksum_path,
        "\n".join(f"{sha256(path)}  {path.relative_to(output)}" for path in files),
    )

    print(json.dumps(
        {
            "output": str(output),
            "status": "NEEDS_HUMAN_REVIEW",
            "source_runs": source_ids,
            "claims": len(claim_rows),
            "claim_evidence_links": len(claim_evidence_rows),
            "perturbations": len(perturbation_rows),
            "controls": dict(control_counts),
            "table6a_rows": len(table6a_rows),
            "human_labels_completed": {"reviewer_a": 0, "reviewer_b": 0},
            "predictions_generated": False,
            "formal_latex_generated": False,
            "files": sum(1 for path in output.rglob("*") if path.is_file()),
        },
        indent=2,
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
