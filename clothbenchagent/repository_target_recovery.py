"""Explicit pre-native target revision; no grant increase or replay of assets.

Settled preparation may be retained, including original component provenance.
It retains the original parsed task, failed model receipts, all unknown tails,
and exact qualified adapter. Existing native attempts cannot use this path.
It releases only a fully reconciled parser reservation, never uncertain spend.
"""
import fcntl
from pathlib import Path
from .contracts import strict_io
from .contracts.scene_package import digest,file_digest,immutable_json


def settle_parser(root, *, failed_interpretation=False):
    from .shared_proposal_budget import SharedProposalCommand
    root=Path(root).resolve();framework=Path(__file__).resolve().parents[1]
    if failed_interpretation:
        result=strict_io.load(root/'result.json')
        if (result.get('stage')!='text_interpretation' or result.get('status')!='STOPPED' or
                result.get('scene_accepted') is not False or (root/'workspace').exists() or
                any((root/name).exists() for name in ('normalized_plan.json','reading_provenances.json','requirements.json'))):
            raise ValueError('only a settled pre-plan interpretation failure is recoverable here')
    clients={s:SharedProposalCommand(root/(s+'_command.json'),root/'unused',framework,5400)
        for s in ('author_extract','author_review')}
    report=clients['author_extract'].summary()
    if not report['calls'] or not report['token_accounting']['complete']:
        raise ValueError('parser has unknown or unsettled spend; do not release reservation')
    bindings={}
    for row in report['calls']:
        if row['status']!='COMPLETE':raise ValueError('parser recovery requires complete retained readings')
        client=clients[row['receipt']['stage']];client._validate();client._replay(row)
        binding=client._binding(row)
        child=next(r for r in client.child.journal.rows() if r['key']==binding['child_key'])
        receipt=dict(child['receipt'],status=child['status'],charged=child['charged'])
        retained=strict_io.load(client.child.root/('call_'+str(child['id']))/'receipt.json')
        if (child['status']!='COMPLETE' or retained!=receipt or digest(receipt)!=row['receipt']['child_receipt_digest'] or
                child['request']!=digest(binding['child_context'])):
            raise ValueError('parser child receipt differs')
        usage=row['receipt']['usage']
        if row['charged']['tokens']!=usage['input_tokens']+usage['output_tokens']:
            raise ValueError('parser measured charge differs from retained usage')
    for folder in (root/'interpretation_budget',root/'author_extract_ledger',root/'author_review_ledger',root/'authoring',
                   root/'author_extract_provider',root/'author_review_provider'):
        for p in folder.rglob('*'):
            if p.is_file() and (p.suffix in ('.json','.sqlite') or p.name=='codex_events.jsonl'):
                if p.is_symlink():raise ValueError('redirected parser evidence')
                bindings[str(p)]=file_digest(p)
    names=['request.json','engineering_policy.json','author_extract_command.json','author_review_command.json']
    names+=['result.json','handoff.json'] if failed_interpretation else ['normalized_plan.json','reading_provenances.json','requirements.json']
    for name in names:
        p=root/name;bindings[str(p)]=file_digest(p)
    if failed_interpretation and report!=result.get('interpretation_budget'):
        raise ValueError('parser ledger changed after failed interpretation')
    amount=report['token_accounting']['confirmed_total_tokens']
    metered=report['campaign'].get('token_mode')=='observe_only'
    if type(amount) is not int or amount<0 or not metered and amount>report['limits']['tokens']:
        raise ValueError('invalid settled parser spend')
    if metered:
        return dict(schema_version='parser-metered-settlement-v1',source_root=str(root),charged_tokens=amount,
            previous_reservation=None,released_reservation=0,report=report,bindings=bindings,
            scope='Observed parser usage with no token ceiling; nominal compatibility limits are not reservations or actual spend.')
    return dict(schema_version='parser-reservation-settlement-v1',source_root=str(root),charged_tokens=amount,
        previous_reservation=report['limits']['tokens'],released_reservation=report['limits']['tokens']-amount,
        report=report,bindings=bindings,scope='Release unused reservation only; no refund of usage or unknown tails, no new total grant.')


def verify_settlement(path):
    row=strict_io.load(path)
    if row.get('schema_version')=='parser-lineage-settlement-v1':
        from .repository_interpretation_recovery import verify_combined_settlement
        return verify_combined_settlement(path)
    metered=row.get('schema_version')=='parser-metered-settlement-v1'
    if not metered and row.get('schema_version')!='parser-reservation-settlement-v1':raise ValueError('unknown parser settlement')
    if any(Path(p).is_symlink() or file_digest(p)!=sha for p,sha in row['bindings'].items()):
        raise ValueError('parser settlement evidence changed')
    if (row['charged_tokens']!=row['report']['token_accounting']['confirmed_total_tokens'] or
            not row['report']['token_accounting']['complete'] or
            (not metered and row['charged_tokens']+row['released_reservation']!=row['previous_reservation']) or
            (metered and (row['report']['campaign'].get('token_mode')!='observe_only' or
                row['previous_reservation'] is not None or row['released_reservation']!=0))):
        raise ValueError('invalid parser release')
    return row


def retained_parser_settlement(root):
    root=Path(root).resolve();path=root/'parser_settlement.json'
    # Revisions have no new parser ledgers. Verify the original settlement,
    # not a second release or a fictitious new parsing/model call.
    return verify_settlement(path) if path.exists() else settle_parser(root)


def reserve_recovery(root,destination,authorization=None):
    from .agent_workspace import Workspace
    from .workspace_revision import accounting
    from .workspace_scene import requirements
    from .validation_authorization import validate,model_bounds
    if authorization is not None:authorization=validate(authorization)
    root=Path(root).resolve();destination=Path(destination).absolute()
    if destination!=destination.resolve() or destination==root or root in destination.parents or destination in root.parents:
        raise ValueError('separate canonical recovery root required')
    if destination.exists():raise ValueError('fresh recovery destination required; never branch a prior reservation')
    parent=Workspace(root/'workspace');old=strict_io.load(root/'handoff.json')
    result=strict_io.load(root/'result.json');req=strict_io.load(root/'requirements.json')
    if (result.get('workspace_result_sha256')!=file_digest(parent.owner/'scene_result.json') or
            result.get('requirements_digest')!=digest(req) or result.get('selected_job')):
        raise ValueError('retained incomplete target identity required')
    if requirements(strict_io.load(root/'normalized_plan.json'),strict_io.load(root/'engineering_policy.json'))!=req:
        raise ValueError('retained parsed task no longer reproduces exact requirements')
    settlement=retained_parser_settlement(root)
    if settlement['report']!=result['interpretation_budget']:raise ValueError('parser ledger changed since target stopped')
    with (parent.owner/'session.lock').open('a+b') as lease:
        try:fcntl.flock(lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('parent model is still active')
        with parent.lock():
            if (parent.owner/'revision_successor.json').exists():raise ValueError('parent target already handed off')
            from .workspace_preparation import snapshot,publish
            preparation=snapshot(parent,digest(req))
            cost=accounting(parent.root);cfg=strict_io.load(parent.owner/'model_config.json')
            limits=model_bounds(cfg,authorization)
            cap=None if authorization or old['cumulative_token_ceiling'] is None else old['cumulative_token_ceiling']-settlement['charged_tokens']
            if cap is not None and cap<=cost['usage']['total_tokens']+cost['unknown_token_reserve']:
                raise ValueError('same authorized token grant remains exhausted')
            a=authorization or {}
            if (cost['charged_model_turns']>=limits['max_turns']-1 or cost['charged_author_seconds']>=limits['max_seconds'] or
                    min(cost['remaining_job_count']+a.get('additional_job_count',0),
                        cost['remaining_job_seconds']+a.get('additional_job_seconds',0),
                        cost['remaining_tool_calls']+a.get('additional_tool_calls',0))<=0):
                raise ValueError('original remaining author/tool/execution allowance cannot support recovery')
            destination.mkdir(parents=True)
            h=dict(old,inherited_accounting=cost,target_workspace=str(destination/'workspace'),
                target_token_ceiling=cap,extension=dict(additional_tokens=0,additional_tool_calls=0,
                    reason='Explicit infrastructure revision inside already approved cumulative allowance; no additional grant.'),
                recovery_parent=str(root),original_extension=old['extension'],
                preparation_digest=digest(preparation),
                scope='Same integration lineage; pre-native implementation revision with exact same-task preparation, parser readings and component origins retained; no assets/jobs replayed, no new grant.')
            # A later infrastructure revision inherits the current configured
            # grants, not another application of a previous increment.
            h.pop('validation_authorization',None)
            if authorization:
                h.update(validation_authorization=authorization,cumulative_token_ceiling=None,
                    extension=dict(additional_tokens=0,additional_tool_calls=authorization['additional_tool_calls'],reason=authorization['reason']),
                    scope='Explicit owner-authorized metered validation of the SAME task. No token ceiling; inherited measured usage and unknown tails preserved. Same-task preparation reused, not a new cold trial. Additional finite author/tool/job allowances are recorded separately; repair policy unchanged.')
            immutable_json(destination/'handoff.json',h)
            immutable_json(parent.owner/'revision_successor.json',dict(child=str(destination/'workspace'),parent_accounting_digest=digest(cost)))
            immutable_json(destination/'parser_settlement.json',settlement)
            publish(destination/'preparation_sources',preparation)
            for name in ('request.json','engineering_policy.json','normalized_plan.json','reading_provenances.json','requirements.json'):
                immutable_json(destination/name,strict_io.load(root/name))
    return h


def run(root,destination,seconds=900,render=True,authorization=None,component_installation=None):
    from .agent_workspace import Workspace
    from .repository_target_handoff import prepare
    from .workspace_components import register,sources as component_sources,revision_registration
    from .workspace_scene import execute
    if type(seconds) is not int or not 1<=seconds<=900 or type(render) is not bool:
        raise ValueError('bounded model time and explicit delivery flag required')
    parent=Workspace(Path(root).resolve()/'workspace')
    if (parent.authority.get('components') or {}).get('garment') and component_installation is None:
        raise ValueError('pre-native recovery needs explicit garment installation provenance; do not silently drop it')
    registered=parent.authority['components']
    component_spec=(strict_io.load(component_installation) if component_installation is not None else dict(blender=registered['blender']))
    components=register(component_spec)
    component_revision=revision_registration(registered,components)
    h=reserve_recovery(root,destination,authorization=authorization);destination=Path(destination).resolve()
    immutable_json(destination/'component_revision.json',component_revision)
    parent=Workspace(Path(h['inherited_accounting']['parent']))
    req=strict_io.load(destination/'requirements.json');request=strict_io.load(destination/'request.json')['original_text']
    excluded={'task','runtime','adaptation','revision','preparation','components','knowledge','geometry_reference','qualified_adapter'}
    sources={p.name:str(p) for p in (parent.root/'source').iterdir() if p.is_dir() and p.name not in excluded}
    sources.update(component_sources(components))
    summary=None;w=None
    try:
        w=prepare(destination,request,req,sources,component_spec,limits=parent.limits)
        summary=execute(w,req,seconds=seconds,delivery_required=render)
        summary={k:v for k,v in summary.items() if k!='attempts'}
        summary['workspace_result_sha256']=file_digest(w.owner/'scene_result.json')
    except Exception as exc:
        summary=dict(status='STOPPED',error=type(exc).__name__+': '+str(exc),scene_accepted=False)
    finally:
        if summary is None:summary=dict(status='INTERRUPTED',scene_accepted=False)
        summary.update(recovery_parent=str(Path(root).resolve()),new_token_grant=None if authorization else 0,
            new_tool_grant=(authorization or {}).get('additional_tool_calls',0),validation_authorization=authorization,
            interpretation_budget=strict_io.load(destination/'parser_settlement.json')['report'],parser_rerun=False)
        immutable_json(destination/'result.json',summary)
    from .workspace_scene_recovery import RENDERABLE
    if w is not None and render and summary['status'] in RENDERABLE:
        from .workspace_postprocess import deliver
        summary=dict(summary,delivery=deliver(destination))
    elif w is not None and render:
        from .workspace_postprocess import failed_target_playback
        diagnostic=failed_target_playback(w)
        immutable_json(destination/'diagnostic_delivery_result.json',diagnostic)
        summary=dict(summary,diagnostic_delivery=diagnostic)
    return summary
