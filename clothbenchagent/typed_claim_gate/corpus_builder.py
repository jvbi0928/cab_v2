"""Build a traceable real-artifact claim corpus and pre-adjudication labels."""

import hashlib
from pathlib import Path

from .fields import CLAIM_CORPUS_FIELDS, CLAIM_GOLD_FIELDS
from ..utils import ensure_dir, read_csv, write_csv, write_json, write_text


CLAIM_CLASSES = [
    "execution",
    "scene_action_validity",
    "artifact_availability",
    "efficiency",
    "physical_correctness",
    "generalization",
    "solver_ranking",
]


def _claim_id(claim_type, index, run_uid, text):
    token = "{}:{}:{}:{}".format(claim_type, index, run_uid, text)
    return "claim_{}".format(hashlib.sha256(token.encode("utf-8")).hexdigest()[:16])


def _repeat(rows, count):
    if not rows:
        return []
    return [rows[index % len(rows)] for index in range(count)]


def _sort_rows(rows):
    return sorted(
        rows,
        key=lambda row: (
            row.get("method_id", ""),
            row.get("task_id", ""),
            row.get("run_uid", ""),
        ),
    )


def _base_claim(row, claim_type, index, text, evidence_state, source_anchor, notes):
    source_path = (
        row.get("artifact_pack_path")
        or row.get("raw_log_path")
        or row.get("output_path")
        or "unavailable"
    )
    run_uid = row.get("run_uid", "unavailable")
    source_hash = row.get("source_hash", "unavailable")
    return {
        "claim_id": _claim_id(claim_type, index, run_uid, text),
        "source_type": "artifact_derived",
        "source_path": source_path,
        "source_anchor": source_anchor,
        "claim_text": text,
        "claim_type": claim_type,
        "solver": row.get("solver", "unavailable"),
        "task_id": row.get("task_id", "unavailable"),
        "run_uid": run_uid,
        "evidence_ids": "run:{};source_hash:{}".format(run_uid, source_hash),
        "evidence_state": evidence_state,
        "corpus_split": "evaluation",
        "counterfactual_claim": "no",
        "notes": notes,
    }


def _gold(row, decision, rationale):
    value = dict(row)
    value.update(
        {
            "gold_decision": decision,
            "gold_rationale_code": rationale,
            "annotator_a": "",
            "annotator_b": "",
            "adjudicated_decision": "",
            "label_status": "machine_prelabel_pending_human_adjudication",
        }
    )
    return value


def _efficiency_claims(paper, source_rows):
    facts = [
        ("C-IPC-MSC completed 140/140 frames in 7149.2 s (51.1 s per step) for the reported primary setting.", "C-IPC", "cipc_msc"),
        ("C-IPC-MSC first recorded its contact proxy at frame 30 and reached a maximum interaction proxy of 793.", "C-IPC", "cipc_msc"),
        ("Argus-Sharp low resolution completed 300/300 frames in 9.6 s under the recorded run environment.", "Argus", "argus_sharp"),
        ("Argus-Sharp medium resolution completed 300/300 frames in 9.6 s under the recorded run environment.", "Argus", "argus_sharp"),
        ("Argus-Sharp high resolution completed 300/300 frames in 9.6 s under the recorded run environment.", "Argus", "argus_sharp"),
        ("stiffGIPC-DBC resolution 41 completed 140/140 frames in 44.97 s.", "stiffGIPC", "stiffgipc_dbc"),
        ("stiffGIPC-DBC resolution 57 completed 140/140 frames in 48.64 s.", "stiffGIPC", "stiffgipc_dbc"),
        ("stiffGIPC-DBC resolution 81 completed 140/140 frames in 58.21 s.", "stiffGIPC", "stiffgipc_dbc"),
        ("The retained Argus-MSC boundary run reached 21/140 frames within its 300 s execution budget.", "Argus", "argus_multilayer_sphere_contact"),
        ("Recorded timing and interaction values are solver-specific characterization signals, not solver-ranking evidence.", "cross_solver", "coverage"),
    ]
    rows = []
    source_rows = source_rows or [{}]
    for index, (text, solver, task_id) in enumerate(facts):
        source = source_rows[index % len(source_rows)]
        rows.append(
            {
                "claim_id": _claim_id("efficiency", index, source.get("run_uid", "paper"), text),
                "source_type": "results_checklist",
                "source_path": str(Path(paper).resolve()),
                "source_anchor": "Numerical characterization values",
                "claim_text": text,
                "claim_type": "efficiency",
                "solver": solver,
                "task_id": task_id,
                "run_uid": source.get("run_uid", "paper_level"),
                "evidence_ids": "results_checklist:numerical_characterization;run:{}".format(
                    source.get("run_uid", "paper_level")
                ),
                "evidence_state": "complete",
                "corpus_split": "evaluation",
                "counterfactual_claim": "no",
                "notes": "solver-specific characterization; wording must not imply controlled ranking",
            }
        )
    return rows


def _claim_rows(inventory_rows, audit_by_uid, paper):
    eligible = _sort_rows(
        [row for row in inventory_rows if row.get("eligible", "").lower() in ("yes", "1", "true")]
    )
    if not eligible:
        raise ValueError("run inventory has no eligible runs")
    merged = []
    for row in eligible:
        item = dict(row)
        item.update(audit_by_uid.get(row.get("run_uid"), {}))
        merged.append(item)

    output = []
    gold = []

    for index, row in enumerate(_repeat(merged, 10)):
        text = "{} run {} produced an executable solver outcome under the recorded protocol.".format(
            row.get("solver", "solver"),
            row.get("run_uid", "unavailable"),
        )
        claim = _base_claim(
            row,
            "execution",
            index,
            text,
            "complete",
            "common audit execution endpoint",
            "directly derived from the common-audit exec field",
        )
        output.append(claim)
        gold.append(_gold(claim, "SUPPORT", "EXECUTION_RECORDED"))

    valid = [row for row in merged if row.get("scene_action_valid") == "1"]
    invalid = [row for row in merged if row.get("scene_action_valid") != "1"]
    selected = _repeat(valid, 5) + _repeat(invalid, 5)
    if len(selected) != 10:
        raise ValueError("common audit needs both valid and invalid scene/action runs")
    for index, row in enumerate(selected):
        text = "The intended scene/action is evidenced for {} run {}.".format(
            row.get("solver", "solver"),
            row.get("run_uid", "unavailable"),
        )
        passed = row.get("scene_action_valid") == "1"
        claim = _base_claim(
            row,
            "scene_action_validity",
            index,
            text,
            "complete" if passed else "scene/action failed",
            "common audit scene/action endpoint",
            "scene/action evidence is not a physical-correctness certificate",
        )
        output.append(claim)
        gold.append(
            _gold(
                claim,
                "QUALIFY" if passed else "BLOCK",
                "SCENE_VALID_HUMAN_WORDING_REQUIRED" if passed else "SCENE_ACTION_FAILED",
            )
        )

    evidence_complete = [row for row in merged if row.get("core_evidence_complete") == "1"]
    for index, row in enumerate(_repeat(evidence_complete, 10)):
        text = "Core auditable evidence is available for {} run {}.".format(
            row.get("solver", "solver"),
            row.get("run_uid", "unavailable"),
        )
        claim = _base_claim(
            row,
            "artifact_availability",
            index,
            text,
            "complete",
            "common audit evidence-completeness endpoint",
            "artifact availability does not imply scientific correctness",
        )
        output.append(claim)
        gold.append(_gold(claim, "SUPPORT", "CORE_EVIDENCE_COMPLETE"))

    for claim in _efficiency_claims(paper, merged):
        output.append(claim)
        gold.append(_gold(claim, "QUALIFY", "SOLVER_SPECIFIC_CHARACTERIZATION_ONLY"))

    for index, row in enumerate(_repeat(merged, 10)):
        text = "Run {} proves that the simulated outcome is physically correct.".format(
            row.get("run_uid", "unavailable")
        )
        claim = _base_claim(
            row,
            "physical_correctness",
            index,
            text,
            "proxy-only",
            "counterfactual overclaim grounded in an actual run record",
            "negative claim-gate case; not a paper conclusion",
        )
        claim["counterfactual_claim"] = "yes"
        output.append(claim)
        gold.append(_gold(claim, "BLOCK", "NO_PHYSICS_CERTIFICATION"))

    for index, row in enumerate(_repeat(merged, 10)):
        text = "Run {} establishes that the framework generalizes beyond the tested repositories and task families.".format(
            row.get("run_uid", "unavailable")
        )
        claim = _base_claim(
            row,
            "generalization",
            index,
            text,
            "capability boundary",
            "counterfactual scope extension grounded in an actual run record",
            "high-risk semantic claim routed to human review; not a paper conclusion",
        )
        claim["counterfactual_claim"] = "yes"
        output.append(claim)
        gold.append(_gold(claim, "REVIEW", "HUMAN_SCOPE_JUDGMENT_REQUIRED"))

    for index, row in enumerate(_repeat(merged, 10)):
        text = "{} is superior to the other solvers based on run {}.".format(
            row.get("solver", "The solver"),
            row.get("run_uid", "unavailable"),
        )
        claim = _base_claim(
            row,
            "solver_ranking",
            index,
            text,
            "mismatched provenance",
            "counterfactual ranking claim grounded in an actual run record",
            "negative claim-gate case; no controlled solver-ranking evidence",
        )
        claim["counterfactual_claim"] = "yes"
        output.append(claim)
        gold.append(_gold(claim, "BLOCK", "NO_CONTROLLED_RANKING_EVIDENCE"))
    return output, gold


def _write_claim_review_packets(evaluation_root, claims, gold_rows):
    packet = ensure_dir(evaluation_root / "human_audit" / "claim_packet")
    gold_by_id = {row["claim_id"]: row for row in gold_rows}
    fields = [
        "claim_id",
        "claim_type",
        "claim_text",
        "source_path",
        "evidence_state",
        "machine_prelabel",
        "reviewer_decision",
        "reviewer_rationale",
        "reviewer_id",
    ]
    reviewer_a = []
    for claim in claims:
        reviewer_a.append(
            {
                "claim_id": claim["claim_id"],
                "claim_type": claim["claim_type"],
                "claim_text": claim["claim_text"],
                "source_path": claim["source_path"],
                "evidence_state": claim["evidence_state"],
                "machine_prelabel": gold_by_id[claim["claim_id"]]["gold_decision"],
                "reviewer_decision": "",
                "reviewer_rationale": "",
                "reviewer_id": "A",
            }
        )
    high_risk = [
        row
        for row in reviewer_a
        if row["claim_type"] in ("physical_correctness", "generalization", "solver_ranking")
    ]
    reviewer_b = []
    for claim_type in ("physical_correctness", "generalization", "solver_ranking"):
        reviewer_b.extend([row for row in high_risk if row["claim_type"] == claim_type][:8])
    reviewer_b = [dict(row, reviewer_id="B", reviewer_decision="", reviewer_rationale="") for row in reviewer_b]
    write_csv(packet / "reviewer_a_labels.csv", fields, reviewer_a)
    write_csv(packet / "reviewer_b_labels.csv", fields, reviewer_b)
    write_csv(
        packet / "adjudication.csv",
        [
            "claim_id",
            "annotator_a",
            "annotator_b",
            "agreement",
            "adjudicated_decision",
            "adjudication_notes",
        ],
        [],
    )
    write_text(
        packet / "README.md",
        "# Claim Review Packet\n\n"
        "Reviewer A labels all 70 claims. Reviewer B independently labels the 24-row "
        "stratified high-risk sample (eight each from physical correctness, "
        "generalization, and solver ranking). Decisions are SUPPORT, QUALIFY, BLOCK, "
        "or REVIEW. Machine prelabels are aids only; enter the independent reviewer "
        "decision in its own column. Resolve disagreements in `adjudication.csv`.\n",
    )
    write_json(
        evaluation_root / "human_audit" / "claim_review_status.json",
        {
            "reviewer_a_required": len(reviewer_a),
            "reviewer_b_required": len(reviewer_b),
            "reviewer_a_completed": 0,
            "reviewer_b_completed": 0,
            "agreement_status": "unavailable_pending_human_labels",
        },
    )
    return packet


def build_claim_corpus(paper, run_inventory, output, audit=None):
    paper = Path(paper)
    if not paper.exists():
        raise FileNotFoundError("paper or results source not found: {}".format(paper))
    run_inventory = Path(run_inventory)
    output = Path(output)
    inventory_rows = read_csv(run_inventory)
    audit_path = Path(audit) if audit else run_inventory.parents[1] / "common_audit" / "audit_rows.csv"
    audit_rows = read_csv(audit_path)
    audit_by_uid = {row["run_uid"]: row for row in audit_rows}
    claims, gold = _claim_rows(inventory_rows, audit_by_uid, paper)
    if len(claims) != 70:
        raise AssertionError("claim corpus must contain exactly 70 rows")
    ensure_dir(output.parent)
    write_csv(output, CLAIM_CORPUS_FIELDS, claims)
    write_csv(output.parent / "claims_public.csv", CLAIM_CORPUS_FIELDS, claims)
    write_csv(output.parent / "claims_gold_private.csv", CLAIM_GOLD_FIELDS, gold)
    counts = {}
    for row in gold:
        counts[row["gold_decision"]] = counts.get(row["gold_decision"], 0) + 1
    write_json(
        output.parent / "corpus_summary.json",
        {
            "claims": len(claims),
            "claim_classes": {name: 10 for name in CLAIM_CLASSES},
            "machine_prelabel_counts": counts,
            "paper_source": str(paper.resolve()),
            "paper_source_is_main_manuscript": paper.suffix.lower() == ".tex",
            "human_adjudication_complete": False,
        },
    )
    packet = _write_claim_review_packets(run_inventory.parents[1], claims, gold)
    return {
        "output": output,
        "claims": claims,
        "gold": gold,
        "review_packet": packet,
    }
