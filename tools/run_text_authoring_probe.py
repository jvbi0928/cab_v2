"""Opt-in text authoring through the existing isolated Codex proposal adapter.

No scene answers, mesh data, owner approval, Blender or solver are supplied.
Separate ledgers keep the second reading blind to the first response.
"""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.codex_proposal import write_provider
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.proposal_provider import IsolatedProposalCommand
from clothbenchagent.intent_authoring import author_from_text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('output','text-file','cli','auth-file','model'):
        parser.add_argument('--'+name,required=True)
    parser.add_argument('--reasoning-effort',choices=('low','medium','high','xhigh'),default='high')
    parser.add_argument('--max-seconds',type=int,default=600)
    parser.add_argument('--tokens-per-call',type=int,default=24000)
    parser.add_argument('--execute',action='store_true')
    args = parser.parse_args()
    root = Path(args.output).resolve(); root.mkdir(parents=True,exist_ok=False)
    if not 1<=args.max_seconds<=1800 or not 1000<=args.tokens_per_call<=100000:
        raise ValueError('bounded model probe budget required')
    text = Path(args.text_file).read_text(encoding='utf-8')
    immutable_json(root/'probe_plan.json',{'text':text,'text_sha256':file_digest(args.text_file),
        'model':args.model,'max_seconds':args.max_seconds,'max_calls':4,
        'max_tokens_per_call':args.tokens_per_call,'real_model_requested':args.execute,
        'scope':'text authoring only; no human semantic approval or simulation claim'})
    proxies = {}
    for key in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','NO_PROXY'):
        value = os.environ.get(key) or os.environ.get(key.lower())
        if value: proxies[key]=proxies[key.lower()]=value
    providers = []
    # Each provider can receive the single shared correction. The orchestrator
    # remains capped at four total calls, not the sum of these local ceilings.
    for name,calls in [('extract',2),('compile',2),('review',2)]:
        limits = {'max_calls':calls,'max_seconds':args.max_seconds,'seconds_per_call':args.max_seconds,
            'max_tokens':calls*args.tokens_per_call,'tokens_per_call':args.tokens_per_call,
            'max_output_bytes':8*1024**2,'max_memory_bytes':4*1024**3}
        docs = ([ROOT/'docs/production_recipe_api.md',ROOT/'clothbenchagent/schemas/scene_package.schema.json',
                 ROOT/'clothbenchagent/scene_production.py'] if name=='compile' else [])
        spec = write_provider(root/(name+'_provider'),root/(name+'_ledger'),
            {'repository_root':str(ROOT),'file_ids':{'unused':'source'},'max_file_bytes':1024,'max_total_bytes':1024},
            limits,args.cli,args.auth_file,args.model,args.reasoning_effort,docs,proxies)
        providers.append(IsolatedProposalCommand(spec,root/'unused',ROOT,args.max_seconds))
    if not args.execute:
        print(json.dumps({'status':'PREPARED','model_calls':0,'solver_executions':0}))
        return 0
    result = author_from_text(text,root.name,providers[0],providers[1],providers[2],root/'authoring',
        max_calls=4,max_seconds=args.max_seconds)
    print(json.dumps({key:result[key] for key in ('status','agent_calls','agent_seconds','agent_tokens','issues','execution_ready')},ensure_ascii=False))
    return 0 if result['status']=='DRAFT_REQUIRES_OWNER_REVIEW' else 2


if __name__=='__main__': sys.exit(main())
