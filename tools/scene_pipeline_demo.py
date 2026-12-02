"""Persist synthetic control traces. Does not call any physics solver or model."""
import argparse
from pathlib import Path

from tests.test_scene_package_pipeline import session_fixture, proposal_fixture
from clothbenchagent.evaluation.scene_packages import summarize_scene_runs
from clothbenchagent.utils import write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    run_dirs = []
    for label, offset, late_contact in (("first_pass", 0, 1), ("paired_config_repair", 1, 1),
                                        ("three_noops", 1, 1), ("late_failure", 0, 0)):
        case = output / label
        case.mkdir()
        session = session_fixture(case, offset=offset, late_contact=late_contact)
        provider = None
        if label == "paired_config_repair":
            provider = lambda context: proposal_fixture(session, context, value=0)
        elif label == "three_noops":
            provider = lambda context: proposal_fixture(session, context, value=1)
        result = session.run(provider)
        run_dirs.append(session.root)
        print("{}: {}, attempts={}, subprocesses={} (synthetic, not physics)".format(
            label, result["status"], result["repair_attempts"], result["solver_executions"]))
    write_json(output / "summary.json", summarize_scene_runs(run_dirs))


if __name__ == "__main__":
    main()
