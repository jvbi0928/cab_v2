"""Stdlib-only, isolated child launcher for an explicitly granted environment."""
import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import site
import sys


def main():
    config = json.loads(sys.argv[1])
    args = sys.argv[2:]
    if not args:
        raise ValueError('Python script, -c program or -m module required')
    # -S avoids host .pth/sitecustomize execution and Python 3.7's user-home
    # lookup in an intentionally empty /etc. Only the granted installation's
    # package directories are added; no user site or ambient path injection.
    for path in site.getsitepackages([config['python_prefix']]):
        if Path(path).is_dir() and path not in sys.path:
            sys.path.append(path)
    sys.path[:0] = config['module_roots']
    for row in config['preloads']:
        path = Path(row['path'])
        h = hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024*1024), b''):
                h.update(block)
        if h.hexdigest() != config['files'][str(path)]:
            raise ValueError('preload dependency changed')
        spec = importlib.util.spec_from_file_location(row['module'], str(path))
        module = importlib.util.module_from_spec(spec)
        sys.modules[row['module']] = module
        spec.loader.exec_module(module)
    if args[0] == '-c':
        if len(args) < 2:
            raise ValueError('-c requires a program')
        sys.argv = ['-c'] + args[2:]
        sys.path.insert(0, str(Path.cwd()))
        exec(compile(args[1], '<candidate>', 'exec'), {'__name__': '__main__'})
    elif args[0] == '-m':
        if len(args) < 2:
            raise ValueError('-m requires a module')
        sys.argv = args[1:]
        sys.path.insert(0, str(Path.cwd()))
        runpy.run_module(args[1], run_name='__main__', alter_sys=True)
    else:
        if args[0].startswith('-'):
            raise ValueError('use a script, -c or -m; interpreter flags are owner-selected')
        sys.argv = args
        sys.path.insert(0, str(Path(args[0]).resolve().parent))
        runpy.run_path(args[0], run_name='__main__')


if __name__ == '__main__':
    main()
