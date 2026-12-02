"""Publish narrow probe knowledge through the EXISTING repository registry.

No model prose is promoted wholesale. Only fixed owner meanings of actually
checked interface fixtures can become verified entries; readiness stays partial.
Every reused source, build dependency and native/model artifact is rechecked.
"""
from pathlib import Path

from .contracts.scene_package import digest,file_digest,immutable_json
from .contracts.strict_io import load
from .contracts.repository_profile import register_repository_profile
from .repository_probe_fixtures import FAMILIES,evaluate,negative_controls,noninterference


def register(root,catalogue,suite,result,repository,build,authority,provider):
    root=Path(root); repository=Path(repository);build=Path(build)
    run=root/'probes';attempt=result['attempts'][-1];folder=run/('attempt_'+str(attempt['attempt']))
    if result['status']!='VERIFIED_WITHIN_FIXTURE_SCOPE' or len(attempt['native_results'])!=len(suite):
        raise ValueError('complete current probe evidence required for profile promotion')
    from .cipc_state_port import verify
    from .repository_investigation import revalidate_catalogue
    verify(repository,build);revalidate_catalogue(catalogue)
    program=load(folder/'program.json');proposal=load(folder/'proposal.json')
    if proposal['program']!=program:raise ValueError('probe program differs from internal proposal')
    from .repository_probe_workflow import validate_proposal
    validate_proposal(proposal,catalogue,load(folder/'source_reads.json'),authority['policy'])
    provenance=load(folder/'provenance.json')
    if provenance['origin']!='internal_agent' or provenance['parent_receipt']['response_digest']!=digest(proposal):
        raise ValueError('internal program authorship not bound')
    from .repository_investigation import retained_call_evidence
    reads,retained=retained_call_evidence(provider,load(folder/'context.json'),proposal,stage='repository_probe')
    if retained!=provenance or reads!=load(folder/'source_reads.json'):
        raise ValueError('settled model/source provenance changed')
    for case,evidence in zip(suite,attempt['native_results']):
        if evidence['program_digest']!=digest(program) or evidence['fixture_digest']!=digest(case['fixture']):
            raise ValueError('profile refers to another fixture/program')
        case_folder=folder/case['fixture']['case_id']
        if load(case_folder/'result.json')!=evidence:raise ValueError('retained probe result changed')
        for receipt,mode in zip(evidence['executions'],('observe_on','observe_off')):
            output=case_folder/mode
            from .process_receipt import read_process_receipt
            invocation=load(output/'process_invocation.json')
            status=read_process_receipt(output,invocation['argv'],output,invocation['environment_digest'])
            if status['returncode']!=0 or status['timed_out'] or file_digest(output/'process_result.json')!=receipt['process_receipt_sha256']:
                raise ValueError('successful native process evidence changed')
        on=load(case_folder/'observe_on/observations.json');off=load(case_folder/'observe_off/observations.json')
        replay=evaluate(case,on,evidence['executions'][0]['identity'])
        if (replay['status']!='FIXTURE_VERIFIED' or replay!=evidence['report'] or
                negative_controls(case,on,evidence['executions'][0]['identity'])!=evidence['negative_controls'] or
                noninterference(on,off)!=evidence['noninterference'] or
                evidence['negative_controls']['status']!='PASS' or evidence['noninterference']['status']!='PASS' or
                evidence['status']!='VERIFIED_WITHIN_FIXTURE_SCOPE'):
            raise ValueError('independent replay does not establish promotion')
    framework=Path(__file__).resolve().parents[1]
    roots=dict(repository=str(repository),run=str(root),framework=str(framework))
    artifacts={}
    def artifact(key,path,basis,scope):
        path=Path(path).resolve()
        choices=[(len(Path(v).parts),k,Path(v)) for k,v in roots.items() if Path(v) in path.parents]
        if choices:
            _,anchor,base=max(choices)
        else:
            anchor='dependency_'+str(len(roots));base=path.parent;roots[anchor]=str(base)
        artifacts[key]=dict(root=anchor,path=path.relative_to(base).as_posix(),sha256=file_digest(path),
            media_type='application/octet-stream',basis=basis,claim_scope=scope)
    # Include build source dependencies, not merely a hash of a JSON manifest.
    manifest=load(build/'build_manifest.json')
    source_identity={p:r['sha256'] for p,r in catalogue['scope']['entries'].items()}
    for i,(name,sha) in enumerate(sorted(manifest['source_hashes'].items())):
        path=Path(name)
        if file_digest(path)!=sha:raise ValueError('compiled dependency changed')
        artifact('compiled_'+str(i),path,'build','Frozen input to reused native build; not a new build')
        if repository in path.parents:source_identity[path.relative_to(repository).as_posix()]=sha
    for name,sha in authority['implementation'].items():
        if file_digest(framework/name)!=sha:raise ValueError('probe implementation changed')
        artifact('implementation_'+str(len(artifacts)),framework/name,'source_audit','Frozen owner execution/checking implementation')
    for name,sha in dict(manifest['dependency_hashes'],**authority['runtime_libraries']['files']).items():
        if file_digest(name)!=sha:raise ValueError('native build/runtime dependency changed')
        artifact('dependency_'+str(len(artifacts)),name,'build','Frozen build or runtime shared-library dependency')
    artifact('interpreter',authority['python']['path'],'build','Pinned configured interpreter executable; not a complete OS identity')
    binary=next(build.glob('JGSL*.so'))
    for key,path in [('binary',binary),('build_manifest',build/'build_manifest.json'),('build_result',build/'build_result.json')]:
        artifact(key,path,'build','Reused reviewed fresh-shell build identity')
    identity_path=immutable_json(root/'profile_source_identity.json',dict(records=source_identity))
    artifact('source_identity',identity_path,'source_audit','Explicit bounded native sources plus current Python drivers')
    for path in sorted(folder.rglob('*')):
        if path.is_symlink():raise ValueError('redirected profile evidence')
        if path.is_file():
            artifact('probe_'+str(len(artifacts)),path,'native_run' if '/observe_' in str(path) else 'source_audit',
                     'Retained onboarding chain; individual files are not independent proof of task success')
    artifact('campaign',run/'result.json','native_run','Owner cross-fixture results with retained failed attempts and costs')
    artifact('agent_program',folder/'program.json','source_audit','Actual internal-agent call program, validated only on retained fixtures')
    for path in sorted((root/'repository_probe_ledger').glob('call_*/output/*')):
        if path.name in ('codex_events.jsonl','codex_invocation.json','codex_usage_audit.json','source_reads.json'):
            artifact('model_'+str(len(artifacts)),path,'source_audit','Retained real model/source-delivery provenance')
    artifact('authority',root/'authority.json','source_audit','Frozen onboarding scope and implementation')
    source_refs={}
    for i,ref in enumerate(proposal['source_refs']):
        lines=(repository/ref['path']).read_text().splitlines()
        line=next(n for n in range(ref['start_line'],ref['end_line']+1) if lines[n-1].strip())
        source_refs['source_'+str(i)]=dict(root='repository',path=ref['path'],sha256=ref['sha256'],line=line,
            symbol=lines[line-1].strip(),context='Internal program citation; semantics verified only within named fixtures',basis='source_derived')
    refs=list(source_refs);runs=['campaign']
    limitations=['Only the two retained single-shell, gravity-only, stationary-partial-support fixtures and exact build were tested.',
        'Not B01, not target acceptance, not an arbitrary mesh/material range or multi-object/garment/contact capability claim.',
        'Thin observation and safety port is external framework work; call ordering and operands are internal-agent output.',
        'No claim about full dependency installation/OS reproducibility; input and binary changes require revalidation.']
    categories=dict(zip(FAMILIES,['asset_loader','index_constraints','material_loading','time_motion']))
    meanings=['Fresh mesh geometry/topology agrees up to a validated vertex bijection.',
        'Actual constrained vertex set, degrees of freedom and stationary targets agree.',
        'Read-back material extrema and per-node gravity forces agree; first integrator input matches loaded state.',
        'Actual completed-step counter and consumed dt cover three requested steps, and fixture state advances.']
    interfaces={name:dict(category=categories[name],status='verified',meaning=meaning,
        native_binding='See internal program digest '+digest(program),units=['m','s','kg'],
        prerequisites=['Exact source/build/observer identities and retained fixture conditions'],sampling_stage='completed_step',
        source_refs=refs,validation_artifact_ids=runs,supports_requirements=[],limitations=limitations)
        for name,meaning in zip(FAMILIES,meanings)}
    profile=dict(schema_version='repository-profile-v1',profile_id='cipc_agent_interface_probes',profile_version='1.0.0',
        definition_status='confirmed',repository=dict(repository_id='codim_ipc',display_name='CIPC bounded agent-composed interface probes',
            source_root='repository',version_identity=dict(kind='source_manifest',value=digest(source_identity),
                scope='Approved investigation sources and native build base inputs; overlay dependencies pinned as artifacts',
                dirty_state='not_available',file_count=len(source_identity),manifest_artifact_id='source_identity',
                records_key='records',path_mode='repository_relative',limitations=['Checkout has no Git identity; existing external modifications retained']),
            source_refs=refs,limitations=limitations),source_refs=source_refs,artifacts=artifacts,builds={},
        interfaces=interfaces,native_examples={},metrics={},observers={},
        readiness={axis:dict(status='partial',validated_scope='Only named onboarding fixtures, not task readiness',
            source_refs=refs,validation_artifact_ids=runs,gaps=['target_scope']) for axis in ('capability','adaptation','observation')},
        gaps=dict(target_scope=dict(area='validation',status='open',description='Target binding/composition/dynamics and broader solver domains not verified',
            blocking_for=['target_scene_acceptance','general_cross_repository_autonomy'],source_refs=refs,artifact_refs=runs)))
    # A separate profile in the existing registry; no mutation of old profiles.
    immutable_json(root/'profile_roots.json',roots)
    immutable_json(root/'profile_candidate.json',profile)
    registered=register_repository_profile(profile,root/'repository_registry',roots)
    immutable_json(root/'profile_registration_result.json',dict(registered=registered,
        verified_scope=list(FAMILIES),target_scene_accepted=False,readiness='partial'))
    return registered
