"""Opt-in restoration of registered asset paths after a real input exception.

Execution failures are not physical FAILs. This narrow route cannot repair
solvers, change assets/physics, grant PASS, or infer permission from stderr.
"""
import ast
import difflib
import json
from pathlib import Path

from ..contracts.scene_package import digest, file_digest
from ..contracts.strict_io import exact_fields, load
from .skill_handoff import _pointer, _protected_path


def validate_policy(policy, files, instance):
    records = policy.get('asset_path_repairs', [])
    if not isinstance(records, list) or len(records) > 128:
        raise ValueError('bounded registered asset path repair list required')
    assets = {a['asset_id']:a for a in instance['assets']}
    approved = {}
    for row in records:
        exact_fields(row, {'file_id','pointer','asset_file_id','asset_id'})
        fid, pointer = row['file_id'], row['pointer']
        if (not isinstance(pointer,str) or (fid,pointer) in approved or
                fid not in files or files[fid]['category'] != 'config' or
                _protected_path(tuple(pointer.split('/')[1:]),policy,fid)):
            raise ValueError('unique nonphysical config path binding required')
        asset = files.get(row['asset_file_id'], {})
        frozen = assets.get(row['asset_id'], {})
        path = Path(asset.get('path',''))
        if (asset.get('category') != 'asset' or not frozen or not path.is_absolute() or
                any(p.is_symlink() for p in (path,)+tuple(path.parents)) or not path.is_file() or
                asset.get('sha256') != frozen['sha256'] or file_digest(path) != frozen['sha256']):
            raise ValueError('repair target must be an unchanged inventoried frozen asset')
        document = load(files[fid]['path'])
        parent,key = _pointer(document,pointer)
        if not isinstance(parent[key],str):
            raise ValueError('asset path field must already be a string')
        approved[(fid,pointer)] = dict(row, target_path=str(path.resolve()),current_value=parent[key])
    return approved


def diagnose(execution, policy, files, instance, repository):
    """Authorize investigation only for a verified, exact missing-input symptom."""
    approved = validate_policy(policy,files,instance)
    if (not approved or type(execution.get('returncode')) is not int or execution['returncode'] != 1 or execution.get('timed_out') is not False or
            execution.get('inputs_unchanged') is not True or execution.get('error') or
            execution.get('native_execution_diagnostics') or
            execution.get('backend_receipt',{}).get('status') == 'ERROR'):
        return None
    output = Path(execution['output_dir'])
    stderr = output/'stderr.txt'
    metadata = execution.get('artifacts',{}).get('stderr.txt')
    if (not metadata or not stderr.is_file() or stderr.is_symlink() or
            stderr.stat().st_size > 64*1024 or stderr.stat().st_size != metadata['bytes'] or
            file_digest(stderr) != metadata['sha256']):
        return None
    text = stderr.read_text(encoding='utf-8')
    lines = text.strip().splitlines()
    prefix = 'FileNotFoundError: [Errno 2] No such file or directory: '
    if not lines or not lines[-1].startswith(prefix) or 'Traceback (most recent call last):' not in text:
        return None
    try:
        missing = ast.literal_eval(lines[-1][len(prefix):])
    except (ValueError,SyntaxError):
        return None
    if not isinstance(missing,str) or not Path(missing).is_absolute() or Path(missing).exists():
        return None
    # A Python exception must be associated with an inventoried source frame,
    # not just an arbitrary string printed by a native executable.
    if not any('File "'+str(Path(f['path']))+'", line ' in text
               for f in files.values() if f['category']=='source'):
        return None
    fields = [{k:v for k,v in row.items() if k!='target_path'}
              for row in approved.values() if row['current_value']==missing]
    if not fields:
        return None
    return {'kind':'missing_registered_asset_path','execution_run_id':execution['run_id'],
        'execution_record_digest':digest(execution),'fields':fields,
        'stderr_ref':{'path':stderr.relative_to(repository).as_posix(),
                      'sha256':metadata['sha256'],'locator':'terminal FileNotFoundError'},
        'stderr_tail':text[-8192:],
        'scope':'execution input symptom, not a physical requirement FAIL; full native regression required'}


def proposal_contract():
    return {'version':'registered-asset-path-execution-repair-v1',
        'required_fields':['type','candidate_digest','check_report_digest','check_ids','cause',
            'cause_evidence','causal_argument','selection_reason','alternatives','expected_effect','recheck_ids','operations'],
        'type':'patch (or investigation)',
        'diagnosis_refs':'Copy candidate_digest and check_report_digest from feedback.',
        'check_ids':'Use []: this is an execution failure, not an observed physical FAIL.',
        'cause_evidence_fields':['path (repository-relative)','sha256','locator'],
        'cause_evidence':'Cite the supplied actual stderr_ref and an inventoried source consumer.',
        'operation_fields':['operation=json_field_replace','file_id','pointer','before','after'],
        'operation_boundary':'Only fields identified in feedback.execution_repair.fields; replacement must resolve to the same frozen inventoried asset, not another asset or new geometry.',
        'procedure_fields':'Omit procedure_id and procedure_version; this is a common execution mechanism.',
        'recheck_ids':'Use current mandatory check IDs; the owner always reruns loaded, probe and formal, regardless of this list.',
        'attempts':'All submitted/rejected/no-op patches consume the same three-attempt ledger.'}


def validate_patch(proposal, feedback, policy, files, instance, repository):
    contract = proposal_contract()
    if not isinstance(proposal,dict) or any(k not in proposal for k in contract['required_fields']):
        raise ValueError('complete execution repair proposal required')
    if (proposal['type']!='patch' or proposal['candidate_digest']!=feedback['candidate_digest'] or
            proposal['check_report_digest']!=feedback['check_report_digest'] or proposal['check_ids']!=[] or
            proposal.get('procedure_id') is not None or proposal.get('procedure_version') is not None):
        raise ValueError('execution repair must bind current evidence and cannot invent physical FAILs or Skill authority')
    if any(not isinstance(proposal[k],str) or not proposal[k].strip() for k in
           ('cause','causal_argument','selection_reason','expected_effect')) or not isinstance(proposal['alternatives'],list):
        raise ValueError('execution repair needs an explicit evidence-backed hypothesis')
    checks = {c['check_id'] for c in instance['checks'] if c['mandatory']}
    if (not isinstance(proposal['recheck_ids'],list) or not proposal['recheck_ids'] or
            not set(proposal['recheck_ids']).issubset(checks)):
        raise ValueError('current mandatory regression check IDs required')
    diagnosis = feedback['execution_repair']
    stderr = diagnosis['stderr_ref']
    allowed_refs = {str(Path(f['path']).resolve()):f for f in files.values() if f['category']=='source'}
    refs = proposal['cause_evidence']
    if not isinstance(refs,list) or not refs or len(refs)>32:
        raise ValueError('bounded cause evidence list required')
    cited_log, cited_source = False, False
    for ref in refs:
        exact_fields(ref,{'path','sha256','locator'})
        path = Path(repository)/ref['path']
        if Path(ref['path']).is_absolute() or '..' in Path(ref['path']).parts or not ref['locator']:
            raise ValueError('repository-relative exact evidence reference required')
        if any(p.is_symlink() for p in (path,)+tuple(path.parents)) or file_digest(path)!=ref['sha256']:
            raise ValueError('execution cause evidence changed')
        if ref['path']==stderr['path'] and ref['sha256']==stderr['sha256']:
            cited_log=True
        elif str(path.resolve()) in allowed_refs:
            cited_source=True
        else:
            raise ValueError('cause evidence must be current stderr or inventoried source')
    if not (cited_log and cited_source):
        raise ValueError('both actual exception and source consumer evidence required')
    approved = validate_policy(policy,files,instance)
    eligible = {(r['file_id'],r['pointer']) for r in diagnosis['fields']}
    before, documents, seen = {}, {}, set()
    if not isinstance(proposal['operations'],list) or len(proposal['operations'])>128:
        raise ValueError('bounded execution repair operations required')
    for op in proposal['operations']:
        exact_fields(op,{'operation','file_id','pointer','before','after'})
        key = (op['file_id'],op['pointer'])
        if op['operation']!='json_field_replace' or key not in eligible or key not in approved or key in seen:
            raise ValueError('operation outside diagnosed frozen asset path scope')
        seen.add(key)
        record = approved[key]
        if op['before']!=record['current_value'] or op['after']!=record['target_path']:
            raise ValueError('only restoring the same frozen asset path is authorized')
        fid,pointer = key
        if fid not in documents:
            before[fid]=Path(files[fid]['path']).read_text(encoding='utf-8')
            documents[fid]=json.loads(before[fid])
        parent,leaf=_pointer(documents[fid],pointer)
        parent[leaf]=op['after']
    changes=[]
    for fid,document in documents.items():
        after=json.dumps(document,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n'
        if document!=json.loads(before[fid]):
            changes.append({'file_id':fid,'path':files[fid]['path'],'before':before[fid],'after':after,
                'diff':''.join(difflib.unified_diff(before[fid].splitlines(True),after.splitlines(True)))})
    return {'status':'READY' if changes else 'NO_OP','changes':changes,'proposal_digest':digest(proposal),
            'cause_status':'execution_input_hypothesis_not_physical_verdict','execution_run_id':diagnosis['execution_run_id']}
