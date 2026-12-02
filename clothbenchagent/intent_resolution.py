"""Stable issue identities and bounded, partial, source-citing resolutions.

No model response can delete an unhandled issue. Accepted patches are provisional
until aggregate normalization, compilation and independent review all succeed.
"""
import copy

from . import intent_semantics as semantics
from .contracts.scene_package import digest
from .contracts.strict_io import exact_fields, validate_data


def _signature(group):
    return sorted((digest({k:v for k,v in f.items() if k not in ('fact_id','source_units')}) for f in group))


def groups(reading):
    result={}
    for f in reading['facts']:
        result.setdefault(semantics.key(f), []).append(f)
    return result


def inventory(request, first, second):
    a,b=groups(first),groups(second); items={}
    def add(kind, target, causes):
        identity=dict(request_digest=digest(request),kind=kind,target=target)
        ident='issue_'+digest(identity)[:24]
        if ident not in items:
            k=tuple(target)
            items[ident]=dict(issue_id=ident,kind=kind,target=list(target),causes=[],
                first=copy.deepcopy(a.get(k,[])),blind=copy.deepcopy(b.get(k,[])))
            if kind=='auxiliary':
                items[ident]['auxiliary_readings']=[
                    {s:copy.deepcopy(r[s]) for s in semantics.AUXILIARY} for r in (first,second)]
        items[ident]['causes'] += copy.deepcopy(causes)
    for k in sorted(set(a)|set(b)):
        if _signature(a.get(k,[])) != _signature(b.get(k,[])):
            add('facts',k,[dict(code='reader_disagreement')])
    for reading in (first,second):
        for issue in reading['issues']:
            if 'subject' in issue and 'field' in issue:
                matches=[k for k in set(a)|set(b) if k[:2]==(issue['subject'],issue['field'])]
                for k in matches or [(issue['subject'],issue['field'],issue.get('frame','none'))]:
                    add('facts',k,[issue])
            else:
                add('auxiliary',('auxiliary',),[issue])
    for section in ('choices','investigations','gaps'):
        if sorted(digest(r[:-1]) for r in first[section]) != sorted(digest(r[:-1]) for r in second[section]):
            add('auxiliary',('auxiliary',),[dict(code='auxiliary_disagreement',section=section)])
    return dict(schema_version='intent-resolution-ledger-v1',request_digest=digest(request),
        first_digest=digest(first),blind_digest=digest(second),items=[items[k] for k in sorted(items)])


def contract(request, ledger, pending, candidate, feedback=None):
    from .intent_authoring import source_units
    selected=[dict(issue_id=i['issue_id'],kind=i['kind'],target=i['target'],causes=i['causes'],
        first_fact_rows=[[f[k] for k in semantics.COLUMNS] for f in i['first']],
        blind_fact_rows=[[f[k] for k in semantics.COLUMNS] for f in i['blind']])
        for i in ledger['items'] if i['issue_id'] in pending]
    for item in selected:
        if item['kind']=='auxiliary':
            item['auxiliary_readings']=copy.deepcopy(next(
                i['auxiliary_readings'] for i in ledger['items'] if i['issue_id']==item['issue_id']))
    return dict(schema_version='intent-resolution-contract-v1',request=request,request_digest=digest(request),
        ledger_digest=digest(ledger),response_schema_version='intent-resolution-v1',
        response_fields=['schema_version','request_digest','ledger_digest','decisions'],
        required_issue_ids=sorted(pending),pending_items=selected,
        fact_columns=semantics.COLUMNS,field_catalog=semantics.contract(request)['field_catalog'],
        phase_values=list(semantics.legacy.PHASES),frame_values=['world','local','none'],
        scope_values=list(semantics.SCOPES),origin_values=['explicit','derived_grid_spacing'],
        source_units=source_units(request['original_text']),
        retained_fact_rows=[[f[k] for k in semantics.COLUMNS] for f in candidate['facts']],
        auxiliary={k:candidate[k] for k in semantics.AUXILIARY},
        feedback=feedback or [],
        decision_contract=dict(keys=['action','facts','auxiliary','source_units','reason'],
            actions=['replace','reject','unresolved'],
            meaning='decisions is an object keyed by EVERY required issue ID exactly once. facts use the complete V3 row layout; auxiliary is null except for an auxiliary issue, where it has context/choices/investigations/gaps. Empty facts and null auxiliary on reject/unresolved.'),
        instructions=[
            'Resolve only the numbered pending items against the original text. Address EVERY required issue ID; no invented IDs and no unmentioned deletion. Each item may remain explicitly unresolved rather than invent a value.',
            'For a facts issue replace supplies ALL rows for its subject/field/frame, including all justified temporal scopes and phases. Do not overwrite unrelated groups. A rejection must explain from the original why a reader invented the condition; never discard an agreed obligation.',
            'For an auxiliary issue return the complete four small auxiliary sections. Do not hide a physical requirement under context or mark a repository investigation as completed.',
            'Preserve values and tolerances explicitly stated in the source. Distinguish local rest and world placement, initial instants and throughout-trajectory requirements. A cited sentence alone is not authority to invent a value.',
            'Previous locally validated decisions are retained but not scientifically approved. Return only pending decisions; the host will recheck the aggregate before any compilation or native execution.',
            'No recipe, scene package, approval, executable code or expected test answer.'])


def apply(request, ledger, pending, candidate, response):
    """Accept independently typed patches; retain all missing/invalid obligations."""
    validate_data(response)
    exact_fields(response,{'schema_version','request_digest','ledger_digest','decisions'})
    if (response['schema_version']!='intent-resolution-v1' or response['request_digest']!=digest(request)
            or response['ledger_digest']!=digest(ledger)):
        raise ValueError('resolution response identity mismatch')
    decisions=response['decisions']
    if not isinstance(decisions,dict) or len(decisions)>512:
        raise ValueError('bounded issue-ID decision map required')
    unknown=sorted(set(decisions)-set(pending))
    if unknown:
        raise ValueError('unknown or already handled issue IDs: '+str(unknown))
    from .intent_authoring import source_units
    units={u['unit_id']:u for u in source_units(request['original_text'])}
    by_id={i['issue_id']:i for i in ledger['items']}
    raw=semantics.raw_reading(request,candidate); accepted=[]; errors=[]; unresolved=[]
    for ident in sorted(pending):
        if ident not in decisions:
            errors.append(dict(issue_id=ident,code='missing_decision',target=by_id[ident]['target']))
            continue
        d=decisions[ident]; item=by_id[ident]
        try:
            exact_fields(d,{'action','facts','auxiliary','source_units','reason'})
            semantics.legacy._sources(d['source_units'],units)
            if not isinstance(d['reason'],str) or not d['reason'].strip() or len(d['reason'])>2048:
                raise ValueError('bounded source-based decision reason required')
            if d['action'] not in ('replace','reject','unresolved') or not isinstance(d['facts'],list):
                raise ValueError('typed decision action/facts required')
            if d['action'] in ('reject','unresolved') and (d['facts'] or d['auxiliary'] is not None):
                raise ValueError('reject/unresolved must not smuggle replacements')
            if d['action']=='unresolved':
                unresolved.append(dict(issue_id=ident,reason=d['reason'],source_units=d['source_units']))
                continue
            trial=copy.deepcopy(raw)
            if item['kind']=='facts':
                if d['auxiliary'] is not None:
                    raise ValueError('fact decision cannot replace auxiliary records')
                target=tuple(item['target'])
                a=semantics.atoms({'facts':item['first']}); b=semantics.atoms({'facts':item['blind']})
                agreed={k:v for k,v in a.items() if b.get(k)==v}
                if d['action']=='reject':
                    if agreed:
                        raise ValueError('cannot reject an agreed source obligation')
                elif not d['facts']:
                    raise ValueError('replacement cannot be an implicit rejection')
                for row in d['facts']:
                    if not isinstance(row,list) or len(row)!=len(semantics.COLUMNS):
                        raise ValueError('replacement fact row length mismatch')
                    if (row[0],row[1],row[4])!=target:
                        raise ValueError('replacement changes an unrelated subject/field/frame')
                    if not set(row[8]).intersection(d['source_units']):
                        raise ValueError('replacement lacks decision source support')
                trial['facts']=[row for row in trial['facts'] if (row[0],row[1],row[4])!=target]+copy.deepcopy(d['facts'])
            else:
                if d['action']!='replace' or d['facts'] or not isinstance(d['auxiliary'],dict):
                    raise ValueError('auxiliary issue needs complete auxiliary replacement')
                exact_fields(d['auxiliary'],set(semantics.AUXILIARY))
                for section in ('choices','investigations'):
                    left,right=item['auxiliary_readings']
                    agreed_aux={digest(r[:-1]) for r in left[section]} & {digest(r[:-1]) for r in right[section]}
                    if not agreed_aux.issubset({digest(r[:-1]) for r in d['auxiliary'][section]}):
                        raise ValueError('cannot remove an agreed implementation obligation')
                trial.update(copy.deepcopy(d['auxiliary']))
            normalized=semantics.normalize(request,trial)
            if item['kind']=='facts':
                after=semantics.atoms(normalized)
                if any(after.get(k)!=v for k,v in agreed.items()):
                    raise ValueError('replacement changed an agreed source obligation')
            # Other pending groups may still be inconsistent. Never admit a
            # patch that leaves its OWN structural issue unresolved.
            own=[i for i in normalized['issues'] if item['kind']=='facts' and
                 (i.get('subject'),i.get('field'))==tuple(item['target'][:2])]
            if own:
                raise ValueError('replacement still violates its field obligations: '+str(own))
            raw=semantics.raw_reading(request,normalized)
            accepted.append(ident)
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            errors.append(dict(issue_id=ident,code='invalid_decision',reason=str(exc)))
    candidate=semantics.normalize(request,raw)
    remaining=sorted(set(pending)-set(accepted))
    return candidate,dict(schema_version='intent-resolution-progress-v1',ledger_digest=digest(ledger),
        response_digest=digest(response),accepted=accepted,pending=remaining,errors=errors,unresolved=unresolved,
        candidate_digest=digest(candidate),approval=False)
