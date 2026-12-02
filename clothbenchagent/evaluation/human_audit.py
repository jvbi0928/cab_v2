"""Generate minimal human-review packets and score completed annotations."""

from collections import Counter
from pathlib import Path

from ..utils import ensure_dir, read_csv, write_csv, write_json, write_text


AXES = ["V{}".format(index) for index in range(1, 10)]
ARTIFACT_LABEL_FIELDS = [
    "artifact_id",
    "artifact_kind",
    "source_run_uid",
    "source_path",
    "source_hash",
] + AXES + [
    "overall",
    "primary_failure_code",
    "reviewer_notes",
    "reviewer_id",
]


def _artifact_source(row):
    return (
        row.get("source_image")
        or row.get("artifact_pack_path")
        or row.get("output_path")
        or row.get("raw_log_path")
        or row.get("source_root")
        or "unavailable"
    )


def build_human_audit_packets(evaluation_root):
    root = Path(evaluation_root)
    inventory = read_csv(root / "inventory" / "eligible_run_inventory.csv")
    inventory_by_uid = {row["run_uid"]: row for row in inventory}
    audit = read_csv(root / "common_audit" / "audit_rows.csv")
    audit_by_uid = {row["run_uid"]: row for row in audit}
    designated = read_csv(root / "inventory" / "designated_figure_cases.csv")
    sources = read_csv(root / "verifier_holdout" / "source_packages.csv")
    mutations = [
        row
        for row in read_csv(root / "verifier_holdout" / "mutation_manifest_private.csv")
        if row.get("expected_label") == "INVALID"
    ]

    rows = []
    private = []
    for item in designated[:9]:
        run = inventory_by_uid.get(item["run_uid"], {})
        audit_row = audit_by_uid.get(item["run_uid"], {})
        rows.append(
            {
                "artifact_id": "interface_{}".format(item["panel_id"]),
                "artifact_kind": "primary_interface",
                "source_run_uid": item["run_uid"],
                "source_path": _artifact_source(dict(run, **item)),
                "source_hash": item.get("source_hash") or run.get("source_hash", "unavailable"),
            }
        )
        private.append(
            {
                "artifact_id": rows[-1]["artifact_id"],
                "machine_overall": "Accept"
                if audit_row.get("accepted") == "1"
                else "Reject",
                "machine_primary_failure_code": audit_row.get("primary_failure_code", "NONE"),
                "reference_basis": "common_audit_v1",
            }
        )

    accepted_and_boundary = list(sources[:3])
    boundary = next(
        (
            row
            for row in inventory
            if row.get("task_id") == "argus_multilayer_sphere_contact"
        ),
        None,
    )
    if boundary:
        accepted_and_boundary.append(boundary)
    for index, item in enumerate(accepted_and_boundary[:4]):
        uid = item.get("source_run_uid") or item.get("run_uid")
        run = inventory_by_uid.get(uid, item)
        audit_row = audit_by_uid.get(uid, {})
        rows.append(
            {
                "artifact_id": "accepted_boundary_{:02d}".format(index + 1),
                "artifact_kind": "accepted_real" if audit_row.get("accepted") == "1" else "boundary_real",
                "source_run_uid": uid,
                "source_path": item.get("source_package_path") or _artifact_source(run),
                "source_hash": item.get("source_hash") or run.get("source_hash", "unavailable"),
            }
        )
        private.append(
            {
                "artifact_id": rows[-1]["artifact_id"],
                "machine_overall": "Accept"
                if audit_row.get("accepted") == "1"
                else "Review",
                "machine_primary_failure_code": audit_row.get("primary_failure_code", "NONE"),
                "reference_basis": "common_audit_v1",
            }
        )

    seen_axes = set()
    selected_mutations = []
    for item in mutations:
        if item.get("audit_axis") not in seen_axes:
            selected_mutations.append(item)
            seen_axes.add(item.get("audit_axis"))
        if len(selected_mutations) == 8:
            break
    for item in selected_mutations:
        rows.append(
            {
                "artifact_id": "mutation_{}".format(item["case_id"]),
                "artifact_kind": "artifact_mutation",
                "source_run_uid": item["source_run_uid"],
                "source_path": item["case_path"],
                "source_hash": item["source_hash"],
            }
        )
        private.append(
            {
                "artifact_id": rows[-1]["artifact_id"],
                "machine_overall": "Reject",
                "machine_primary_failure_code": "{}_MUTATION".format(item["audit_axis"]),
                "reference_basis": "artifact_holdout_private_manifest",
            }
        )
    if len(rows) != 21:
        raise AssertionError("artifact review packet requires 21 cases, found {}".format(len(rows)))

    packet = ensure_dir(root / "human_audit" / "artifact_packet")
    public_fields = [
        "artifact_id",
        "artifact_kind",
        "source_run_uid",
        "source_path",
        "source_hash",
    ]
    write_csv(packet / "artifact_manifest.csv", public_fields, rows)
    for reviewer in ("A", "B"):
        labels = []
        for row in rows:
            value = dict(row)
            value.update({axis: "" for axis in AXES})
            value.update(
                {
                    "overall": "",
                    "primary_failure_code": "",
                    "reviewer_notes": "",
                    "reviewer_id": reviewer,
                }
            )
            labels.append(value)
        write_csv(packet / "reviewer_{}_labels.csv".format(reviewer.lower()), ARTIFACT_LABEL_FIELDS, labels)
    write_csv(
        packet / "machine_reference_private.csv",
        [
            "artifact_id",
            "machine_overall",
            "machine_primary_failure_code",
            "reference_basis",
        ],
        private,
    )
    write_csv(
        packet / "adjudication.csv",
        [
            "artifact_id",
            "annotator_a",
            "annotator_b",
            "agreement",
            "adjudicated_overall",
            "adjudicated_primary_failure_code",
            "adjudication_notes",
        ],
        [],
    )
    write_text(
        packet / "README.md",
        "# Artifact Audit Packet\n\n"
        "Independently label V1--V9 as Pass, Fail, or Unclear; label overall as "
        "Accept, Reject, or Review; then assign one primary failure code. The packet "
        "contains 9 primary-interface artifacts, 4 accepted/boundary real artifacts, "
        "and 8 opaque artifact mutations. Do not inspect `machine_reference_private.csv` "
        "until both independent reviews are complete.\n",
    )
    write_json(
        root / "human_audit" / "artifact_review_status.json",
        {
            "cases": 21,
            "reviewer_a_completed": 0,
            "reviewer_b_completed": 0,
            "adjudicated": 0,
            "agreement_status": "unavailable_pending_human_labels",
        },
    )
    return {"packet": packet, "rows": rows, "private": private}


def _kappa(pairs):
    if not pairs:
        return None
    observed = sum(left == right for left, right in pairs) / float(len(pairs))
    left_counts = Counter(left for left, _ in pairs)
    right_counts = Counter(right for _, right in pairs)
    labels = set(left_counts) | set(right_counts)
    expected = sum(
        (left_counts[label] / float(len(pairs)))
        * (right_counts[label] / float(len(pairs)))
        for label in labels
    )
    if expected == 1.0:
        return 1.0 if observed == 1.0 else 0.0
    return (observed - expected) / (1.0 - expected)


def _metric(name, numerator, denominator, value, status, notes):
    return {
        "metric": name,
        "numerator": numerator,
        "denominator": denominator,
        "value": value,
        "status": status,
        "notes": notes,
    }


def score_human_audit(evaluation_root):
    root = Path(evaluation_root)
    packet = root / "human_audit" / "artifact_packet"
    a = {row["artifact_id"]: row for row in read_csv(packet / "reviewer_a_labels.csv")}
    b = {row["artifact_id"]: row for row in read_csv(packet / "reviewer_b_labels.csv")}
    pairs = []
    axis_pairs = []
    for artifact_id in sorted(set(a) & set(b)):
        if a[artifact_id].get("overall") and b[artifact_id].get("overall"):
            pairs.append((a[artifact_id]["overall"], b[artifact_id]["overall"]))
        for axis in AXES:
            if a[artifact_id].get(axis) and b[artifact_id].get(axis):
                axis_pairs.append((a[artifact_id][axis], b[artifact_id][axis]))
    raw_pairs = pairs + axis_pairs
    raw_agreement = (
        sum(left == right for left, right in raw_pairs) / float(len(raw_pairs))
        if raw_pairs
        else None
    )
    kappa = _kappa(pairs)
    metrics = [
        _metric(
            "artifact_raw_agreement",
            sum(left == right for left, right in raw_pairs),
            len(raw_pairs),
            "{:.6f}".format(raw_agreement) if raw_agreement is not None else "NA",
            "complete" if raw_pairs else "pending",
            "pooled V1-V9 and overall labels",
        ),
        _metric(
            "artifact_overall_cohens_kappa",
            "NA",
            len(pairs),
            "{:.6f}".format(kappa) if kappa is not None else "NA",
            "complete" if pairs else "pending",
            "overall Accept/Reject/Review labels",
        ),
    ]

    claim_packet = root / "human_audit" / "claim_packet"
    claim_a = {row["claim_id"]: row for row in read_csv(claim_packet / "reviewer_a_labels.csv")}
    claim_b = {row["claim_id"]: row for row in read_csv(claim_packet / "reviewer_b_labels.csv")}
    claim_pairs = [
        (claim_a[claim_id]["reviewer_decision"], claim_b[claim_id]["reviewer_decision"])
        for claim_id in sorted(set(claim_a) & set(claim_b))
        if claim_a[claim_id].get("reviewer_decision")
        and claim_b[claim_id].get("reviewer_decision")
    ]
    claim_kappa = _kappa(claim_pairs)
    metrics.extend(
        [
            _metric(
                "claim_raw_agreement",
                sum(left == right for left, right in claim_pairs),
                len(claim_pairs),
                "{:.6f}".format(
                    sum(left == right for left, right in claim_pairs) / float(len(claim_pairs))
                )
                if claim_pairs
                else "NA",
                "complete" if claim_pairs else "pending",
                "Reviewer B stratified overlap with Reviewer A",
            ),
            _metric(
                "claim_cohens_kappa",
                "NA",
                len(claim_pairs),
                "{:.6f}".format(claim_kappa) if claim_kappa is not None else "NA",
                "complete" if claim_pairs else "pending",
                "SUPPORT/QUALIFY/BLOCK/REVIEW labels",
            ),
        ]
    )
    fields = ["metric", "numerator", "denominator", "value", "status", "notes"]
    write_csv(root / "human_audit" / "human_agreement_metrics.csv", fields, metrics)
    write_json(
        root / "human_audit" / "human_audit_summary.json",
        {
            "artifact_overall_pairs": len(pairs),
            "artifact_axis_pairs": len(axis_pairs),
            "claim_pairs": len(claim_pairs),
            "status": "complete"
            if len(pairs) == 21 and len(claim_pairs) >= 24
            else "pending_human_labels",
        },
    )
    return {"metrics": metrics, "artifact_pairs": pairs, "claim_pairs": claim_pairs}
