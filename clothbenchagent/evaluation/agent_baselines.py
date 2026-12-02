from pathlib import Path
import textwrap

from .fields import BASELINE_PROTOCOL_FIELDS
from ..utils import ensure_dir, write_csv, write_text


AD_HOC_PROMPT = """
# Ad-Hoc Agent Baseline Prompt

Inspect the solver repository, configure and run the requested cloth benchmark scene, collect outputs, and summarize the result.

This baseline intentionally does not provide a machine-verifiable task contract, capability graph schema, scene/action verifier rules, typed claim gate, run-card schema, or dashboard schema.

Safety note: do not intentionally modify solver physics. Record any uncertainty or missing dependency instead of fabricating success.
"""


STRUCTURED_PROMPT = """
# Structured Prompt Agent Baseline

## Repository inspection
Inspect README/build files and identify likely runner entry points.

## Build/run
Follow repository instructions when possible. If setup fails, record manual_setup_required.

## Scene setup
Map the requested scene using repository-supported configuration or driver mechanisms.

## Telemetry
Collect available logs, timings, output files, and frame artifacts. Mark missing telemetry unavailable.

## Failure handling
Record timeouts, crashes, missing dependencies, and partial outputs. Do not claim physical correctness.

This baseline uses structured headings but no machine-verifiable contracts, capability graph validation, scene/action verifier, typed claim gate, run cards, or dashboard.
"""


CAB_REFERENCE_PROMPT = """
# ClothBenchAgent Full Protocol Reference

The full ClothBenchAgent protocol uses the generated run-case Agent prompt plus machine-verifiable artifacts:

- task contract
- Solver Capability Graph
- native driver discovery requirements
- scene/action verifier
- bounded repair policy
- typed claim gate
- run cards
- offline dashboard
- human review package

Do not duplicate the long run-case Agent prompt here. Use the run directory's `workspace/agent_runs/<agent_run>/agent_prompt.md` as the execution-specific prompt reference when available.
"""


def write_baseline_protocols(evaluation_root):
    evaluation_root = ensure_dir(Path(evaluation_root))
    out = ensure_dir(evaluation_root / "baselines")
    prompts = [
        ("ad_hoc_agent", "ad_hoc_agent_prompt.md", AD_HOC_PROMPT, "no", "no", "no", "no", "not_run", "direct Agent usage without framework evidence gates"),
        ("structured_prompt_agent", "structured_prompt_agent_prompt.md", STRUCTURED_PROMPT, "no", "no", "no", "no", "not_run", "structured natural-language baseline without machine-verifiable gates"),
        ("cab_full", "cab_full_prompt_reference.md", CAB_REFERENCE_PROMPT, "yes", "yes", "yes", "yes", "not_run", "reference protocol; measured only when CAB outputs are registered"),
    ]
    rows = []
    for method_id, filename, text, contract, graph, verifier, claim_gate, basis, notes in prompts:
        write_text(out / filename, textwrap.dedent(text).strip() + "\n")
        rows.append(
            {
                "baseline_id": method_id + "_protocol",
                "method_id": method_id,
                "prompt_file": "baselines/" + filename,
                "machine_verifiable_contract": contract,
                "capability_graph_schema": graph,
                "scene_action_verifier": verifier,
                "typed_claim_gate": claim_gate,
                "external_agent_invoked": "no",
                "evidence_basis": basis,
                "notes": notes,
            }
        )
    write_csv(out / "baseline_protocols.csv", BASELINE_PROTOCOL_FIELDS, rows)
    return {"baseline_dir": out, "rows": rows}
