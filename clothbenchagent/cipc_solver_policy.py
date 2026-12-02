"""Owner decision: upstream numerical code only for NEW C-IPC execution.

This is an installation/admission policy, not a claim that the old observation
ports work with upstream. Offline historical readers keep their old identities.
There is no CLI/environment escape hatch or implicit fallback to a local build.
The concrete audited build is pinned until a separately reviewed registration
is added; this module does not label arbitrary locally compiled binaries official.
"""
from pathlib import Path

from .contracts.scene_package import file_digest
from .contracts.strict_io import load
from .repository_reference import git_blob

ROOT = Path(__file__).resolve().parents[1]
INSTALLATION = ROOT/'config/local/cipc_upstream_runtime.json'
OBSERVER_INSTALLATION = ROOT/'config/local/cipc_upstream_observer.json'
# Populated only after a separately reviewed additive patch and parity report.
# No caller can self-certify a build by writing a local pointer/"passed" flag.
OBSERVER_APPROVED = dict(
    binary='3baeaac3b78d59630c99a4d21211bf3ae375db84a76d153945fc344a84d49c73',
    manifest='5f4b1e6514044dafb82f3fa3a02d057215f6f175c02f296c9f11840ba90c6cae',
    result='a856946230d4381437ec5338dd044db6e0924f03cb16a39734f5a9c939698a88',
    parity='a34aa1927378f3b659774b494e00899b62c28df4001a7d0fa98465d75c41634b')
UPSTREAM = 'https://github.com/ipc-sim/Codim-IPC'
COMMIT = '9c6cbe3a5bef09a967ca8d420056adfafdf1fc9a'
APPROVED = dict(
    binary='2ee2e81a9cf2b5530c8342fb82c2f478771d7e79135cf2d9660978dee76d8755',
    plan='02ea9fa9da8aeacf22e50bbf09042d6af4eeff8231f2355a486c9de644f40f91',
    manifest='b217d6816a5c373a16ea04a0c17bfe8ac3a9d43f083d2ff74dd44278287c0acc',
    result='04384c5984298e2f52f84d2954052c427cafbdf7524f15c7e05a549967d9ef98',
    reference='b5b7882aafbaa89bd8922dc962bc62b7a7912651f93168d384e298dc4c7f12d3')
HISTORICAL_MODIFIED = {
    '29532f60dbf336525334d6403db86cc3f0da4426ae45778219751a4c91610211',
    'fd07a36dabfd76b9b5cba3137e24f7e7c4e4d5ac1d87b55556c7d316461e95f0',
    '7924b2d7b37729c7bf4c660c2ffa95aa21678f64c7d7263d14da7df69f4fc786',
    'bc25e52df8adfe32514739661219622de1c8df2a8a00fd1ec9474cacf78a54cd'}
AVAILABLE = ('native_driver', 'native_obj_exports')


class SolverPolicyError(ValueError):
    """A pre-execution policy failure, not a scene or solver failure."""


def _path(value, directory=False):
    p = Path(value).absolute()
    if (p != p.resolve() or any(x.is_symlink() for x in (p,)+tuple(p.parents))
            or not (p.is_dir() if directory else p.is_file())):
        raise SolverPolicyError('CIPC_OFFICIAL_INSTALLATION_MISSING_OR_REDIRECTED: '+str(p))
    return p


def installation():
    """Resolve an owner pointer, never a garment config or an old-build fallback."""
    if not INSTALLATION.is_file():
        raise SolverPolicyError('CIPC_OFFICIAL_INSTALLATION_REQUIRED: configure '+str(INSTALLATION))
    cfg = load(_path(INSTALLATION))
    keys = {'schema_version','repository','build','restoration_plan','python','reference'}
    if set(cfg) != keys or cfg['schema_version'] != 'cipc-upstream-installation-v1':
        raise SolverPolicyError('CIPC_OFFICIAL_INSTALLATION_INVALID')
    for k in keys-{'schema_version'}:
        # Conda's python launcher is a normal symlink; freeze its real target.
        value = Path(cfg[k]).resolve() if k == 'python' else cfg[k]
        cfg[k] = str(_path(value, directory=k in ('repository','build','reference')))
    return cfg


def _pinned(path, label):
    p = _path(path)
    if file_digest(p) != APPROVED[label]:
        raise SolverPolicyError('CIPC_UPSTREAM_PROVENANCE_CHANGED: '+label)
    return load(p)


def verify_installation():
    """Verify real bytes, including headers omitted by the historical builder.

    Pinned build/restore receipts bind this binary to the reviewed source tree.
    This does not certify material parameters, trajectories or observation ports.
    """
    cfg = installation()
    repo, build = Path(cfg['repository']), Path(cfg['build'])
    plan = _pinned(cfg['restoration_plan'], 'plan')
    manifest = _pinned(build/'build_manifest.json', 'manifest')
    result = _pinned(build/'build_result.json', 'result')
    reference = _pinned(Path(cfg['reference'])/'reference.json', 'reference')
    if any(v.get('commit') != COMMIT or v.get('upstream') != UPSTREAM for v in (plan, reference)):
        raise SolverPolicyError('CIPC_UPSTREAM_REVISION_MISMATCH')
    binaries = list(build.glob('JGSL*.so'))
    if len(binaries) != 1 or file_digest(_path(binaries[0])) != APPROVED['binary']:
        raise SolverPolicyError('CIPC_UPSTREAM_BINARY_CHANGED')
    if (result.get('status') != 'BUILT' or result.get('sha256') != APPROVED['binary']
            or not result.get('sources_unchanged_during_build') or not result.get('original_binary_unchanged')
            or Path(result['binary']) != binaries[0] or Path(manifest['repository']) != repo
            or manifest.get('include_overlay') or str(Path(manifest['python_executable']).resolve()) != cfg['python']):
        raise SolverPolicyError('CIPC_UPSTREAM_BUILD_BINDING_INVALID')
    expected = {name: sha for name, sha in reference['tree'].items()
        if name.startswith(('Library/', 'Python/Drivers/'))
        and Path(name).suffix in ('.h','.hpp','.cpp','.py')}
    current = {p.relative_to(repo).as_posix() for scope in ('Library','Python/Drivers')
        for p in (repo/scope).rglob('*') if p.is_file() and p.suffix in ('.h','.hpp','.cpp','.py')}
    if current != set(expected) or set(plan['source_files']) != set(expected):
        raise SolverPolicyError('CIPC_UPSTREAM_SOURCE_INVENTORY_CHANGED')
    for name, sha in expected.items():
        path = _path(repo/name)
        if git_blob(path.read_bytes()) != sha or file_digest(path) != plan['source_files'][name]['sha256']:
            raise SolverPolicyError('CIPC_UPSTREAM_SOURCE_CHANGED: '+name)
    compiled = {str(repo/name): plan['source_files'][name]['sha256'] for name in expected
        if name.startswith('Library/') and Path(name).suffix in ('.h','.cpp')}
    if manifest['source_hashes'] != compiled:
        raise SolverPolicyError('CIPC_UPSTREAM_COMPILED_SOURCE_BINDING_INVALID')
    for name, sha in manifest['dependency_hashes'].items():
        # System/conda libraries may use versioned SONAME symlinks; validate
        # the resolved bytes against the exact pinned build dependency hash.
        if file_digest(_path(Path(name).resolve())) != sha:
            raise SolverPolicyError('CIPC_UPSTREAM_BUILD_DEPENDENCY_CHANGED: '+name)
    return dict(policy='upstream_numerics_only',upstream=UPSTREAM,commit=COMMIT,
        repository=str(repo),build=str(build),python=cfg['python'],binary=str(binaries[0]),
        binary_sha256=APPROVED['binary'],source_files=len(expected),available=list(AVAILABLE),
        observation_port_status='NOT_MIGRATED',physics_certified=False,
        environment_scope='verified upstream core and drivers; local compiler and dependencies')


def verify_observer():
    """Validate the admitted read-only build without relabelling pristine upstream.

    Pins bind a reviewed report, not a universal numerical-equivalence theorem.
    Reconstructing the overlay rejects even an extra unreviewed header. The
    original full core/driver inventory remains verified on every admission.
    """
    from .cipc_upstream_observer import overlay_contents, PORT_ID
    from .contracts.scene_package import digest
    if not OBSERVER_APPROVED or not OBSERVER_INSTALLATION.is_file():
        raise SolverPolicyError('CIPC_OFFICIAL_OBSERVATION_PORT_PENDING: read-only build is not admitted')
    base=verify_installation()
    cfg=load(_path(OBSERVER_INSTALLATION))
    if set(cfg)!={'schema_version','build','parity_report'} or cfg['schema_version']!='cipc-upstream-observer-installation-v1':
        raise SolverPolicyError('CIPC_OBSERVER_INSTALLATION_INVALID')
    build=_path(cfg['build'],True);report_path=_path(cfg['parity_report'])
    def pinned(path,key):
        path=_path(path)
        if file_digest(path)!=OBSERVER_APPROVED[key]:
            raise SolverPolicyError('CIPC_OBSERVER_PROVENANCE_CHANGED: '+key)
        return load(path)
    manifest=pinned(build/'build_manifest.json','manifest')
    result=pinned(build/'build_result.json','result')
    report=pinned(report_path,'parity')
    binaries=list(build.glob('JGSL*.so'))
    if len(binaries)!=1 or file_digest(_path(binaries[0]))!=OBSERVER_APPROVED['binary']:
        raise SolverPolicyError('CIPC_OBSERVER_BINARY_CHANGED')
    if (result.get('status')!='BUILT' or result.get('sha256')!=OBSERVER_APPROVED['binary']
            or not result.get('sources_unchanged_during_build') or not result.get('original_binary_unchanged')
            or Path(result['binary'])!=binaries[0] or manifest['repository']!=base['repository']
            or str(Path(manifest['python_executable']).resolve())!=base['python']):
        raise SolverPolicyError('CIPC_OBSERVER_BUILD_BINDING_INVALID')
    pristine=load(Path(base['build'])/'build_manifest.json')
    for key in ('compiler','original_flags','original_link','dependency_build','dependency_hashes','link_correction'):
        if manifest[key]!=pristine[key]:raise SolverPolicyError('CIPC_OBSERVER_BUILD_ENVIRONMENT_CHANGED: '+key)
    overlay=_path(manifest['include_overlay'],True)
    expected=overlay_contents(base['repository'])
    actual={p.relative_to(overlay).as_posix() for p in overlay.rglob('*') if p.is_file()}
    if actual!=set(expected):raise SolverPolicyError('CIPC_OBSERVER_OVERLAY_INVENTORY_CHANGED')
    overlay_hashes={}
    for name,content in expected.items():
        path=_path(overlay/name)
        if path.read_text()!=content:raise SolverPolicyError('CIPC_OBSERVER_NON_ADDITIVE_OR_UNREVIEWED_PATCH: '+name)
        overlay_hashes[name]=file_digest(path)
    compiled=dict(pristine['source_hashes'],**{str(overlay/k):v for k,v in overlay_hashes.items()})
    if manifest['source_hashes']!=compiled:raise SolverPolicyError('CIPC_OBSERVER_COMPILED_SOURCE_BINDING_INVALID')
    if (report.get('status') not in ('PASSED','PARTIAL_SHELL_ONLY') or report.get('baseline_sha256')!=base['binary_sha256']
            or report.get('observer_sha256')!=OBSERVER_APPROVED['binary']
            or set(report.get('cases',{}))!={'pinned','free','contact'}
            or report.get('shell_parity_verified') is not True
            or any(report['cases'][k].get('parity_verified') is not True
                or report['cases'][k].get('observer_enabled_disabled_bytes_identical') is not True
                or (report['cases'][k].get('comparison') or {}).get('positions_within_native_print_unit') is not True
                or (report['cases'][k].get('comparison') or {}).get('per_step_counters_identical') is not True
                for k in ('pinned','free'))
            or report['cases']['pinned']['parameters'].get('collision') is not True):
        raise SolverPolicyError('CIPC_OBSERVER_PARITY_EVIDENCE_INVALID')
    fixed=report.get('fixed_volume_parity_verified') is True
    contact=report['cases']['contact']
    if fixed and (contact.get('parity_verified') is not True or contact.get('native_contact_steps',0)<=0
            or contact['parameters'].get('collision') is not True
            or contact.get('observer_enabled_disabled_bytes_identical') is not True
            or (contact.get('comparison') or {}).get('positions_within_native_print_unit') is not True
            or (contact.get('comparison') or {}).get('per_step_counters_identical') is not True):
        raise SolverPolicyError('CIPC_OBSERVER_PARITY_EVIDENCE_INVALID: fixed-volume claim lacks actual coverage')
    base.update(build=str(build),binary=str(binaries[0]),binary_sha256=OBSERVER_APPROVED['binary'],
        available=list(AVAILABLE)+['full_state']+(['fixed_volume_state'] if fixed else []),
        observation_port_status='READ_ONLY_SHELL_AND_FIXED_VOLUME_MIGRATED' if fixed else 'READ_ONLY_SHELL_MIGRATED_FIXED_VOLUME_BLOCKED',
        numerical_base_binary_sha256=APPROVED['binary'],observation_parity_report=str(report_path),
        observation_parity_sha256=OBSERVER_APPROVED['parity'],
        observation_scope='read-only state/entry/completion; no garment/seam or dynamic-volume input witness',
        fixed_volume_admitted=fixed,fixed_volume_gap=None if fixed else contact.get('comparison_error','not validated'),
        port_identity=dict(port_id=PORT_ID,binary_sha256=OBSERVER_APPROVED['binary'],
            source_hashes={Path(k).relative_to(base['repository']).as_posix():v for k,v in pristine['source_hashes'].items()},
            library_digest=digest(pristine['source_hashes']),overlay_hashes=overlay_hashes,
            fixed_volume_input_witness=fixed,upstream_commit=COMMIT,
            parity_report_sha256=OBSERVER_APPROVED['parity'],
            scope='upstream numerical core; additive shell readback'+('; fixed volumes admitted' if fixed else '; fixed volumes NOT admitted')+'; no sewn-shell certification'))
    return base


def runtime_installation(capability='full_state'):
    """Select a capability-appropriate verified build, never an old local fallback."""
    cfg=installation()
    if capability not in AVAILABLE:
        verified=verify_observer()
        if capability not in verified['available']:
            raise SolverPolicyError('CIPC_OFFICIAL_OBSERVATION_PORT_PENDING: '+capability)
        cfg['build']=verified['build']
    return cfg


def require_binary(binary, repository=None):
    """Enforce before importing JGSL or starting a native child."""
    binary = _path(binary)
    sha = file_digest(binary)
    if sha in HISTORICAL_MODIFIED:
        raise SolverPolicyError('CIPC_MODIFIED_BUILD_DISABLED: historical local numerical changes; '
            'new experiments require verified upstream code. No fallback is allowed.')
    if OBSERVER_APPROVED and sha==OBSERVER_APPROVED['binary']:
        result=verify_observer()
    elif sha == APPROVED['binary']:
        result=verify_installation()
    else:
        raise SolverPolicyError('CIPC_UNAPPROVED_BINARY: no verified upstream build registration')
    if binary != Path(result['binary']) or (repository is not None and _path(repository,True) != Path(result['repository'])):
        raise SolverPolicyError('CIPC_UPSTREAM_RUNTIME_PAIR_MISMATCH: use the verified upstream source/build pair')
    return result


def require_runtime(repository, build, capability='native_driver'):
    binaries = list(Path(build).glob('JGSL*.so'))
    if len(binaries) != 1:
        raise SolverPolicyError('CIPC_EXPLICIT_SINGLE_BINARY_REQUIRED')
    result = require_binary(binaries[0], repository)
    if capability not in result['available']:
        raise SolverPolicyError('CIPC_OFFICIAL_OBSERVATION_PORT_PENDING: upstream numerical code is ready, '
            'but '+capability+' is not migrated; do not disable checks or substitute a modified solver.')
    return result


def experimentation_environment(capability='native_driver', required_envelope=None):
    """Grant the verified installation, not a prewritten C-IPC adapter.

    This is installer/policy information only: no parameter preset, target
    driver, RPC port, observer reader or capability certification is supplied.
    The generic environment executor also supports other explicit grants.
    """
    from .runtime_libraries import inventory
    from .contracts.strict_io import load
    cfg=runtime_installation(capability)
    verified=require_runtime(cfg['repository'],cfg['build'],capability)
    repository=Path(cfg['repository']);build=Path(cfg['build'])
    python=Path(cfg['python']).resolve()
    files={str(p):file_digest(p) for p in sorted((repository/'Python/Drivers').glob('*.py'))}
    for p in (python,Path(verified['binary']),build/'build_manifest.json',build/'build_result.json'):
        files[str(p)]=file_digest(p)
    files.update(inventory(load(build/'build_manifest.json')['dependency_hashes'])['files'])
    return dict(schema_version='repository-environment-v1',repository_id='cipc_upstream',
        repository=str(repository),python=str(python),python_prefix=str(python.parents[1]),
        files=files,module_roots=[str(build),str(repository/'Python')],
        preloads=[dict(module='JGSL',path=verified['binary'])],required_envelope=required_envelope)


def check_runtime_files(profile, files):
    """Guard controlled-runtime JGSL dependencies; unrelated solvers unaffected."""
    paths = {Path(row['path']) for row in files.values()
        if Path(row['path']).name.startswith('JGSL') and Path(row['path']).suffix == '.so'}
    for row in profile.get('module_checks',[]):
        if row['module'] == 'JGSL':
            paths.add(Path(files[row['file_id']]['path']))
    result = [require_binary(p) for p in sorted(paths)]
    if any('full_state' not in r['available'] for r in result) and any(row['module'] == 'JGSL' and any('CBA_' in a for a in row.get('attributes',[]))
                      for row in profile.get('module_checks',[])):
        raise SolverPolicyError('CIPC_OFFICIAL_OBSERVATION_PORT_PENDING: requested CBA bindings '
            'are not registered on the upstream build; no legacy substitution')
    return result
