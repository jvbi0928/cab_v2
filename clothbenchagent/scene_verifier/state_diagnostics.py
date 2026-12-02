"""Bounded descriptions of actual state differences; never acceptance authority.

Generic comparison/parameter reporting is separate from native state readers.
Unknown readers and missing evidence retain a diagnostic gap, not an inferred
cause or a repair permission. Full geometry is never copied into model feedback.
"""
from pathlib import Path

from ..contracts.scene_package import approved_file, digest, file_digest


def bounded_diff(before, after, limit=8):
    samples = []
    count = [0]
    def atom(v):
        if isinstance(v,(list,dict)):
            return {'type':type(v).__name__, 'items':len(v), 'sha256':digest(v)}
        return v if not isinstance(v,str) or len(v)<=160 else {'sha256':digest(v),'characters':len(v)}
    def walk(a,b,path):
        if type(a) is type(b) and a==b:
            return
        if isinstance(a,dict) and isinstance(b,dict) and set(a)==set(b):
            for k in sorted(a): walk(a[k],b[k],path+'/'+k.replace('~','~0').replace('/','~1'))
        elif isinstance(a,list) and isinstance(b,list) and len(a)==len(b):
            for i,(x,y) in enumerate(zip(a,b)): walk(x,y,path+'/'+str(i))
        else:
            count[0] += 1
            if len(samples)<limit: samples.append({'pointer':path,'reference':atom(a),'actual':atom(b)})
    walk(before,after,'')
    return {'difference_count':count[0], 'samples':samples, 'samples_limited':count[0]>len(samples)}


def _initial(row, executions, repository):
    refs = row.get('raw_refs',[])
    if len(refs)!=1:
        raise ValueError('one exact initial native artifact reference required')
    ref=refs[0]; execution=executions.get(ref.get('run_id'))
    if (not execution or execution.get('returncode')!=0 or execution.get('timed_out') is not False or
            execution.get('inputs_unchanged') is not True or execution.get('error') or
            execution.get('stage')!=row.get('source_stage')):
        raise ValueError('initial witness lacks a successful unchanged execution')
    meta=execution.get('artifacts',{}).get(ref['path'])
    path=approved_file(execution['output_dir'],ref['path'])
    if (not meta or meta['sha256']!=ref['sha256'] or file_digest(path)!=ref['sha256'] or
            ref.get('locator')!='line:1 (derived from native snapshot)'):
        raise ValueError('initial native artifact changed or locator is not initial')
    # Static reader dispatch, not an agent-selected module/path.
    if ref.get('adapter_id')=='cipc-native-jsonl-v1':
        from ..cipc_state_diagnostics import initial_input
        value=initial_input(path,execution['run_id'],row)
    else:
        raise ValueError('no audited state-difference reader for this adapter')
    return value, {'path':path.relative_to(repository).as_posix(), 'sha256':ref['sha256'],
                   'locator':ref['locator']}


def describe(report, bundles, executions, repository):
    repository=Path(repository).resolve()
    ex={e['run_id']:e for e in executions if e.get('candidate_digest')==report['candidate_digest']}
    rows=[r for b in bundles if b.get('candidate_digest')==report['candidate_digest'] and not b.get('errors')
          for r in b['observations']]
    details=[]; cache={}
    for check in report['checks']:
        if (check.get('mandatory') is not True or check.get('status')!='FAIL' or
                check.get('sufficiency')!='sufficient' or not check.get('evidence_refs')):
            continue
        if check['predicate_id']=='physics.parameter_range':
            values=[v for r in check['observed'] for v in
                    (r['value'] if isinstance(r['value'],list) else [r['value']])]
            details.append({'check_id':check['check_id'],'stage':check['stage'],
                'keys':['parameter:'+check['expected']['parameter']], 'kind':'effective_parameter_mismatch',
                'expected':check['expected'], 'actual_bounds':[min(values),max(values)],
                'observation_count':len(check['observed']), 'cause_status':'not_established'})
        elif check['predicate_id']=='execution.stage_policy' and check['expected'].get('restart_from_initial'):
            item={'check_id':check['check_id'],'stage':check['stage'],'kind':'initial_state_difference',
                  'keys':[], 'cause_status':'not_established'}
            try:
                oid=check['binding_refs'][0]['object_ids'][0]
                states=[]; evidence=[]
                for stage in ('loaded',check['stage']):
                    candidates=[r for r in rows if r['kind']=='execution_state' and r['subjects']==[oid]
                                and r['source_stage']==stage and r['time']==0]
                    if len(candidates)!=1: raise ValueError('unambiguous initial frame required')
                    row=candidates[0]; key=digest(row)
                    if key not in cache: cache[key]=_initial(row,ex,repository)
                    state,ref=cache[key]; states.append(state); evidence.append(ref)
                sections=[]
                for name in sorted(set(states[0])|set(states[1])):
                    a,b=states[0].get(name),states[1].get(name)
                    if a!=b:
                        sections.append(dict(bounded_diff(a,b), section=name,
                            reference_sha256=digest(a), actual_sha256=digest(b)))
                item.update(sections=sections, evidence_refs=evidence,
                    keys=['state:'+s['section'] for s in sections],
                    scope='complete scene input, not just the reporting object',
                    note='An observed difference is not proof of which source line caused it.')
                if not sections: item['gap']='state identity differs without an input-field difference; no state repair inferred'
            except (ValueError,KeyError,TypeError,OSError) as exc:
                item['gap']=str(exc)
            details.append(item)
    return {'schema_version':'bounded-initialization-diagnostics-v1', 'details':details,
            'authority':'diagnostic only; original check verdicts and full raw evidence are unchanged'}
