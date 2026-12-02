"""Bounded owner geometry audit; candidate files/reports never certify states."""
from pathlib import Path

from .contracts.strict_io import load
from .contracts.scene_package import digest,file_digest,immutable_json
from .workspace_garment_checks import validate_policy

ROOT=Path(__file__).resolve().parents[1]


def run(workspace,job,policy,folder,seconds=1800,prefix_head=None):
    from .native_workspace import observations
    from .workspace_components import verify
    from .workspace_job import sandbox_command
    from .process_receipt import run_process
    validate_policy(policy)
    if type(seconds) is not int or not 1<=seconds<=7200:raise ValueError('bounded owner audit time required')
    def verify_source():
        if prefix_head is not None:
            from .short_run_runtime import waiting
            waiting(workspace,job,prefix_head)
        else:
            if workspace.running():raise ValueError('audit requires settled workspace jobs')
            for _ in observations(workspace,job):pass
    verify_source()
    config=workspace.authority.get('components')
    if not config or not config.get('garment'):raise ValueError('independent geometry environment unavailable; do not accept without audit')
    verify(config);g=config['garment'];source=workspace.owner/'jobs'/job
    spec=load(source/'spec.json')
    identity=prefix_head['identity'] if prefix_head is not None else load(source/'native/native_result.json')['identity']
    if workspace.authority['native']['port']!='cipc-sewn-shell-rpc-v1':raise ValueError('wrong native domain for garment audit')
    folder=Path(folder)
    if folder.exists() or folder!=folder.resolve() or workspace.owner not in folder.parents:raise ValueError('fresh private owner audit directory required')
    folder.mkdir(parents=True);output=folder/'output';output.mkdir();process=folder/'process';process.mkdir()
    mounts=[];mapped=[]
    for label,rows in [('assets',spec['native_assets']),('poses',spec.get('auxiliary_assets',{}))]:
        result={}
        for i,(key,row) in enumerate(sorted(rows.items())):
            if prefix_head is not None and label=='poses' and key not in policy['motion_assets']:continue
            path=Path(row['path'])
            if file_digest(path)!=row['sha256']:raise ValueError('frozen audit input changed')
            dest='/audit/inputs/'+label+str(i)+path.suffix
            mounts+=['--ro-bind',str(path),dest];result[key]=dict(row,path=dest)
        mapped.append(result)
    binding=digest(dict(assets=spec['native_assets'],poses=spec.get('auxiliary_assets',{})))
    payload=dict(identity=identity,assets=mapped[0],poses=mapped[1],policy=policy,
        input_binding_digest=binding,seconds=seconds,memory_bytes=8*1024**3)
    if prefix_head is not None:payload['prefix_head']=prefix_head
    request=immutable_json(folder/'request.json',payload)
    for root in g['python_roots']:mounts+=['--ro-bind',root,root]
    # observations() above exhausts and verifies the protocol's exact file set.
    # Mount that complete set for the same verifier in the audit namespace;
    # pinning the old two data files would drop newer provenance records.
    files=(['states.jsonl','raw_states.jsonl','checkpoint_head.json','checkpoint_journal.jsonl'] if prefix_head is not None
        else sorted(load(source/'native/stream_manifest.json')['files'])+['stream_manifest.json'])
    for name in files:
        mounts+=['--ro-bind',str(source/'native'/name),'/audit/native/'+name]
    mounts+=['--ro-bind',str(ROOT/'clothbenchagent'),'/audit/framework/clothbenchagent',
        '--ro-bind',str(ROOT/'tools'),'/audit/framework/tools',
        '--ro-bind',str(request),'/audit/request.json','--bind',str(output),'/audit/output',
        '--setenv','OMP_NUM_THREADS','1','--setenv','OPENBLAS_NUM_THREADS','1','--setenv','MKL_NUM_THREADS','1']
    argv=[g['python'],'-B','/audit/framework/tools/workspace_garment_audit_worker.py']
    command=sandbox_command(workspace,dict(argv=argv),work_readonly=True);command[1:1]=mounts
    def monitor():
        total=0
        for path in output.rglob('*'):
            if path.is_symlink() or not path.is_file():raise ValueError('invalid audit artifact')
            total+=path.stat().st_size
        if total>256*1024**2:raise ValueError('owner geometry audit output allowance exceeded')
    receipt=run_process(command,workspace.work,{'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},seconds,process,monitor=monitor)
    workspace.verify();verify(config)
    verify_source()
    if receipt['returncode']!=0 or receipt['timed_out'] or receipt.get('monitor_error'):
        result=dict(status='GARMENT_AUDIT_PROCESS_FAILED',scene_accepted=False,process=receipt)
    else:
        result=load(output/'result.json')
        if result['native_identity']!=identity or result['policy_digest']!=digest(policy) or result['input_binding_digest']!=binding:
            raise ValueError('geometry auditor result identity mismatch')
        result=dict(result,process=receipt)
    immutable_json(folder/'receipt.json',dict(result,artifacts={p.name:file_digest(p) for p in output.iterdir()}))
    return result
