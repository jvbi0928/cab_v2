"""Offline delivery preflight using retained owner context. No model or solver.

Replays read-only files through an explicit local map for paths which would be
mounted in the proposal sandbox. It does not grant any new provider access.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.codex_monitor import BoundedReader, initial_briefing
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import confined, load
from clothbenchagent.model_context import compact_context
from clothbenchagent.proposal_access import materialize_source_view, verify_source_view
from tools.run_cipc_gallery_pilot import construction_access, construction_docs


class OfflineReader(BoundedReader):
    def __init__(self, context, config, local_files):
        super().__init__(context, config)
        self.local_files = local_files

    def _file_payload(self, path):
        if path not in self.local_files:
            return super()._file_payload(path)
        if path not in self.files:
            raise ValueError('offline map is not a read grant')
        return Path(self.local_files[path]).read_bytes()


def replay_recorded_reads(reader, events_path, recorded_bootstrap=None):
    """Replay only acknowledged reads; never invent a model trajectory or usage.

    Original logs and responses remain unchanged. This compares delivery bytes
    under the SAME requests, not the requests a future model would actually make.
    Live token gates are deliberately not modeled; no token saving is inferred.
    """
    pending, seen, comparisons, recorded_lines, verified_sources = {}, set(), [], {}, {}
    def record_sources(rows):
        for row in rows:
            if not row.get('sha256') or row.get('error'): continue
            approved = reader.files.get(row['path'])
            if not approved or approved['sha256'] != row['sha256']:
                raise ValueError('replay source differs from recorded snapshot')
            source_key=(row['path'],row['sha256'])
            if source_key not in verified_sources:
                raw=reader._file_payload(row['path'])
                if hashlib.sha256(raw).hexdigest()!=row['sha256']:
                    raise ValueError('replay source snapshot changed')
                verified_sources[source_key]=raw.decode('utf-8').splitlines()
            for line in row.get('text','').splitlines():
                number, separator, _ = line.partition(': ')
                if not separator or not number.isdigit() or int(number)<1:
                    raise ValueError('recorded source lacks exact line numbers')
                actual=verified_sources[source_key]
                if int(number)>len(actual) or line!='{}: {}'.format(int(number),actual[int(number)-1]):
                    raise ValueError('recorded source text differs from pinned bytes')
                key=(row['path'],row['sha256'],int(number))
                if key in recorded_lines and recorded_lines[key]!=line:
                    raise ValueError('inconsistent recorded source line')
                recorded_lines[key]=line
    record_sources((recorded_bootstrap or {}).get('files',[]))
    with Path(events_path).open(encoding='utf-8') as stream:
        while True:
            line = stream.readline(4*1024**2+1)
            if not line: break
            if len(line.encode('utf-8')) > 4*1024**2:
                raise ValueError('oversized recorded protocol line')
            event = json.loads(line)
            method, params = event.get('method'), event.get('params', {})
            if method == 'item/tool/call':
                if params.get('tool') != 'read_evidence':
                    raise ValueError('recorded call is not a bounded read')
                call_id = params['callId']
                if call_id in seen: raise ValueError('duplicate recorded call ID')
                seen.add(call_id)
                pending[call_id] = params['arguments']
            elif method == 'cba/toolResult':
                call_id = params['callId']
                if call_id not in pending: raise ValueError('recorded response without request')
                arguments = pending.pop(call_id)
                old_text = params['text']
                if len(old_text.encode('utf-8')) != params['bytes']:
                    raise ValueError('recorded response byte receipt differs')
                old = json.loads(old_text)
                if not isinstance(old, list):
                    raise ValueError('replay requires a successful bounded-read response')
                record_sources(old)
                new_text = reader.call(arguments)
                new = json.loads(new_text)
                comparisons.append({'call_id':call_id, 'requests':arguments['requests'],
                    'recorded_response_bytes':params['bytes'], 'replayed_response_bytes':len(new_text.encode('utf-8')),
                    'recorded_source_text_bytes':sum(len(r.get('text','').encode('utf-8')) for r in old),
                    'replayed_source_text_bytes':sum(len(r.get('text','').encode('utf-8')) for r in new),
                    'recorded_errors':[r['error'] for r in old if r.get('error')],
                    'replayed_errors':[r['error'] for r in new if r.get('error')],
                    'replayed_sources':[{'path':r['path'],'sha256':r['sha256'],
                        'delivered_ranges':r['delivered_ranges'], 'already_delivered_ranges':r['already_delivered_ranges'],
                        'next_line':r['next_line']} for r in new if 'delivered_ranges' in r]})
    totals = {key:sum(r[key] for r in comparisons) for key in
              ('recorded_response_bytes','replayed_response_bytes','recorded_source_text_bytes','replayed_source_text_bytes')}
    replayed_lines={(path,sha,number) for (path,sha),numbers in reader.delivered_lines.items() for number in numbers}
    missing=set(recorded_lines)-replayed_lines
    missing_sources=[]
    for path,sha in sorted(set((p,s) for p,s,n in missing)):
        numbers=[n for p,s,n in missing if (p,s)==(path,sha)]
        missing_sources.append({'path':path,'sha256':sha,'line_ranges':reader._ranges(numbers),
                                'line_count':len(numbers)})
    return {'scope':'fixed recorded read sequence only; live token gates and future model behavior are not simulated',
        'events_sha256':file_digest(events_path), 'model_calls':0,'solver_calls':0,
        'actual_token_savings':None,'agent_success_not_established':True,
        'replayed_calls':len(comparisons),'unacknowledged_calls_not_replayed':len(pending),
        'totals':totals,'calls':comparisons,
        'source_coverage':{'includes_recorded_bootstrap':recorded_bootstrap is not None,
            'all_recorded_source_lines_delivered':not missing,'recorded_unique_lines':len(recorded_lines),
            'replayed_unique_lines':len(replayed_lines),'recorded_lines_missing':len(missing),
            'additional_replayed_lines':len(replayed_lines-set(recorded_lines)),
            'missing_sources':missing_sources,
            'warning':'Fewer bytes are not an efficiency improvement if previously delivered evidence is now missing.'}}


def run(root, output, replay_reads=False):
    root, output = Path(root).absolute(), Path(output).absolute()
    if output.exists() or any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError('new nonredirected profile directory required')
    ledger = root/'construction_ledger/call_1'
    owner_path = confined(root, 'construction_ledger/call_1/owner_context.json')
    before = file_digest(owner_path)
    owner = load(owner_path)
    if owner['task_type'] != 'initial_scene_construction': raise ValueError('wrong context type')
    output.mkdir(parents=True)
    delivered, manifest = materialize_source_view(output/'inputs', owner, construction_access())
    compact = compact_context(delivered)
    local = {entry['view_path']:confined(output/'inputs', key) for key,entry in manifest['files'].items()}
    if owner['skill_mode'] == 'on':
        for name in owner['skill']['file_hashes']:
            local['/skill/'+name] = confined(ledger/'skill', name)
    reader = OfflineReader(compact, {'documentation_paths':[str(p) for p in construction_docs(root)]}, local)
    original_compact = copy.deepcopy(compact)
    payload = initial_briefing(reader)
    briefing = json.loads(payload)
    old = load(ledger/'output/codex_invocation.json')
    navigation = []
    for path in list(reader.files):
        if Path(path).suffix != '.py': continue
        index = reader.read_one({'kind':'symbols','path':path,'count':300})
        navigation.append(index)
    immutable_json(output/'source_navigation.json', navigation)
    alias_checks = []
    for key in ('bridge_contracts_scene_package.py', 'bridge_contracts_strict_io.py'):
        entry = manifest['files'][key]
        row = reader.read_one({'kind':'file','path':entry['path'],'count':1})
        if row['sha256'] != entry['sha256'] or row['path'] != entry['view_path']:
            raise ValueError('authorized original-path alias not bound to copied bytes')
        alias_checks.append({'file_id':key,'snapshot_sha256':row['sha256'],'canonical_read_path':row['path']})
    replay = None
    if replay_reads:
        events = confined(ledger, 'output/codex_events.jsonl')
        events_before = file_digest(events)
        recorded_payload = old['prompt'].rsplit('\n',1)[-1]
        if len(recorded_payload.encode('utf-8')) != old['bootstrap_bytes']:
            raise ValueError('recorded bootstrap byte receipt differs')
        replay = replay_recorded_reads(reader, events, json.loads(recorded_payload))
        if file_digest(events) != events_before:
            raise ValueError('recorded events changed during offline replay')
    projected = briefing['context']['construction_view']['checks']
    if isinstance(projected,dict) and projected.get('encoding')=='factored-records-v1':
        from clothbenchagent.codex_monitor import decode_factored_records
        projected=decode_factored_records(projected)
    elif isinstance(projected,dict) and projected.get('encoding')=='columnar-records-v1':
        restored=[None]*projected['count']
        for group in projected['groups']:
            for index,row in zip(group['indices'],group['rows']):
                restored[index]=dict(zip(group['columns'],row))
        projected=restored
    full = compact['construction_view']['checks']
    keys = ('check_id','predicate_id','predicate_version','parameters','mandatory','subjects','stage','phase_ref','dependencies','evidence_requirements')
    if len(projected) != len(full) or any(any(a.get(k) != b.get(k) for k in keys) for a,b in zip(projected,full)):
        raise ValueError('construction check meaning changed in bootstrap projection')
    verify_source_view(output/'inputs', manifest)
    if file_digest(owner_path) != before or compact != original_compact:
        raise ValueError('offline profiling mutated source context')
    immutable_json(output/'bootstrap.json', briefing)
    size = len(payload.encode('utf-8'))
    report = {'scope':'offline proposed-delivery preflight, not another model invocation',
        'model_calls':0,'solver_calls':0,'formal_ready':False,'agent_success_not_established':True,
        'owner_context_path':str(owner_path),'owner_context_sha256':before,'owner_context_unchanged':True,
        'previous_bootstrap_bytes':old['bootstrap_bytes'],'proposed_bootstrap_bytes':size,
        'bootstrap_byte_reduction_fraction':1-size/old['bootstrap_bytes'],'actual_token_savings':None,
        'check_parameters_and_mandatory_flags_unchanged':True,'check_count':len(full),
        'preloaded_files':[f['path'] for f in briefing['files']], 'approved_alias_checks':alias_checks,
        'source_entrypoint':briefing.get('source_entrypoint'),
        'navigation_indexed_files':len(navigation),
        'file_delivery':briefing.get('file_delivery'),
        'reader_source_sha256':file_digest(ROOT/'clothbenchagent/codex_monitor.py'),
        'public_api_sha256':file_digest(ROOT/'docs/construction_proposal_api.md')}
    if replay is not None:
        immutable_json(output/'read_replay.json', replay)
        report['read_replay'] = {k:v for k,v in replay.items() if k != 'calls'}
        report['bootstrap_plus_tool_bytes'] = {
            'recorded':old['bootstrap_bytes']+replay['totals']['recorded_response_bytes'],
            'proposed':size+replay['totals']['replayed_response_bytes'],
            'scope':'Delivery bytes once each, not repeated model-input tokens; includes bootstrap rather than only smaller tool replies.'}
    immutable_json(output/'profile.json', report)
    print(json.dumps({k:v for k,v in report.items() if k not in ('preloaded_files','approved_alias_checks')}))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True); parser.add_argument('--output', required=True)
    parser.add_argument('--replay-reads', action='store_true', help='Compare the retained acknowledged tool requests, without a model')
    args = parser.parse_args()
    return run(args.root, args.output, args.replay_reads)


if __name__ == '__main__': sys.exit(main())
