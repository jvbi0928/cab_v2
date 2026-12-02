"""Audit any retained monitored call offline; no model, solver or source writes.

Pinned documentation and approved source snapshots only. Fixed-request replay
does not predict future model choices, tokens, or autonomous success.
"""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.codex_monitor import (decode_factored_records, dump, initial_briefing)
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import confined, load
from clothbenchagent.model_context import compact_context
from clothbenchagent.proposal_access import verify_source_view
# These existing read-only helpers are solver-neutral. The legacy tool's
# solver-specific materialization/CLI is deliberately NOT used here.
from tools.profile_cipc_construction_delivery import OfflineReader, replay_recorded_reads


def pointer(value, path):
    for key in path.split('/')[1:]:
        key=key.replace('~1','/').replace('~0','~')
        value=value[int(key)] if isinstance(value,list) else value[key]
    return value


def profile(call_root, output):
    root, output = Path(call_root).absolute(), Path(output).absolute()
    if output.exists() or any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError('new nonredirected output directory required')
    protected_roots=[root]+[p for p in root.parents if (p/'source_snapshot').is_dir()]
    if any(p==output or p in output.parents for p in protected_roots):
        raise ValueError('offline report must be outside the retained experiment')
    manifest=load(confined(root,'inputs/manifest.json'))
    verify_source_view(root/'inputs',manifest)
    owner=load(confined(root,'owner_context.json'))
    old_context=load(confined(root,'context.json'))
    if (digest(owner)!=manifest['owner_context_digest'] or
            old_context['source_view']['manifest_digest']!=digest(manifest) or
            old_context['source_view']['files']!=manifest['files']):
        raise ValueError('retained owner/source authority differs')
    launch=load(confined(root,'launch.json'))
    pinned={row['path']:row['sha256'] for row in launch['read_files']}
    config_path=Path(launch['argv'][-1])
    if file_digest(config_path)!=pinned.get(str(config_path)):
        raise ValueError('retained provider configuration changed')
    config=load(config_path)
    for path in config['documentation_paths']:
        if file_digest(path)!=pinned.get(path):
            raise ValueError('retained documentation changed')
    protected=[confined(root,p) for p in ('owner_context.json','context.json','inputs/manifest.json',
        'launch.json','output/codex_events.jsonl','output/codex_invocation.json','output/codex_usage_audit.json')]
    protected += [config_path]+[Path(p) for p in config['documentation_paths']]
    before={str(p):file_digest(p) for p in protected}
    compact=compact_context(dict(owner,source_view=old_context['source_view']))
    original=copy.deepcopy(compact)
    local={row['view_path']:confined(root/'inputs',key) for key,row in manifest['files'].items()}
    if owner.get('skill_mode')=='on':
        for name,sha in owner['skill']['file_hashes'].items():
            path=confined(root/'skill',name)
            if file_digest(path)!=sha: raise ValueError('retained skill changed')
            local['/skill/'+name]=path
    reader=OfflineReader(compact,config,local)
    bootstrap=initial_briefing(reader); brief=json.loads(bootstrap)
    for receipt in brief.get('lossless_record_tables',[]):
        raw=pointer(compact,receipt['path'])
        restored=decode_factored_records(pointer(brief['context'],receipt['path']))
        if dump(raw)!=dump(restored) or digest(raw)!=receipt['original_sha256']:
            raise ValueError('lossless table differs from authorized context')
    checks=compact.get('construction_view',{}).get('checks',[])
    check_receipts=[]
    for index,check in enumerate(checks):
        path='/construction_view/checks/'+str(index)
        selection=reader.read_one({'kind':'context','path':path})
        check_receipts.append({'check_id':check['check_id'], 'sha256':digest(check),
            'exactly_delivered':selection.get('delivery_status')=='already_delivered'})
    old=load(root/'output/codex_invocation.json')
    prior_payload=old['prompt'].rsplit('\n',1)[-1]
    if len(prior_payload.encode())!=old['bootstrap_bytes']:
        raise ValueError('retained bootstrap byte receipt differs')
    replay=replay_recorded_reads(reader,root/'output/codex_events.jsonl',json.loads(prior_payload))
    if compact!=original or before!={str(p):file_digest(p) for p in protected}:
        raise ValueError('offline replay changed retained records or context')
    verify_source_view(root/'inputs',manifest)
    usage=load(root/'output/codex_usage_audit.json')
    size=len(bootstrap.encode())
    old_total=old['bootstrap_bytes']+replay['totals']['recorded_response_bytes']
    report={'schema_version':'model-delivery-offline-profile-v1','source_call':str(root),
        'scope':'fixed acknowledged historical reads only; no live token gate or new agent trajectory',
        'model_calls':0,'solver_calls':0,'actual_token_savings':None,'autonomous_success_established':False,
        'source_hashes':before,'owner_context_unchanged':True,'access_catalog_unchanged':True,
        'delivery_profile':brief.get('delivery_profile'),
        'prior_bootstrap_bytes':old['bootstrap_bytes'],'bootstrap_bytes':size,
        'bootstrap_reduction_fraction':1-size/old['bootstrap_bytes'],
        'prior_context_bytes':len(dump(json.loads(prior_payload)['context']).encode()),
        'context_bytes':len(dump(brief['context']).encode()),
        'prior_acknowledged_delivery_bytes':old_total,'replayed_delivery_bytes':reader.bytes,
        'check_count':len(checks),'all_checks_exactly_delivered':all(r['exactly_delivered'] for r in check_receipts),
        'lossless_record_tables':brief.get('lossless_record_tables',[]),
        'replayed_acknowledged_calls':replay['replayed_calls'],
        'unacknowledged_calls_not_replayed':replay['unacknowledged_calls_not_replayed'],
        'source_coverage':replay['source_coverage'],
        'historical_usage':{k:usage.get(k) for k in ('input_tokens','output_tokens','cached_input_tokens',
            'complete','unknown_inflight_tail','interruption_reason')},
        'historical_costs_refunded':False,
        'implementation_sha256':file_digest(ROOT/'clothbenchagent/codex_monitor.py'),
        'implementation_files_sha256':{name:file_digest(ROOT/name) for name in (
            'clothbenchagent/codex_monitor.py','clothbenchagent/model_context.py',
            'tools/profile_model_delivery.py','tools/profile_cipc_construction_delivery.py')},
        'limitations':['Bytes are not tokens. Cached input still counts; no savings or success rate is inferred.',
            'The retained final tool call was not acknowledged; do not invent its delivery or cost.',
            'Old requests are fixed, so this replay cannot demonstrate fewer real model rounds.']}
    output.mkdir(parents=True)
    immutable_json(output/'bootstrap.json',brief)
    immutable_json(output/'read_replay.json',replay)
    immutable_json(output/'check_delivery.json',check_receipts)
    immutable_json(output/'profile.json',report)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--call-root',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    report=profile(args.call_root,args.output)
    print(json.dumps({k:report[k] for k in ('model_calls','solver_calls','prior_bootstrap_bytes',
        'bootstrap_bytes','bootstrap_reduction_fraction','check_count','all_checks_exactly_delivered',
        'prior_acknowledged_delivery_bytes','replayed_delivery_bytes','source_coverage')},ensure_ascii=False))


if __name__=='__main__': main()
