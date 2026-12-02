"""Wearable requirements/check dispatch inside the same autonomous workspace.

Uses drafting templates, NOT the legacy garment executor/binding answers.
Current semantic evidence covers those templates and their explicit numeric
overrides. Arbitrary tailoring and mixed extra props remain a coverage gap.
"""
import json
from pathlib import Path

from .contracts.strict_io import load
from .contracts.scene_package import digest,file_digest,immutable_json

SCHEMA='workspace-garment-requirements-v2'
CONTINUOUS_POLICY='garment-continuous-window-v2'


def normalize(request,raw):
    from .garment_public_entry import normalize as read
    plan,provenance=read(request,raw)
    plan['workspace_domain']='wearable'
    plan['parameter_contract']=dict(schema_version='agent-parameter-contract-v2',user_values={},
        defaults_allowed=plan['allow_registered_defaults'],transfer_review_required=True)
    return plan,provenance


def requirements(plan):
    current=dict(plan,checking_policy_version=CONTINUOUS_POLICY)
    return dict(schema_version=SCHEMA,plan_digest=digest(plan),mode='wearable',
        items=plan['items'],design_profiles=plan['design_profiles'],nominal_spacing_m=plan['nominal_spacing'],
        body_profile=plan['component_selection']['body'],motion=plan['component_selection']['motion'],
        static_seconds=plan['static_seconds'],motion_frames=plan['motion_frames'],dt=plan['dt'],
        gravity=plan['gravity'],initial_velocity=plan['initial_velocity'],seam_quality=plan['seam_quality'],
        parameter_contract=plan['parameter_contract'],
        checking_policy_version=CONTINUOUS_POLICY,
        checking_policy=policy_values(current),
        checking_policy_scope=('Frozen engineering checks, not physical truth. Exactly one requested continuous '
            'unactuated full-gravity static_seconds window; qualification_seconds=0, no additional window. '
            'Each sample is a completed interval with its preceding endpoint, not a fabricated initial displacement. '
            'motion_frames * dt is separate and unchanged. Geometric intersections are checked throughout initialization too. '
            'Threshold sources: existing garment_initialization policy and disclosed default body/seam checking policy.'),
        steps=None,duration=None,vertex_count=None,
        clock_scope='Exact source motion count and continuous static window; initialization/settling duration is measured, not silently counted as requested motion.',
        checks=['fresh component paper/mesh lineage and declared template parameters','no added cross-garment stitches',
            'registered default body and exact ordered source poses','native paper reference/material/seam binding',
            'continuous native state through initialization/static/motion','no physical-phase velocity reset or control substitution',
            'per-state surface intersections and material stretch','static stability window and exact motion duration',
            'body maximum coordinate error and aggregate target progress'],
        limitations=['Template drafting is a reusable professional component, not arbitrary style synthesis.',
            'Template design ratios are not guaranteed anatomical lengths or aesthetic fit.',
            'Only installed body/motion assets; surface intersections are not closed-body containment certification.',
            'Native call sequence, mapping, initialization loops and repairs must be authored internally; no old garment driver is supplied.'])


def paper_mesh_origin(path,sha,producer):
    """Trace bounded coordinate/placement operations, never accept a pose as rest input."""
    seen=set();chain=[]
    for _ in range(16):
        key=(path,sha)
        if key in seen:raise ValueError('cyclic paper component provenance')
        seen.add(key)
        record=producer(path,sha,('garment.mesh','garment.place','artifact.apply_transform'))
        if record['component']=='garment.mesh':return record,chain
        call=record['request'];request=call['request'];p=request['parameters']
        chain.append(dict(component=record['component'],output=path,sha256=sha))
        if record['component']=='garment.place':
            if path!=request['output']+'/stage.obj':raise ValueError('placement output is not paper stage')
            path=p['stage']
        else:
            if path!=request['output']+'/mesh.obj' or p['artifact']['profile']!='cipc-unwelded-paper-obj-v1':
                raise ValueError('coordinate output is not base paper mesh')
            path=p['artifact']['mesh']
        sha=call['inputs'][path]['sha256']
    raise ValueError('paper component provenance exceeds bounded chain')


def body_motion_origin(path,sha,poses,req,producer,package):
    """One provenance chain for the initial body AND every ordered pose.

    A body-only transformation cannot authorize untransformed motion. This
    consumes frozen component inputs/outputs, never current mutable work files.
    Native initial transforms and actual target consumption remain separately
    checked by workspace_garment_checks.
    """
    from .artifact_geometry import coordinates
    from .body_asset_coordinates import frame
    chain=[];seen=set();expected_frame=None;current=dict(poses)
    for _ in range(16):
        key=(path,sha)
        if key in seen:raise ValueError('cyclic body/motion component provenance')
        seen.add(key);record=producer(path,sha,('body.export','artifact.apply_transform'))
        call=record['request'];request=call['request'];p=request['parameters'];out=request['output']
        if record['component']=='body.export':
            from .workspace_components import validate_request
            validate_request('body.export',request)
            if path!=out+'/body.obj' or p['motion']!=req['motion'] or p['steps']!=req['motion_frames']:
                raise ValueError('body/motion export differs from requested initial body or source count')
            selected=p.get('coordinate_frame','source')
            if expected_frame is not None and (selected!='measurement' or expected_frame!=frame('measurement')):
                raise ValueError('transformed body and poses must share the verified exported frame')
            if 'pose_interval_s' in p and abs(p['pose_interval_s']-req['dt'])>1e-12:
                raise ValueError('exported source-pose spacing differs from frozen task')
            paths=[out+'/poses/%04d.obj'%i for i in range(req['motion_frames'])]
            if set(paths)!=set(current):raise ValueError('body export does not own every requested motion pose')
            sequence=load(package['bundle'])['sequences']['Rumba_Dancing']
            for i,item in enumerate(paths):
                if current[item]['sha256']!=sequence[i]['derived']['sha256']:
                    raise ValueError('registered source motion was substituted')
                if producer(item,current[item]['sha256'],('body.export',))!=record:
                    raise ValueError('body and source poses have different export producers')
            if selected=='source' and sha!=file_digest(package['body']):
                raise ValueError('raw default human identity changed')
            return dict(export_parameters=p,placement_chain=chain,registered_pose_paths=paths)
        desc=p['artifact'];coordinates(desc['coordinates'],True);coordinates(p['target_coordinates'],True)
        if path!=out+'/mesh.obj' or desc['profile']!='obj-tri-v1' or desc['material_reference']!='none':
            raise ValueError('coordinate output is not base body surface')
        if expected_frame is None:
            if p['target_coordinates']['length_unit']!='m':raise ValueError('native body inputs must use metres')
        elif p['target_coordinates']!=expected_frame:
            raise ValueError('body/motion transform chain declares inconsistent frames')
        expected_frame=desc['coordinates']
        paths=[out+'/pose_%04d.obj'%i for i in range(req['motion_frames'])]
        if len(desc['poses'])!=req['motion_frames'] or set(current)!=set(paths):
            raise ValueError('one body transform must cover every motion pose, without extras or omissions')
        previous={}
        for i,item in enumerate(paths):
            if producer(item,current[item]['sha256'],('artifact.apply_transform',))!=record:
                raise ValueError('body/pose transforms come from different operations')
            source=desc['poses'][i]
            if abs(source['time_s']-i*req['dt'])>1e-9:
                raise ValueError('transformed pose source clock or ordering changed')
            previous[source['mesh']]={'sha256':call['inputs'][source['mesh']]['sha256']}
        chain.append(dict(component=record['component'],body=path,sha256=sha,
            source_coordinates=desc['coordinates'],target_coordinates=p['target_coordinates'],
            rotation=p['rotation'],translation_m=p['translation_m'],motion_poses=len(paths)))
        path=desc['mesh'];sha=call['inputs'][path]['sha256'];current=previous
    raise ValueError('body/motion component provenance exceeds bounded chain')


def component_lineage(workspace,req,spec,first):
    """Match actual frozen mesh hashes to owner component receipts, recursively."""
    from .body_asset_package import load_package
    from .workspace_preparation import inherited_component_receipts
    receipts=inherited_component_receipts(workspace)
    for folder in workspace.jobs():
        if folder.name>=spec['_job']:continue
        path=folder/'component_receipt.json'
        if path.exists() and load(folder/'job_result.json')['status']=='COMPLETE':receipts.append((folder,load(path)))
    def producer(path,sha,allowed):
        key=path[5:] if path.startswith('work/') else None
        matches=[(folder,r) for folder,r in receipts if r['component'] in allowed and r['artifacts'].get(key,{}).get('sha256')==sha]
        if not matches:raise ValueError('fresh declared component provenance unavailable for '+path)
        folder,r=matches[-1]
        if r['request']!=load(folder/'spec.json')['component_call']:raise ValueError('component receipt and frozen request disagree')
        return r
    garment=next(c for c in first['components'] if c['kind']=='garment')
    body=next(c for c in first['components'] if c['kind']=='body')
    stage=spec['native_assets'][garment['asset']]
    mesh,placement_chain=paper_mesh_origin(garment['asset'],stage['sha256'],producer)
    call=mesh['request'];params=call['request']['parameters']
    if params['spacing_m']!=req['nominal_spacing_m']:raise ValueError('paper meshing target differs from original requirement')
    path=params['pattern'];pattern=producer(path,call['inputs'][path]['sha256'],('garment.pattern','garment.compose'))
    produced=[]
    if pattern['component']=='garment.compose':
        call=pattern['request'];args=call['request']['parameters']
        if args['items']!=req['items']:raise ValueError('composed clothing items differ from requested drafting templates')
        for item in args['items']:
            path=args['patterns'][item['id']]
            r=producer(path,call['inputs'][path]['sha256'],('garment.pattern',))
            produced.append((item,r['request']))
    else:
        if len(req['items'])!=1:raise ValueError('outfit must include all independent garments')
        produced.append((req['items'][0],pattern['request']))
    for item,call in produced:
        params=call['request']['parameters']
        if params['style']!=item['style'] or params['design_overrides']!=item['design_overrides']:
            raise ValueError('current template semantic checker requires declared template parameters; native mapping is not prescribed')
        path=params['body_measurements']
        measured=producer(path,call['inputs'][path]['sha256'],('body.measure',))
        if item['style']=='straight_pants' and not measured['request']['request']['parameters']['lower_body']:
            raise ValueError('lower-body drafting requires the actual lower-body measurement component')
    cfg=workspace.authority['components']['garment'];package=load_package(cfg['body_package'])
    actual_body=spec['native_assets'][body['asset']]
    poses=spec.get('auxiliary_assets',{})
    body_lineage=body_motion_origin(body['asset'],actual_body['sha256'],poses,req,producer,package)
    # Final pose order comes from the final producer's explicit output naming,
    # not sorting arbitrary candidate files or relying on frozen dict order.
    if body_lineage['placement_chain']:
        prefix=body['asset'].rsplit('/',1)[0]
        paths=[prefix+'/pose_%04d.obj'%i for i in range(req['motion_frames'])]
    else:paths=body_lineage['registered_pose_paths']
    return dict(motion_assets=paths,body_asset=body['asset'],garment_asset=garment['asset'],
        template_items=req['items'],fresh_paper_verified=True,body_reused=True,placement_chain=placement_chain,body_lineage=body_lineage,
        template_scope='Declared installed drafting recipes, not arbitrary garment semantics or anatomical fit')


def policy_values(req):
    from .garment_initialization import policy
    q=policy()
    version=req.get('checking_policy_version')
    if version not in (None,CONTINUOUS_POLICY):raise ValueError('unknown garment checking policy version')
    return dict(dt=req['dt'],static_seconds=req['static_seconds'],qualification_seconds=0. if version==CONTINUOUS_POLICY else .2,maximum_settling_seconds=10.,
        gravity=req['gravity'],static_seam_max_m=.002,
        motion_seam_max_m=.003 if req['seam_quality']=='dynamic-3mm-v1' else .002,
        geometry_seam_tolerance_m=.002,body_static_error_m=1e-6,body_motion_error_m=.005,body_relative_l2_error=.01,
        speed_max_m_s=q['speed_max_m_s'],displacement_max_m=q['displacement_max_m'],
        stretch_max=q['stretch_max'],motion_spike_m=q['motion_spike_m'])


def check_policy(req,motion_assets):
    from .workspace_garment_checks import validate_policy
    if req.get('checking_policy')!=policy_values(req):
        raise ValueError('missing or changed frozen garment checking policy; no hidden legacy defaults')
    result=dict(req['checking_policy'],motion_assets=motion_assets)
    validate_policy(result)
    return result


def validate_parameter_stream(effective,rows,on_state=None):
    from .repository_probe_fixtures import _close
    first=None
    for state,raw in rows:
        if first is None:first=state
        if on_state is not None:on_state(state,raw)
        for c in state['components']:
            for name,wanted in effective['material'].items():
                stats=c['material'][name]
                if stats['complete'] is not True or not stats['sample_count'] or not _close(stats['minimum'],wanted) or not _close(stats['maximum'],wanted):
                    raise ValueError('native material differs from committed source-linked choice: '+name)
        for k,wanted in effective['native_parameters'].items():
            value=raw['input']['parameters'][k]
            if not (value==wanted if isinstance(wanted,list) else _close(value,wanted)):raise ValueError('native contact value differs from committed choice: '+k)
    if first is None:raise ValueError('missing native initial state')
    return first


def check_job(workspace,req,job,folder):
    from .native_workspace import observations
    from .workspace_garment_audit import run
    from .workspace_decisions import effective_requirements
    from .repository_probe_fixtures import _close
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=False)
    result=dict(status='EVIDENCE_UNAVAILABLE_OR_REJECTED',job=job,requirements_digest=digest(req),
        scene_accepted=False,physics_certified=False)
    try:
        spec=load(workspace.owner/'jobs'/job/'spec.json')
        if spec.get('parameter_probe'):raise ValueError('garment parameter-probe protocol not implemented; never promote as target')
        from .workspace_short_run import verify_freeze
        admission=verify_freeze(workspace,job)
        effective=effective_requirements(workspace,req,spec)
        # Record scalar solver activity during the existing verified traversal;
        # do not decode the full garment geometry a second time for this audit.
        from .solver_activity import ActivityTracker
        from .cipc_diagnostic_adapter import CipcDiagnostics
        activity=ActivityTracker()
        with (folder/'solver_activity.jsonl').open('x') as activity_file:
            def capture_activity(state,raw):
                step=raw['snapshot']['step'];parameters=raw['input']['parameters']
                frame=dict(sequence=state['sequence'],time=state['time'],integration_activity=
                    CipcDiagnostics.activity_evidence(state['sequence'],step,raw['trace'],parameters.get('terminate')))
                row=activity.consume(frame,{})
                row.update(phase=raw['phase'],native_stopping=dict(
                    iterations=step.get('iterations') if step['available'] else None,
                    converged=step.get('converged') if step['available'] else None,
                    metric=step.get('residual') if step['available'] else None,
                    tolerance=step.get('tolerance') if step['available'] else None,
                    unit='m/s',scope='CIPC stopping direction metric, not force-balance residual'))
                row['numerical_metrics_ref']='Same record: native_stopping'
                activity_file.write(json.dumps(row,allow_nan=False)+'\n')
            first=validate_parameter_stream(effective,observations(workspace,job),on_state=capture_activity)
        result.update(solver_activity=activity.summary(),
            solver_activity_sha256=file_digest(folder/'solver_activity.jsonl'))
        lineage=component_lineage(workspace,req,dict(spec,_job=job),first)
        policy=check_policy(req,lineage['motion_assets'])
        audit=run(workspace,job,policy,folder/'geometry',seconds=7200)
        if audit['status']=='GARMENT_AUDIT_PROCESS_FAILED':
            from .workspace_postprocess import ServiceUnavailable
            raise ServiceUnavailable('independent geometry worker failed; retain attempt, retry checks only')
        result.update(garment_audit=audit,asset_lineage=lineage,checking_policy=policy,short_admission=admission,
            issues=audit.get('issues',[]),missing_evidence=audit.get('missing_evidence',[]),
            state_stream_sha256=file_digest(workspace.owner/'jobs'/job/'native/states.jsonl'),
            states=audit.get('states'),duration=audit.get('continuous_time_s'),phase_steps=audit.get('phase_steps'))
        if audit['status']=='GARMENT_DECLARED_CHECKS_VERIFIED':
            result.update(status='TARGET_BINDING_VERIFIED',diagnostic_status='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS',flags=[])
        else:result.update(status='BINDING_REJECTED',diagnostic_status='REVIEW_REQUIRED',
            failure_scope='candidate' if audit['status']=='GARMENT_CHECK_REJECTED' and not audit.get('missing_evidence') else 'evidence')
    except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
        result['issues']=[dict(error=type(exc).__name__+': '+str(exc))]
    immutable_json(folder/'scene_check.json',result)
    return result
