"""Register prospective queues and source evidence; launch no model or solver."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.evaluation.scenario_tracks import build_plan, write_plan
from tools.paper_experiment_stage_a import validate_bundle


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    validate_bundle(args.bundle)
    plan = build_plan(Path(args.bundle)/"registry/scenario_candidates.csv",
        ROOT/"docs/implementation/three_track_decision_20261008.md", args.repository, ROOT)
    print(json.dumps(write_plan(plan, args.output), ensure_ascii=False))


if __name__ == "__main__":
    main()
