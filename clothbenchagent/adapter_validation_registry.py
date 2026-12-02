"""Owner validation providers, NOT Agent execution adapters.

An unknown solver is a coverage gap, never a reason to fall back to C-IPC.
Providers must verify environment identity, not trust a claimed format label.
"""
from importlib import import_module

PROVIDERS = {
    'cipc-sewn-passive-readback-v1': dict(suite='cipc-sewn-passive-target-validation-v1',
        base=None,extensions={},target='clothbenchagent.cipc_sewn_target',target_validation_only=True),
    'cipc-passive-readback-v1': dict(suite='cipc-mixed-passive-target-validation-v1',
        base=None,extensions={},target='clothbenchagent.cipc_mixed_target',target_validation_only=True),
    'cipc-shell-readback-v1': dict(suite='cipc-fresh-shell-base-v1',
        base='clothbenchagent.cipc_adapter_base_validation',
        extensions={'oipc_shell_self_collision':'clothbenchagent.cipc_adapter_contact_validation'},
        target='clothbenchagent.cipc_adapter_target'),
}


def provider(manifest):
    formats=list(manifest.get('execution',{}).get('observations',{}).values())
    if len(formats)!=1 or formats[0] not in PROVIDERS:
        raise ValueError('VALIDATION_CAPABILITY_GAP: no independent provider for '+repr(formats))
    return dict(PROVIDERS[formats[0]],observation_format=formats[0])


def base_for_suite(suite):
    if suite in ('cipc-shell-self-contact-extension-v1','cipc-shell-self-contact-extension-v2'):
        return import_module('clothbenchagent.cipc_adapter_contact_validation')
    found=[v for v in PROVIDERS.values() if v['suite']==suite and v['base'] is not None]
    if len(found)!=1:raise ValueError('VALIDATION_CAPABILITY_GAP: unknown/ambiguous suite '+str(suite))
    return import_module(found[0]['base'])


def target_provider(manifest):
    return import_module(provider(manifest)['target'])
