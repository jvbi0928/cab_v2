from pathlib import Path

from .fields import SCENE_ACTION_SCORE_FIELDS, SCENE_ACTION_SUMMARY_FIELDS, REPAIR_POLICY_FIELDS
from .verify import verify_scene_action, write_outputs
from ..utils import ensure_dir, write_json, write_text


def _markdown(result):
    lines = [
        "# Scene/Action Verification Report",
        "",
        "## Summary",
        "",
        "- Status: {}".format(result.get("status", "INSUFFICIENT_EVIDENCE")),
        "- Case: {}".format(result.get("report", {}).get("case_slug", "unavailable")),
        "- Solver: {}".format(result.get("report", {}).get("solver", "unavailable")),
        "",
        "## Combo Results",
        "",
    ]
    for row in result.get("summary_rows", []):
        lines.append(
            "- `{combo_id}`: {scene_action_status}, formal_execution_allowed={formal_execution_allowed}, paper_use_level={paper_use_level}, primary_failure_reason={primary_failure_reason}".format(
                **row
            )
        )
    lines.extend(
        [
            "",
            "## Boundary",
            "",
            "This verifier checks whether the intended benchmark scene and action are evidenced. It does not certify physical correctness, strict non-penetration, exact frictional validity, or solver superiority.",
            "",
        ]
    )
    return "\n".join(lines)


def write_scene_action_reports(run_dir, combo_id=None):
    run_dir = Path(run_dir)
    result = verify_scene_action(run_dir, combo_id=combo_id)
    out = write_outputs(run_dir, result)
    write_json(out / "scene_action_verification_report.json", result["report"])
    write_text(out / "scene_action_verification_report.md", _markdown(result))
    return result
