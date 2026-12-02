"""One-way restoration of owner-reviewed initialization driver literals.

The immutable reference is a frozen task asset, NOT a model supplied answer.
Only reviewed literal slots can return to those exact bytes/values. This is not
permission to tune physics, rewrite kernels, change a reference shape, or add
new code. The normal session ledger and full three-stage regression still own
all mutations and verdicts. Works identically with Skill on and off.
"""
import copy
import difflib
from pathlib import Path

from ..contracts.strict_io import exact_fields, canonical
from ..contracts.scene_package import approved_file, file_digest, digest
from .driver_patch import inspect_slots, _value


def validate_policy(policy, files, instance, repository):
    records=policy.get('initialization_restorations',[])
    if not isinstance(records,list) or len(records)>16:
        raise ValueError('bounded initialization restoration list required')
    assets={a['asset_id']:a for a in instance['assets']}
    checks={c['check_id']:c for c in instance['checks'] if c['mandatory']}
    approved={}; framework=Path(__file__).resolve().parents[1]
    other={r['file_id'] for r in policy.get('python_driver_slots',[])}
    for record in records:
        exact_fields(record,{'file_id','path','reference_file_id','reference_asset_id','slots','approved_by','source_review'}, {'consumer_file_ids'})
        fid=record['file_id']; entry=files.get(fid,{})
        if (fid in approved or fid in other or entry.get('category')!='source' or
                not record['approved_by'] or not record['source_review'] or
                not isinstance(record['slots'],dict) or not 1<=len(record['slots'])<=16):
            raise ValueError('unique reviewed task-driver restoration required')
        consumers=record.get('consumer_file_ids',[])
        if (not isinstance(consumers,list) or len(consumers)>16 or len(set(consumers))!=len(consumers) or
                any(files.get(k,{}).get('category')!='source' for k in consumers)):
            raise ValueError('reviewed consumers must be explicitly inventoried source files')
        path=approved_file(repository,record['path'])
        if (str(path)!=str(Path(entry['path']).absolute()) or path.suffix!='.py' or
                framework==path or framework in path.parents):
            raise ValueError('only explicit task-local driver sources may be restored')
        reference=files.get(record['reference_file_id'],{}); asset=assets.get(record['reference_asset_id'],{})
        refpath=Path(reference.get('path','')).absolute()
        if (reference.get('category')!='asset' or not asset or path==refpath or
                any(p.is_symlink() for p in (refpath,)+tuple(refpath.parents)) or
                not refpath.is_file() or refpath.stat().st_size>1024*1024 or
                reference.get('sha256')!=asset['sha256'] or file_digest(refpath)!=asset['sha256'] or
                record['reference_asset_id'] not in instance['access']['construction_asset_ids']):
            raise ValueError('reference must be an unchanged construction-visible frozen task asset')
        refpath.relative_to(Path(repository).resolve())
        if path.stat().st_size>1024*1024: raise ValueError('bounded driver required')
        text=path.read_text(encoding='utf-8'); baseline=refpath.read_text(encoding='utf-8')
        actual,skeleton=inspect_slots(text,record['slots']); expected,reference_skeleton=inspect_slots(baseline,record['slots'])
        if skeleton!=reference_skeleton:
            raise ValueError('code outside reviewed initialization literals differs from frozen reference')
        for name,slot in record['slots'].items():
            exact_fields(slot,{'semantic_field','diagnostic_keys','check_ids'})
            if (not isinstance(slot['semantic_field'],str) or not slot['semantic_field'].strip() or
                    not isinstance(slot['diagnostic_keys'],list) or not 1<=len(slot['diagnostic_keys'])<=16 or
                    any(not isinstance(k,str) or not k.startswith(('parameter:','state:')) or len(k)>160 for k in slot['diagnostic_keys']) or
                    not isinstance(slot['check_ids'],list) or not slot['check_ids'] or not set(slot['check_ids']).issubset(checks)):
                raise ValueError('explicit semantics, related diagnostics and mandatory checks required')
            for cid in slot['check_ids']:
                c=checks[cid]
                if c['predicate_id']=='physics.parameter_range':
                    if 'parameter:'+c['parameters']['parameter'] not in slot['diagnostic_keys']:
                        raise ValueError('parameter restoration diagnostic does not match related check')
                elif c['predicate_id']!='execution.stage_policy' or not c['parameters'].get('restart_from_initial'):
                    raise ValueError('restoration requires a parameter or complete-initial-state check')
        approved[fid]={'record':record,'path':str(path),'before':text,'actual':actual,'expected':expected,
                       'reference':{'path':refpath.relative_to(repository).as_posix(),'sha256':asset['sha256'],
                                    'locator':'reviewed initialization literal assignments'}}
    return approved


def diagnose(report, diagnostics, policy, files, instance, repository):
    records=validate_policy(policy,files,instance,repository)
    failed={r['check_id']:r for r in report['checks'] if r['mandatory'] and r['status']=='FAIL'
            and r.get('sufficiency')=='sufficient' and r.get('evidence_refs')}
    fields=[]
    for fid,record in records.items():
        for name,slot in record['record']['slots'].items():
            before=record['actual'][name]['value']; after=record['expected'][name]['value']
            if canonical(before)==canonical(after): continue
            related=[d['check_id'] for d in diagnostics['details'] if d['check_id'] in failed and not d.get('gap')
                     and d['check_id'] in slot['check_ids'] and set(d['keys']).intersection(slot['diagnostic_keys'])]
            if related:
                fields.append({'file_id':fid,'slot':name,'before':before,'after':after,
                    'semantic_field':slot['semantic_field'],'check_ids':sorted(related),
                    'source_ref':{'path':record['record']['path'],'sha256':file_digest(record['path']),
                                  'locator':'line:'+str(record['actual'][name]['index']+1)},
                    'reference_ref':record['reference']})
    return ({'kind':'reviewed_initialization_restoration','fields':fields,'diagnostics_digest':digest(diagnostics),
             'scope':'exact restoration only; diagnosis is a supported hypothesis, not a proof of cause'} if fields else None)


def patch_schema():
    text={'type':'string','minLength':1}
    refs={'type':'array','minItems':1,'maxItems':32,'items':{'type':'object',
        'required':['path','sha256','locator'],'additionalProperties':False,
        'properties':{'path':text,'locator':text,'sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'}}}}
    identifiers={'type':'array','minItems':1,'uniqueItems':True,'items':text}
    return {'type':'object','required':['type','candidate_digest','check_report_digest','check_ids','cause','cause_evidence',
        'causal_argument','selection_reason','alternatives','expected_effect','recheck_ids','operations'],
        'properties':{'type':{'enum':['patch']},'candidate_digest':text,'check_report_digest':text,
            'check_ids':identifiers,'cause':text,'cause_evidence':refs,'causal_argument':text,'selection_reason':text,
            'alternatives':{'type':'array'},'expected_effect':text,'recheck_ids':identifiers,
            'operations':{'type':'array','maxItems':16,'items':{'type':'object',
                'required':['operation','file_id','slot','before','after'],'additionalProperties':False,
                'properties':{'operation':{'enum':['restore_initialization_literal']},'file_id':text,'slot':text,'before':{},'after':{}}}}}}


class ProposalShapeError(ValueError):
    def __init__(self,errors):
        self.diagnostic={'schema_version':'initialization-proposal-shape-error-v1','errors':errors,
            'instruction':"Return type='patch'; cause_evidence must be a FLAT list of {path,sha256,locator}. "
                          'Do not wrap references in source_ref/reference_ref objects. No input was changed.'}
        super().__init__('initialization proposal shape invalid: '+str(errors))


def validate_shape(proposal):
    from jsonschema import Draft4Validator
    errors=[]
    for error in Draft4Validator(patch_schema()).iter_errors(proposal):
        path='/'+ '/'.join(str(v).replace('~','~0').replace('/','~1') for v in error.absolute_path)
        # Do not include potentially huge submitted values in the response.
        messages={'enum':"must be one of "+repr(error.validator_value),'required':'missing required fields: '+', '.join(error.validator_value) if error.validator=='required' else '',
                  'additionalProperties':'unknown fields; expected keys are '+', '.join(sorted(error.schema.get('properties',{}))),
                  'type':'expected '+str(error.validator_value),'pattern':'must match '+str(error.validator_value)}
        errors.append({'path':path,'validator':error.validator,'message':messages.get(error.validator,'violates '+error.validator)})
        if len(errors)==12: break
    if errors: raise ProposalShapeError(errors)


def proposal_contract():
    return {'version':'reviewed-initialization-restoration-v1',
        'type':"Use exactly 'patch' for a mutation proposal, never 'repair'. Use 'investigation' only for a read-only answer.",
        'patch_json_schema':patch_schema(),
        'required_fields':['type','candidate_digest','check_report_digest','check_ids','cause','cause_evidence',
            'causal_argument','selection_reason','alternatives','expected_effect','recheck_ids','operations'],
        'operation_fields':['operation=restore_initialization_literal','file_id','slot','before','after'],
        'boundary':'Only feedback.initialization_repair.fields; after must equal the frozen reference literal. No tuning, code changes, raw evidence edits or direct writes.',
        'cause_evidence':'Cite the exact supplied source_ref and reference_ref for each changed file. Use observed state_diagnostics to explain the causal hypothesis.',
        'cause_evidence_fields':['path (repository-relative)','sha256','locator'],
        'cause_evidence_structure':'A flat array: append field.source_ref and field.reference_ref directly as two entries. Do not wrap them inside another object.',
        'procedure_fields':'Omit procedure_id/procedure_version; this is a common mechanism independent of Skill.',
        'recheck_ids':'Every current mandatory check. Owner reruns loaded, probe and formal in new processes.',
        'check_ids':'Actual failed check IDs related to the selected fields; never invent a failure.'}


def bounded_context(context, policy):
    """Model view only; full plan, inputs, checks and mappings stay owner-frozen.

Initialization repair cannot change mappings or unreviewed dependencies. Send
the related consumers and failures, retaining every regression check ID. Do not
spend model context on hundreds of immutable build/library source records or
repeated implementation chains. All omissions are counted and hash-bound.
"""
    result=copy.deepcopy(context); summaries={}
    for i,issue in enumerate(result['feedback']['issues']):
        divergence=issue.get('divergence',{})
        if divergence.get('evidence_refs') and divergence['evidence_refs']==issue.get('evidence_refs'):
            duplicate=divergence.pop('evidence_refs')
            divergence['evidence_refs_view']={'same_as':'/feedback/issues/'+str(i)+'/evidence_refs',
                'sha256':digest(duplicate),'count':len(duplicate)}
        semantic=issue.get('native_semantic_binding')
        if semantic:
            issue['native_semantic_binding']={k:semantic[k] for k in
                ('check_id','evidence_kinds','metric_id','reader_id','profile_digest')}
            issue['native_semantic_binding'].update(original_sha256=digest(semantic),
                model_view='registered binding summary; full metric definition retained in owner report')
    keep={r['file_id'] for r in policy.get('initialization_restorations',[])}
    keep.update(r['reference_file_id'] for r in policy.get('initialization_restorations',[]))
    keep.update(k for r in policy.get('initialization_restorations',[]) for k in r.get('consumer_file_ids',[]))
    keep.update(k for k,v in context['input_inventory'].items() if v['category']=='config')
    for field in ('input_inventory','source_inventory'):
        original=context[field]
        result[field]={k:v for k,v in original.items() if k in keep}
        summaries[field]={'original_sha256':digest(original),'original_items':len(original),'delivered_items':len(result[field])}
    failed={i['check_id'] for i in context['feedback']['issues']}
    binding=result.get('mapping',{}).get('native_binding')
    if binding:
        original=copy.deepcopy(binding['requirements'])
        binding['requirements']=[r for r in original if any(o['check_id'] in failed for o in r['observations'])]
        summaries['native_binding']={'original_sha256':digest(original),'original_items':len(original),'delivered_items':len(binding['requirements'])}
    view=result.get('construction_view',{})
    if 'checks' in view:
        original=copy.deepcopy(view['checks'])
        view['checks']=[c if c['check_id'] in failed else dict(
            {k:c[k] for k in ('check_id','predicate_id','stage','mandatory','subjects')},
            original_sha256=digest(c),model_view='unchanged mandatory regression obligation; owner retains full check') for c in original]
        summaries['checks']={'original_sha256':digest(original),'original_items':len(original),'delivered_items':len(view['checks'])}
    if 'native_binding_contract' in result:
        summaries['native_binding_contract']={'original_sha256':digest(result.pop('native_binding_contract')),
            'notice':'No new implementation bindings are authorized during initialization restoration.'}
    result['initialization_context_view']={'schema_version':'bounded-initialization-context-v1','summaries':summaries,
        'notice':'Delivery-only summaries, never acceptance evidence. Full candidate inventory and protocol remain in the owner session.'}
    return result


def validate_patch(proposal, feedback, policy, files, instance, repository):
    validate_shape(proposal)
    contract=proposal_contract()
    if any(k not in proposal for k in contract['required_fields']): raise ValueError('complete initialization repair proposal required')
    if (proposal['type']!='patch' or proposal['candidate_digest']!=feedback['candidate_digest'] or
            proposal['check_report_digest']!=feedback['check_report_digest'] or
            proposal.get('procedure_id') is not None or proposal.get('procedure_version') is not None):
        raise ValueError('restoration must bind current evidence without claiming Skill authority')
    if any(not isinstance(proposal[k],str) or not proposal[k].strip() for k in
           ('cause','causal_argument','selection_reason','expected_effect')) or not isinstance(proposal['alternatives'],list):
        raise ValueError('explicit causal hypothesis and alternatives required')
    checks={c['check_id'] for c in instance['checks'] if c['mandatory']}
    if set(proposal['recheck_ids'])!=checks: raise ValueError('all mandatory checks must be revalidated')
    diagnosis=feedback['initialization_repair']
    fields={(r['file_id'],r['slot']):r for r in diagnosis['fields']}
    targets=set(proposal['check_ids']); related={c for r in fields.values() for c in r['check_ids']}
    if not targets or not targets.issubset(related): raise ValueError('unrelated or unobserved repair target')
    records=validate_policy(policy,files,instance,repository)
    refs=proposal['cause_evidence']; cited=set()
    allowed={(r[k]['path'],r[k]['sha256']) for r in fields.values() for k in ('source_ref','reference_ref')}
    if not isinstance(refs,list) or not 1<=len(refs)<=32: raise ValueError('bounded source/reference evidence required')
    for ref in refs:
        exact_fields(ref,{'path','sha256','locator'})
        key=(ref['path'],ref['sha256'])
        if key not in allowed or not ref['locator'] or file_digest(approved_file(repository,ref['path']))!=ref['sha256']:
            raise ValueError('unapproved or changed initialization cause evidence')
        cited.add(key)
    ops=proposal['operations']; seen=set(); documents={}
    if not isinstance(ops,list) or len(ops)>16: raise ValueError('bounded restoration operations required')
    for op in ops:
        exact_fields(op,{'operation','file_id','slot','before','after'})
        key=(op['file_id'],op['slot'])
        if op['operation']!='restore_initialization_literal' or key not in fields or key in seen:
            raise ValueError('unapproved or repeated restoration slot')
        seen.add(key); field=fields[key]; fid,name=key; record=records[fid]
        if not targets.intersection(field['check_ids']): raise ValueError('slot unrelated to repair targets')
        if any((field[k]['path'],field[k]['sha256']) not in cited for k in ('source_ref','reference_ref')):
            raise ValueError('both current driver and frozen reference evidence required')
        actual=record['actual'][name]; target=record['expected'][name]['value']
        if canonical(op['before'])!=canonical(actual['value']) or canonical(op['after'])!=canonical(target):
            raise ValueError('only exact frozen initialization restoration is allowed')
        lines=documents.setdefault(fid,record['before'].splitlines(True))
        lines[actual['index']]=actual['prefix']+_value(target)+actual['suffix']
    changes=[]
    for fid,lines in documents.items():
        record=records[fid]; after=''.join(lines)
        if after!=record['before']:
            changes.append({'file_id':fid,'path':record['path'],'before':record['before'],'after':after,
                'diff':''.join(difflib.unified_diff(record['before'].splitlines(True),after.splitlines(True)))})
    return {'status':'READY' if changes else 'NO_OP','changes':changes,'proposal_digest':digest(proposal),
            'cause_status':'reviewed_restoration_hypothesis_requires_native_regression'}
