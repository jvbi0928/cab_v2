"""Owner-authorized repository experimentation, WITHOUT a registered adapter.

This is an execution grant, not a capability or observation certificate. Only
explicit runtime files (and the selected Python installation) are exposed;
repository, framework, owner, old runs and credentials are not directory mounts.
"""
import json
from pathlib import Path
import re

from .contracts.scene_package import digest, file_digest
from .contracts.strict_io import exact_fields

SCHEMA = 'repository-environment-v1'
ROOT = Path(__file__).resolve().parents[1]
SYSTEM_ROOTS = tuple(Path(p) for p in ('/usr', '/bin', '/sbin', '/lib', '/lib64'))


def _path(value, directory=False):
    from .agent_workspace import canonical_directory
    if not isinstance(value, str):
        raise ValueError('explicit absolute environment path required')
    p = canonical_directory(value)
    if not (p.is_dir() if directory else p.is_file()):
        raise ValueError('environment dependency missing: ' + value)
    if p in (Path('/'), Path('/home'), Path('/tmp'), Path.home()):
        raise ValueError('environment root is too broad')
    if ROOT == p or ROOT in p.parents or any(s in p.parts for s in ('.codex', '.ssh', '.aws')):
        raise ValueError('framework/history/credential paths are not repository runtime inputs')
    return p


def register(spec):
    """Validate a host-selected grant. Never called with model-selected roots."""
    exact_fields(spec, {'schema_version', 'repository_id', 'repository', 'python',
        'python_prefix', 'files', 'module_roots', 'preloads', 'required_envelope'})
    if spec['schema_version'] != SCHEMA or not re.fullmatch(r'[a-z][a-z0-9_.-]{0,99}', spec['repository_id']):
        raise ValueError('versioned repository environment required')
    repository = _path(spec['repository'], True)
    python = _path(spec['python'])
    prefix = _path(spec['python_prefix'], True)
    if prefix not in python.parents:
        raise ValueError('interpreter must belong to its selected installation')
    files = spec['files']
    if not isinstance(files, dict) or not 1 <= len(files) <= 8192:
        raise ValueError('bounded explicit runtime file inventory required')
    for path, sha in files.items():
        p = _path(path)
        if not isinstance(sha, str) or not re.fullmatch('[0-9a-f]{64}', sha) or file_digest(p) != sha:
            raise ValueError('runtime dependency hash changed: ' + path)
    if str(python) not in files:
        raise ValueError('interpreter must be pinned in runtime files')
    roots = spec['module_roots']
    if not isinstance(roots, list) or len(roots) > 32 or len(set(roots)) != len(roots):
        raise ValueError('bounded unique module roots required')
    for path in roots:
        root = _path(path, True)
        if not any(root in Path(p).parents for p in files):
            raise ValueError('module root has no inventoried runtime file')
    preloads = spec['preloads']
    if not isinstance(preloads, list) or len(preloads) > 16:
        raise ValueError('bounded exact module preloads required')
    names = set()
    for row in preloads:
        exact_fields(row, {'module', 'path'})
        if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]*', row['module']) or row['module'] in names:
            raise ValueError('unique top-level preload module required')
        names.add(row['module'])
        if row['path'] not in files:
            raise ValueError('preload is not a pinned runtime file')
    # Existing official-only C-IPC policy is environmental, not an adapter.
    # Neither an absent state port nor a generic runtime grant bypasses it.
    cipc = []
    for path in files:
        p = Path(path)
        if p.name.startswith('JGSL') and p.suffix == '.so':
            from .cipc_solver_policy import require_binary
            cipc.append(require_binary(p, repository))
            if not any(r == dict(module='JGSL', path=path) for r in preloads):
                raise ValueError('C-IPC Python runtime requires its exact approved JGSL preload')
    if spec['required_envelope'] is not None:
        from .resource_envelope import require_envelope
        require_envelope(spec['required_envelope'])
    return dict(spec, identity=digest(spec), solver_policy=cipc,
        permission='ENVIRONMENT_EXPERIMENT_ONLY', adapter_registered=False,
        provenance_scope='explicit runtime files and interpreter; NOT a whole-source-tree identity',
        resource_scope='inherited verified cgroup' if spec['required_envelope'] else
            'per-process limits and workspace polling; NOT a process-tree hard memory quota')


def verify(config):
    fields = ('schema_version', 'repository_id', 'repository', 'python', 'python_prefix',
              'files', 'module_roots', 'preloads', 'required_envelope')
    if register({k: config[k] for k in fields}) != config:
        raise ValueError('frozen repository environment changed')


def identity(workspace):
    """Keep old note identities unchanged; bootstrap facts do not need a port."""
    cfg = workspace.authority.get('repository_environment')
    return cfg['identity'] if cfg else digest(workspace.authority.get('native'))


def describe(workspace):
    cfg = workspace.authority.get('repository_environment')
    if cfg is None:
        return dict(status='UNAVAILABLE', reason='No repository experimentation grant', scene_accepted=False)
    verify(cfg)
    return dict(status='ENVIRONMENT_EXPERIMENT_ONLY', identity=cfg['identity'],
        repository_id=cfg['repository_id'], python=cfg['python'], module_roots=cfg['module_roots'],
        preloads=cfg['preloads'], runtime_file_count=len(cfg['files']),
        execution='exec(runtime="environment", argv=["python3", "probe.py"], seconds=...)',
        paths='cwd=/work; /source is read-only. Runtime files are mounted at their exact original paths.',
        scope=cfg['provenance_scope'], resource_scope=cfg['resource_scope'],
        observation_authority=False, scene_accepted=False,
        next_action='Read source, write and test necessary adapter code. Submit a bundle; execution alone cannot promote it.')


def command(workspace, spec, work_root=None, work_readonly=False, extra_mounts=()):
    from .workspace_job import sandbox_command
    cfg = workspace.authority['repository_environment']
    verify(cfg)
    args = list(spec['argv'])
    python_call = args[0] in ('python', 'python3', '/usr/bin/python3', cfg['python'])
    if python_call:
        # Generic bootstrap pins preloads before candidate imports; no solver
        # method/name whitelist and no prewritten target program is involved.
        args = [cfg['python'], '-I', '-S', '-B', '/runtime/repository_bootstrap.py',
                json.dumps(dict(module_roots=cfg['module_roots'], preloads=cfg['preloads'],
                                python_prefix=cfg['python_prefix'],
                                files={r['path']: cfg['files'][r['path']] for r in cfg['preloads']}))] + args[1:]
    cmd = sandbox_command(workspace, dict(spec, argv=[]),
                          work_readonly=work_readonly, input_root=work_root)
    prefix = Path(cfg['python_prefix'])
    mounts = []
    if not any(prefix == p or p in prefix.parents for p in SYSTEM_ROOTS):
        mounts += ['--ro-bind', str(prefix), str(prefix)]
    for path in sorted(cfg['files']):
        p = Path(path)
        if prefix not in p.parents and not any(root in p.parents for root in SYSTEM_ROOTS):
            mounts += ['--ro-bind', path, path]
    for name in ('workspace_exec.py', 'repository_bootstrap.py'):
        mounts += ['--ro-bind', str(ROOT/'clothbenchagent'/name), '/runtime/'+name]
    for key, value in dict(PATH=cfg['python_prefix']+'/bin:/usr/bin:/bin', PYTHONNOUSERSITE='1',
            OMP_NUM_THREADS='1', MKL_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1').items():
        mounts += ['--setenv', key, value]
    mounts += list(extra_mounts)
    cmd[cmd.index('--'):cmd.index('--')] = mounts
    limits = dict(max_address_space_bytes=workspace.limits['max_address_space_bytes'],
                  max_file_bytes=workspace.limits['max_file_bytes'], max_cpu_seconds=spec['seconds']+10)
    return cmd + ['/usr/bin/python3', '-I', '-B', '/runtime/workspace_exec.py', json.dumps(limits)] + args


def run(workspace, folder, spec):
    from .process_receipt import run_process, read_process_receipt
    from .workspace_job import check_work_limits
    from .workspace_progress import check_cancel
    from .agent_workspace import inventory
    cmd = command(workspace, spec)
    process = folder/'process'
    process.mkdir()
    env = {'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8'}
    def monitor():
        check_cancel(workspace, folder)
        check_work_limits(workspace)
    result = run_process(cmd, workspace.work, env, spec['seconds'], process, monitor=monitor)
    read_process_receipt(process, cmd, workspace.work, digest(env))
    workspace.verify()
    verify(workspace.authority['repository_environment'])
    ok = result['returncode'] == 0 and not result['timed_out'] and not result.get('monitor_error')
    return dict(status='COMPLETE' if ok else 'PROCESS_FAILED', process=result,
        output_inventory=inventory(workspace.work, workspace.limits),
        environment_identity=identity(workspace), origin='candidate_repository_experiment',
        observation_authority=False, scene_accepted=False,
        scope='real isolated execution; candidate outputs are claims, NOT independent native evidence')
