"""Synthetic completed-answer protocol exercise; no model invoked."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from codex_proposal import _capture_proposal

out = Path(os.environ['CBA_PROPOSAL_PATH']).parent
context = json.loads(Path(os.environ['CBA_CONTEXT_PATH']).read_text())
usage = {'input_tokens': 11, 'output_tokens': 7,
         'source': 'synthetic isolated protocol fixture, not billed usage',
         'context_digest': os.environ['CBA_CONTEXT_DIGEST']}
(out/'usage.json').write_text(json.dumps(usage))
(out/'codex_usage_audit.json').write_text(json.dumps(dict(usage,
    complete=True, model_started=True, terminal={'status': 'completed'},
    fixture_not_model=True)))
final = {'proposal_json': json.dumps(context['fixture_response'])
         if context.get('construction_feedback') else '{"type":"construction",'}
(out/'codex_last_message.json').write_text(json.dumps(final))
_capture_proposal(out/'codex_last_message.json', out)
