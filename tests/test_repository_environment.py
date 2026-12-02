"""Infrastructure fixtures only, never claimed as autonomous/physics trials."""
import copy
import json
import os
from pathlib import Path
import sys
import time

import pytest

from tests.test_scene_package_pipeline import tmp_path
from tests.test_agent_workspace import invoke
from clothbenchagent.agent_workspace import create, WORKSPACE_TOOL
from clothbenchagent.contracts.scene_package import file_digest, digest
from clothbenchagent.repository_environment import register, verify, command, identity
from clothbenchagent.repository_adapter_bundle import submit, status, stage_result


def environment(tmp_path):
    repository=tmp_path/'repository';repository.mkdir()
    api=repository/'solver_fixture.py'
    api.write_text('def convert(x):\n    return 7 * x\n')
    python=Path(sys.executable).resolve()
    prefix=python.parents[1]
    return dict(schema_version='repository-environment-v1',repository_id='fixture',
        repository=str(repository),python=str(python),python_prefix=str(prefix),
        files={str(python):file_digest(python),str(api):file_digest(api)},
        module_roots=[str(repository)],preloads=[],required_envelope=None)


def workspace(tmp_path,mainline=False):
    spec=environment(tmp_path)
    return create(tmp_path/'workspace','Test a source-derived adapter. Synthetic infrastructure task.',
        sources={'repository':spec['repository']},repository_environment=spec,mainline=mainline)


def bundle(w):
    path=w.work/'bridge.py'
    path.write_text('raise RuntimeError("must never be imported by owner")\n')
    src=w.root/'source/repository/solver_fixture.py'
    return dict(schema_version='repository-adapter-bundle-v1',adapter_id='fixture_adapter',version='1.0.0',
        environment_identity=identity(w),files={'work/bridge.py':file_digest(path)},
        entrypoints={'execute':'work/bridge.py'},
        capabilities=[dict(id='conversion',prerequisites=[],limitations=['Synthetic arithmetic, not physics'])],
        source_refs=[dict(path='source/repository/solver_fixture.py',sha256=file_digest(src),start=1,end=2)],
        validation_plan=[dict(id='scaling',capability_ids=['conversion'],question='Does conversion multiply by seven?',
            positive_expectation='2 produces 14',negative_expectation='An identity mapping fails the known-value comparison')],
        limitations=['Independent adapter validation and full-flow admission not performed'])


def test_bootstrap_needs_no_port_and_keeps_distinct_authority(tmp_path):
    w=workspace(tmp_path)
    assert w.authority['native'] is None
    cfg=w.authority['repository_environment']
    assert cfg['permission']=='ENVIRONMENT_EXPERIMENT_ONLY'
    assert not cfg['adapter_registered']
    result,row=invoke(w,'env',op='repository_environment')
    assert result['success'] and not row['scene_accepted'] and not row['observation_authority']
    assert (w.root/'source/adaptation/README.md').is_file()
    result,row=invoke(w,'native-denied',op='native_exec',argv=['python3','driver.py'],assets=['work/a.obj'])
    assert not result['success'] and 'no authorized native runtime' in row['error']


def test_environment_dependency_change_is_not_accepted(tmp_path):
    spec=environment(tmp_path);cfg=register(spec)
    (Path(spec['repository'])/'solver_fixture.py').write_text('changed\n')
    with pytest.raises(ValueError,match='hash changed'):verify(cfg)


def test_environment_and_registered_port_cannot_be_implicitly_mixed(tmp_path):
    spec=environment(tmp_path)
    with pytest.raises(ValueError,match='distinct workspaces'):
        create(tmp_path/'bad','test',native={},repository_environment=spec)
    assert not (tmp_path/'bad').exists()


def test_sandbox_mounts_files_not_whole_repository_or_framework(tmp_path):
    w=workspace(tmp_path)
    cfg=w.authority['repository_environment']
    cmd=command(w,dict(argv=['python3','driver.py'],seconds=20))
    ro=[cmd[i+1:i+3] for i,x in enumerate(cmd) if x=='--ro-bind']
    assert [cfg['repository'],cfg['repository']] not in ro
    assert [str(w.owner),str(w.owner)] not in ro
    assert [str(Path(__file__).resolve().parents[1])]*2 not in ro
    assert str(w.work) in cmd and '/runtime/repository_bootstrap.py' in cmd
    assert 'runtime=native' not in str(cmd)


def test_framework_code_cannot_be_granted_as_cold_runtime_dependency(tmp_path):
    spec=environment(tmp_path)
    framework=Path(__file__).resolve().parents[1]/'clothbenchagent/agent_run.py'
    spec['files'][str(framework)]=file_digest(framework)
    with pytest.raises(ValueError,match='framework/history'):
        register(spec)


def test_unknown_or_unpinned_preload_rejected(tmp_path):
    spec=environment(tmp_path)
    spec['preloads']=[dict(module='missing',path='/tmp/no-module.py')]
    with pytest.raises(ValueError,match='not a pinned'):register(spec)


def test_intake_freezes_code_without_importing_it_or_promoting(tmp_path):
    w=workspace(tmp_path);value=bundle(w)
    result,row=invoke(w,'submit',op='adapter_submit',document=value)
    assert result['success'] and row['state']=='DRAFT'
    assert not row['trial_admitted'] and row['validation_status']=='NOT_RUN'
    assert row['capability_states']=={'conversion':'DRAFT'}
    retained=w.owner/'adapter_candidates'/row['bundle_digest']/'files/work/bridge.py'
    assert retained.read_bytes()==(w.work/'bridge.py').read_bytes()
    assert submit(w,value)['bundle_digest']==row['bundle_digest']
    (w.work/'bridge.py').write_text('print("changed candidate")\n')
    assert 'must never be imported' in retained.read_text()
    with pytest.raises(ValueError,match='changed before submission'):submit(w,value)
    value['files']['work/bridge.py']=file_digest(w.work/'bridge.py')
    with pytest.raises(ValueError,match='version is immutable'):submit(w,value)
    value['version']='1.0.1';second=submit(w,value)
    assert second['bundle_digest']!=row['bundle_digest']
    assert len(status(w)['candidates'])==2


def test_model_completion_does_not_mean_adapter_or_fullflow_completion(tmp_path):
    w=workspace(tmp_path)
    completed=dict(status='AGENT_TASK_COMPLETE')
    assert stage_result(w,completed)['status']=='NO_ADAPTER_SUBMITTED'
    submit(w,bundle(w))
    row=stage_result(w,completed)
    assert row['status']=='DRAFT_RETAINED_NOT_VALIDATED'
    assert row['independent_validation']=='NATIVE_VALIDATION_NOT_CONNECTED'
    assert not row['adapter_registered'] and not row['scene_accepted']
    assert stage_result(w,dict(status='AGENT_TASK_INCOMPLETE'))['status']=='AGENT_STAGE_INCOMPLETE'


def test_integration_cli_requires_explicit_budget_before_creating_workspace(tmp_path,monkeypatch):
    from tools.run_agent_workspace import main
    monkeypatch.setattr(sys,'argv',['run_agent_workspace.py','--output',str(tmp_path/'not-created'),
        '--request','unused.txt','--cipc-upstream-environment','--prepare-only'])
    with pytest.raises(SystemExit) as exc:main()
    assert exc.value.code==2
    assert not (tmp_path/'not-created').exists()


@pytest.mark.parametrize('field,value',[('state','REGISTERED'),('author','internal_agent'),('passed',True)])
def test_candidate_cannot_assert_authority_metadata(tmp_path,field,value):
    w=workspace(tmp_path);row=bundle(w);row[field]=value
    with pytest.raises(ValueError) as exc:submit(w,row)
    assert exc.value.tool_help['code']=='INVALID_PROPOSAL_STRUCTURE'
    assert field in exc.value.tool_help['errors'][0]['unexpected']
    assert not (w.owner/'adapter_candidates').exists()


def test_source_and_capability_coverage_are_required_not_proof(tmp_path):
    w=workspace(tmp_path);row=bundle(w)
    row['validation_plan'][0]['capability_ids']=[]
    with pytest.raises(ValueError) as exc:submit(w,row)
    assert exc.value.tool_help['field']=='document.validation_plan[0].capability_ids'
    row=bundle(w);row['validation_plan'][0]['capability_ids']=['invented_capability']
    with pytest.raises(ValueError,match='declared capabilities'):submit(w,row)
    row=bundle(w);row['source_refs'][0]['end']=9999
    with pytest.raises(ValueError,match='line range'):submit(w,row)
    row=bundle(w);row['environment_identity']='0'*64
    with pytest.raises(ValueError,match='another repository'):submit(w,row)


def test_tool_inventory_and_help_expose_bootstrap_and_submission(tmp_path):
    from clothbenchagent.workspace_tool_contract import FIELDS
    w=workspace(tmp_path)
    assert set(WORKSPACE_TOOL['inputSchema']['properties']['op']['enum'])==set(FIELDS)
    result,row=invoke(w,'help',op='tool_help',operation='adapter_submit')
    assert result['success'] and row['document']['schema_version']=='repository-adapter-bundle-v2'


def test_bootstrap_facts_use_environment_identity_not_null_native(tmp_path):
    from clothbenchagent.workspace_knowledge import remember, dependency_state
    from clothbenchagent.experience.repository import references
    w=workspace(tmp_path)
    assert identity(w)!=digest(None)
    dependencies,current=dependency_state(w)
    assert current and set(w.authority['repository_environment']['files'].values())<=dependencies
    src=w.root/'source/repository/solver_fixture.py'
    note=dict(topic='interfaces',claim='The fixture conversion multiplies by seven',scope='Synthetic fixture only',
        limitations='Source statement, not a validated physical capability',sources=[dict(
            path='source/repository/solver_fixture.py',sha256=file_digest(src),start=1,end=2,quote='return 7 * x')])
    remember(w,note)
    refs=references(w)
    assert len(refs['cards'])==1 and not refs['unavailable']
    assert next(iter(refs['cards'].values()))['applicability']['runtime_identity_digest']==identity(w)
    # Source references keep the existing note shape; the identity is now
    # useful even before native mapping exists.
    from clothbenchagent.workspace_briefing import prepare
    w2=create(tmp_path/'mainline','Investigate native mapping',repository_environment={k:v for k,v in w.authority['repository_environment'].items()
        if k in ('schema_version','repository_id','repository','python','python_prefix','files','module_roots','preloads','required_envelope')},mainline=True)
    brief=prepare(w2)
    assert brief['native_interface']['status']=='NOT_YET_ADAPTED'
    assert brief['repository_environment']['identity']==identity(w)


def test_cipc_policy_remains_mandatory_without_adapter(tmp_path,monkeypatch):
    from clothbenchagent import cipc_solver_policy
    spec=environment(tmp_path)
    binary=Path(spec['repository'])/'JGSL.test.so';binary.write_bytes(b'not an approved binary')
    spec['files'][str(binary)]=file_digest(binary)
    spec['preloads']=[dict(module='JGSL',path=str(binary))]
    calls=[]
    def reject(path,repository):
        calls.append((path,repository))
        raise ValueError('upstream-only policy rejects this binary')
    monkeypatch.setattr(cipc_solver_policy,'require_binary',reject)
    with pytest.raises(ValueError,match='upstream-only'):register(spec)
    assert calls==[(binary,Path(spec['repository']))]


def test_methods_are_not_repository_source_evidence(tmp_path):
    from clothbenchagent.workspace_knowledge import remember
    w=workspace(tmp_path);row=bundle(w)
    path=w.root/'source/adaptation/README.md'
    source=dict(path='source/adaptation/README.md',sha256=file_digest(path),start=1,end=1)
    row['source_refs']=[source]
    with pytest.raises(ValueError,match='repository source'):submit(w,row)
    with pytest.raises(ValueError,match='actual authorized repository'):
        remember(w,dict(topic='interfaces',claim='Not a native fact',scope='test',limitations='test',
            sources=[dict(source,quote='# Repository adaptation working methods')]))


def test_environment_note_library_reuses_facts_without_a_native_port(tmp_path):
    from clothbenchagent.workspace_knowledge import remember
    from clothbenchagent.repository_library import publish
    from clothbenchagent.experience.repository import references
    w=workspace(tmp_path)
    src=w.root/'source/repository/solver_fixture.py'
    remember(w,dict(topic='interfaces',claim='Fixture conversion multiplies by seven',scope='synthetic',limitations='not physics',
        sources=[dict(path='source/repository/solver_fixture.py',sha256=file_digest(src),start=1,end=2,quote='return 7 * x')]))
    library=tmp_path/'library'
    publish(library,workspaces=[w.root])
    env={k:v for k,v in w.authority['repository_environment'].items() if k in
        ('schema_version','repository_id','repository','python','python_prefix','files','module_roots','preloads','required_envelope')}
    second=create(tmp_path/'second','A different task, reuse repository facts only',
        sources={'repository':env['repository']},repository_environment=env,
        reference_library=library/'library.json')
    assert len(references(second)['cards'])==1
    assert second.authority['native'] is None
    assert not list(second.work.iterdir())


def test_profile_reuse_before_adaptation_requires_matching_repository_and_build(tmp_path):
    from tests.test_repository_profile import _fixture
    from clothbenchagent.contracts.repository_profile import register_repository_profile
    from clothbenchagent.contracts.scene_package import immutable_json
    from clothbenchagent.experience.repository import import_profile
    from clothbenchagent.workspace_knowledge import search
    profile,roots,source=_fixture(tmp_path)
    registry=tmp_path/'registry';register_repository_profile(profile,registry,roots)
    python=Path(sys.executable).resolve()
    files={str(python):file_digest(python),str(source):file_digest(source)}
    files.update({str(roots[a['root']]/a['path']):a['sha256'] for a in profile['artifacts'].values() if a['basis']=='build'})
    env=dict(schema_version='repository-environment-v1',repository_id='fixture_solver',
        repository=str(roots['repository']),python=str(python),python_prefix=str(python.parents[1]),
        files=files,module_roots=[str(roots['repository'])],preloads=[],required_envelope=None)
    selection=immutable_json(tmp_path/'selection.json',dict(registry_root=str(registry),
        profile_id=profile['profile_id'],profile_version=profile['profile_version'],roots={k:str(v) for k,v in roots.items()}))
    w=create(tmp_path/'workspace','Synthetic profile reuse before adaptation',repository_environment=env)
    assert import_profile(w,selection)['cards']==2
    assert len(search(w,'Fixture')['matches'])==2
    assert w.authority['native'] is None
    other=tmp_path/'different_repository';other.mkdir()
    different=create(tmp_path/'different','Same dependencies do not establish same repository',
        repository_environment=dict(env,repository=str(other)))
    with pytest.raises(ValueError,match='different granted repository'):
        import_profile(different,selection)


@pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='real isolated process opt-in')
def test_real_bootstrap_job_imports_granted_api_without_any_native_port(tmp_path):
    w=workspace(tmp_path,mainline=True)
    result,_=invoke(w,'intent',op='workflow_plan',document=dict(role='diagnostic',
        purpose='Test the known conversion through the authorized repository environment'))
    assert result['success']
    program='import solver_fixture\nfrom pathlib import Path\nprint(solver_fixture.convert(2))\nassert not Path(%r).exists()\n' % str(w.owner)
    program+='import sys\nsys.path.insert(0,"/source/adaptation")\nimport initialization_methods, seam_semantics\n'
    program+='assert "observed-seam-loading-v1" in initialization_methods.catalog()["methods"]\n'
    program+='assert seam_semantics.audit([[0,1,2]],[0],[[0,1],[0,2]],3)["inactive_endpoint_exclusion_count"] == 1\n'
    result,_=invoke(w,'code',op='write',path='work/probe.py',content=program,expected_sha256=None)
    assert result['success']
    result,row=invoke(w,'launch',op='exec',argv=['python3','probe.py'],runtime='environment',seconds=20)
    assert result['success'],row
    job=row['job'];deadline=time.monotonic()+35
    while not (w.owner/'jobs'/job/'job_result.json').exists() and time.monotonic()<deadline:
        time.sleep(.1)
    from clothbenchagent.contracts.strict_io import load
    outcome=load(w.owner/'jobs'/job/'job_result.json')
    assert outcome['status']=='COMPLETE',outcome
    assert outcome['origin']=='candidate_repository_experiment'
    assert not outcome['observation_authority'] and not outcome['scene_accepted']
    stdout=(w.owner/'jobs'/job/'process/stdout.txt').read_text()
    assert '14' in stdout


@pytest.mark.skipif(os.environ.get('CBA_RUN_UPSTREAM_ENV_TESTS')!='1',reason='verified upstream installation and real sandbox opt-in')
def test_real_pristine_cipc_import_does_not_require_full_state_or_old_port(tmp_path):
    from clothbenchagent.cipc_solver_policy import experimentation_environment
    from clothbenchagent.contracts.strict_io import load
    spec=experimentation_environment()
    w=create(tmp_path/'upstream','Owner-authored environment import test, NOT an autonomous scene.',
        repository_environment=spec,limits=dict(max_address_space_bytes=8*1024**3))
    assert w.authority['native'] is None
    code='import JGSL, Drivers\nprint("APPROVED_BINARY", JGSL.__file__)\nprint("NATIVE_CONSTRUCTOR_AVAILABLE", hasattr(Drivers,"FEMDiscreteShellBase"))\n'
    result,_=invoke(w,'write',op='write',path='work/import_probe.py',content=code,expected_sha256=None)
    assert result['success']
    result,row=invoke(w,'launch',op='exec',argv=['python3','import_probe.py'],runtime='environment',seconds=30)
    assert result['success'],row
    job=row['job'];deadline=time.monotonic()+45
    while not (w.owner/'jobs'/job/'job_result.json').exists() and time.monotonic()<deadline:time.sleep(.1)
    outcome=load(w.owner/'jobs'/job/'job_result.json')
    stderr=(w.owner/'jobs'/job/'process/stderr.txt').read_text()
    assert outcome['status']=='COMPLETE',(outcome,stderr[-2000:])
    stdout=(w.owner/'jobs'/job/'process/stdout.txt').read_text()
    assert spec['preloads'][0]['path'] in stdout
    assert 'NATIVE_CONSTRUCTOR_AVAILABLE True' in stdout
    assert not outcome['scene_accepted'] and not outcome['observation_authority']
