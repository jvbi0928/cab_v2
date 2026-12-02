"""NL requirements -> independent checks around an internally authored program.

No geometry producer or registered target driver is called here. The current
checker has an explicit flat-rectangle domain, not a scene-name dispatch.
"""
import json
from pathlib import Path
import time

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load
from . import text_scene_plan as frontend
from .geometric_regions import select_vertices
from .repository_probe_fixtures import _permutation


def workspace_policy():
    """Declared clock/checking defaults, with NO selected native material.

    Keep this separate from the legacy scene compiler's preset table. The
    programming entry must not need that table merely to start investigating.
    """
    return dict(schema_version='workspace-engineering-authority-v1',agent_parameter_selection=True,
        dt=.02,geometry_tolerance_m=1e-6,stationary_tolerance_m=1e-10,parameter_transfer_review=True,
        clock_basis='Declared fallback only; an explicit supported user clock overrides it.',
        numeric_basis='Initial geometry export and stationary-target roundoff allowances, not trajectory accuracy.',
        parameter_origin='Internal agent selects permitted unspecified material/contact values after source investigation.',
        limitations=['No native material preset, calibrated physical values or target trajectory supplied.'])


def _ordinary_reading_contract(request, policy):
    """Tell the reader which obligations belong to later stages, not to parsing.

    This is a declaration of existing workflow responsibilities, not a promise
    that a future run will succeed. Original prose remains in the owner request
    and in the internal programming task. No unresolved item is programmatically
    removed and neither reader receives a target plan or previous answer.
    """
    context=frontend.contract(request,policy,workspace=True)
    # The legacy compiler enforces a fixed clock; this programming entry does
    # not. Do not tell the reader to reject a supported explicit user dt.
    context['instructions']=[s for s in context['instructions'] if not s.startswith('If the original text explicitly specifies a time step or output interval,')]
    context.pop('ordinary_scene_execution_policy',None)
    context['workspace_clock_policy']=dict(default_dt_seconds=policy['dt'],
        precedence='Explicit supported user dt overrides the fallback; record it without substitution.',
        output='This checker requires one state per integrator step and an exact integer step count.',
        scope='Registered native clock/resource bounds are checked downstream; do not invent a user quote for a default.')
    context['instructions'].append('If the text specifies dt or output interval, extract it into requested_execution in time_unit with exact source quotes. Unlike the legacy compiler, this workspace honors supported explicit clocks; the disclosed default is only a fallback. Never replace or omit an explicit clock to make it fit.')
    context['stage_responsibilities']=dict(
        reader='Extract physical intent and exact source quotes, not execute or certify the experiment.',
        original_text='The complete original text is retained in request.json and forwarded verbatim to the internal programming agent; the plan is NOT a replacement for it.',
        internal_programming='The internal agent authors fresh assets and a complete driver, investigates native source, executes and diagnoses; failures and tool records are retained.',
        native_observation='The separate native worker captures the actual pre-integration state and each completed integrator step. Independent checks verify requested count and time. These are downstream obligations, not parser output claims.',
        material_reference='This entry covers fresh initially flat rectangular shells, optionally with fully stationary solid-sphere tetrahedral obstacles or fixed closed cylinder surfaces. Dynamic cloth references initialize from loaded flat meshes with no initial prestress. Fixed cylinder shell references retain their loaded curved geometry and never move. Dynamic volumes, garments, rotated/predeformed cloth references and moving constraints remain outside this checker. Actual geometry/reference is checked downstream, not promised by the reader.',
        delivery='The owner renderer can create HTML and video from retained native states after a completed checked target. Delivery is verified separately and may fail; the reader must not claim it already exists.',
        unsupported='An alternative material reference, predeformed/rest-shape distinction not represented here, missing physical conditions, contradictions, or genuinely unsupported physical behavior must still remain unresolved.')
    context['instructions']+= [
        'Distinguish semantic ambiguity or unsupported physical intent from an execution/verification obligation handled by the declared downstream stages. Do not put a known downstream obligation in unresolved merely because this JSON schema has no field certifying its future completion.',
        'For a fresh initially flat rectangular shell, an explicitly requested initial-flat material reference is compatible with the declared reference-initialization scope. Do not generalize this to garments or predeformed/reference-shape differences.',
        'Do not erase requirements, invent success, or clear a genuine ambiguity to make a plan valid. Original workflow/output obligations remain in the verbatim text for execution and independent checking.']
    if policy.get('mixed_shell_volume'):
        context['stage_responsibilities']['material_reference'] = (
            'Initially planar rectangular shells may be static, free or geometrically pinned, with explicit local-X pitch then world-Y yaw. '
            'Solid-sphere tetrahedral objects may be fully fixed or freely deformable. Loaded initial geometry is the stress-free reference; '
            'native rest metrics/bases, materials, object partition and constraints are independently checked. '
            'Garments, moving constraints and alternative prestrained references are outside this provider.')
        context['instructions'].append(
            'Dynamic solid_sphere and rotated planar rectangles are supported in this workspace. '
            'Contact relations denote an actual interaction required during the trajectory, not only enabling collision. '
            'For a contact between a sphere and one particular member of a repeated group, describe that member as a singleton '
            'so the two subjects are unambiguous. Other stack members may remain grouped. Never add contact events not required by the text.')
    if policy.get('agent_clock_selection'):
        context['workspace_clock_policy'] = dict(default_dt_seconds=None,
            precedence='Extract explicit clocks only. Unspecified dt is chosen later by the internal Agent from native source.',
            output='Every actual integrator step; 1..400 steps must exactly cover the requested duration.')
    if policy.get('agent_parameter_selection'):
        from .workspace_decisions import PARAMETERS,UNITS
        context['instructions']=[s for s in context['instructions'] if not s.startswith(('Use material_policy=', 'Material defaults are'))]
        context['instructions'] += [
            'This workspace does NOT prescribe material/contact values before repository investigation. Extract explicit user numeric requirements separately from permission to select unspecified engineering defaults.',
            'Return parameter_requirements with values (only explicit values), sources (exact original quotes for each value), defaults_allowed (boolean), permission_quote (exact default permission, or null if not permitted). Units are fixed SI/native as listed, not length_unit/time_unit conversions.',
            'Use material_policy=native_engineering_defaults if the user permits defaults, otherwise explicit_physical_parameters. material_source must quote the corresponding original material/default requirement. Do not put suggested repository parameters into user values.',
            'Unsupported explicit material/contact/numerical requirements, including a prescribed solver tolerance not represented by this schema, must remain unresolved. Do not silently discard them.']
        context['instructions'].append('parameter_requirements values describe the shared shell material/contact controls. Explicit per-object or volume material values are not represented by this extraction schema and must remain unresolved; permission for unspecified engineering defaults also permits separately source-linked fixed-obstacle initialization values, chosen downstream by the agent.')
        context['response_schema']['parameter_requirements']=dict(values={k:'optional explicit value in '+UNITS[k] for k in PARAMETERS},
            sources={'each explicit key':'exact original quote'},defaults_allowed='boolean',permission_quote='exact original permission or null')
        context['response_schema']['material_policy']='native_engineering_defaults|explicit_physical_parameters'
    return context


def reading_contract(request,policy):
    ordinary=_ordinary_reading_contract(request,policy)
    if not policy.get('wearable_component_enabled'):return ordinary
    from .garment_public_entry import contract
    wearable=contract(request,initialization_controls=True)
    wearable['instructions'].append('This unified workspace uses the paper templates as geometric components only. The internal agent investigates source and writes the complete native program, including sewing, static qualification and motion; no legacy native binding/executor is called. Explicit native material requirements not represented here must remain unresolved.')
    wearable['stage_responsibilities']=dict(
        reader='Extract requested physical intent and exact quotes. Do not certify future execution or invent unspecified parameter numbers.',
        parameter_selection='The downstream internal agent investigates native source/examples, selects permitted unspecified material, contact/friction and numerical settings, records actual values with source evidence, and commits them before execution. The executable parameter_contract and transfer review enforce this responsibility.',
        original_text='The entire original request is retained and forwarded verbatim. A workflow obligation does not disappear because the physical-intent JSON has no separate field for its future completion.',
        execution='Fresh assets, source-derived mapping, declared initialization assistance/withdrawal, independent short check, frozen same-state continuation, and retained failures belong to the later execution stages.',
        delivery='HTML/video are produced from retained native states by the downstream renderer, not certified by the reader.',
        unsupported='Missing physical intent, contradictory requirements, unsupported physical behavior and explicit numeric parameters not represented by this extraction schema still remain unresolved.')
    wearable['instructions'] += [
        'Distinguish a supported downstream workflow obligation from unsupported physical intent. Requests to investigate native code/examples, choose unspecified engineering parameters, and record values/justification are supported by parameter_selection above; they do not require predetermined numbers at text parsing time.',
        'Do not invent a new workflow or parameter field in the response. The complete original text and the executable workspace parameter_contract carry these obligations. Never clear a genuine unresolved physical requirement or ignore an explicit prescribed value under this delegation.']
    return dict(request=request,instructions=[
        'Return exactly ONE response following the matching schema below, selected from semantic physical intent, not a substring or scene name.',
        'A complete wearable garment/outfit uses wearable. Flat cloth or fabric over obstacles uses ordinary. Do not drop any object or substitute a wearable template for unsupported mixed interactions.',
        'No user generator/solver/body-asset name is required. Missing or unsupported conditions remain unresolved. Both variants produce requirements, not execution success.'],
        ordinary=ordinary,wearable=wearable)


def normalize_reading(request,raw,policy):
    if raw.get('schema_version')=='sewn-garment-plan-v4':
        if not policy.get('wearable_component_enabled'):raise ValueError('wearable component not registered in this workspace entry')
        from .workspace_garments import normalize
        return normalize(request,raw)
    if not policy.get('agent_parameter_selection'):return frontend.normalize(request,raw,workspace=True)
    from .workspace_decisions import validate_values
    from .contracts.strict_io import exact_fields
    row=dict(raw)
    if 'parameter_requirements' not in row:raise ValueError('explicit parameter authority extraction required')
    authority=row.pop('parameter_requirements')
    exact_fields(authority,{'values','sources','defaults_allowed','permission_quote'})
    validate_values(authority['values'],complete=False)
    exact_fields(authority['sources'],set(authority['values']))
    text=request['original_text']
    spans={k:frontend._quote(text,q) for k,q in authority['sources'].items()}
    if type(authority['defaults_allowed']) is not bool:raise ValueError('boolean default permission required')
    if authority['defaults_allowed']:permission=frontend._quote(text,authority['permission_quote'])
    else:
        if authority['permission_quote'] is not None:raise ValueError('no fabricated default permission')
        permission=None
    expected='native_engineering_defaults' if authority['defaults_allowed'] else 'explicit_physical_parameters'
    if row['material_policy']!=expected:raise ValueError('material policy contradicts extracted authority')
    # Reuse geometric normalization only; preserve the actual authority below.
    # No rewritten user text and no default numeric values enter this conversion.
    row['material_policy']='native_engineering_defaults'
    plan,provenance=frontend.normalize(request,row,workspace=True)
    plan['material_policy']=expected
    plan['parameter_contract']=dict(schema_version='agent-parameter-contract-v1',
        user_values=authority['values'],defaults_allowed=authority['defaults_allowed'])
    if policy.get('parameter_transfer_review'):
        plan['parameter_contract']['transfer_review_required']=True
        plan['parameter_contract']['schema_version']='agent-parameter-contract-v2'
    provenance['parameter_spans']=spans;provenance['default_permission_span']=permission
    return plan,provenance


def effective_reading(plan,policy):
    """Compare only declared, deterministic clock defaults, not guessed intent.

    Original readings and explicit-text spans remain in the journal. Different
    requested durations, dt, output intervals or other fields still disagree.
    This does not certify that both models extracted every user requirement.
    """
    if plan.get('schema_version')!='normalized-text-scene-v1' or policy.get('agent_clock_selection'):return plan
    value=dict(plan);clock=dict(plan.get('requested_execution',{}))
    dt=clock.get('dt',policy['dt'])
    value['requested_execution']=dict(clock,dt=dt,output_interval=clock.get('output_interval',dt))
    return value


def interpret(root, request, policy, readers, *, authoring_limits=None):
    """Independent text readings, no source/asset/previous-answer access."""
    from .intent_authoring_v3 import Journal
    root=Path(root)
    limits=dict(authoring_limits or dict(max_calls=6,max_seconds=3000))
    if (set(limits)!={'max_calls','max_seconds'} or
            any(type(v) is not int or v<=0 for v in limits.values()) or
            limits['max_calls']>6 or limits['max_seconds']>3000):
        raise ValueError('authoring continuation may only reduce the original limits')
    if len(readers)!=2:raise ValueError('exactly two independent text readers required')
    journal=Journal(root/'authoring',dict(schema_version='workspace-text-readings-v1',
        request_digest=digest(request),source_files={str(Path(p).resolve()):file_digest(p) for p in (__file__,frontend.__file__)},
        limits=limits))
    readings=[];provenances=[]
    for index,reader in enumerate(readers):
        context=reading_contract(request,policy)
        for attempt in range(2):
            raw=journal.call('reading_{}_{}'.format(index,attempt),reader,context)
            try:
                normalized,provenance=normalize_reading(request,raw,policy)
                journal.validation(dict(status='VALID',normalized_digest=digest(normalized)))
                break
            except (ValueError,KeyError,TypeError,IndexError) as exc:
                journal.validation(dict(status='INVALID',error=str(exc)))
                if attempt:raise
                context=dict(reading_contract(request,policy),feedback=dict(error=str(exc),previous_response=raw,
                    rule='Correct representation from original text only. Do not omit requirements.'))
        readings.append(normalized);provenances.append(provenance)
    if effective_reading(readings[0],policy)!=effective_reading(readings[1],policy):
        conflict=dict(first=readings[0],second=readings[1],rule='Neither reading is ground truth. Resolve from original text only.')
        for index,reader in enumerate(readers):
            raw=journal.call('reconcile_'+str(index),reader,dict(reading_contract(request,policy),feedback=conflict))
            readings[index],provenances[index]=normalize_reading(request,raw,policy)
        if effective_reading(readings[0],policy)!=effective_reading(readings[1],policy):raise ValueError('independent text readings disagree; no owner answer substitution')
    immutable_json(root/'normalized_plan.json',readings[0])
    immutable_json(root/'reading_provenances.json',provenances)
    journal.finish(dict(status='MODEL_READINGS_AGREE_NOT_GROUND_TRUTH',calls=journal.calls,
        normalized_digest=digest(readings[0]),semantic_truth_certified=False,
        effective_reading_digest=digest(effective_reading(readings[0],policy)),
        declared_reading_digests=[digest(r) for r in readings],
        equivalence_scope='Only deterministic ordinary dt/output_interval defaults; original source spans retained.'))
    return readings[0]


def requirements(plan,policy):
    from .workspace_admission import describe
    result=describe(_requirements(plan,policy), policy.get('short_run_admission',False), policy.get('mapping_review_required',False))
    if policy.get('execution_backend')=='qualified_adapter':
        result['input_admission'].pop('port',None)
        result['input_admission']['execution_binding']='Qualified adapter plus independent provider; no legacy native-port selection.'
    return result


def _requirements(plan,policy):
    if plan.get('workspace_domain')=='wearable':
        from .workspace_garments import requirements as wearable
        return wearable(plan)
    groups=plan['groups']
    if len(groups)>1 or groups and (groups[0]['shape']!='rectangle' or groups[0]['count']!=1):
        from .workspace_objects import requirements as composed
        return composed(plan,policy)
    if (len(groups)!=1 or groups[0]['shape']!='rectangle' or groups[0]['count']!=1 or
            not plan['closed_world'] or plan['relations'] or plan['initial_velocity']!=[0,0,0]):
        raise ValueError('CHECK_SCOPE_GAP: currently one closed-world flat rectangular shell, zero initial velocity')
    g=groups[0];p=g['placement']
    if (p['yaw'] or p.get('pitch') or any(p['step']) or p['yaw_step']) and not policy.get('mixed_shell_volume'):
        raise ValueError('CHECK_SCOPE_GAP: rotated or repeated initial grids not yet covered by this checker')
    from .workspace_clock import requirements as clock_requirements
    clock=clock_requirements(plan,policy)
    dt,interval,steps=clock['dt'],clock['output_interval'],clock['steps']
    nu,nv=g['geometry']['segments']
    if (nu+1)*(nv+1)>20000 or nu*nv*2>40000:raise ValueError('native vertex/face resource grant exceeded')
    result=dict(schema_version='workspace-shell-requirements-v1',plan_digest=digest(plan),
        geometry=dict(shape='rectangle',size=g['geometry']['size'],segments=[nu,nv],center=p['center'],
            normal=[0,1,0],triangulation='either nonoverlapping diagonal per cell; arbitrary vertex ordering'),
        mode=g['mode'],fixed_regions=g.get('fixed_regions',[]),gravity=plan['gravity'],initial_velocity=[0,0,0],
        dt=dt,output_interval=interval,steps=steps,duration=plan['duration'],
        material=None,collision=True,native_parameters=None,
        stationary_tolerance_m=policy['stationary_tolerance_m'],geometry_tolerance_m=policy['geometry_tolerance_m'],
        material_source=None,
        defaults_origin='disclosed framework native engineering policy, NOT agent-selected or measured material',
        parameter_semantics='native_parameters are readback requirements, not a prescribed API sequence; numerical solver tolerance may be tightened, never physical requirements',
        checks=['complete world-space regular grid and valid cell triangulation','exact geometrically selected stationary supports',
            'zero initial velocity','native material, gravity and collision readback','unchanged rest metric, topology, mass and forces',
            'complete actual integration count and native time','finite states and positive mass','motion/nonconvergence screening; flags require review'],
        scientific_limitations=['model semantic agreement is fallible','screening is not a reference trajectory or full physics certificate'])
    if policy.get('agent_parameter_selection'):
        if not plan.get('parameter_contract'):raise ValueError('missing user parameter authority')
        result.update(schema_version='workspace-shell-requirements-v2',parameter_contract=plan['parameter_contract'],
            material=None,native_parameters=None,material_source=None,
            defaults_origin='internal_agent_must_select_from_authorized_repository_evidence_before_execution',
            parameter_semantics='Parameter freezing is declared by the workspace execution policy; explicit user values never change.')
        if clock.get('clock_contract'):
            result['clock_contract']=clock['clock_contract']
            result['parameter_contract']=dict(result['parameter_contract'],clock_contract=clock['clock_contract'])
    else:
        # Compatibility for already declared legacy fixtures, not the new CLI.
        result.update(material=policy['cloth'],material_source=policy['native_material_source'],
            native_parameters=dict(mu=policy['mu'],offset=policy['ipc_offset'],dhat2=policy['ipc_thickness']**2,kappa_s=[1000.,0.]))
    if policy.get('mixed_shell_volume'):
        result['geometry'].update(yaw=p['yaw'],pitch=p.get('pitch',0))
    return result


def reference_vertices(req):
    g=req['geometry'];nu,nv=g['segments'];sx,sz=g['size'];cx,cy,cz=g['center']
    bu,bv=reference_axes(g)
    return [[g['center'][k]+sx*(u/nu-.5)*bu[k]+sz*(v/nv-.5)*bv[k] for k in range(3)]
        for v in range(nv+1) for u in range(nu+1)]


def reference_axes(geometry):
    import math
    y=math.radians(geometry.get('yaw',0));p=math.radians(geometry.get('pitch',0))
    return [math.cos(y),0.,-math.sin(y)], [math.sin(y)*math.cos(p),-math.sin(p),math.cos(y)*math.cos(p)]


def checked_faces(req,vertices,faces):
    """An oracle, NOT an asset producer: accept either diagonal and indexing."""
    nu,nv=req['geometry']['segments'];stride=nu+1
    mapping=_permutation(reference_vertices(req),vertices)
    if len(faces)!=2*nu*nv:raise ValueError('actual grid triangle count differs')
    cells={};mapped=[]
    for face in faces:
        if len(face)!=3 or len(set(face))!=3 or any(type(v)is not int or v not in mapping for v in face):
            raise ValueError('invalid triangle')
        t=[mapping[v] for v in face];coords=[(v%stride,v//stride) for v in t]
        xs=[p[0] for p in coords];zs=[p[1] for p in coords];a,b,c=coords
        if max(xs)-min(xs)!=1 or max(zs)-min(zs)!=1:raise ValueError('triangle is not a regular grid half-cell')
        if (b[1]-a[1])*(c[0]-a[0])-(b[0]-a[0])*(c[1]-a[1])!=1:raise ValueError('triangle normal is not positive Y')
        cells.setdefault((min(xs),min(zs)),[]).append(set(t));mapped.append(t)
    if len(cells)!=nu*nv:raise ValueError('missing grid cells')
    for (x,z),tri in cells.items():
        corners={z*stride+x,z*stride+x+1,(z+1)*stride+x,(z+1)*stride+x+1}
        if len(tri)!=2 or tri[0]|tri[1]!=corners or len(tri[0]&tri[1])!=2:raise ValueError('missing or overlapping grid triangles')
        a,b=list(tri[0]&tri[1])
        if abs(a%stride-b%stride)!=1 or abs(a//stride-b//stride)!=1:raise ValueError('cell split is not a diagonal')
    return mapped


def expected_supports(req):
    vertices=reference_vertices(req)
    if req['mode']=='static':return list(range(len(vertices)))
    if req['mode']=='free_dynamics':return []
    if req['mode']!='dynamic_constraint':raise ValueError('unsupported constraint mode')
    g=req['geometry']
    bu,bv=reference_axes(g)
    return select_vertices(vertices,dict(frame=dict(center=g['center'],size=g['size'],basis_u=bu,basis_v=bv),
        regions=req['fixed_regions'],tolerance_m=req['geometry_tolerance_m']))


def check_job(workspace,req,job,folder):
    from .native_workspace import observations
    from .native_target_observation import evaluate
    folder=Path(folder);folder.parent.mkdir(parents=True,exist_ok=True)
    result=None;spec={}
    try:
        from .workspace_decisions import execution_requirements
        spec=load(workspace.owner/'jobs'/job/'spec.json')
        # Dispatch by actual executor before the legacy domain-specific port.
        # Garment requirements alone do not authorize an old native build.
        if spec.get('kind')=='adapter_target':
            from .adapter_target import check_job as adapter_check
            return adapter_check(workspace,req,job,folder)
        if req.get('schema_version')=='workspace-garment-requirements-v2':
            from .workspace_garments import check_job as wearable_check
            return wearable_check(workspace,req,job,folder)
        from .workspace_short_run import verify_freeze
        admission=verify_freeze(workspace,job)
        effective=execution_requirements(workspace,req,spec)
        from .parameter_transfer import verify_probe_controls
        # Exhaust coverage verification without retaining all frames in RAM.
        first=last=None
        for state,raw in observations(workspace,job):
            if first is None:first=state
            last=state
        if first is None:raise ValueError('no independent native states')
        if req.get('objects'):
            from .workspace_objects import case as object_case
            first,first_raw=next(iter(observations(workspace,job)))
            case=object_case(effective,spec,first,first_raw)
        else:
            faces=checked_faces(req,first['positions'],first['triangles'])
            fixture={k:effective[k] for k in ('dt','steps','gravity','material','collision','native_parameters','stationary_tolerance_m')}
            fixture['case_id']='cloth'
            case=dict(fixture=fixture,expected=dict(vertices=reference_vertices(req),triangles=faces,fixed_ids=expected_supports(req)))
        native=workspace.owner/'jobs'/job/'native';identity=load(native/'native_result.json')['identity']
        result=evaluate(case,native,identity,folder)
        result=dict(result,job=job,requirements_digest=digest(req),short_admission=admission)
        if req.get('objects'):result['object_reports']=case['object_reports']
        if req.get('parameter_contract'):
            choice=load(workspace.owner/'jobs'/job/'spec.json')['engineering_choice']
            result['engineering_choice_digest']=digest(choice)
            result['effective_parameters']=dict(effective['material'],**effective['native_parameters'])
        moved=max(abs(a-b) for p,q in zip(first['positions'],last['positions']) for a,b in zip(p,q))
        result['initial_to_final_maximum_displacement_m']=moved
        # No scene-specific bounce target. A completely frozen loaded dynamic
        # sheet is a review trigger; a moving sheet is not automatically valid.
        dynamic=any(o['mode']!='static' for o in req['objects']) if req.get('objects') else req['mode']!='static'
        if dynamic and any(req['gravity']) and moved<=1e-10:
            result['flags']=result['flags']+[dict(kind='no_observed_net_motion_under_load',disposition='REVIEW_REQUIRED')]
            result['diagnostic_status']='REVIEW_REQUIRED'
        if spec.get('parameter_probe'):
            verify_probe_controls(workspace,spec,observations(workspace,job))
            result['status']='DIAGNOSTIC_BINDING_VERIFIED' if result['status']=='TARGET_BINDING_VERIFIED' else 'DIAGNOSTIC_BINDING_REJECTED'
    except (ValueError,OSError,KeyError,TypeError,IndexError) as exc:
        folder.mkdir(exist_ok=True)
        result=dict(status='EVIDENCE_UNAVAILABLE_OR_REJECTED',job=job,issues=[dict(error=type(exc).__name__+': '+str(exc))],
            scene_accepted=False,physics_certified=False,requirements_digest=digest(req))
    if spec.get('parameter_probe'):
        result.update(role='DIAGNOSTIC_ONLY_NEVER_TARGET',probe_id=spec['parameter_probe']['probe_id'],
            baseline_job=spec['parameter_probe']['baseline_job'],
            declared_differences=spec['parameter_probe']['declared_differences'])
        baseline=load(workspace.owner/'scene_checks'/result['baseline_job']/'scene_check.json')
        result['baseline_diagnostic_status']=baseline.get('diagnostic_status')
        result['baseline_flags']=baseline.get('flags',[])[:12]
        result['comparison_scope']='Same geometry, reference, initial velocity, supports, gravity and physical duration; declared parameter differences only. Not a causal proof or target acceptance.'
    if result.get('status')=='BINDING_REJECTED':
        result['failure_scope']='evidence' if any(str(i.get('error','')).startswith('STREAM_EVIDENCE_UNAVAILABLE:') for i in result.get('issues',[])) else 'candidate'
    immutable_json(folder/'scene_check.json',result)
    return result


def retained_check(workspace,req,job):
    """A previously checked target/probe is not permission to skip identity."""
    from .repository_execution import verify
    result=load(workspace.owner/'scene_checks'/job/'scene_check.json')
    if result.get('job')!=job:raise ValueError('retained check job identity changed')
    if result.get('requirements_digest')!=digest(req):raise ValueError('retained check requirements changed')
    if result.get('status') in ('TARGET_BINDING_VERIFIED','DIAGNOSTIC_BINDING_VERIFIED'):
        source=verify(workspace,job,check=result)
        if result.get('state_stream_sha256')!=source['state_stream_sha256']:
            raise ValueError('retained check refers to a different state stream')
    return result


def task_accounting(tasks):
    """Usage is cumulative within the retained thread, not additive per task.

    A rejected launch can have no usage/thread. Retain prior measured usage
    without pretending that a missing ID is evidence of a second thread.
    Unknown tails and completeness remain separate and conservative.
    """
    usage=next((t['usage'] for t in reversed(tasks) if t.get('usage') is not None),None)
    threads={t['thread_id'] for t in tasks if t.get('thread_id')}
    threads.update(v['thread_id'] for t in tasks for v in t.get('turns',[]) if v.get('thread_id'))
    cumulative=bool(tasks) and len(threads)<=1 and all('session_unknown_token_reserve' in t for t in tasks)
    return dict(usage=usage,usage_complete=(tasks[-1]['session_usage_complete'] if cumulative else
            bool(tasks) and all(t['usage_complete'] for t in tasks)),
        unknown_token_reserve=(tasks[-1]['session_unknown_token_reserve'] if cumulative else
            sum(t['unknown_token_reserve'] for t in tasks)),
        unpriced_token_tail_turns=(tasks[-1].get('session_unpriced_token_tail_turns',0) if tasks else 0),
        same_thread=bool(threads) and len(threads)==1,observed_thread_ids=sorted(threads),
        usage_scope='Latest retained cumulative session usage, not a sum of task totals; missing launches do not erase spend')


def continuation_message(workspace,req,feedback,diagnostic=False):
    """Explain existing capabilities and freeze policy; supply no repair answer."""
    from .workspace_short_run import enabled
    frozen=enabled(workspace) and any((p/'short_gate/frozen_candidate.json').exists() for p in workspace.jobs())
    message=('保持原始任务、工作区和同一线程。原始任务绑定已验证，但动力学有异常或诊断证据不足，不得宣称通过。'
        if diagnostic else '保持原始任务、工作区和同一线程。独立检查尚未通过，请读实际记录并报告缺口。')
    message+='用户要求和检查阈值不变。先查已有 checks、diagnose 与 diagnostic_capabilities；缺少观测不能补零或当作不收敛。'
    if frozen:
        from .workspace_candidate_revision import permission
        revision=permission(workspace)
        if revision['allowed']:
            message+='长跑已有终态失败证据，可在剩余候选额度内自行修复并提交新候选，重新短跑通过后续跑。不得改写旧冻结候选或拼接轨迹，不能重置预算、修改用户要求和检查标准。'
        else:
            message+='短跑已通过、候选已冻结；只分析现有证据或获准的独立诊断，不得替换目标驱动、重建素材或重跑目标。长跑失败必须保留，不以短跑通过覆盖。原因：'+revision['reason']
    else:
        message+='如有可证实的调用错误可在剩余候选额度内自行修复；未指定工程参数只可按当前授权与证据修改，不能为过检盲目调参。'
    if diagnostic and workspace.authority.get('adapter_target'):
        message+='当前目标使用已验收适配器；继续用已有 diagnose、observation_query 和原生源码分析。不要调用旧 native_exec 参数对照端口；尚无已验收的对照接口时如实报告能力缺口。'
    elif diagnostic and req.get('schema_version')!='workspace-garment-requirements-v2':
        message+='有依据的独立参数对照可用 plan_parameter_probe、native_exec(probe=返回ID)、review_parameter_probe；自己编写对照驱动，对照不能替换原任务。'
    elif req.get('schema_version')=='workspace-garment-requirements-v2':
        message+='当前服装端口未接通普通布参数对照协议，不要调用 plan_parameter_probe；没有合适能力时如实报告。'
    return message+'不要强求无意义重跑。检查摘要：'+json.dumps(feedback,ensure_ascii=False)


def execute(workspace,req,seconds=900,attempts=3,delivery_required=False):
    from .workspace_session import Session
    from .workspace_stop import guard,requested as owner_stop_requested,request as request_owner_stop
    from .workspace_evidence import check_feedback
    result=dict(status='STARTED',attempts=[],scene_accepted=False,physics_certified=False,
        external_candidate_edits=0,workflow_class='internal_agent_full_program_from_natural_language',
        fresh_assets_required=True,old_target_driver_supplied=False,requirements_digest=digest(req))
    if (workspace.owner/'preparation.json').exists():
        from .workspace_preparation import retained
        preparation=retained(workspace)
        result.update(same_task_preparation_reused=True,preparation_digest=digest(preparation),
            preparation_parent=preparation['parent'],
            asset_freshness_scope='Assets must originate in this original task, but retained preparation is NOT newly generated in this revision. Unrelated prior-target assets remain prohibited.',
            driver_origin_scope='Exact internal-Agent files of the original task may be restored. No outside-authored target driver is supplied; mapping still requires current independent checks.')
    message=None;checked_jobs=set()
    try:
        for attempt in range(attempts):
            guard(workspace)
            # A newer failed target must not leave a previous target selected
            # for rendering/closure after an interrupted repair.
            result.pop('selected_job',None)
            result.pop('parameter_validation',None)
            task=Session(workspace.root).run_task(message,seconds=seconds)
            # This describes the latest internal task, not a prior task that
            # completed before a later repair was interrupted or failed.
            result['author_session_complete']=task['status']=='AGENT_TASK_COMPLETE'
            # Legacy field preserved for consumers, with an explicit scope.
            # Finishing a response/session never means the simulation passed.
            result['internal_task_complete']=result['author_session_complete']
            result['internal_task_complete_scope']='Legacy alias of author_session_complete; not simulation completion, target acceptance, or delivery.'
            row=dict(task=task,checks=[]);result['attempts'].append(row)
            print(json.dumps(dict(event='WORKSPACE_TASK_SETTLED',attempt=attempt+1,status=task['status'],usage=task['usage'])),flush=True)
            from .workflow_scheduler import await_job,consume_terminal
            if workspace.authority.get('mainline_policy'):
                for job in workspace.running():await_job(workspace,job)
                for folder in workspace.jobs():
                    if (folder/'job_result.json').exists():consume_terminal(workspace,folder.name)
            else:
                deadline=time.monotonic()+workspace.limits['max_job_seconds']+30
                while workspace.running() and time.monotonic()<deadline:
                    if any(workspace.poll(j,0,20)['status']=='UNRESOLVED_SUPERVISOR_EXIT' for j in workspace.running()):break
            if workspace.running():raise ValueError('active/unresolved job; no duplicate launch')
            guard(workspace)  # Retain cancellation receipts; no checker/repair.
            jobs=[p.name for p in workspace.jobs() if load(p/'spec.json').get('kind') in ('native','adapter_target')]
            blocked=[job for job in jobs if load(workspace.owner/'jobs'/job/'job_result.json').get('failure_scope')=='infrastructure']
            if blocked:
                result.update(status='INFRASTRUCTURE_BLOCKED',blocked_job=blocked[-1],
                    error='Owner runtime/transport failure; consult its recorded code and execution-start evidence. Do not treat infrastructure failure as a physical repair or launch a duplicate simulation.')
                break
            # Retain every completed native attempt, including microtests and
            # failed candidates. Never promote a previous lucky job while a
            # newer target failed: only the latest native job can be selected.
            for job in jobs:
                if job in checked_jobs:continue
                spec=load(workspace.owner/'jobs'/job/'spec.json')
                if spec.get('mainline') and spec['mainline']['role']!='target' and not spec.get('parameter_probe'):
                    continue
                check_path=workspace.owner/'scene_checks'/job/'scene_check.json'
                if not check_path.exists():
                    from .workspace_postprocess import enabled,run,ServiceUnavailable
                    if enabled(workspace):
                        service=run(workspace,'check',job,req)
                        if service['status']!='SERVICE_COMPLETE':
                            from .workspace_scene_recovery import checkpoint
                            result['postprocess_checkpoint']=checkpoint(workspace,req,job,service,delivery_required)
                            raise ServiceUnavailable('independent check service '+service['status']+'; recover retained check, not candidate simulation')
                    else:check_job(workspace,req,job,check_path.parent)
                check=retained_check(workspace,req,job)
                checked_jobs.add(job);row['checks'].append(check)
            from .workspace_scene_recovery import check_jobs,target_summary
            checks={job:load(workspace.owner/'scene_checks'/job/'scene_check.json') for job in check_jobs(workspace)}
            result.update(target_summary(workspace,jobs,checks,result['internal_task_complete']))
            from .workspace_finalization import authoring_stop_reason
            stop_reason=authoring_stop_reason(workspace,task,result.get('selected_job'))
            if stop_reason:
                result['authoring_stop_reason']=stop_reason
                break
            jobs=[job for job in jobs if not load(workspace.owner/'jobs'/job/'spec.json').get('parameter_probe') and
                (load(workspace.owner/'jobs'/job/'spec.json').get('mainline') or {}).get('role','target')=='target']
            latest=load(workspace.owner/'scene_checks'/jobs[-1]/'scene_check.json') if jobs else dict(error='no independent native execution')
            feedback=check_feedback(workspace,jobs[-1]) if jobs else latest
            if latest.get('status')=='EVIDENCE_UNAVAILABLE_OR_REJECTED':
                # A finished checker that reports unusable evidence is not a
                # verified scene failure. Repeated author launches cannot fix
                # the frozen owner checker and waste budget/encourage guessing.
                result.update(status='TARGET_CHECK_UNAVAILABLE',blocked_job=jobs[-1],
                    failure_scope='evidence_verification',candidate_violation_established=False,
                    error='Retained target requires evidence/checker review; no automatic scene repair or simulation replay.',
                    check_issues=latest.get('issues',[]))
                break
            if latest.get('status')=='TARGET_BINDING_VERIFIED':
                diagnostic=latest.get('diagnostic_status','INSUFFICIENT_EVIDENCE')
                if not result['internal_task_complete']:
                    break
                if diagnostic!='NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS' and row['checks'] and attempt+1<attempts:
                    # Let the SAME agent diagnose, with actual observations.
                    # No owner chooses a softer material or edits its driver.
                    message=continuation_message(workspace,req,feedback,diagnostic=True)
                    continue
                break
            if task['status']!='AGENT_TASK_COMPLETE':raise ValueError('internal task incomplete; retain failures without external repair')
            message=continuation_message(workspace,req,feedback)
        else:result['status']='TARGET_NOT_VERIFIED'
        workspace.verify()
    except KeyboardInterrupt as exc:
        request_owner_stop(workspace,'Owner interrupted scene execution with SIGINT/KeyboardInterrupt.')
        result.update(status='USER_STOPPED',error=type(exc).__name__+': '+str(exc))
    except BaseException as exc:result.update(status='STOPPED',error=type(exc).__name__+': '+str(exc))
    stop=owner_stop_requested(workspace)
    if stop:result.update(stop)
    tasks=[r['task'] for r in result['attempts']]
    result.update(task_accounting(tasks))
    immutable_json(workspace.owner/'scene_result.json',result)
    if workspace.authority.get('mainline_policy'):
        from .workspace_finalization import close_report
        with workspace.lock():close_report(workspace,delivery_required)
    return result
