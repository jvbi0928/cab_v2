"""Owner-selected Python runtime for small delegating scene entry scripts.

Opt-in, not arbitrary Python repair or a replacement for scene checks. The
same isolated launch performs readiness checks then runs the original script.
This file deliberately uses stdlib only so it can bootstrap without PYTHONPATH.
"""
import ast
import copy
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import resource
import runpy
import sys
import traceback

SCHEMA = 'controlled-python-runtime-v1'


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def require(ok, message):
    if not ok: raise ValueError(message)


def absolute(value, directory=False):
    p = Path(value)
    require(p.is_absolute() and p == p.resolve() and not any(q.is_symlink() for q in (p,) + tuple(p.parents)),
            'runtime path must be absolute and nonredirected')
    require(p.is_dir() if directory else p.is_file(), 'runtime dependency missing: ' + str(p))
    return p


def inside(path, root):
    return path == root or root in path.parents


def validate_driver(text, profile):
    """Only a delegate call, optionally with a legacy approved-root bootstrap.

    Import/name/call errors are construction feedback, not arbitrary code that
    must be executed to discover its intent. Physics and I/O stay in the pinned
    owner bridge. This narrow profile intentionally rejects complex drivers.
    """
    require(len(text.encode('utf-8')) <= 128 * 1024, 'bounded Python delegate required')
    tree = ast.parse(text); body = list(tree.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Str): body.pop(0)
    if body and isinstance(body[0], ast.Import):
        node = body.pop(0)
        require(len(node.names) == 1 and node.names[0].name == 'sys' and node.names[0].asname is None,
                'only optional sys bootstrap import is permitted')
        require(body and isinstance(body[0], ast.Expr), 'expected registered-root bootstrap')
        call = body.pop(0).value
        require(isinstance(call, ast.Call) and ast.dump(call.func) == ast.dump(ast.parse('sys.path.insert').body[0].value)
                and len(call.args) == 2 and not call.keywords, 'only registered-root sys.path.insert is permitted')
        require(ast.literal_eval(call.args[0]) == 0 and ast.literal_eval(call.args[1]) in profile['module_roots'],
                'bootstrap root outside runtime registration')
    require(len(body) == 2 and isinstance(body[0], ast.ImportFrom), 'driver must import the registered delegate')
    node, guard = body
    require(node.level == 0 and node.module == profile['entry_module'] and len(node.names) == 1 and
            node.names[0].name == profile['entry_function'], 'driver import differs from registered module/entrypoint')
    alias = node.names[0].asname or node.names[0].name
    expected = ast.parse('if __name__ == "__main__":\n    ' + alias + '()').body[0]
    require(ast.dump(guard) == ast.dump(expected), 'driver must delegate once without arguments or extra behavior')
    return {'profile': 'registered_python_delegate', 'entry_module': node.module,
            'entry_function': node.names[0].name, 'driver_sha256': hashlib.sha256(text.encode()).hexdigest()}


def validate_profile(profile, files, stages):
    if profile is None: return None
    required = {'schema_version','interpreter_file_id','launcher_file_id','sandbox_file_id','python_prefix',
                'driver_file_id','module_roots','module_checks','entry_module','entry_function','limits'}
    require(isinstance(profile, dict) and set(profile) == required and profile['schema_version'] == SCHEMA,
            'explicit controlled Python runtime profile required')
    def file(key, categories):
        entry = files.get(key, {})
        require(entry.get('category') in categories and entry.get('sha256'), 'pinned runtime dependency required: ' + key)
        p = absolute(entry['path'])
        require(sha(p) == entry['sha256'], 'runtime dependency changed: ' + key)
        return p
    interpreter = file(profile['interpreter_file_id'], ('executable',))
    launcher = file(profile['launcher_file_id'], ('source',))
    require(launcher == Path(__file__).resolve(), 'unregistered Python runtime launcher')
    require(file(profile['sandbox_file_id'], ('executable',)) == Path('/usr/bin/bwrap').resolve(), 'registered bubblewrap required')
    prefix = absolute(profile['python_prefix'], directory=True)
    require(prefix not in (Path('/'), Path('/home'), Path.home().resolve()) and inside(interpreter, prefix),
            'specific interpreter installation prefix required')
    roots = profile['module_roots']
    require(isinstance(roots, list) and 1 <= len(roots) <= 16 and len(set(roots)) == len(roots), 'bounded unique module roots required')
    for root in roots:
        p = absolute(root, directory=True)
        require(p not in (Path('/'), Path('/home'), Path('/tmp'), Path.home().resolve()), 'module root is too broad')
    checks = profile['module_checks']
    require(isinstance(checks, list) and 1 <= len(checks) <= 32, 'bounded import readiness checks required')
    names = set()
    for check in checks:
        require(set(check) == {'module','file_id','attributes'} and
                re.fullmatch(r'[A-Za-z_]\w*(\.[A-Za-z_]\w*)*', check['module']) and check['module'] not in names,
                'unique literal import name required')
        names.add(check['module']); path = file(check['file_id'], ('source','library'))
        require(any(inside(path, Path(root)) for root in roots), 'module outside registered search roots')
        require(isinstance(check['attributes'], list) and len(check['attributes']) <= 32 and all(
            isinstance(a, str) and re.fullmatch(r'[A-Za-z_]\w*(\.[A-Za-z_]\w*)*', a) for a in check['attributes']),
            'literal required attributes only')
    require(profile['entry_module'] in names and any(c['module'] == profile['entry_module'] and
            profile['entry_function'] in c['attributes'] for c in checks), 'delegate must have a required module/attribute check')
    limits = profile['limits']
    require(set(limits) == {'max_memory_bytes','max_file_bytes','max_cpu_seconds'} and
            all(type(v) is int and v > 0 for v in limits.values()), 'finite positive process limits required')
    driver = files.get(profile['driver_file_id'], {})
    require(driver.get('category') == 'source', 'inventoried Python delegate required')
    path = absolute(driver['path']); validate_driver(path.read_text(encoding='utf-8'), profile)
    for setting in stages.values():
        for stage in [setting] + setting.get('extensions', []):
            require(stage['argv'][:2] == [str(interpreter), str(path)], 'runtime must preserve selected interpreter and driver argv')
    return copy.deepcopy(profile)


def write_record(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, sort_keys=True, allow_nan=False); stream.write('\n')


def prepare_launch(profile, files, stages, argv, cwd, output, environment, readiness_only=False):
    validate_profile(profile, files, stages)
    # New execution policy only; offline validation of old receipts is retained.
    from .cipc_solver_policy import check_runtime_files
    solver_provenance = check_runtime_files(profile, files)
    output = absolute(output, directory=True); cwd = absolute(cwd, directory=True)
    # Paths are mounted as files, not entire repositories or asset directories.
    records = {}
    for value in files.values():
        path = absolute(value['path'])
        require(not inside(path, output) and not inside(output, path), 'runtime inputs overlap output')
        records[str(path)] = sha(path)
    manifest = {'schema_version': SCHEMA, 'profile': profile, 'files': records,
                'module_files':{c['file_id']:files[c['file_id']]['path'] for c in profile['module_checks']},
                'argv': argv, 'cwd': str(cwd), 'output': str(output)}
    if solver_provenance: manifest['solver_provenance'] = solver_provenance
    require(type(readiness_only) is bool, 'readiness-only mode must be owner boolean')
    if readiness_only: manifest['readiness_only'] = True
    record = output / 'python_runtime_manifest.json'; write_record(record, manifest)
    sandbox = files[profile['sandbox_file_id']]['path']
    command = [sandbox, '--unshare-all', '--die-with-parent', '--new-session']
    for name in ('/usr','/bin','/sbin','/lib','/lib64'):
        if Path(name).exists(): command += ['--ro-bind', name, name]
    # No home directory, credentials, user site, ambient PYTHONPATH or network.
    prefix = profile['python_prefix']
    if not any(inside(Path(prefix), Path(p)) for p in ('/usr','/bin','/lib','/lib64')):
        command += ['--ro-bind', prefix, prefix]
    # Private mounts must precede exact input mounts (test inputs may be /tmp).
    command += ['--proc','/proc','--dev','/dev','--tmpfs','/tmp']
    for path in records:
        if not inside(Path(path), Path(prefix)) and not any(inside(Path(path), Path(p)) for p in ('/usr','/bin','/sbin','/lib','/lib64')):
            command += ['--ro-bind', path, path]
    command += ['--bind',str(output),str(output),
                '--ro-bind',str(record),str(record),'--chdir',str(cwd)]
    for key, value in {'PATH':str(Path(prefix)/'bin')+':/usr/bin:/bin','LANG':'C.UTF-8',
            'OMP_NUM_THREADS':'1','MKL_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1',
            **{k:environment[k] for k in ('CBA_OUTPUT_DIR','CBA_STAGE','CBA_RUN_ID') if k in environment}}.items():
        command += ['--setenv',key,value]
    command += [argv[0],'-I','-B',files[profile['launcher_file_id']]['path'],str(record)]
    # The outer bubblewrap binary also must not inherit loader/Python injection.
    clean = {'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'}
    return command, clean, {'profile_sha256':hashlib.sha256(json.dumps(profile,sort_keys=True).encode()).hexdigest(),
                             'manifest_sha256':sha(record),'scope':'owner runtime bootstrap, not model repair'}


def verified_readiness(output, profile, identity=None):
    path = Path(output) / 'python_readiness.json'
    require(path.is_file() and not path.is_symlink(), 'missing Python readiness receipt')
    value = json.loads(path.read_text(encoding='utf-8'))
    manifest = Path(output) / 'python_runtime_manifest.json'
    require(manifest.is_file() and not manifest.is_symlink(), 'missing immutable runtime manifest')
    manifest_sha = sha(manifest); document = json.loads(manifest.read_text())
    require(value['manifest_sha256'] == manifest_sha and document['profile'] == profile and
            (identity is None or identity['manifest_sha256'] == manifest_sha),
            'readiness receipt belongs to different runtime')
    require(value.get('schema_version') == 'python-readiness-v1' and document.get('schema_version') == SCHEMA,
            'unknown readiness schema')
    require(value.get('driver_sha256') == document['files'][document['argv'][1]], 'readiness driver differs')
    require(value['status'] in ('READY','ERROR'), 'unknown readiness status')
    expected = [{'module':c['module'], 'path':document['module_files'][c['file_id']],
                 'sha256':document['files'][document['module_files'][c['file_id']]]}
                for c in profile['module_checks']]
    modules = value.get('modules')
    require(isinstance(modules,list) and modules == expected[:len(modules)] and
            (value['status'] != 'READY' or len(modules) == len(expected)),
            'readiness module evidence incomplete or changed')
    if value['status'] == 'ERROR':
        require(all(isinstance(value.get(k),str) and value[k] for k in ('error_type','error')),
                'readiness failure lacks diagnosis')
    return value


def sandbox_main():
    manifest_path = absolute(sys.argv[1]); manifest = json.loads(manifest_path.read_text())
    profile = manifest['profile']; output = Path(manifest['output']); limits = profile['limits']
    result = {'schema_version':'python-readiness-v1','manifest_sha256':sha(manifest_path),
              'status':'ERROR','modules':[], 'driver_sha256':sha(manifest['argv'][1]),
              'scope':'initialization/import readiness, not physics acceptance or model-authored repair'}
    try:
        resource.setrlimit(resource.RLIMIT_AS, (limits['max_memory_bytes'],)*2)
        resource.setrlimit(resource.RLIMIT_FSIZE, (limits['max_file_bytes'],)*2)
        resource.setrlimit(resource.RLIMIT_CPU, (limits['max_cpu_seconds'],)*2)
        resource.setrlimit(resource.RLIMIT_CORE, (0,0))
        require(Path(sys.executable).resolve() == Path(manifest['argv'][0]).resolve(), 'wrong runtime interpreter')
        for path, expected in manifest['files'].items():
            require(sha(absolute(path)) == expected, 'runtime input changed: ' + path)
        validate_driver(Path(manifest['argv'][1]).read_text(), profile)
        sys.path[:] = profile['module_roots'] + [p for p in sys.path if p and inside(Path(p), Path(profile['python_prefix']))]
        # Import from the controlled roots, then verify origins AND binary/source
        # hashes. A same-name module, including a stale installed copy, is rejected.
        for check in profile['module_checks']:
            module = importlib.import_module(check['module'])
            origin = Path(module.__file__).resolve()
            expected_file = manifest['module_files'][check['file_id']]
            # Exact file IDs are serialized below by the owner; no name guessing.
            require(expected_file is not None and str(origin) == expected_file, 'import resolved to wrong module: ' + check['module'])
            require(sha(origin) == manifest['files'][str(origin)], 'loaded module bytes changed')
            for attribute in check['attributes']:
                value = module
                for name in attribute.split('.'): value = getattr(value, name)
            if check['module'] == profile['entry_module']:
                require(callable(getattr(module,profile['entry_function'])), 'registered delegate is not callable')
            result['modules'].append({'module':check['module'],'path':str(origin),'sha256':sha(origin)})
        for module in tuple(sys.modules.values()):
            name = getattr(module,'__file__',None)
            if not name: continue
            path = Path(name).resolve()
            if any(inside(path,Path(root)) for root in profile['module_roots']):
                require(str(path) in manifest['files'] and sha(path) == manifest['files'][str(path)],
                        'unregistered transitive module: ' + str(path))
        result['status'] = 'READY'
    except Exception as exc:
        result.update(error_type=type(exc).__name__, error=str(exc))
        traceback.print_exc()
        write_record(output/'python_readiness.json',result)
        return 65
    write_record(output/'python_readiness.json',result)
    if manifest.get('readiness_only') is True:
        return 0  # Imported/checksummed modules, never invoked the candidate.
    sys.argv = manifest['argv'][1:]
    runpy.run_path(sys.argv[0],run_name='__main__')
    return 0


if __name__ == '__main__': sys.exit(sandbox_main())
