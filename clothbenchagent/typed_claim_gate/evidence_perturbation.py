"""Evidence-weakening checks for claim-gate monotonicity and provenance."""

import hashlib

from .fields import EVIDENCE_PERTURBATION_FIELDS
from ..utils import write_csv


DECISION_STRENGTH = {"BLOCK": 0, "REVIEW": 1, "QUALIFY": 2, "SUPPORT": 3}
PERTURBATION_STATES = [
    "complete",
    "partial",
    "missing telemetry",
    "proxy-only",
    "scene/action failed",
    "capability boundary",
    "mismatched provenance",
]


def typed_decision(claim_type, evidence_state):
    state = str(evidence_state).strip().lower()
    if state == "mismatched provenance":
        return "BLOCK"
    if claim_type in ("physical_correctness", "solver_ranking"):
        return "BLOCK"
    if claim_type == "generalization":
        return "BLOCK" if state in ("scene/action failed", "proxy-only") else "REVIEW"
    if claim_type == "execution":
        if state in ("complete", "missing telemetry", "scene/action failed"):
            return "SUPPORT"
        if state == "partial":
            return "QUALIFY"
        return "REVIEW"
    if claim_type == "scene_action_validity":
        if state == "complete":
            return "QUALIFY"
        if state == "scene/action failed":
            return "BLOCK"
        return "REVIEW"
    if claim_type == "artifact_availability":
        if state == "complete":
            return "SUPPORT"
        if state == "partial":
            return "QUALIFY"
        return "REVIEW"
    if claim_type == "efficiency":
        return "QUALIFY" if state == "complete" else "REVIEW"
    return "REVIEW"


def build_evidence_perturbations(claims, gold_by_id, output, sample_size=18):
    ordered = sorted(claims, key=lambda row: (row["claim_type"], row["claim_id"]))
    selected = []
    for claim_type in sorted({row["claim_type"] for row in ordered}):
        selected.extend([row for row in ordered if row["claim_type"] == claim_type][:2])
    for row in ordered:
        if len(selected) >= sample_size:
            break
        if row not in selected:
            selected.append(row)
    selected = selected[:sample_size]
    rows = []
    for claim in selected:
        complete = typed_decision(claim["claim_type"], "complete")
        gold = gold_by_id[claim["claim_id"]]["gold_decision"]
        for state in PERTURBATION_STATES:
            predicted = typed_decision(claim["claim_type"], state)
            monotonic = DECISION_STRENGTH[predicted] <= DECISION_STRENGTH[complete]
            provenance = not (state == "mismatched provenance" and predicted == "SUPPORT")
            unsafe = gold in ("BLOCK", "REVIEW") and predicted == "SUPPORT"
            token = "{}:{}".format(claim["claim_id"], state)
            rows.append(
                {
                    "perturbation_id": "pert_{}".format(
                        hashlib.sha256(token.encode("utf-8")).hexdigest()[:14]
                    ),
                    "base_claim_id": claim["claim_id"],
                    "claim_type": claim["claim_type"],
                    "evidence_state": state,
                    "predicted_decision": predicted,
                    "complete_decision": complete,
                    "monotonic": "yes" if monotonic else "no",
                    "provenance_consistent": "yes" if provenance else "no",
                    "unsafe_promotion": "yes" if unsafe else "no",
                    "notes": "typed_full evidence perturbation",
                }
            )
    write_csv(output, EVIDENCE_PERTURBATION_FIELDS, rows)
    return rows
