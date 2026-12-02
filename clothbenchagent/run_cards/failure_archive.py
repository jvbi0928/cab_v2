"""Failure-safe inventory, independent of successful verifier/finalize steps."""
from pathlib import Path

from ..utils import write_json


def archive_finalization(run_dir, returncode, error=None):
    root = Path(run_dir).resolve()
    inventory, truncated = [], False
    for path in sorted(root.rglob("*")):
        if len(inventory) >= 10000:
            truncated = True
            break
        if path.is_file() and not path.is_symlink() and path.name != "finalization_archive.json":
            inventory.append({"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size})
    reports = {
        "run_card": (root / "run_card.json").is_file() or (root / "run_cards" / "run_card_summary.csv").is_file(),
        "scene_checks": (root / "scene_verification" / "scene_action_summary.csv").is_file() or
                        any((root / "checks").glob("*/check_results.json")),
    }
    report = {"finalization_returncode": returncode, "error": error,
              "finalization_succeeded": returncode == 0,
              "scene_acceptance": "not_inferred_from_finalization", "artifact_inventory": inventory,
              "inventory_truncated": truncated,
              "report_presence": reports,
              "missing_reports": [name for name, present in reports.items() if not present]}
    write_json(root / "finalization_archive.json", report)
    return report
