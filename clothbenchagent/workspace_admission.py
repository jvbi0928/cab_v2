"""Task input compatibility and actual initial-state checks, never a driver.

Checker coverage is distinct from user intent and solver capability. These
checks neither choose mappings nor admit a long run: only a passing short
prefix freezes the candidate for continuation. Legacy contracts are unchanged.
"""
import json
from pathlib import Path

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load

VERSION = 'task-input-admission-v1'
REPRESENTATIONS = {
    'rectangle': dict(kind='shell', profile='obj-tri-v1'),
    'solid_sphere': dict(kind='fixed_volume', profile='vtk-legacy-ascii-tet4-v1',
                         mesh_profile='spherified-cube-tet4-v1'),
    'cylinder': dict(kind='shell', profile='obj-tri-v1',
                     mesh_profile='closed-uniform-ring-cylinder-surface-v1'),
}


def representation(shape):
    if shape not in REPRESENTATIONS:
        raise ValueError('CHECK_SCOPE_GAP: no registered geometric checker for ' + str(shape))
    return dict(REPRESENTATIONS[shape])


def selection_policy(short_enabled):
    return dict(version='parameter-freeze-policy-v1',
        freeze_event='short_check_passed' if short_enabled else 'first_native_job',
        user_values='immutable throughout preparation, repairs and execution',
        candidate_snapshot='Each submitted attempt retains immutable inputs; this is not short-run acceptance.',
        before_freeze='Permitted unspecified choices may be corrected with source evidence; old attempts and budgets remain.',
        after_freeze='Continue the same native process/state. Never edit the frozen candidate. An explicit owner revision policy may allow a new candidate after terminal failure within the original shared budget; user requirements/checks remain immutable.',
        scope='Passing initial checks is not admission; a passing short prefix is not full-trajectory certification.')


def coverage(req):
    domain = req['schema_version']
    row = dict(version=VERSION, origin='framework_checker_coverage_not_user_requirement',
               solver_capability='Not inferred from checker coverage; consult the registered native interface.')
    if domain == 'workspace-garment-requirements-v2':
        row.update(domain='wearable', port='cipc-sewn-shell-rpc-v1',
            assets=[dict(kind='garment', profile='cipc-unwelded-paper-obj-v1', count=1),
                    dict(kind='shell', profile='obj-tri-v1', count=1)],
            source_pose_count=req['motion_frames'],
            scope='One composed paper asset and the registered body; initialization seam closure is NOT a pre-step requirement.')
    elif domain in ('workspace-shell-requirements-v1', 'workspace-shell-requirements-v2', 'workspace-object-requirements-v1','workspace-object-requirements-v2'):
        parts = req.get('objects') or [dict(object_id='cloth', shape='rectangle')]
        row.update(domain='ordinary', port='cipc-fresh-shell-rpc-v1',
                   objects=[dict(object_id=p['object_id'], shape=p['shape'], **representation(p['shape'])) for p in parts],
                   scope='Current geometric oracles, not a statement that other solver representations are impossible.')
        if domain=='workspace-object-requirements-v2':
            row.pop('port',None)
            for item,part in zip(row['objects'],parts):
                if part['shape']=='solid_sphere':item['kind']='volume'
            row['execution_binding']='Registered mixed observation provider and source-bound Agent adapter; not the legacy fixed-volume port.'
    else:
        raise ValueError('CHECK_SCOPE_GAP: no task input checker for ' + str(domain))
    return row


def describe(req, short_enabled=False, mapping_review_required=False):
    """One declaration feeds task documentation, admission and final oracles."""
    req = dict(req, input_admission=coverage(req), freeze_policy=selection_policy(short_enabled),
               mapping_review_required=mapping_review_required)
    if req.get('parameter_contract'):
        event = 'first passing short run' if short_enabled else 'first native job'
        req['parameter_semantics'] = (
            'User values are immutable. Permitted unspecified choices may be corrected with source evidence before the '
            + event + '; every submitted candidate retains its own choice. After this event, that candidate is frozen. '
            'A separately authorized post-freeze revision can create a new candidate only after terminal failure within the shared original repair budget. '
            'An input snapshot or initial-state check does not itself pass a short run. Full-trajectory checks remain required.')
    return req


def mapping_record(workspace, row):
    """A concise source-linked choice, not a claim that its reasoning is true."""
    from .contracts.strict_io import exact_fields
    from .workspace_decisions import bounded_text
    exact_fields(row, {'assets','time_and_phases'})
    bounded_text(row['time_and_phases'],'mapping clock and phase rationale')
    if not isinstance(row['assets'],list) or not 1<=len(row['assets'])<=8:
        raise ValueError('mapping needs one to eight loaded assets, not motion source poses')
    seen=set();assets=[]
    for index,item in enumerate(row['assets']):
        exact_fields(item, {'asset','loader','coordinates','constraints'})
        for name in item:bounded_text(item[name],'mapping '+name,1500)
        path=item['asset']
        if path in seen or not path.startswith('work/'):
            raise ValueError('mapping needs distinct work asset paths')
        try:source=workspace.file(path)
        except (ValueError,OSError) as exc:
            from .contracts.tool_feedback import ToolContractError
            raise ToolContractError('mapping asset path is unavailable: '+str(exc)[:500],
                code='MAPPING_ASSET_PATH_UNAVAILABLE',field='document.mapping.assets[{}].asset'.format(index),
                expected='Exact existing work/ mesh path, without a hash or prose suffix',
                failure_scope='interface_input',attempted_operation_executed=False,
                next_action='Use list/read to confirm the asset path. The owner binds its hash; do not append it to the filename. No target was executed.') from exc
        if not source.is_file() or source.suffix not in ('.obj','.vtk'):
            raise ValueError('mapping must reference an existing mesh, not a proposed filename')
        seen.add(path);assets.append(dict(item,sha256=file_digest(source)))
    return dict(row,assets=assets)


def selected_mapping(workspace, assets):
    notes=sorted((workspace.owner/'decisions').glob('decision_*.json'))
    for path in reversed(notes):
        note=load(path)
        if 'mapping' not in note:continue
        recorded={r['asset']:r['sha256'] for r in note['mapping']['assets']}
        actual={k:v['sha256'] for k,v in assets.items()}
        if recorded!=actual:
            raise ValueError('mapping asset identities changed; revise record_decision mapping before submitting')
        return dict(record=note['mapping'],decision_sha256=file_digest(path),
                    scope='Source references and asset identity checked; rationale is an Agent claim, not semantic proof.')
    raise ValueError('record_decision with source-linked mapping is required before a formal target; see runtime README')


def prepare(workspace, folder, spec, req):
    """Check frozen assets; retain rejections without promoting probes to targets."""
    contract = coverage(req)
    issues = []
    if req.get('input_admission') != contract:
        issues.append(dict(code='CHECK_COVERAGE_CHANGED', expected=contract, actual=req.get('input_admission')))
    port = workspace.authority['native']['port']
    if port != contract['port']:
        issues.append(dict(code='REGISTERED_PORT_MISMATCH', expected=contract['port'], actual=port))
    from .workspace_short_run import enabled
    if req.get('freeze_policy') != selection_policy(enabled(workspace)):
        issues.append(dict(code='FREEZE_POLICY_MISMATCH', expected=selection_policy(enabled(workspace)), actual=req.get('freeze_policy')))
    assets = spec['native_assets']
    lineage = None; mapping = None
    if req.get('mapping_review_required'):
        try:mapping=selected_mapping(workspace,assets)
        except ValueError as exc:issues.append(dict(code='MAPPING_REVIEW_MISSING_OR_STALE',error=str(exc)))
    if contract['domain'] == 'ordinary':
        wanted = {o['object_id']: o for o in contract['objects']}
        bound = spec.get('objects') if req.get('objects') else {'cloth': next(iter(assets))} if len(assets) == 1 else {}
        if not bound or set(bound) != set(wanted) or set(bound.values()) != set(assets):
            issues.append(dict(code='OBJECT_ASSET_COVERAGE', expected=sorted(wanted), actual=bound))
        else:
            for key, expected in wanted.items():
                actual = assets[bound[key]]
                for field in ('kind', 'profile'):
                    if actual[field] != expected[field]:
                        issues.append(dict(code='CHECKER_REPRESENTATION_UNSUPPORTED', object_id=key, asset=bound[key],
                            field=field, expected=expected[field], actual=actual[field], origin=contract['origin'],
                            next='Consult input_admission and native source; this is checker coverage, not solver incapability.'))
    else:
        expected = sorted((a['kind'], a['profile']) for a in contract['assets'] for _ in range(a['count']))
        actual = sorted((a['kind'], a['profile']) for a in assets.values())
        if actual != expected:
            issues.append(dict(code='GARMENT_ASSET_COVERAGE', expected=expected, actual=actual))
        if len(spec.get('auxiliary_assets', {})) != contract['source_pose_count']:
            issues.append(dict(code='MOTION_SOURCE_COVERAGE', expected=contract['source_pose_count'], actual=len(spec.get('auxiliary_assets', {}))))
        if not issues:
            from .workspace_garments import component_lineage
            # Roles here come from parsed asset formats, not a claimed native load.
            parts = [dict(kind='garment' if a['kind']=='garment' else 'body', asset=k) for k,a in assets.items()]
            try:
                lineage = component_lineage(workspace, req, dict(spec, _job=folder.name), dict(components=parts))
            except (ValueError, KeyError, TypeError, IndexError) as exc:
                issues.append(dict(code='ASSET_PROVENANCE_MISMATCH', error=str(exc)))
    result = dict(version=VERSION, status='INPUT_REJECTED' if issues else 'INPUTS_COMPATIBLE_NOT_RUN',
        requirements_digest=digest(req), coverage=contract, assets_digest=digest(assets),
        auxiliary_assets_digest=digest(spec.get('auxiliary_assets', {})), asset_lineage=lineage,
        mapping_review=mapping, issues=issues, scene_accepted=False, short_run_passed=False)
    immutable_json(folder/'input_admission.json', result)
    exported=workspace.root/'evidence'/folder.name/'input_admission.json'
    immutable_json(exported,result)
    spec['input_admission'] = dict(version=VERSION, report_sha256=file_digest(folder/'input_admission.json'),
                                    requirements_digest=digest(req))
    if issues:
        raise ValueError('INPUT_ADMISSION_REJECTED: '+folder.name+'; see evidence/'+folder.name+'/input_admission.json; ' + json.dumps(issues, ensure_ascii=False))
    return result


def ordinary_case(req, spec, state, raw):
    if req.get('objects'):
        from .workspace_objects import case
        return case(req, spec, state, raw)
    from .workspace_scene import checked_faces, reference_vertices, expected_supports
    faces = checked_faces(req, state['positions'], state['triangles'])
    fixture = {k:req[k] for k in ('dt', 'steps', 'gravity', 'material', 'collision', 'native_parameters', 'stationary_tolerance_m')}
    fixture['case_id'] = 'cloth'
    return dict(fixture=fixture, expected=dict(vertices=reference_vertices(req), triangles=faces, fixed_ids=expected_supports(req)))


def inspect_initial(config, state, raw, components=None):
    """Trusted first snapshot, before integration; preserves any failed snapshot."""
    entry = config.get('task_input_check')
    if entry is None:
        return  # Legacy/exploratory jobs did not declare this task admission.
    req = entry['requirements']
    result = dict(version=VERSION, requirements_digest=entry['requirements_digest'],
        identity=config['identity'], state_digest=digest(state), raw_digest=digest(raw),
        status='INITIAL_STATE_REJECTED', scene_accepted=False, short_run_passed=False,
        scope='Declared initial input checks only; initialization, short-prefix and full-trajectory checks remain.')
    if 'effective_requirements_digest' in entry:
        if entry['effective_requirements_digest']!=digest(req):raise ValueError('effective initial requirements changed')
        result.update(effective_requirements_digest=entry['effective_requirements_digest'],
            experiment_role=entry['experiment_role'],parameter_probe_id=entry.get('parameter_probe_id'))
    try:
        if entry['version'] != VERSION or coverage(req) != req['input_admission']:
            raise ValueError('task checker coverage changed')
        mapping=entry.get('mapping_review')
        if req.get('mapping_review_required'):
            if not mapping:raise ValueError('missing frozen mapping review')
            wanted={r['asset']:r['loader'] for r in mapping['record']['assets']}
            loaded=components if components is not None else state.get('components',[])
            actual={c['asset']:c['loader'] for c in loaded}
            result['actual_loaders']=actual
            if len(actual)!=len(loaded) or actual!=wanted:
                raise ValueError('actual native loaders differ from the source-linked mapping review')
        if req['input_admission']['domain'] == 'ordinary':
            from .native_target_observation import BindingInspector
            case = ordinary_case(req, dict(native_assets=config['assets'], objects=config.get('objects')), state, raw)
            BindingInspector(case).inspect(state, raw, 0)
        else:
            from .workspace_garments import validate_parameter_stream
            validate_parameter_stream(req, [(state, raw)])
            if state['sequence'] != 0 or state['time'] != 0 or state.get('phase') != 'initialization':
                raise ValueError('garment requires a fresh initialization state')
            bodies = [c for c in state['components'] if c['kind']=='body']
            garments = [c for c in state['components'] if c['kind']=='garment']
            if len(bodies)!=1 or len(garments)!=1:
                raise ValueError('actual garment/body inventory differs')
            fixed = [c['vertex'] for c in state['constraints']]
            if sorted(fixed) != list(range(bodies[0]['range'][0], bodies[0]['range'][2])):
                raise ValueError('actual fixed set must contain only the registered body, not garment pins')
            # Native paper/rest/seam binding already ran in the garment port.
            # Do not apply static/motion gap, gravity-ramp or dt limits here.
            if not raw.get('initial_binding'):
                raise ValueError('missing actual paper/rest/seam binding')
        result['status'] = 'INITIAL_INPUTS_VERIFIED_NOT_SHORT_PASS'
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        result['error'] = type(exc).__name__ + ': ' + str(exc)
        immutable_json(Path(config['output'])/'initial_input_check.json', result)
        raise ValueError('INITIAL_INPUT_CHECK_REJECTED: ' + result['error']) from exc
    immutable_json(Path(config['output'])/'initial_input_check.json', result)
