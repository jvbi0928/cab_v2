"""CIPC registration data for the solver-independent controlled Python runtime."""
import copy
from pathlib import Path

from .contracts.scene_package import file_digest


def configure(policy, repository, build):
    """Owner opt-in; does not touch candidate bytes, physics or legacy defaults."""
    value = copy.deepcopy(policy); files = value['dependencies']
    framework = Path(__file__).resolve().parents[1]
    # Package initializers import other contract utilities. Register the small
    # framework SOURCE/DATA tree, not the whole repository (which holds runs,
    # candidates and budgets). No pycache, credentials or experiment outputs.
    for path in sorted((framework/'clothbenchagent').rglob('*')):
        if not path.is_file() or path.suffix not in ('.py','.json'): continue
        name=path.relative_to(framework/'clothbenchagent').as_posix()
        files['runtime_'+name.replace('/','_')] = {'path':str(path),'sha256':file_digest(path),'category':'source'}
    sandbox = Path('/usr/bin/bwrap').resolve()
    files['runtime_sandbox'] = {'path':str(sandbox),'sha256':file_digest(sandbox),'category':'executable'}
    native_init = next(k for k,v in files.items() if Path(v['path']) == Path(repository)/'Python/Drivers/__init__.py')
    value['plan']['python_runtime'] = {'schema_version':'controlled-python-runtime-v1',
        'interpreter_file_id':'python','launcher_file_id':'runtime_python_runtime.py','sandbox_file_id':'runtime_sandbox',
        'python_prefix':str(Path(files['python']['path']).parents[1]),'driver_file_id':'driver',
        'module_roots':[str(framework),str(build),str(Path(repository)/'Python')],
        'entry_module':'clothbenchagent.cipc_shell_driver','entry_function':'main',
        'module_checks':[
            {'module':'clothbenchagent.cipc_shell_driver','file_id':'bridge_cipc_shell_driver.py','attributes':['main']},
            {'module':'JGSL','file_id':'jgsl','attributes':['FEM.DiscreteShell.CBA_Runtime_Snapshot','FEM.DiscreteShell.CBA_Reset_Observation']},
            {'module':'Drivers','file_id':native_init,'attributes':['FEMDiscreteShellBase']}],
        'limits':{'max_memory_bytes':8*1024**3,'max_file_bytes':1024**3,'max_cpu_seconds':2400}}
    return value
