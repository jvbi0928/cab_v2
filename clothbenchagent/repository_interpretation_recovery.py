"""Owner continuation before a parsed task exists, without a second budget grant.

Failed readings remain immutable. Each recovery owns one successor of the
original reservation, re-reads the unchanged prose, and spends only the remaining
calls/time/tokens. No prior response is supplied as a target answer. A native
attempt or a partially published plan needs its own recovery, never this path.
"""
import fcntl
import math
import shutil
from pathlib import Path

from .contracts import strict_io
from .contracts.scene_package import digest, file_digest, immutable_json


def canonical(path):
    path=Path(path).absolute()
    if path!=path.resolve() or any(p.is_symlink() for p in (path,)+tuple(path.parents)):
        raise ValueError('canonical nonredirected interpretation path required')
    return path


def _bindings(value):
    for p,sha in value.items():
        if file_digest(canonical(p))!=sha:raise ValueError('interpretation recovery evidence changed')


def _authoring_budget(root):
    """Charge all retained local calls, including errors, separately from transport."""
    root=canonical(root);authority=strict_io.load(root/'authoring/authority.json')
    if authority['request_digest']!=digest(strict_io.load(root/'request.json')):
        raise ValueError('authoring request differs')
    elapsed=0.;calls=sorted((root/'authoring/calls').iterdir(),key=lambda p:int(p.name))
    for index,p in enumerate(calls):
        if p.name!=str(index):raise ValueError('noncontiguous authoring history')
        row=strict_io.load(p/'receipt.json') # In-flight without a receipt is not free.
        if row['context_digest']!=digest(strict_io.load(p/'context.json')):
            raise ValueError('authoring call context differs')
        if row['status']=='RETURNED' and row['response_digest']!=digest(strict_io.load(p/'response.json')):
            raise ValueError('authoring response differs')
        seconds=row['wall_seconds']
        if type(seconds) not in (float,int) or not math.isfinite(seconds) or seconds<0:
            raise ValueError('unsettled authoring time')
        elapsed+=seconds
    return dict(limits=authority['limits'],totals=dict(calls=len(calls),seconds=elapsed))


def _segments(paths):
    from .repository_target_recovery import verify_settlement
    rows=[];seen=set()
    for path in paths:
        path=canonical(path);raw=strict_io.load(path)
        if raw.get('schema_version') not in ('parser-metered-settlement-v1','parser-reservation-settlement-v1'):
            raise ValueError('only leaf parser settlements may enter a lineage')
        row=verify_settlement(path);root=canonical(row['source_root'])
        if root in seen:raise ValueError('parser spend cannot be counted twice')
        seen.add(root);rows.append(row)
    if not rows:raise ValueError('parser lineage cannot be empty')
    return rows


def _remaining(rows):
    first=rows[0];limits=first['report']['limits'];metered=first['report']['campaign'].get('token_mode')=='observe_only'
    author_limits=_authoring_budget(first['source_root'])['limits']
    totals=dict(calls=0,seconds=0.,tokens=0);author=dict(calls=0,seconds=0.)
    request=strict_io.load(Path(first['source_root'])/'request.json')
    policy=strict_io.load(Path(first['source_root'])/'engineering_policy.json')
    for index,row in enumerate(rows):
        report=row['report'];root=Path(row['source_root']);budget=_authoring_budget(root)
        if (strict_io.load(root/'request.json')!=request or strict_io.load(root/'engineering_policy.json')!=policy or
                (report['campaign'].get('token_mode')=='observe_only')!=metered):
            raise ValueError('parser recovery cannot change task, checking policy or token mode')
        if index:
            for key in ('calls','seconds','tokens'):
                maximum=limits[key] if key=='tokens' and metered else math.floor(limits[key]-totals[key])
                if report['limits'][key]>maximum:raise ValueError('parser recovery increased the shared allowance')
            for key in ('calls','seconds'):
                if budget['limits']['max_'+key]>math.floor(author_limits['max_'+key]-author[key]):
                    raise ValueError('parser recovery increased the authoring allowance')
        for key in totals:totals[key]+=report['totals'][key]
        for key in author:author[key]+=budget['totals'][key]
    shared={f'max_{k}':limits[k] if k=='tokens' and metered else math.floor(limits[k]-totals[k]) for k in totals}
    local={f'max_{k}':math.floor(author_limits['max_'+k]-author[k]) for k in author}
    return dict(shared_limits=shared,authoring_limits=local,totals=totals,authoring_totals=author)


def combine_settlements(paths):
    paths=[str(canonical(p)) for p in paths];rows=_segments(paths);balance=_remaining(rows)
    first=rows[0];metered=first['report']['campaign'].get('token_mode')=='observe_only'
    bindings={};calls=[]
    for path,row in zip(paths,rows):
        bindings.update(row['bindings']);bindings[path]=file_digest(path)
        calls.extend(dict(call,source_root=row['source_root']) for call in row['report']['calls'])
    amount=sum(r['charged_tokens'] for r in rows)
    report=dict(schema_version='parser-lineage-budget-report-v1',campaign=first['report']['campaign'],
        limits=first['report']['limits'],totals=balance['totals'],calls=calls,
        token_accounting=dict(complete=True,confirmed_total_tokens=amount,accounted_tokens=amount),
        authoring_totals=balance['authoring_totals'],
        scope='All immutable parsing segments of one task; no new grant or simulation calls.')
    return dict(schema_version='parser-lineage-settlement-v1',segments=paths,charged_tokens=amount,
        previous_reservation=None if metered else first['previous_reservation'],
        released_reservation=0 if metered else first['previous_reservation']-amount,
        report=report,bindings=bindings,
        scope='Cumulative parser cost, separate from inherited integration usage; never count only the last segment.')


def verify_combined_settlement(path):
    row=strict_io.load(path)
    if row!=combine_settlements(row['segments']):raise ValueError('cumulative parser settlement differs')
    return row


def verify_ownership(root,cost):
    """Resolve the single reservation without rewriting the original parent claim."""
    root=canonical(root);start=root;seen=set()
    if (root/'interpretation_successor.json').exists():raise ValueError('interpretation already handed off')
    while True:
        if root in seen:raise ValueError('cyclic interpretation lineage')
        seen.add(root);h=strict_io.load(root/'handoff.json')
        if h['inherited_accounting']!=cost or h['target_workspace']!=str(root/'workspace'):
            raise ValueError('interpretation handoff identity differs')
        if not h.get('interpretation_parent'):break
        parent=canonical(h['interpretation_parent']);record=strict_io.load(root/'interpretation_recovery.json')
        _bindings(record['bindings'])
        if (record['parent']!=str(parent) or record['child']!=str(root) or
                strict_io.load(parent/'interpretation_successor.json')!=dict(child=str(root),recovery_digest=digest(record))):
            raise ValueError('interpretation does not own unique predecessor')
        old=strict_io.load(parent/'handoff.json')
        expected=dict(old,interpretation_parent=str(parent),target_workspace=str(root/'workspace'))
        if h!=expected:raise ValueError('interpretation recovery changed integration grant or adapter')
        for name in ('request.json','engineering_policy.json'):
            if strict_io.load(root/name)!=strict_io.load(parent/name):raise ValueError('original task or policy changed')
        if (parent/'workspace').exists():raise ValueError('parser predecessor acquired a target workspace')
        if _remaining(_segments(record['prior_segments']))!=record['balance']:
            raise ValueError('interpretation remaining allowance differs')
        root=parent
    claim=strict_io.load(Path(cost['parent'])/'owner/revision_successor.json')
    if claim!=dict(child=str(root/'workspace'),parent_accounting_digest=digest(cost)):
        raise ValueError('target does not own parent balance')
    return dict(reservation_root=str(root),active_root=str(start))


def inspect(root):
    """Reconcile retained evidence only; no successor, workspace or model call."""
    from .repository_target_recovery import settle_parser
    from .workspace_revision import accounting
    root=canonical(root);h=strict_io.load(root/'handoff.json');cost=h['inherited_accounting']
    verify_ownership(root,cost)
    if accounting(cost['parent'])!=cost:raise ValueError('integration accounting changed')
    leaf=settle_parser(root,failed_interpretation=True)
    paths=strict_io.load(root/'interpretation_recovery.json')['prior_segments'] if h.get('interpretation_parent') else []
    return _remaining((_segments(paths) if paths else [])+[leaf])


def reserve(root,destination):
    from .agent_workspace import Workspace
    from .repository_target_recovery import settle_parser
    from .workspace_revision import accounting
    root=canonical(root);destination=canonical(destination)
    if destination==root or root in destination.parents or destination in root.parents or destination.exists():
        raise ValueError('fresh separate interpretation recovery destination required')
    old=strict_io.load(root/'handoff.json');cost=old['inherited_accounting'];parent=Workspace(Path(cost['parent']))
    with (parent.owner/'session.lock').open('a+b') as lease:
        try:fcntl.flock(lease.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('integration session is still active')
        with parent.lock():
            if accounting(parent.root)!=cost:raise ValueError('integration accounting changed')
            verify_ownership(root,cost)
            # This replays receipts only, never model work or old parsed answers.
            leaf=settle_parser(root,failed_interpretation=True)
            prior=(strict_io.load(root/'interpretation_recovery.json')['prior_segments']
                if old.get('interpretation_parent') else [])
            rows=(_segments(prior) if prior else [])+[leaf];balance=_remaining(rows)
            shared=balance['shared_limits'];local=balance['authoring_limits']
            if min(shared['max_calls'],local['max_calls'])<2 or min(shared['max_seconds'],local['max_seconds'],shared['max_tokens'])<=0:
                raise ValueError('remaining allowance cannot fund two independent readings; explicit owner decision needed')
            destination.mkdir(parents=True)
            prior=prior+[str(immutable_json(destination/'prior_segment_settlement.json',leaf))]
            bindings=dict(leaf['bindings'])
            bindings.update({p:file_digest(p) for p in prior})
            for name in ('handoff.json','result.json','request.json','engineering_policy.json'):
                bindings[str(root/name)]=file_digest(root/name)
            if old.get('interpretation_parent'):
                bindings[str(root/'interpretation_recovery.json')]=file_digest(root/'interpretation_recovery.json')
            record=dict(schema_version='interpretation-recovery-v1',parent=str(root),child=str(destination),
                prior_segments=prior,balance=balance,bindings=bindings,
                scope='Fresh independent readings of identical prose after a settled failure. No target answer or new budget.')
            immutable_json(destination/'interpretation_recovery.json',record)
            immutable_json(destination/'handoff.json',dict(old,interpretation_parent=str(root),target_workspace=str(destination/'workspace')))
            for name in ('request.json','engineering_policy.json'):
                immutable_json(destination/name,strict_io.load(root/name))
            immutable_json(root/'interpretation_successor.json',dict(child=str(destination),recovery_digest=digest(record)))
            verify_ownership(destination,cost)
    return record


def run(root,destination,*,seconds=900,native_seconds=7200,render=True,component_installation=None):
    from .agent_workspace import Workspace
    from .model_provider_factory import provider
    from .repository_environment import verify as verify_environment
    from .repository_target_handoff import prepare
    from .repository_target_recovery import settle_parser
    from .workspace_components import register,sources as component_sources
    from .workspace_scene import interpret,requirements,execute
    from .workspace_session import validate_turn_seconds
    validate_turn_seconds(seconds)
    if type(native_seconds) is not int or native_seconds<=0 or type(render) is not bool:
        raise ValueError('explicit bounded execution and delivery policy required')
    root=canonical(root);destination=canonical(destination)
    if not destination.parent.is_dir() or shutil.disk_usage(destination.parent).free<32*1024**3:
        raise ValueError('need an existing destination parent with >=32 GiB free')
    available=next(int(r.split()[1])*1024 for r in Path('/proc/meminfo').read_text().splitlines() if r.startswith('MemAvailable:'))
    if available<16*1024**3:raise ValueError('need >=16 GiB available host memory')
    h=strict_io.load(root/'handoff.json');parent=Workspace(Path(h['inherited_accounting']['parent']))
    verify_environment(parent.authority['repository_environment'])
    request=strict_io.load(root/'request.json');policy=strict_io.load(root/'engineering_policy.json')
    from .repository_validation_trial import selected,verify as verify_trial
    if selected(h['selection']):verify_trial(h['selection'],request['original_text'])
    if policy.get('wearable_component_enabled') and component_installation is None:
        raise ValueError('explicit garment component installation required')
    spec=strict_io.load(component_installation) if component_installation else dict(blender='/usr/local/bin/blender')
    components=register(spec)
    if bool(components.get('garment'))!=bool(policy.get('wearable_component_enabled')):
        raise ValueError('recovery cannot change the declared component capability')
    record=reserve(root,destination);readers=[];w=None;summary=None;stage='text_interpretation'
    try:
        campaign=dict(root=str(destination/'interpretation_budget'),campaign_id=destination.name,skill_mode='off',
            limits=record['balance']['shared_limits'])
        if h.get('parser_token_mode')=='observe_only':campaign['token_mode']='observe_only'
        framework=Path(__file__).resolve().parents[1]
        access=dict(repository_root=str(framework),file_ids={'driver':'source'},max_file_bytes=4096,max_total_bytes=4096)
        for name in ('author_extract','author_review'):
            deployment=strict_io.load(root/(name+'_provider')/'codex_config.json')
            readers.append(provider(destination,name,digest(request),campaign,access,[],300000,
                **{k:deployment[k] for k in ('cli','auth_file','model','reasoning_effort')}))
        plan=interpret(destination,request,policy,readers,authoring_limits=record['balance']['authoring_limits'])
        req=requirements(plan,policy);immutable_json(destination/'requirements.json',req)
        leaf=immutable_json(destination/'current_parser_settlement.json',settle_parser(destination))
        immutable_json(destination/'parser_settlement.json',combine_settlements(record['prior_segments']+[str(leaf)]))
        excluded={'task','runtime','adaptation','revision','preparation','components','knowledge','geometry_reference','qualified_adapter'}
        sources={p.name:str(p) for p in (parent.root/'source').iterdir() if p.is_dir() and p.name not in excluded}
        sources.update(component_sources(components));stage='immutable_target_handoff'
        w=prepare(destination,request['original_text'],req,sources,spec,limits=dict(max_job_seconds=native_seconds,
            max_work_bytes=12*1024**3,max_file_bytes=256*1024**2,max_address_space_bytes=16*1024**3))
        stage='target_authoring_execution'
        summary=execute(w,req,seconds=seconds,delivery_required=render)
        summary={k:v for k,v in summary.items() if k!='attempts'}
        summary['workspace_result_sha256']=file_digest(w.owner/'scene_result.json')
    except Exception as exc:
        summary=dict(status='STOPPED',stage=stage,error=type(exc).__name__+': '+str(exc),scene_accepted=False)
    finally:
        if summary is None:summary=dict(status='INTERRUPTED',stage=stage,scene_accepted=False)
        current=readers[0].summary() if readers else None
        combined=destination/'parser_settlement.json'
        summary.update(interpretation_recovery_parent=str(root),parser_rerun=True,new_parser_grant=0,
            inherited_integration_usage=h['inherited_accounting']['usage'],
            inherited_unknown_token_reserve=h['inherited_accounting']['unknown_token_reserve'],
            interpretation_budget=strict_io.load(combined)['report'] if combined.exists() else current,
            prior_interpretation_usage=record['balance']['totals'],
            scope='Same task/reservation, fresh independent parsing; previous failures and all costs retained. Not a new cold trial.')
        immutable_json(destination/'result.json',summary)
    if w is not None and render:
        from .workspace_scene_recovery import RENDERABLE
        from .workspace_postprocess import deliver,failed_target_playback
        if summary['status'] in RENDERABLE:summary=dict(summary,delivery=deliver(destination))
        else:
            diagnostic=failed_target_playback(w)
            immutable_json(destination/'diagnostic_delivery_result.json',diagnostic)
            summary=dict(summary,diagnostic_delivery=diagnostic)
    return summary
