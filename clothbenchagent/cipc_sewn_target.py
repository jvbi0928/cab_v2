"""Independent sewn target binding and checks, not a garment execution path.

The Agent-authored adapter remains the only native driver. This provider
matches fresh component provenance, source poses and retained caller-boundary
arrays, then evaluates disclosed stage conditions using owner measurements.
"""
import copy
from pathlib import Path
import numpy as np

from .contracts import strict_io
from .contracts.scene_package import digest,file_digest
from .cipc_sewn_observation import StreamInspector,FORMAT
from .cipc_sewn_audit import assets,envelope,exported_state,configured_parameters
from .cipc_mixed_observation import equal
from .cipc_mixed_target import Diagnostics as CounterDiagnostics
from .sewn_stage_checks import PhaseChecks,measurements

CAPABILITIES=['paper_rest_metric','weighted_stitches','prescribed_surface_all_vertices',
    'ordered_surface_poses','native_oipc_collision','bounded_same_session_stages','sewn_passive_readback']
ROLES=('paper_garment','prescribed_surface')


def initialization_policy(requirements):
    from .initialization_relaxation import POLICY
    return dict(version=POLICY,required=True,
        supported_strategies=['natural_decay','native_velocity_reset'],
        validation='existing_continuous_static_window',
        scope='Declare dissipation, native binding and withdrawal before execution; '
              'verify actual state changes and one unassisted quiet endpoint before the existing static window. '
              'Plan v2 treats the withdrawal step as an upper allowance, allowing observed early release. '
              'Restore target load before final withdrawal; assembly loading bounds are not acceptance tolerances. '
              'Native damping is not covered by this passive observation mapping.')


def validate_initialization_plan(plan,configuration):
    from .initialization_relaxation import validate_sewn_binding
    return validate_sewn_binding(plan,configuration)


def task_contract(requirements=None):
    from .workspace_submission_schema import adapter_task
    value=adapter_task();objects=value['properties']['objects']
    objects.update(minItems=2,maxItems=2,description='Exactly one paper_garment and one prescribed_surface; these are the selected adapter/observer role identifiers, not universal solver names.')
    objects['items']['properties']['role']=dict(enum=list(ROLES))
    return value


def object_bindings(task):
    from .workspace_proposal_contract import validate_value
    from .contracts.tool_feedback import ToolContractError
    validate_value(task['objects'],task_contract()['properties']['objects'],'adapter_exec',root='document.task.objects')
    if sorted(o['role'] for o in task['objects'])!=sorted(ROLES):
        raise ToolContractError('Exactly one object per declared sewn role is required',
            operation='adapter_exec',field='document.task.objects',code='INVALID_OBJECT_ROLE_COVERAGE',
            expected=dict(roles=list(ROLES),count_per_role=1),failure_scope='interface_input',
            attempted_operation_executed=False,next_action='Read native_api.task_contract and the selected read-only adapter source. Reuse assets; this is not a failed simulation.')


class Diagnostics(CounterDiagnostics):
    def __init__(self,binding=None):
        super().__init__(binding)
        for item in self.catalog.values():item['scope']='sewn triangle shell and prescribed surface implicit Euler'

    def capabilities(self):
        row=super().capabilities();row['adapter']='cipc-sewn-passive-diagnostics-v1'
        return row


def diagnostics(workspace):return Diagnostics(workspace.authority['adapter_target']['bundle_digest'])


def validate_environment(selection,environment):
    """Require finite sewn-reader non-interference, not merely a format label."""
    from .cipc_solver_policy import verify_installation
    base=verify_installation();preloads={v['module']:v['path'] for v in environment['preloads']}
    if preloads.get('JGSL')!=base['binary'] or environment['files'].get(base['binary'])!=base['binary_sha256']:
        raise ValueError('sewn target requires exact verified pristine numerical binary')
    for path,sha in selection.get('evidence',{}).items():
        if file_digest(path)!=sha:raise ValueError('owner environment evidence changed')
        row=strict_io.load(path,max_bytes=16*1024**2)
        if row.get('schema_version')!='cipc-sewn-reader-control-v1' or row.get('status')!='PASS_NONINTERFERENCE_ONLY':continue
        folder=Path(path).parent;plan=strict_io.load(folder/'plan.json')
        if (file_digest(folder/'plan.json')!=row['plan_sha256'] or
                plan['baseline']['binary_sha256']!=base['binary_sha256'] or
                plan['reader']!=preloads.get('CBAReadOnly') or
                plan['reader_sha256']!=environment['files'].get(plan['reader'])):continue
        if not row.get('evidence') or any(file_digest(p)!=h for p,h in row['evidence'].items()):
            raise ValueError('finite sewn reader control evidence changed')
        return dict(status='FINITE_SEWN_READER_NONINTERFERENCE_VERIFIED',report=path,sha256=sha,
            scope='Finite installation checks, not arbitrary garment or contact correctness.')
    raise ValueError('sewn target lacks finite source-bound reader non-interference evidence')


def coverage(req):
    from .workspace_garments import SCHEMA,CONTINUOUS_POLICY,check_policy
    if req.get('schema_version')!=SCHEMA or req.get('checking_policy_version')!=CONTINUOUS_POLICY:
        raise ValueError('TARGET_CHECK_COVERAGE_GAP: versioned continuous wearable requirements required')
    if req.get('initial_velocity')!=[0,0,0] or not req.get('items') or req['motion_frames']<3:
        raise ValueError('TARGET_CHECK_COVERAGE_GAP: fresh zero-velocity paper garment and motion tail required')
    check_policy(req,['pose_%d'%i for i in range(req['motion_frames'])])
    return dict(capabilities=CAPABILITIES,requirements_schema=req['schema_version'],
        scope='Fresh component lineage, paper/material/seam/pose binding, bounded stability and surface checks; passive caller-boundary evidence, not physical certification.')


def validate_schedule(req,value):
    from .adapter_schedule import validate
    from .stability_window import continuous_window_policy
    coverage(req);stages=validate(value['schedule'])['stages'];c=value['task']['configuration']
    object_bindings(value['task'])
    from .sewn_control_contract import VERSIONS,feedback,validate_feedback
    if c['configuration_version'] not in VERSIONS:raise ValueError('unknown sewn configuration mapping')
    if feedback(c):validate_feedback(c)
    if [s['id'] for s in stages]!=['initialization','static','motion']:
        raise ValueError('complete initialization/static/motion schedule required')
    first,static,motion=stages
    if first['completion']!='verified_condition' or static['completion']!='verified_condition' or motion['completion']!='count':
        raise ValueError('initialization and static require independent conditions; motion requires complete count')
    for s in stages[:2]:
        for key in ('min_steps','max_steps'):
            if c[s['id']][key]!=s[key]:raise ValueError('adapter/stage bounds differ')
    if not 0<first['dt']<=.1:raise ValueError('initialization interval exceeds disclosed execution envelope')
    # The adapter's nominal value initializes its Driver; every actual stage
    # has an explicit checked dt. Do not invent a physical-phase restriction
    # on a pre-integration default or confuse it with the requested interval.
    window=continuous_window_policy(req['dt'],req['static_seconds'],req['checking_policy']['maximum_settling_seconds'])
    if (static['dt']!=req['dt'] or static['min_steps']!=window['validation_steps'] or
            static['max_steps']!=window['maximum_steps']):
        raise ValueError('static schedule changed the single continuous stability window or cumulative allowance')
    if (motion['dt']!=req['dt'] or motion['min_steps']!=req['motion_frames'] or
            motion['max_steps']!=req['motion_frames'] or len(c['motion']['pose_assets'])!=req['motion_frames']):
        raise ValueError('exact requested source pose count and motion interval required')


def lineage(workspace,req,folder,spec,task):
    """Bridge path metadata only; never invent legacy numerical observations."""
    from .workspace_garments import component_lineage
    object_bindings(task)
    submitted=spec['adapter_target']['task'];used={o['asset'] for o in task['objects']}
    native={};aux={};parts=[];paths={}
    for aid,item in task['assets'].items():
        key=submitted['assets'][aid]['path'];paths[aid]=key
        if key in native or key in aux:raise ValueError('distinct native assets require distinct declared paths')
        entry=dict(path=str(strict_io.confined(folder/'inputs',item['path'][8:])),sha256=item['sha256'])
        (native if aid in used else aux)[key]=entry
    for obj in task['objects']:
        parts.append(dict(asset=paths[obj['asset']],kind='garment' if obj['role']=='paper_garment' else 'body'))
    bridge=dict(native_assets=native,auxiliary_assets=aux,_job=folder.name)
    result=component_lineage(workspace,req,bridge,dict(components=parts))
    if [paths[a] for a in task['configuration']['motion']['pose_assets']]!=result['motion_assets']:
        raise ValueError('adapter pose order differs from registered component lineage')
    return result


class Inspector:
    def __init__(self,workspace,folder,spec,manifest,task):
        from .workspace_decisions import execution_requirements
        from .workspace_garments import check_policy
        from .motion_diagnostics import MotionDiagnostics
        req=strict_io.load(workspace.root/'source/task/requirements.json');coverage(req)
        validate_schedule(req,spec['adapter_target'])
        self.req=execution_requirements(workspace,req,spec);req=self.req
        components=workspace.authority.get('components')
        if not components or not components.get('garment'):raise ValueError('owner geometry runtime unavailable')
        workspace.verify_component_observations()
        self.geometry_config=dict(python=components['garment']['python'],maximum_seconds=120)
        self.folder,self.task=folder,task;self.count=0;self.previous=None
        meshes=assets(task,folder/'inputs');self.meshes={o['id']:meshes[o['asset']] for o in task['objects']}
        c=task['configuration'];mat,native=configured_parameters(task)
        for key in mat:equal('committed material '+key,mat[key],req['material'][key])
        for key in native:equal('committed native parameter '+key,native[key],req['native_parameters'][key])
        if (c['gravity_m_per_s2']!=req['gravity'] or c['initial_velocity_m_per_s']!=req['initial_velocity'] or
                c['contact']['enabled'] is not True):raise ValueError('physical gravity/initial velocity/contact differs')
        self.lineage=lineage(workspace,req,folder,spec,task)
        self.policy=check_policy(req,self.lineage['motion_assets'])
        plan=spec['adapter_target'].get('initialization_plan')
        self.checks=PhaseChecks(self.policy,req['motion_frames'],plan,c['initialization']['max_steps'])
        self.native=StreamInspector(task,self.meshes,req['material'],req['native_parameters'],req['gravity'],
            [meshes[a] for a in c['motion']['pose_assets']],record_interventions=plan is not None)
        self.adapter=Diagnostics(workspace.authority['adapter_target']['bundle_digest'])
        self.screen=MotionDiagnostics(self.adapter.catalog)
        self.name=next(iter(manifest['execution']['observations']))
        self.geometry_identity=digest(dict(task=task,requirements=req,bundle=manifest,policy=self.policy))

    def consume(self,row):
        from .native_geometry import payload,observe_cached
        if row['seq']!=self.count:raise ValueError('noncontiguous retained sewn target')
        raw=envelope(row,self.folder/'snapshots',self.name)
        state=self.native.consume(raw,row['seq'],row['command'])
        exported_state(row,self.folder/'snapshots',state)
        cloth=self.native.cloth;body=self.native.body;mesh=self.meshes[cloth['object_id']]
        metrics=measurements(state,self.previous,cloth,body,mesh)
        native=raw['after'];seams=[ids+[r] for ids,r in zip(native['stitches'],native['stitch_ratio'])]
        query=payload(dict(node_count=len(state['positions']),nodes=[dict(position=p) for p in state['positions']],
            triangles=[[i]+f for i,f in enumerate(state['triangles'])]),state['components'],seams,self.policy['geometry_seam_tolerance_m'])
        geometry=observe_cached(self.geometry_config,query,self.folder/'sewn_geometry'/('%06d'%self.count),
            self.geometry_identity,self.count,120)
        nominal=np.asarray(state['masses'])[:,None]*self.req['gravity']
        from .sewn_control_contract import feedback,stiffness_in_bounds
        config=self.task['configuration'];stiffness=native['driver_fields']['k_stitch']
        sewn_control=(stiffness_in_bounds(config,stiffness) if feedback(config) else
            stiffness==config['sewing']['target_stiffness_n_per_m'])
        full=bool(np.allclose(np.asarray(native['body_force']).reshape((-1,3)),nominal,rtol=1e-9,atol=1e-12) and sewn_control)
        self.checks.consume(state,metrics,geometry,full)
        state['garment_measurements']=metrics
        state['geometry_check']=dict(status=geometry['status'],input_sha256=geometry['input_sha256'],
            geometry=geometry.get('geometry'),scope=geometry.get('scope'))
        metric,_=self.screen.consume(self.adapter.adapt(state,raw,self.folder.name))
        self.previous=copy.deepcopy(state);self.count+=1
        return state,raw,metric

    def stage_ready(self,stage,step):return self.checks.stage_ready(stage,step)

    def stage_outcome(self,stage,step):return self.checks.stage_outcome(stage,step)

    def short_ready(self,index,minimum,total):return self.checks.short_ready(minimum)

    def summary(self,expected):
        row=self.checks.summary(expected)
        row.update(component_lineage=self.lineage,diagnostic_status=self.screen.status,
            diagnostic_coverage=self.screen.coverage,flags=self.screen.flags,solver_activity=self.screen.activity.summary(),
            native_state_checks=dict(states=self.count,time_s=self.native.time,
                initialization_controls=self.native.initialization_controls,strain_updates=self.native.strain_updates,
                consumed_input_witness=False),
            observation_origin='candidate_passive_reader_with_independent_array_checks',
            limitations=['No native residual, stopping decision, contact pair identity or energy certificate.',
                'Exact-predicate surface intersections do not establish closed-body containment or aesthetic fit.'])
        return row
