"""Synthetic admission tests, not numerical/physical or autonomous evidence."""
import json
from pathlib import Path

import pytest

from clothbenchagent import cipc_solver_policy as policy
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.repository_reference import git_blob
from tests.test_scene_package_pipeline import tmp_path


def save(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value))


@pytest.fixture
def upstream(tmp_path,monkeypatch):
    """Owner-pinned fake files only; no executable is imported or run."""
    monkeypatch.setattr(policy,'OBSERVER_APPROVED',{})
    repo=tmp_path/'source';build=tmp_path/'build';ref=tmp_path/'reference'
    build.mkdir();ref.mkdir()
    source={
        'Library/EXPORTER.cpp':'// synthetic exporter\n',
        'Library/NUMERICS.h':'// synthetic numerical header\n',
        'Library/IMPL.hpp':'// synthetic hpp dependency\n',
        'Python/Drivers/__init__.py':'# synthetic driver\n'}
    for name,contents in source.items():
        path=repo/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(contents)
    binary=build/'JGSL.synthetic.so';binary.write_bytes(b'NOT a shared library; admission fixture')
    interpreter=tmp_path/'fixture_python';interpreter.write_text('not executable')
    dependency=tmp_path/'dependency';dependency.write_bytes(b'synthetic dependency')
    plan=tmp_path/'plan.json'
    save(plan,dict(commit=policy.COMMIT,upstream=policy.UPSTREAM,
        source_files={name:dict(sha256=file_digest(repo/name)) for name in source}))
    save(ref/'reference.json',dict(commit=policy.COMMIT,upstream=policy.UPSTREAM,
        tree={name:git_blob((repo/name).read_bytes()) for name in source}))
    save(build/'build_manifest.json',dict(repository=str(repo),include_overlay=None,
        python_executable=str(interpreter),dependency_hashes={str(dependency):file_digest(dependency)},
        compiler='synthetic',original_flags='synthetic unchanged flags',original_link='synthetic',
        dependency_build=str(tmp_path/'dependency_build'),link_correction='synthetic',
        source_hashes={str(repo/name):file_digest(repo/name) for name in source
            if name.startswith('Library/') and Path(name).suffix in ('.h','.cpp')}))
    save(build/'build_result.json',dict(status='BUILT',sha256=file_digest(binary),binary=str(binary),
        sources_unchanged_during_build=True,original_binary_unchanged=True))
    cfg=tmp_path/'installation.json'
    save(cfg,dict(schema_version='cipc-upstream-installation-v1',repository=str(repo),build=str(build),
        restoration_plan=str(plan),reference=str(ref),python=str(interpreter)))
    monkeypatch.setattr(policy,'INSTALLATION',cfg)
    monkeypatch.setattr(policy,'APPROVED',dict(binary=file_digest(binary),plan=file_digest(plan),
        manifest=file_digest(build/'build_manifest.json'),result=file_digest(build/'build_result.json'),
        reference=file_digest(ref/'reference.json')))
    return dict(repo=repo,build=build,binary=binary,cfg=cfg,dependency=dependency)


def test_verified_source_is_not_a_claim_of_migrated_observers(upstream):
    r=policy.require_runtime(upstream['repo'],upstream['build'])
    assert r['source_files']==4 and r['policy']=='upstream_numerics_only'
    assert r['available']==['native_driver','native_obj_exports']
    assert r['observation_port_status']=='NOT_MIGRATED' and not r['physics_certified']
    for capability in ('full_state','sewn_shell_state','invented'):
        with pytest.raises(policy.SolverPolicyError,match='OBSERVATION_PORT_PENDING'):
            policy.require_runtime(upstream['repo'],upstream['build'],capability)


@pytest.mark.parametrize('name',['Library/NUMERICS.h','Library/IMPL.hpp','Python/Drivers/__init__.py'])
def test_changed_numerics_hpp_or_driver_cannot_keep_official_label(upstream,name):
    (upstream['repo']/name).write_text('changed source')
    with pytest.raises(policy.SolverPolicyError,match='UPSTREAM_SOURCE_CHANGED'):
        policy.verify_installation()


def test_extra_core_header_is_rejected(upstream):
    (upstream['repo']/'Library/EXTRA.h').write_text('unreviewed')
    with pytest.raises(policy.SolverPolicyError,match='SOURCE_INVENTORY_CHANGED'):
        policy.verify_installation()


@pytest.mark.parametrize('name',['build_manifest.json','build_result.json'])
def test_receipts_are_pinned_not_trusted_just_because_they_say_built(upstream,name):
    (upstream['build']/name).write_text('{"status":"BUILT"}')
    with pytest.raises(policy.SolverPolicyError,match='PROVENANCE_CHANGED'):
        policy.verify_installation()


def test_changed_dependency_and_binary_rejected(upstream):
    upstream['dependency'].write_bytes(b'changed dependency')
    with pytest.raises(policy.SolverPolicyError,match='DEPENDENCY_CHANGED'):
        policy.verify_installation()
    upstream['binary'].write_bytes(b'changed binary')
    with pytest.raises(policy.SolverPolicyError,match='UNAPPROVED_BINARY'):
        policy.require_binary(upstream['binary'])


def test_missing_installation_never_falls_back_to_garment_or_local_build(tmp_path,monkeypatch):
    monkeypatch.setattr(policy,'INSTALLATION',tmp_path/'absent.json')
    with pytest.raises(policy.SolverPolicyError,match='INSTALLATION_REQUIRED'):
        policy.installation()


@pytest.mark.parametrize('sha',sorted(policy.HISTORICAL_MODIFIED))
def test_known_modified_build_is_rejected_before_installation_or_import(tmp_path,monkeypatch,sha):
    binary=tmp_path/'JGSL.fixture.so';binary.write_bytes(b'fixture')
    monkeypatch.setattr(policy,'file_digest',lambda path:sha)
    def forbidden():raise AssertionError('do not resolve/import a legacy binary')
    monkeypatch.setattr(policy,'verify_installation',forbidden)
    with pytest.raises(policy.SolverPolicyError,match='MODIFIED_BUILD_DISABLED'):
        policy.require_binary(binary)


def test_same_binary_cannot_be_paired_with_different_drivers(upstream,tmp_path):
    different=tmp_path/'other_source';different.mkdir()
    with pytest.raises(policy.SolverPolicyError,match='RUNTIME_PAIR_MISMATCH'):
        policy.require_binary(upstream['binary'],different)
    link=tmp_path/'JGSL.link.so';link.symlink_to(upstream['binary'])
    with pytest.raises(policy.SolverPolicyError,match='REDIRECTED'):
        policy.require_binary(link)


def test_controlled_runtime_cannot_smuggle_a_renamed_jgsl_module(upstream,tmp_path):
    fake=tmp_path/'renamed.so';fake.write_bytes(b'unapproved')
    profile=dict(module_checks=[dict(module='JGSL',file_id='solver',attributes=[])])
    with pytest.raises(policy.SolverPolicyError,match='UNAPPROVED_BINARY'):
        policy.check_runtime_files(profile,{'solver':dict(path=str(fake))})
    profile['module_checks'][0]['attributes']=['FEM.DiscreteShell.CBA_Runtime_Snapshot']
    with pytest.raises(policy.SolverPolicyError,match='OBSERVATION_PORT_PENDING'):
        policy.check_runtime_files(profile,{'solver':dict(path=str(upstream['binary']))})
    assert policy.check_runtime_files(dict(module_checks=[]),{'other':dict(path='/unused/other.so')})==[]


def test_workspace_blocks_before_publishing_an_output_or_starting_a_model(upstream,tmp_path):
    from tools.run_workspace_scene import main
    output=tmp_path/'never_created'
    with pytest.raises(policy.SolverPolicyError,match='OBSERVATION_PORT_PENDING'):
        main(['--output',str(output),'--text',str(tmp_path/'not_read.txt'),'--prepare-only'])
    assert not output.exists()


def test_state_registration_cannot_accept_old_port_identity(upstream):
    from clothbenchagent.native_workspace import registration
    with pytest.raises(policy.SolverPolicyError,match='OBSERVATION_PORT_PENDING'):
        registration(dict(port='cipc-fresh-shell-rpc-v1',repository=str(upstream['repo']),
            build=str(upstream['build']),python='/not/imported'))


def test_full_runtime_guard_runs_before_launch_manifest(tmp_path,monkeypatch):
    from clothbenchagent import python_runtime
    from tests.test_python_runtime import fixture
    p,f,s,c=fixture(tmp_path);out=tmp_path/'output';out.mkdir()
    def blocked(*args):raise policy.SolverPolicyError('fixture policy block')
    monkeypatch.setattr(policy,'check_runtime_files',blocked)
    with pytest.raises(policy.SolverPolicyError,match='fixture policy block'):
        python_runtime.prepare_launch(p,f,s,s['loaded']['argv'],c,out,{})
    assert not (out/'python_runtime_manifest.json').exists()


@pytest.fixture
def observed(upstream,tmp_path,monkeypatch):
    """Synthetic observer evidence tests; never a real admission registration."""
    from clothbenchagent import cipc_upstream_observer as observer
    build=tmp_path/'observer';build.mkdir();overlay=tmp_path/'overlay';overlay.mkdir()
    header=overlay/'fixture.h';header.write_text('// synthetic read-only addition\n')
    monkeypatch.setattr(observer,'overlay_contents',lambda repository:{'fixture.h':header.read_text()})
    binary=build/'JGSL.synthetic.so';binary.write_bytes(b'synthetic observer, not executable')
    base=json.loads((upstream['build']/'build_manifest.json').read_text())
    manifest=dict(base,include_overlay=str(overlay),source_hashes=dict(base['source_hashes'],**{str(header):file_digest(header)}))
    save(build/'build_manifest.json',manifest)
    save(build/'build_result.json',dict(status='BUILT',sha256=file_digest(binary),binary=str(binary),
        sources_unchanged_during_build=True,original_binary_unchanged=True))
    report=tmp_path/'parity.json'
    save(report,dict(status='PASSED',shell_parity_verified=True,fixed_volume_parity_verified=True,
        baseline_sha256=policy.APPROVED['binary'],observer_sha256=file_digest(binary),
        cases={k:dict(parity_verified=True,observer_enabled_disabled_bytes_identical=True,native_contact_steps=2 if k=='contact' else 0,
            parameters=dict(collision=k!='free'),comparison=dict(positions_within_native_print_unit=True,
                per_step_counters_identical=True)) for k in ('pinned','free','contact')}))
    cfg=tmp_path/'observer_installation.json'
    save(cfg,dict(schema_version='cipc-upstream-observer-installation-v1',build=str(build),parity_report=str(report)))
    monkeypatch.setattr(policy,'OBSERVER_INSTALLATION',cfg)
    monkeypatch.setattr(policy,'OBSERVER_APPROVED',dict(binary=file_digest(binary),
        manifest=file_digest(build/'build_manifest.json'),result=file_digest(build/'build_result.json'),parity=file_digest(report)))
    return dict(build=build,binary=binary,header=header,report=report)


def test_observer_does_not_claim_pristine_bytes_or_sewn_capability(upstream,observed):
    r=policy.require_runtime(upstream['repo'],observed['build'],'full_state')
    assert r['binary_sha256']!=r['numerical_base_binary_sha256']
    assert r['port_identity']['fixed_volume_input_witness']
    assert policy.runtime_installation()['build']==str(observed['build'])
    with pytest.raises(policy.SolverPolicyError,match='OBSERVATION_PORT_PENDING'):
        policy.require_runtime(upstream['repo'],observed['build'],'sewn_shell_state')
    p=dict(module_checks=[dict(module='JGSL',file_id='solver',attributes=['FEM.DiscreteShell.CBA_Input_Trace'])])
    assert policy.check_runtime_files(p,dict(solver=dict(path=str(observed['binary']))))


def test_observer_cannot_self_certify_changed_report_or_add_hidden_header(upstream,observed):
    observed['report'].write_text('{"status":"PASSED"}')
    with pytest.raises(policy.SolverPolicyError,match='PROVENANCE_CHANGED'):
        policy.verify_observer()


def test_observer_requires_actual_contact_coverage_even_in_pinned_report(upstream,observed,monkeypatch):
    row=json.loads(observed['report'].read_text());row['cases']['contact']['native_contact_steps']=0
    save(observed['report'],row)
    monkeypatch.setitem(policy.OBSERVER_APPROVED,'parity',file_digest(observed['report']))
    with pytest.raises(policy.SolverPolicyError,match='PARITY_EVIDENCE_INVALID'):
        policy.verify_observer()


def test_observer_extra_compiled_header_rejected(upstream,observed):
    observed['header'].with_name('extra.h').write_text('// unreviewed')
    with pytest.raises(policy.SolverPolicyError,match='OVERLAY_INVENTORY_CHANGED'):
        policy.verify_observer()


def test_partial_admission_keeps_fixed_volumes_blocked(upstream,observed,monkeypatch):
    row=json.loads(observed['report'].read_text())
    row.update(status='PARTIAL_SHELL_ONLY',fixed_volume_parity_verified=False)
    row['cases']['contact'].update(parity_verified=False,comparison=None,comparison_error='fixture mismatch')
    save(observed['report'],row);monkeypatch.setitem(policy.OBSERVER_APPROVED,'parity',file_digest(observed['report']))
    result=policy.require_runtime(upstream['repo'],observed['build'],'full_state')
    assert not result['port_identity']['fixed_volume_input_witness']
    assert result['fixed_volume_gap']=='fixture mismatch'
    with pytest.raises(policy.SolverPolicyError,match='OBSERVATION_PORT_PENDING'):
        policy.require_runtime(upstream['repo'],observed['build'],'fixed_volume_state')
