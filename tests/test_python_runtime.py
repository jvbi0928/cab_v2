"""Runtime isolation and constructor feedback fixtures, NOT cloth trials."""
import copy
import json
import os
from pathlib import Path
import subprocess

import pytest

from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent import python_runtime as runtime
from tests.test_scene_package_pipeline import tmp_path

DRIVER = 'from engine import main\n\nif __name__ == "__main__":\n    main()\n'


def fixture(tmp_path, source=None):
    repo = tmp_path/'modules'; repo.mkdir()
    candidate = tmp_path/'candidate'; candidate.mkdir()
    engine = repo/'engine.py'
    engine.write_text(source or 'import os,json\nfrom pathlib import Path\ndef main():\n'
        '    Path(os.environ["CBA_OUTPUT_DIR"],"answer.json").write_text(json.dumps({"ok":True}))\n')
    driver = candidate/'driver.py'; driver.write_text(DRIVER)
    config = candidate/'config.json'; config.write_text('{}')
    paths = {'engine':(engine,'source'),'driver':(driver,'source'),'config':(config,'config'),
        'python':(Path('/usr/bin/python3').resolve(),'executable'),
        'launcher':(Path(runtime.__file__).resolve(),'source'),'sandbox':(Path('/usr/bin/bwrap').resolve(),'executable')}
    files = {k:{'path':str(p),'category':c,'sha256':file_digest(p)} for k,(p,c) in paths.items()}
    profile = {'schema_version':runtime.SCHEMA,'interpreter_file_id':'python','launcher_file_id':'launcher',
        'sandbox_file_id':'sandbox','python_prefix':'/usr','driver_file_id':'driver','module_roots':[str(repo)],
        'entry_module':'engine','entry_function':'main','module_checks':[{'module':'engine','file_id':'engine','attributes':['main']}],
        'limits':{'max_memory_bytes':2*1024**3,'max_file_bytes':4*1024**2,'max_cpu_seconds':10}}
    stages = {s:{'argv':[files['python']['path'],str(driver),'--config',str(config)],'cwd':str(candidate),
                 'timeout_seconds':10} for s in ('loaded','probe','formal')}
    return profile,files,stages,candidate


def test_missing_bootstrap_is_valid_under_owner_runtime(tmp_path):
    p,f,s,c = fixture(tmp_path)
    assert runtime.validate_profile(p,f,s) == p
    assert runtime.validate_driver(DRIVER,p)['entry_module'] == 'engine'
    text='import sys\nsys.path.insert(0, '+repr(p['module_roots'][0])+')\n'+DRIVER
    assert runtime.validate_driver(text,p)['entry_function'] == 'main'


@pytest.mark.parametrize('text',[
    DRIVER.replace('from engine','from wrong_module'),
    DRIVER.replace('import main','import wrong_function'),
    DRIVER.replace('main()','main("--gravity", "0")'),
    'import os\n'+DRIVER,
    DRIVER+'open("fake_pass.json","w").write("PASS")\n',
    'import sys\nsys.path.insert(0, "/unregistered")\n'+DRIVER,
    DRIVER.replace('if __name__ == "__main__":','if True:'),
    DRIVER.replace('main()','main(); main()'),
])
def test_bad_imports_and_arbitrary_behavior_rejected_before_execution(tmp_path,text):
    p,f,s,c=fixture(tmp_path)
    with pytest.raises((ValueError,SyntaxError)): runtime.validate_driver(text,p)


@pytest.mark.parametrize('change',['hash','interpreter','root','launcher','unknown_key','zero_memory'])
def test_profile_cannot_choose_ambient_or_changed_runtime(tmp_path,change):
    p,f,s,c=fixture(tmp_path)
    if change=='hash':f['engine']['sha256']='0'*64
    elif change=='interpreter':s['formal']['argv'][0]='/some/other/python'
    elif change=='root':p['module_roots']=['/home']
    elif change=='launcher':p['launcher_file_id']='engine'
    elif change=='unknown_key':p['run_shell_command']='anything'
    else:p['limits']['max_memory_bytes']=0
    with pytest.raises(ValueError): runtime.validate_profile(p,f,s)


def test_launch_has_no_ambient_pythonpath_or_broad_home_mount(tmp_path):
    p,f,s,c=fixture(tmp_path); output=tmp_path/'output';output.mkdir()
    argv,env,identity=runtime.prepare_launch(p,f,s,s['loaded']['argv'],c,output,
        {'PYTHONPATH':'/bad','LD_PRELOAD':'/bad.so','CBA_OUTPUT_DIR':str(output),'CBA_STAGE':'loaded','CBA_RUN_ID':'fixture'})
    assert '--unshare-all' in argv and '-I' in argv
    assert set(env)=={'PATH','LANG'}
    assert 'PYTHONPATH' not in env and 'LD_PRELOAD' not in env
    assert '/home' not in argv and '/home/gts' not in argv
    assert identity['manifest_sha256']==file_digest(output/'python_runtime_manifest.json')
    with pytest.raises(FileExistsError):runtime.prepare_launch(p,f,s,s['loaded']['argv'],c,output,{})


def test_owner_import_preflight_does_not_require_candidate_execution(tmp_path):
    p,f,s,c=fixture(tmp_path);output=tmp_path/'output';output.mkdir()
    runtime.prepare_launch(p,f,s,s['loaded']['argv'],c,output,{},readiness_only=True)
    value=json.loads((output/'python_runtime_manifest.json').read_text())
    assert value['readiness_only'] is True
    assert value['argv']==s['loaded']['argv']


ISOLATION=pytest.mark.skipif(os.environ.get('CBA_RUN_ISOLATION_TESTS')!='1',reason='explicit namespace isolation opt-in')


def execute(tmp_path, setup=None, source=None):
    p,f,s,c=fixture(tmp_path,source)
    if setup:setup(p,f,s,c)
    output=tmp_path/'output';output.mkdir()
    env=dict(os.environ,CBA_OUTPUT_DIR=str(output),CBA_STAGE='loaded',CBA_RUN_ID='fixture')
    argv,env,_=runtime.prepare_launch(p,f,s,s['loaded']['argv'],c,output,env)
    before=Path(f['driver']['path']).read_bytes()
    completed=subprocess.run(argv,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15)
    assert Path(f['driver']['path']).read_bytes()==before
    return completed,output,p


@ISOLATION
def test_real_isolated_launch_supplies_missing_path_without_changing_driver(tmp_path):
    result,output,p=execute(tmp_path)
    assert result.returncode==0,result.stderr.decode()
    ready=runtime.verified_readiness(output,p)
    assert ready['status']=='READY' and ready['modules'][0]['module']=='engine'
    assert json.loads((output/'answer.json').read_text())=={'ok':True}


@ISOLATION
def test_real_isolated_import_failure_never_runs_delegate(tmp_path):
    result,output,p=execute(tmp_path,source='import nonexistent_runtime_dependency\ndef main():\n    raise AssertionError("must not run")\n')
    assert result.returncode==65,result.stderr.decode()
    ready=runtime.verified_readiness(output,p)
    assert ready['status']=='ERROR' and ready['error_type']=='ModuleNotFoundError'
    assert not (output/'answer.json').exists()


@ISOLATION
def test_wrong_same_name_module_is_rejected(tmp_path):
    def setup(p,f,s,c):
        shadow=tmp_path/'shadow';shadow.mkdir();path=shadow/'engine.py';path.write_text('def main(): pass\n')
        f['shadow']={'path':str(path),'category':'source','sha256':file_digest(path)}
        p['module_roots'].insert(0,str(shadow))
    result,output,p=execute(tmp_path,setup)
    assert result.returncode==65 and 'wrong module' in runtime.verified_readiness(output,p)['error']


@ISOLATION
def test_source_readonly_home_hidden_and_network_isolated(tmp_path):
    source='''import os,json,socket
from pathlib import Path
def main():
    data={"home_visible":Path("/home/gts/.codex/auth.json").exists()}
    try: Path(__file__).write_text("tamper")
    except OSError: data["source_readonly"]=True
    sock=socket.socket();sock.settimeout(.1)
    try: sock.connect(("1.1.1.1",80));data["network"]=True
    except OSError: data["network"]=False
    finally: sock.close()
    Path(os.environ["CBA_OUTPUT_DIR"],"answer.json").write_text(json.dumps(data))
'''
    result,output,p=execute(tmp_path,source=source)
    assert result.returncode==0,result.stderr.decode()
    assert json.loads((output/'answer.json').read_text())=={'home_visible':False,'source_readonly':True,'network':False}


def test_readiness_receipt_cannot_be_transplanted(tmp_path):
    output=tmp_path/'output';output.mkdir()
    runtime.write_record(output/'python_runtime_manifest.json',{'profile':{}})
    runtime.write_record(output/'python_readiness.json',{'status':'READY','manifest_sha256':'forged'})
    with pytest.raises(ValueError,match='different runtime'):runtime.verified_readiness(output,{})


def test_wrong_entry_import_returns_to_existing_construction_loop(tmp_path):
    from tests.test_scene_construction import build_fixture,construction_proposal
    from clothbenchagent.scene_construction import SceneConstruction
    base=build_fixture(tmp_path); p,f,s,c=fixture(tmp_path)
    policy=copy.deepcopy(base.policy)
    policy['plan']['python_runtime']=p
    policy['dependencies'].update({k:v for k,v in f.items() if k not in ('driver','config')})
    owner=SceneConstruction(tmp_path/'runtime_build',base.instance,base.repository,policy,'off');calls=[]
    def model(context):
        calls.append(context)
        result=construction_proposal(owner,context)
        result['files']['driver']=DRIVER.replace('from engine','from wrong_module') if len(calls)==1 else DRIVER
        # The fixture mapping is anchored to its synthetic original engine, so
        # this test stops at the second admission call instead of claiming PASS.
        if len(calls)==2:
            assert 'registered module/entrypoint' in str(context['construction_feedback'])
            raise RuntimeError('synthetic stop after verified feedback delivery')
        return result
    result=owner.run(model,run_after_build=False)
    assert len(calls)==2 and result['agent_calls']==2 and result['solver_executions']==0


@ISOLATION
@pytest.mark.parametrize('registered',[False,True])
def test_package_initializer_transitive_dependency_is_explicit(tmp_path,registered):
    def setup(p,f,s,c):
        package=Path(p['module_roots'][0])/'package';package.mkdir()
        initializer=package/'__init__.py';initializer.write_text('from .dependency import VALUE\n')
        dependency=package/'dependency.py';dependency.write_text('VALUE=42\n')
        paths={'package_init':initializer}
        if registered:paths['package_dependency']=dependency
        for name,path in paths.items():
            f[name]={'path':str(path),'category':'source','sha256':file_digest(path)}
    source='from package import VALUE\nimport os\nfrom pathlib import Path\n'
    source+='def main():\n    Path(os.environ["CBA_OUTPUT_DIR"],"answer.json").write_text(str(VALUE))\n'
    result,output,p=execute(tmp_path,setup,source)
    ready=runtime.verified_readiness(output,p)
    assert result.returncode==(0 if registered else 65),result.stderr.decode()
    assert ready['status']==('READY' if registered else 'ERROR')
    assert (output/'answer.json').exists()==registered
    if registered:assert (output/'answer.json').read_text()=='42'


@ISOLATION
def test_noncallable_registered_delegate_is_not_ready(tmp_path):
    result,output,p=execute(tmp_path,source='main=42\n')
    ready=runtime.verified_readiness(output,p)
    assert result.returncode==65 and ready['status']=='ERROR'
    assert 'not callable' in ready['error'] and not (output/'answer.json').exists()


@pytest.mark.parametrize('change',['module_missing','module_hash','driver_hash','schema','manifest_identity'])
def test_receipt_must_prove_each_declared_module_and_original_launch(tmp_path,change):
    p,f,s,c=fixture(tmp_path);output=tmp_path/'output';output.mkdir()
    _,_,identity=runtime.prepare_launch(p,f,s,s['loaded']['argv'],c,output,{})
    ready={'schema_version':'python-readiness-v1','manifest_sha256':identity['manifest_sha256'],
           'driver_sha256':f['driver']['sha256'],'status':'READY',
           'modules':[{'module':'engine','path':f['engine']['path'],'sha256':f['engine']['sha256']}]}
    if change=='module_missing':ready['modules']=[]
    elif change=='module_hash':ready['modules'][0]['sha256']='0'*64
    elif change=='driver_hash':ready['driver_sha256']='0'*64
    elif change=='schema':ready['schema_version']='unsupported'
    else:identity['manifest_sha256']='0'*64
    runtime.write_record(output/'python_readiness.json',ready)
    with pytest.raises(ValueError):runtime.verified_readiness(output,p,identity)


def test_new_cipc_shell_policy_registers_package_source_not_outputs(tmp_path):
    import inspect
    from clothbenchagent.cipc_runtime_profile import configure
    from tools.run_cipc_gallery_pilot import construction_policy
    repository=tmp_path/'native';build=tmp_path/'build'
    policy={'dependencies':{'python':{'path':'/specific/env/bin/python3'},
                           'native_init':{'path':str(repository/'Python/Drivers/__init__.py')}},
            'plan':{'stages':{'formal':{'steps':60,'dt':.02}},'repair_policy':{'fields':['mode']}}}
    before=copy.deepcopy(policy);result=configure(policy,repository,build)
    assert policy==before
    assert result['plan']['stages']==policy['plan']['stages']
    assert result['plan']['repair_policy']==policy['plan']['repair_policy']
    assert inspect.signature(construction_policy).parameters['controlled_python'].default is True
    files=result['dependencies']
    assert 'runtime_contracts_build_contract.py' in files
    assert result['plan']['python_runtime']['launcher_file_id']=='runtime_python_runtime.py'
    framework=Path(runtime.__file__).resolve().parent
    registered={Path(v['path']) for k,v in files.items() if k.startswith('runtime_') and k!='runtime_sandbox'}
    expected={p for p in framework.rglob('*') if p.is_file() and p.suffix in ('.py','.json')}
    assert registered==expected
