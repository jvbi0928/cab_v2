"""Evidence-linked engineering choices and experiment notes.

The owner checks provenance, bounds and user constraints, NOT the truth of the
agent's reasoning. Each submitted attempt retains its own choices. The frozen
authority declares the freeze event and any terminal-failure revision policy.
No solver/scene name selects parameter values here.
"""
import copy
import math

from .contracts.scene_package import digest,file_digest,immutable_json
from .contracts.strict_io import load,exact_fields
from .contracts.tool_feedback import ToolContractError

MATERIAL=('density','youngs_modulus','poisson_ratio','thickness','bending_multiplier','strain_limit')
NATIVE=('mu','offset','dhat2','kappa_s')
PARAMETERS=MATERIAL+NATIVE
UNITS=dict(density='kg/m^3',youngs_modulus='Pa',poisson_ratio='1',thickness='m',
    bending_multiplier='1',strain_limit='1',mu='1',offset='m',dhat2='m^2',kappa_s='native')
# Execution safety envelopes, NOT defaults or physical acceptance criteria.
# The same definitions drive introspection and validation.
PARAMETER_BOUNDS=dict(density=(0,1e5,False),youngs_modulus=(0,1e9,False),poisson_ratio=(-.9,.5,False),
    thickness=(0,.1,False),bending_multiplier=(0,1000,True),strain_limit=(1,1e5,False),
    mu=(0,1000,True),offset=(0,.1,True),dhat2=(0,.01,False))


def parameter_schema():
    fields={}
    for name,(low,high,inclusive) in PARAMETER_BOUNDS.items():
        fields[name]=dict(type='number',unit=UNITS[name])
        fields[name].update(minimum=low,maximum=high)
        if not inclusive:fields[name]['exclusiveMinimum']=True
        if name=='poisson_ratio':fields[name]['exclusiveMaximum']=True
    fields['kappa_s']=dict(type='array',minItems=2,maxItems=2,unit=UNITS['kappa_s'],
        items=dict(type='number',minimum=0,maximum=1e5))
    return dict(type='object',required=list(PARAMETERS),additionalProperties=False,properties=fields,
        scope='Shapes, units and execution bounds only; no material recommendations or numerical defaults.')


def source_reference_contract():
    from .workspace_proposal_contract import source_schema
    return source_schema()


def parameter_document_fields(contract):
    return {'parameters','sources','rationale'}|({'applicability'} if contract.get('transfer_review_required') else set())|(
        {'fixed_volume'} if contract.get('fixed_volume_required') else set())|(
        {'volume'} if contract.get('volume_required') else set())|({'clock'} if contract.get('clock_contract') else set())


def parameter_document_contract(contract):
    from .workspace_proposal_contract import parameter_schema as document_schema
    return document_schema(contract)


def parameter_error(name,code,message):
    raise ToolContractError(message,field='parameters.'+name,code=code,
        expected=parameter_schema()['properties'][name],
        next_action='Correct this field only; strain_limit is a scalar and kappa_s is a two-number array. Do not add citations or change physical intent to fix a type error.')


def bounded_text(value,label,limit=3000):
    if not isinstance(value,str) or not value.strip() or len(value)>limit:
        raise ValueError('bounded nonempty '+label+' required')
    return value


def validate_values(values,complete=True):
    if not isinstance(values,dict) or set(values)-set(PARAMETERS) or complete and set(values)!=set(PARAMETERS):
        raise ValueError('parameter fields differ from registered material/contact scope')
    for name,value in values.items():
        items=value if name=='kappa_s' else [value]
        if name=='kappa_s' and (not isinstance(value,list) or len(value)!=2):
            parameter_error(name,'INVALID_SHAPE','kappa_s needs two native coefficients')
        if any(type(v) not in (int,float) or not math.isfinite(v) for v in items):
            parameter_error(name,'INVALID_NUMERIC_TYPE','finite numeric parameters required: '+name)
        if name=='kappa_s':
            if not all(0<=v<=1e5 for v in items):parameter_error(name,'OUT_OF_BOUNDS','native barrier envelope exceeded')
        else:
            low,high,inclusive=PARAMETER_BOUNDS[name]
            if not ((value>=low if inclusive else value>low) and value<=high):parameter_error(name,'OUT_OF_BOUNDS','parameter safety envelope: '+name)
            if name=='poisson_ratio' and value==high:parameter_error(name,'OUT_OF_BOUNDS','Poisson ratio must be below .5')


def source_reference(workspace,row):
    exact_fields(row,{'path','sha256','start','end','quote'})
    path=row['path']
    if not isinstance(path,str) or not path.startswith('source/') or path.startswith(('source/task/','source/runtime/','source/knowledge/','source/geometry_reference/','source/adaptation/','source/components/','source/preparation/')):
        raise ValueError('cite actual authorized repository text, not task/transport/remembered claims')
    p=workspace.file(path)
    if not p.is_file() or p.stat().st_size>2*1024**2 or file_digest(p)!=row['sha256']:
        raise ValueError('source reference identity mismatch')
    lines=p.read_text().splitlines();a,b=row['start'],row['end']
    if type(a) is not int or type(b) is not int or not 1<=a<=b<=len(lines) or b-a>=200:
        raise ValueError('source reference needs bounded existing line range')
    q=bounded_text(row['quote'],'source quotation',8000)
    if q not in '\n'.join(lines[a-1:b]):raise ValueError('source quotation not in referenced lines')
    return dict(row)


def proposal(workspace,path,max_bytes=64*1024):
    if isinstance(path,dict):
        import json
        from .contracts.strict_io import loads
        text=json.dumps(path,ensure_ascii=False,allow_nan=False)
        if len(text.encode('utf-8'))>max_bytes:raise ValueError('bounded inline proposal required')
        return loads(text)
    if not isinstance(path,str) or not path.startswith('work/'):raise ValueError('proposal must be in work/')
    p=workspace.file(path)
    if not p.is_file() or p.stat().st_size>max_bytes:raise ValueError('bounded proposal file required')
    return load(p,max_bytes=max_bytes)


def choices(workspace):
    folder=workspace.owner/'engineering'
    return sorted(folder.glob('choice_*.json')) if folder.exists() else []


def commit_parameters(workspace,path):
    contract=workspace.authority.get('parameter_contract')
    if not contract:raise ValueError('this workspace has no agent-selected parameter contract')
    from .workspace_short_run import enabled as short_enabled
    from .workspace_admission import selection_policy
    if selection_policy(short_enabled(workspace))['freeze_event']=='short_check_passed':
        passed=[j for j in workspace.jobs() if (j/'short_gate/frozen_candidate.json').exists()]
        if passed:
            from .workspace_candidate_revision import permission
            revision=permission(workspace)
            if not revision['allowed']:
                raise ValueError('physical choices frozen by passing short run; '+revision['reason'])
    elif any(load(j/'spec.json').get('kind')=='native' for j in workspace.jobs()):
        raise ValueError('physical choices frozen by first native job; changed material is a new experiment, not a repair')
    row=proposal(workspace,path)
    from .workspace_proposal_contract import validate_document
    validate_document(workspace,'commit_parameters',row)
    exact_fields(row,parameter_document_fields(contract))
    validate_values(row['parameters'])
    bounded_text(row['rationale'],'parameter selection rationale')
    for name,value in contract['user_values'].items():
        if row['parameters'].get(name)!=value:raise ValueError('explicit user parameter changed: '+name)
    if not contract['defaults_allowed'] and set(contract['user_values'])!=set(PARAMETERS):
        raise ValueError('missing user parameter authority; engineering defaults were not permitted')
    exact_fields(row['sources'],set(PARAMETERS))
    sources={}
    for name,refs in row['sources'].items():
        if not isinstance(refs,list) or not 1<=len(refs)<=6:raise ValueError('each parameter needs repository source evidence')
        sources[name]=[source_reference(workspace,r) for r in refs]
    volume=None
    volume_key='volume' if contract.get('volume_required') else 'fixed_volume'
    if contract.get('fixed_volume_required') or contract.get('volume_required'):
        volume=row[volume_key];exact_fields(volume,{'parameters','sources','rationale'})
        exact_fields(volume['parameters'],{'density','youngs_modulus','poisson_ratio'})
        validate_values(volume['parameters'],complete=False);bounded_text(volume['rationale'],'fixed volume parameter rationale')
        exact_fields(volume['sources'],set(volume['parameters']))
        for refs in volume['sources'].values():
            if not isinstance(refs,list) or not 1<=len(refs)<=6:raise ValueError('fixed volume parameter source references required')
            for r in refs:source_reference(workspace,r)
    transfer=None
    if contract.get('transfer_review_required'):
        from .parameter_transfer import applicability
        transfer=applicability(workspace,row['applicability'])
    folder=workspace.owner/'engineering';folder.mkdir(exist_ok=True)
    index=len(choices(workspace))+1
    if index>16:raise ValueError('parameter revision grant exceeded')
    result=dict(schema_version='engineering-choice-v1',index=index,parameters=row['parameters'],sources=sources,
        rationale=row['rationale'],contract_digest=digest(contract),
        evidence_status='SOURCE_LINKS_AND_USER_CONSTRAINTS_CHECKED_NOT_SCIENTIFIC_CALIBRATION',
        author='internal_agent',origin_file_sha256=None if isinstance(path,dict) else file_digest(workspace.file(path)),
        origin_kind='inline-canonical-json-v1' if isinstance(path,dict) else 'file-bytes',
        origin_document_digest=digest(row))
    if transfer is not None:
        result['applicability']=transfer
        result['applicability_status']='AGENT_SOURCE_COMPARISON_RECORDED_NOT_RUNTIME_VALIDATED'
        from .parameter_transfer import requirements
        result['task_requirements_digest']=digest(requirements(workspace))
    if volume is not None:result[volume_key]=volume
    if contract.get('clock_contract'):
        from .workspace_clock import validate_choice
        result['clock']=validate_choice(workspace,row['clock'],contract['clock_contract'])
    immutable_json(folder/('choice_%04d.json'%index),result)
    dest=workspace.root/'evidence/engineering';dest.mkdir(exist_ok=True)
    immutable_json(dest/('choice_%04d.json'%index),result)
    return dict(choice_digest=digest(result),choice_index=index,parameters=result['parameters'],
        evidence_status=result['evidence_status'],next='Native execution must read back this selection. No physical acceptance granted.')


def selected_choice(workspace):
    if not workspace.authority.get('parameter_contract'):return None
    records=choices(workspace)
    if not records:raise ValueError('investigate repository and commit_parameters before first native_exec')
    value=load(records[-1])
    if value['contract_digest']!=digest(workspace.authority['parameter_contract']):raise ValueError('engineering contract changed')
    return value


def effective_requirements(workspace,req,spec):
    if not req.get('parameter_contract'):return req
    choice=spec.get('engineering_choice')
    from .workspace_short_run import enabled as short_enabled
    if short_enabled(workspace):
        retained=[load(p) for p in choices(workspace)]
        if not choice or choice not in retained:raise ValueError('job lacks its retained engineering choice binding')
    elif not choice or choice!=selected_choice(workspace):raise ValueError('job lacks frozen engineering choice binding')
    if choice['contract_digest']!=digest(req['parameter_contract']):raise ValueError('parameter contract mismatch')
    value=copy.deepcopy(req);values=choice['parameters']
    value['material']={k:values[k] for k in MATERIAL}
    value['native_parameters']={k:values[k] for k in NATIVE}
    if req['parameter_contract'].get('fixed_volume_required'):
        value['fixed_volume_material']=choice['fixed_volume']['parameters']
    if req['parameter_contract'].get('volume_required'):
        value['volume_material']=choice['volume']['parameters']
    if req.get('clock_contract'):
        from .workspace_clock import schedule
        clock=choice['clock']
        for name,wanted in req['clock_contract']['user_values'].items():
            if clock[name]!=wanted:raise ValueError('retained choice changed explicit user clock')
        value.update(schedule(req['duration'],clock['dt'],clock['output_interval']))
    return value


def execution_requirements(workspace,req,spec):
    """One bridge for launch and full checking; probes never mutate the task.

    A registered diagnostic can vary only its previously declared controls.
    Geometry/load/duration remain anchored to req, while source/probe bindings
    are revalidated by the existing selection and probe protocols.
    """
    from .parameter_transfer import probe_requirements
    return probe_requirements(workspace,effective_requirements(workspace,req,spec),spec)


def record_decision(workspace,path):
    """Optional concise experiment decision, never a mandatory thought trace."""
    row=proposal(workspace,path)
    from .workspace_proposal_contract import validate_document
    validate_document(workspace,'record_decision',row)
    exact_fields(row,{'question','hypothesis','next_action','expected_observation','sources','jobs'}|({'mapping'} if 'mapping' in row else set()))
    for k in ('question','hypothesis','next_action','expected_observation'):bounded_text(row[k],k)
    if not isinstance(row['sources'],list) or len(row['sources'])>12:raise ValueError('bounded decision sources required')
    refs=[source_reference(workspace,r) for r in row['sources']]
    if 'mapping' in row:
        if not refs:raise ValueError('mapping review needs actual native source references')
        from .workspace_admission import mapping_record
        row=dict(row,mapping=mapping_record(workspace,row['mapping']))
    if not isinstance(row['jobs'],list) or len(row['jobs'])>20:raise ValueError('bounded job evidence required')
    jobs={}
    for job in row['jobs']:
        from .workspace_progress import job_folder
        folder=job_folder(workspace,job)
        jobs[job]=dict(spec_sha256=file_digest(folder/'spec.json'),
            outcome_sha256=file_digest(folder/'job_result.json') if (folder/'job_result.json').exists() else None)
    result=dict(row,sources=refs,job_evidence=jobs,evidence_status='AGENT_HYPOTHESIS_NOT_VERIFIED_FACT')
    folder=workspace.owner/'decisions';folder.mkdir(exist_ok=True)
    index=len(list(folder.glob('decision_*.json')))+1
    if index>128:raise ValueError('decision note grant exceeded')
    immutable_json(folder/('decision_%04d.json'%index),result)
    return dict(decision_digest=digest(result),decision_index=index,evidence_status=result['evidence_status'])
