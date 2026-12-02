"""Finite self-contact extension; external oracle, never a target scene recipe.

One OBJ contains two disconnected parallel triangle patches. The lower patch
is fixed; gravity drives the upper through it ONLY in the collision-off control.
The exact historical Agent adapter is replayed, with no new model or code edits.
Existing base evidence is referenced, not rerun or overwritten.
"""
import copy
from pathlib import Path
from .contracts import strict_io
from .contracts.scene_package import digest,file_digest,immutable_json

SUITE='cipc-shell-self-contact-extension-v1'
REVIEW_SUITE='cipc-shell-self-contact-extension-v2'
CAPABILITY='oipc_shell_self_collision'


def fixture(task,enabled):
    value=copy.deepcopy(task)
    value['configuration'].update(fixed_vertex_ids=[0,1,2,3],gravity_m_per_s2=[0.,-9.81,0.],
        nominal_time_step_s=.005,collision_enabled=enabled)
    vertices=[[x,y,z] for y in (.8,.82) for x,z in ((-.1,-.1),(.1,-.1),(-.1,.1),(.1,.1))]
    faces=[[0,2,1],[1,2,3],[4,6,5],[5,6,7]]
    mesh=''.join('v %.17g %.17g %.17g\n'%tuple(v) for v in vertices)
    mesh+=''.join('f %d %d %d\n'%tuple(v+1 for v in f) for f in faces)
    return dict(id='contact_on' if enabled else 'contact_off',task=value,mesh=mesh,steps=[.005]*40)


def witness(probe,version=REVIEW_SUITE):
    from .adapter_observation_validation import normalize,FORMAT
    names=[n for n,v in probe['manifest']['execution']['observations'].items() if v==FORMAT]
    if len(names)!=1:raise ValueError('one qualified native readback required')
    gaps=[];stencils=[];origin=None;error=0.;fixed_error=0.;support_margins=[]
    for row in probe['rows']:
        info=row['observations'][names[0]];path=Path(probe['snapshot_root'])/info['retained_path']
        if file_digest(path)!=info['sha256']:raise ValueError('contact evidence changed')
        state,raw=normalize(strict_io.load(path,max_bytes=32*1024**2));p=state['positions']
        if len(p)!=8:raise ValueError('contact witness inventory differs')
        if origin is None:origin=p
        error=max(error,max(abs(v[k]-origin[i][k]) for i,v in enumerate(p) for k in (0,2)),
            max(abs(v[k]-origin[i][k]) for i,v in enumerate(p[:4]) for k in range(3)))
        fixed_error=max(fixed_error,max(abs(v[k]-origin[i][k]) for i,v in enumerate(p[:4]) for k in range(3)))
        center=[sum(v[k] for v in p[4:])/4 for k in (0,2)]
        support_margins.append(min(min(center[j]-min(v[k] for v in p[:4]),max(v[k] for v in p[:4])-center[j])
            for j,k in enumerate((0,2))))
        gaps.append(min(v[1] for v in p[4:])-max(v[1] for v in p[:4]))
        if state['completed']:
            native=raw['snapshot']['step'].get('stencils')
            stencils.append(len(native) if isinstance(native,list) else None)
    result=dict(states=len(gaps),minimum_vertical_gap_m=min(gaps),final_gap_m=gaps[-1],
        maximum_fixed_or_lateral_drift_m=error,
        native_stencils_available=all(v is not None for v in stencils),
        maximum_native_stencils=max((v for v in stencils if v is not None),default=None),
        scope='Specific parallel-patch distinguishing witness; not a universal penetration or garment fit tolerance.')
    if version==REVIEW_SUITE:
        result.update(maximum_fixed_drift_m=fixed_error,minimum_upper_centroid_support_margin_m=min(support_margins),
            lateral_motion_policy='Free vertices may move laterally. Only fixed vertices have a zero-motion obligation; actual projected centroid must remain inside the support footprint.')
    return result


def decision(base,cases,manifest,version=REVIEW_SUITE):
    on=cases.get('contact_on',{});off=cases.get('contact_off',{})
    base_passed=base['decision']['state']=='BASE_VALIDATED'
    passed=base_passed and all(v.get('decision',{}).get('status')=='PASS' for v in (on,off))
    a=on.get('witness',{});b=off.get('witness',{})
    if version==SUITE:
        geometry=all(v.get('maximum_fixed_or_lateral_drift_m',1.)<=1e-8 for v in (a,b))
    elif version==REVIEW_SUITE:
        geometry=all(v.get('maximum_fixed_drift_m',1.)<=1e-8 and v.get('minimum_upper_centroid_support_margin_m',-1.)>0 for v in (a,b))
    else:raise ValueError('unknown contact witness policy')
    passed=passed and geometry and all(v.get('states')==41 for v in (a,b))
    passed=passed and a.get('native_stencils_available',False) and (a.get('maximum_native_stencils') or 0)>0
    passed=passed and a.get('minimum_vertical_gap_m',-1.)>=-1e-8 and b.get('final_gap_m',1.)<-.005
    caps=set(base['decision']['capabilities']) if base_passed else set()
    declared={v['id'] for v in manifest['capabilities']}
    if passed and CAPABILITY in declared:caps.add(CAPABILITY)
    while True:
        blocked={v['id'] for v in manifest['capabilities'] if v['id'] in caps and not set(v.get('prerequisites',[]))<=caps}
        if not blocked:break
        caps-=blocked
    return dict(state='BASE_VALIDATED' if base_passed else 'DRAFT',capabilities=sorted(caps),unqualified_capabilities=sorted(declared-caps),
        self_contact_status='PASS' if passed else 'NOT_QUALIFIED',trial_admitted=False,adapter_registered=False,scene_accepted=False)


def run(workspace,job,output,checkpoint,base_path):
    from .adapter_base_validation import verify as verify_base
    from .adapter_reference_validation import archived_probe,validation_replay_workspace
    from .cipc_adapter_base_validation import check_case,_wait
    from .cipc_adapter_audit import run_reference
    from .cipc_solver_policy import experimentation_environment
    base_path=Path(base_path).absolute();base=verify_base(base_path);probe=archived_probe(workspace,job)
    if (base['decision']['state']!='BASE_VALIDATED' or base['bundle_digest']!=digest(probe['manifest']) or
            base['environment_identity']!=probe['environment']['identity']):raise ValueError('extension requires the same base-qualified bundle/environment')
    if strict_io.load(base_path/'plan.json')['schema_version']!='cipc-fresh-shell-base-v1':
        raise ValueError('self-contact extends the original shell base suite only; no recursive reset')
    out=Path(output);out.mkdir(parents=True,exist_ok=False)
    plan=dict(schema_version=REVIEW_SUITE,base_path=str(base_path),base_sha256=file_digest(base_path/'report.json'),
        source=dict(workspace=str(workspace),job=job,identity=probe['identity']),
        bundle_digest=digest(probe['manifest']),environment_identity=probe['environment']['identity'],
        cases=[fixture(probe['task'],True),fixture(probe['task'],False)])
    immutable_json(out/'plan.json',plan);results={}
    envs={False:experimentation_environment(),True:experimentation_environment('full_state')}
    for case in plan['cases']:
        checkpoint(60)
        w,value=validation_replay_workspace(probe,out/case['id']/'candidate')
        mesh=w.work/'contact_fixture.obj';mesh.write_text(case['mesh'])
        value['task']=copy.deepcopy(case['task']);value['step_sizes']=case['steps']
        asset=value['task']['objects'][0]['asset']
        value['task']['assets'][asset].update(path='work/'+mesh.name,sha256=file_digest(mesh))
        folder,terminal=_wait(w,w.start_job(['adapter-session-v2'],60,adapter_probe=value))
        row=dict(workspace=str(w.root),job=folder.name,terminal=terminal,runs={})
        if terminal['status']=='COMPLETE':
            candidate=archived_probe(w.root,folder.name)
            for mode in ('pristine','disabled','observed'):
                checkpoint(60)
                row['runs'][mode]=run_reference(out/case['id']/mode,dict(id=case['id'],mode=mode,
                    task=value['task'],steps=case['steps']),mesh,envs[mode!='pristine'])
            row['decision']=check_case(candidate,row['runs']);row['witness']=witness(candidate)
        else:row['decision']=dict(status='FAIL',reason='exact adapter did not complete contact witness')
        results[case['id']]=row
    report=dict(schema_version='adapter-base-validation-v1',plan_sha256=file_digest(out/'plan.json'),
        bundle_digest=plan['bundle_digest'],environment_identity=plan['environment_identity'],cases=results,
        decision=decision(base,results,probe['manifest']),model_invocations=0,
        limitations=['Finite native parity/input/continuity and parallel-patch contact witness, not full physics or all self-contact geometries.',
            'Shell-volume contact, sewing, moving pins, nonzero initial velocity and restart remain unqualified.',
            'Qualified candidate reader is not an unforgeable native channel; no target acceptance or unchanged-adapter reuse evidence.'])
    report['files']={p.relative_to(out).as_posix():file_digest(p) for p in sorted(out.rglob('*')) if p.is_file()}
    immutable_json(out/'report.json',report);return report


def verify(output):
    from .adapter_base_validation import verify as verify_base
    from .adapter_reference_validation import archived_probe
    from .cipc_adapter_base_validation import check_case
    out=Path(output);report=strict_io.load(out/'report.json',max_bytes=8*1024**2);plan=strict_io.load(out/'plan.json')
    version=plan['schema_version']
    if (version not in (SUITE,REVIEW_SUITE) or report['schema_version']!='adapter-base-validation-v1' or
            report['plan_sha256']!=file_digest(out/'plan.json')):raise ValueError('contact plan changed')
    if {p.relative_to(out).as_posix() for p in out.rglob('*') if p.is_file()}!=set(report['files'])|{'report.json'}:
        raise ValueError('contact evidence inventory changed')
    for name,sha in report['files'].items():
        if file_digest(strict_io.confined(out,name))!=sha:raise ValueError('contact evidence changed')
    evidence_output=out
    if 'reassessment_from' in plan:
        prior=plan['reassessment_from'];evidence_output=Path(prior['path'])
        if (version!=REVIEW_SUITE or strict_io.load(evidence_output/'plan.json')['schema_version']!=SUITE or
                file_digest(evidence_output/'report.json')!=prior['report_sha256']):
            raise ValueError('invalid reassessment lineage; no recursive/native replay')
        verify(evidence_output)
    base_path=Path(plan['base_path'])
    if strict_io.load(base_path/'plan.json')['schema_version']!='cipc-fresh-shell-base-v1':raise ValueError('invalid recursive extension')
    if file_digest(base_path/'report.json')!=plan['base_sha256']:raise ValueError('original base evidence changed')
    base=verify_base(base_path);src=plan['source'];probe=archived_probe(src['workspace'],src['job'])
    if (probe['identity']!=src['identity'] or report['bundle_digest']!=digest(probe['manifest']) or
            report['environment_identity']!=probe['environment']['identity'] or
            base['bundle_digest']!=report['bundle_digest'] or base['environment_identity']!=report['environment_identity']):
        raise ValueError('contact extension source identity changed')
    if plan['cases']!=[fixture(probe['task'],True),fixture(probe['task'],False)]:raise ValueError('contact fixture policy changed')
    if set(report['cases'])!={'contact_on','contact_off'}:raise ValueError('missing distinguishing control')
    for case in plan['cases']:
        row=report['cases'][case['id']]
        if row['terminal']['status']!='COMPLETE':continue
        candidate=archived_probe(row['workspace'],row['job'])
        if digest(candidate['manifest'])!=report['bundle_digest']:raise ValueError('contact adapter bytes changed')
        actual=copy.deepcopy(candidate['task'])
        for name,item in actual['assets'].items():
            mesh=strict_io.confined(Path(candidate['input_root']),item['path'][len('/inputs/'):])
            if mesh.read_text()!=case['mesh']:raise ValueError('contact witness geometry changed')
            actual['assets'][name]=case['task']['assets'][name]
        if actual!=case['task'] or candidate['steps']!=case['steps']:raise ValueError('contact witness inputs changed')
        if set(row['runs'])!={'pristine','disabled','observed'}:raise ValueError('missing reference/parity control')
        from .process_receipt import read_process_receipt
        for mode,run in row['runs'].items():
            owner=evidence_output/case['id']/mode/'owner'
            invocation=strict_io.load(owner/'reference_process/process_invocation.json')
            receipt=read_process_receipt(owner/'reference_process',invocation['argv'],invocation['cwd'],invocation['environment_digest'])
            if receipt!=run['process'] or strict_io.load(owner/'reference_result.json')!=run:
                raise ValueError('contact reference receipt differs')
            config=strict_io.load(owner/'inputs/config.json');wanted=copy.deepcopy(candidate['task'])
            for name in wanted['assets']:wanted['assets'][name]['path']='work/contact_fixture.obj'
            if config['task']!=wanted or config['steps']!=case['steps'] or config['mode']!=mode:
                raise ValueError('contact reference consumed different inputs')
            if file_digest(owner/'inputs/mesh.obj')!=config['mesh_sha256']:raise ValueError('contact reference mesh changed')
        if row['decision']!=check_case(candidate,row['runs']) or row['witness']!=witness(candidate,version):
            raise ValueError('contact verdict differs from retained native evidence')
    if report['decision']!=decision(base,report['cases'],probe['manifest'],version):raise ValueError('contact capability promotion changed')
    return report


def reassess(workspace,job,output,checkpoint,previous):
    """Explicit checking-policy revision over identical retained native bytes.

V1 incorrectly imposed zero lateral motion on free vertices. V2 checks fixed
DOFs separately and actual projected overlap. No numerical tolerance is tuned
to the observed drift; no native execution/model call/old receipt rewrite.
"""
    from .adapter_reference_validation import archived_probe
    from .adapter_base_validation import verify as verify_base
    previous=Path(previous).absolute();old=verify(previous);old_plan=strict_io.load(previous/'plan.json')
    if old_plan['schema_version']!=SUITE:raise ValueError('only the retained V1 predicate is eligible for this explicit revision')
    source=archived_probe(workspace,job)
    if old['bundle_digest']!=digest(source['manifest']) or old['environment_identity']!=source['environment']['identity']:
        raise ValueError('reassessment cannot replace adapter/environment')
    out=Path(output);out.mkdir(parents=True,exist_ok=False)
    plan=dict(old_plan,schema_version=REVIEW_SUITE,reassessment_from=dict(path=str(previous),report_sha256=file_digest(previous/'report.json')),
        policy_change='Separate fixed-DOF drift from allowed free-DOF motion; use measured projected support overlap. Original negative decision retained.')
    immutable_json(out/'plan.json',plan);cases=copy.deepcopy(old['cases'])
    for row in cases.values():
        if row['terminal']['status']=='COMPLETE':row['witness']=witness(archived_probe(row['workspace'],row['job']))
    base=verify_base(Path(plan['base_path']))
    report=dict(old,cases=cases,plan_sha256=file_digest(out/'plan.json'),decision=decision(base,cases,source['manifest']),
        files={'plan.json':file_digest(out/'plan.json')},model_invocations=0,native_processes_started=0,
        original_negative_report_sha256=file_digest(previous/'report.json'),
        scope='Explicit owner checker-policy correction, same retained native evidence; not a new simulation or Agent repair.')
    immutable_json(out/'report.json',report);verify(out);return report
