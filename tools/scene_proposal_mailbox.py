"""Interactive proposal-only bridge. No model API or canned solver answer.

The current conversational agent reads context, then submits a hash-bound JSON
envelope. Waiting time is charged by SceneConstruction; token usage is unknown,
not zero. This is not a claim of unattended natural-language automation.
"""
import argparse
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest, immutable_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mailbox", required=True)
    args = parser.parse_args()
    context = load(os.environ["CBA_CONTEXT_PATH"])
    root = Path(args.mailbox)
    root.mkdir(parents=True, exist_ok=True)
    key = digest(context)
    immutable_json(root/(key+".request.json"), {"context_digest": key, "context_path": os.environ["CBA_CONTEXT_PATH"],
        "provider_kind": "interactive_current_conversation_agent", "additional_model_api_calls": 0,
        "conversation_tokens": None, "token_accounting": "not exposed by this bridge"})
    response = root/(key+".response.json")
    deadline = time.monotonic()+context["agent_call_timeout_seconds"]
    while time.monotonic() < deadline:
        if response.exists():
            envelope = load(response)
            if set(envelope) != {"context_digest", "proposal"} or envelope["context_digest"] != key:
                raise ValueError("response is not bound to the supplied context")
            immutable_json(os.environ["CBA_PROPOSAL_PATH"], envelope["proposal"])
            return
        time.sleep(.2)
    raise TimeoutError("interactive proposal budget exhausted")


if __name__ == "__main__":
    main()
