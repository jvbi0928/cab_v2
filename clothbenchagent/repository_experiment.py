"""Explicit unqualified execution, not a shortcut to adapter registration.

An owner may request a real experiment while a diagnostic qualification question
is unresolved. Preserve that distinction in authority, prompts and delivery.
"""
from .contracts.strict_io import exact_fields


def validate_authorization(value):
    exact_fields(value, {'schema_version', 'reason'})
    if value['schema_version'] != 'owner-repository-experiment-v1':
        raise ValueError('explicit owner experiment authorization required')
    if not isinstance(value['reason'], str) or not value['reason'].strip() or len(value['reason']) > 2000:
        raise ValueError('bounded actual owner decision required')
    return value


def stage_message():
    return (
        'Current stage: owner-authorized repository experiment, NOT adapter qualification. '
        'Execute the original requested simulation with fresh task assets using the granted '
        'repository environment and retained internally authored adapter if suitable. '
        'The owner knowingly requested execution despite an unresolved qualification diagnostic. '
        'Do not repeat qualification or independent-reference comparisons as a prerequisite. '
        'Read components() and source/components/README.md for fresh assets. '
        'Use exec(runtime="environment") for the actual solver program; its mainline role is '
        'diagnostic because this entry does not confer independently checked target acceptance. '
        'Do not call unavailable native_exec/adapter_exec or register the draft yourself. '
        'Keep source-supported parameters, immutable initial inputs, actual native states, '
        'timestamps, logs, unsuccessful attempts and limitations. Do not interrupt a normal '
        'solve for a diagnostic suspicion. Use await_job until terminal. '
        'A driver-level short check/freeze is candidate evidence, NOT the independent owner '
        'short-run gate. Do not claim they are equivalent. Complete the requested duration '
        'and factual handoff; any unsupported observation stays UNKNOWN. '
        'The owner will separately inspect and render retained real states. '
        'Success here means an experiment executed, NOT registered capability, physics '
        'certification or completion of the formal public natural-language pipeline.'
    )
