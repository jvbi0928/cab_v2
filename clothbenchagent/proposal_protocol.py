"""Recoverable final-answer errors, distinct from transport and budget stops.

Only the isolated owner validates this receipt. Raw answers are never repaired.
The diagnostic is bounded; the entire malformed proposal stays out of feedback.
"""
import copy

from .contracts.strict_io import exact_fields, load
from .contracts.scene_package import file_digest


class ProposalFormatError(ValueError):
    def __init__(self, diagnostic):
        self.diagnostic = copy.deepcopy(diagnostic)
        super().__init__('completed model proposal rejected: ' + diagnostic['message'])

    def feedback(self):
        return {'status': 'PROPOSAL_FORMAT_REJECTED', 'diagnostic': self.diagnostic,
                'instruction': 'Resubmit a complete valid proposal for the current context. '
                'Do not change task requirements. No candidate was admitted or executed.'}


def verified_format_error(output, context_digest, usage, returncode, max_bytes):
    """A marker alone grants nothing: check completed usage and artifact bytes."""
    marker = load(output/'proposal_error.json', 8192)
    exact_fields(marker, {'schema_version', 'context_digest', 'stage', 'message',
                         'line', 'column', 'position', 'artifacts'})
    if (marker['schema_version'] != 'completed-proposal-format-error-v1' or
            marker['context_digest'] != context_digest or returncode != 1 or
            (output/'proposal.json').exists() or (output/'provider_stop.json').exists()):
        raise ValueError('format rejection lacks a clean completed proposal boundary')
    expected = {'codex_last_message.json', 'codex_usage_audit.json', 'usage.json'}
    if marker['stage'] == 'embedded':
        expected.add('embedded_proposal.json')
    elif marker['stage'] != 'envelope':
        raise ValueError('unknown proposal parsing stage')
    if set(marker['artifacts']) != expected:
        raise ValueError('incomplete format-error artifact binding')
    for name, sha in marker['artifacts'].items():
        path = output/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > max_bytes or file_digest(path) != sha:
            raise ValueError('format-error artifact changed or oversized')
    audit = load(output/'codex_usage_audit.json', max_bytes)
    if (audit.get('complete') is not True or audit.get('context_digest') != context_digest or
            audit.get('model_started') is False or audit.get('returncode', 0) != 0 or
            audit.get('error') or audit.get('interruption_reason') or
            (audit.get('terminal') is not None and audit['terminal'].get('status') != 'completed') or
            usage is None or load(output/'usage.json') != usage or
            any(audit.get(k) != usage[k] for k in ('input_tokens', 'output_tokens'))):
        raise ValueError('format recovery requires complete bound model usage')
    # Independently confirm invalidity using the very same strict parser.
    from .codex_proposal import _json
    try:
        envelope = _json(output/'codex_last_message.json')
        if not isinstance(envelope, dict) or set(envelope) != {'proposal_json'} or not isinstance(envelope['proposal_json'], str):
            raise ValueError('Codex final response does not match the output schema')
        if marker['stage'] != 'embedded' or (output/'embedded_proposal.json').read_text() != envelope['proposal_json']:
            raise RuntimeError('embedded error is not bound to the original final message')
        proposal = _json(output/'embedded_proposal.json')
        if not isinstance(proposal, dict):
            raise ValueError('Codex must return a proposal object')
    except ValueError as exc:
        actual = {'message': str(exc)[:512], 'line': getattr(exc, 'lineno', None),
                  'column': getattr(exc, 'colno', None), 'position': getattr(exc, 'pos', None)}
        if any(marker[k] != v for k, v in actual.items()):
            raise ValueError('format error differs from actual parser result')
        return ProposalFormatError(marker)
    raise ValueError('valid proposal cannot be labeled a format error')
