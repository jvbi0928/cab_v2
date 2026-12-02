"""Freeze shared-library files in explicitly declared build dependency roots.

No ldd execution on arbitrary binaries, ambient LD_PRELOAD, whole /opt mount or
guessing library versions. Sibling shared objects are included for dlopen-based
CPU dispatch. This is a bounded runtime inventory, not universal ABI discovery.
"""
from pathlib import Path
import re

from .contracts.scene_package import file_digest


def inventory(dependencies,max_files=256,max_bytes=2*1024**3):
    roots=set();files={};total=0
    for name,expected in dependencies.items():
        path=Path(name)
        if not path.is_absolute() or file_digest(path)!=expected:
            raise ValueError('declared build dependency changed: '+name)
        if re.fullmatch(r'.+\.so(?:\.[A-Za-z0-9_.-]+)?',path.name):
            roots.add(path.resolve().parent)
    for root in sorted(roots):
        if root in (Path('/'),Path('/home'),Path('/tmp'),Path.home()):
            raise ValueError('shared library root is too broad')
        for name in sorted(root.iterdir()):
            if not re.fullmatch(r'.+\.so(?:\.[A-Za-z0-9_.-]+)?',name.name):continue
            path=name.resolve()
            if path.parent!=root or not path.is_file():raise ValueError('shared library escapes declared dependency root')
            if str(path) in files:continue
            with path.open('rb') as stream:
                if stream.read(4)!=b'\x7fELF':continue
            total+=path.stat().st_size
            if len(files)>=max_files or total>max_bytes:raise ValueError('shared library inventory exceeds frozen envelope')
            files[str(path)]=file_digest(path)
    return dict(files=files,roots=[str(p) for p in sorted(roots)],bytes=total,
                scope='Exact shared objects from declared dependency roots, including runtime-dispatch siblings; system libraries remain platform dependencies')
