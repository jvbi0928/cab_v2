"""Shared isolated model transport, independent of scene/solver entry points.

Defaults preserve this installation's existing deployment. They are not an
automatic discovery mechanism or a claim of cross-machine portability.
"""
import os
from pathlib import Path

from .codex_proposal import write_provider
from .contracts.scene_package import file_digest, immutable_json
from .shared_proposal_budget import SharedProposalCommand
from .stage_token_allocation import rule_for

CLI = '/usr/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex'
ROOT = Path(__file__).resolve().parents[1]


def provider(root, stage, task_identity, campaign, access, docs, tokens_per_call=None,
             cli=CLI, auth_file='/home/gts/.codex/auth.json', model='gpt-5.6-sol', reasoning_effort='xhigh'):
    root=Path(root)
    rule=rule_for(campaign,stage)
    if tokens_per_call is None: tokens_per_call=rule['max_tokens_per_call'] if rule else 200000
    proxies={}
    for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY'):
        value=os.environ.get(key) or os.environ.get(key.lower())
        if value: proxies[key]=proxies[key.lower()]=value
    limits=dict(campaign['limits'],seconds_per_call=min(900,campaign['limits']['max_seconds']),
        tokens_per_call=min(tokens_per_call,campaign['limits']['max_tokens']),
        max_output_bytes=64*1024**2,max_memory_bytes=8*1024**3)
    spec=write_provider(root/(stage+'_provider'),root/(stage+'_ledger'),access,limits,
        cli,auth_file,model,reasoning_effort,docs,proxies,token_mode=campaign.get('token_mode','enforce'))
    command=immutable_json(root/(stage+'_command.json'),dict(schema_version='shared-proposal-command-v1',
        campaign=campaign,stage=dict(id=stage,task_identity=task_identity),
        provider=dict(command_file=str(spec),sha256=file_digest(spec))))
    return SharedProposalCommand(command,root/'unused',ROOT,campaign['limits']['max_seconds'])
