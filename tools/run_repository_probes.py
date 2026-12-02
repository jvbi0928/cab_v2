"""Bounded internal-agent onboarding probes; no target simulation acceptance."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.repository_probe_workflow import candidate_knowledge,run,runtime_preflight
from clothbenchagent.repository_probe_fixtures import make_suite
from clothbenchagent.cipc_interface_probe import policy
from clothbenchagent.cipc_state_port import verify
from clothbenchagent.model_provider_factory import provider


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--investigation',type=Path,required=True)
    p.add_argument('--build',type=Path,required=True)
    p.add_argument('--python',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--tokens',type=int,default=600000)
    p.add_argument('--attempts',type=int,default=3)
    p.add_argument('--preflight-only',action='store_true')
    p.add_argument('--additional-scope',action='append',default=[],help='Owner-approved extra native text path; candidate knowledge remains unverified')
    a=p.parse_args(argv)
    if not 1<=a.attempts<=3 or a.tokens<=0: p.error('1..3 onboarding attempts and positive token limit required')
    root=a.output.absolute()
    if root!=root.resolve() or any(x.is_symlink() for x in (root,)+tuple(root.parents)):
        p.error('new canonical output required')
    catalogue,request,candidate=candidate_knowledge(a.investigation)
    repository=Path(catalogue['scope']['authority']['repository_root'])
    if a.additional_scope:
        from clothbenchagent.repository_investigation import catalogue_repository
        scope=dict(catalogue['scope']['authority'])
        scope['scopes']=scope['scopes']+a.additional_scope
        catalogue=catalogue_repository(**scope)
    if root==repository or repository in root.parents: p.error('outputs must be outside native repository')
    build=a.build.absolute(); python=a.python.resolve()
    port=verify(repository,build)
    from clothbenchagent.runtime_libraries import inventory
    libraries=inventory(load(build/'build_manifest.json')['dependency_hashes'])
    root.mkdir(parents=True,exist_ok=False)
    suite=make_suite(root/'fixtures')
    implementation={str(path.relative_to(ROOT)):file_digest(path) for path in sorted((ROOT/'clothbenchagent').rglob('*'))
                    if path.is_file() and path.suffix in ('.py','.json')}
    implementation['tools/run_repository_probes.py']=file_digest(__file__)
    campaign=dict(root=str(root/'proposal_budget'),campaign_id=root.name,skill_mode='off',
        limits=dict(max_calls=a.attempts,max_seconds=900*a.attempts,max_tokens=a.tokens))
    authority=dict(schema_version='repository-probe-authority-v1',purpose='onboarding_development_no_target_candidate',
        request_digest=digest(request),source_scope=catalogue['scope'],port=port,runtime_libraries=libraries,
        build_manifest_sha256=file_digest(build/'build_manifest.json'),build_result_sha256=file_digest(build/'build_result.json'),
        python=dict(path=str(python),sha256=file_digest(python)),fixture_digests=[digest(c) for c in suite],
        policy=policy(),implementation=implementation,campaign=campaign,
        limits=dict(native_seconds_per_call=120,native_calls=a.attempts*len(suite)*2,
                    virtual_address_space_bytes=4*1024**3,file_bytes=32*1024**2),
        resource_scope='Per-process RLIMIT_AS/CPU/FSIZE, process-tree timeout, network/file isolation; NOT a cgroup RSS guarantee or total disk quota',
        native_solver_core_writes_authorized=False,target_candidate_exists=False,target_repair_budget_reset=False)
    immutable_json(root/'authority.json',authority)
    immutable_json(root/'candidate_knowledge.json',candidate)
    immutable_json(root/'source_catalogue.json',catalogue)
    runtime_preflight(root/'runtime_preflight',repository,build,python,suite[0],authority)
    if a.preflight_only:
        print(json.dumps(dict(status='PREFLIGHT_ONLY_RUNTIME_READY',model_calls=0,solver_steps=0,fixtures=len(suite))));return 0
    model=provider(root,'repository_probe',digest(request),campaign,catalogue['access'],[],min(a.tokens,300000))
    try:
        result=run(model,request,catalogue,candidate,suite,policy(),root/'probes',repository,build,python,authority,a.attempts)
        if any(file_digest(ROOT/name)!=sha for name,sha in implementation.items()):
            raise ValueError('framework changed during frozen onboarding trial')
        verify(repository,build)
        if result['status']=='VERIFIED_WITHIN_FIXTURE_SCOPE':
            from clothbenchagent.repository_probe_profile import register
            registered=register(root,catalogue,suite,result,repository,build,authority,model)
            immutable_json(root/'handoff_result.json',dict(status=result['status'],profile_registered=True,
                registration=registered,scene_accepted=False,target_driver_composed=False))
        print(json.dumps({k:result[k] for k in ('status','model_budget','native_budget','scope','scene_accepted')},ensure_ascii=False))
        return 0 if result['status']=='VERIFIED_WITHIN_FIXTURE_SCOPE' else 2
    finally:
        immutable_json(root/'budget_summary.json',model.summary())


if __name__=='__main__': sys.exit(main())
