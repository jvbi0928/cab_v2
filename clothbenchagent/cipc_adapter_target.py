"""Independent C-IPC target checks, never a target driver or asset generator.

This provider deliberately admits only the presently checked shell domain.
Additional solvers/domain checks belong to separate owner providers; their
absence is an explicit capability gap, not an Agent restriction disguised as
universal physics. Native configuration remains authored by the internal Agent.
"""
from pathlib import Path
from .contracts import strict_io
from .contracts.scene_package import file_digest
from .adapter_observation_validation import normalize,FORMAT


def diagnostics(workspace):
    from .cipc_diagnostic_adapter import CipcDiagnostics
    class QualifiedReaderDiagnostics(CipcDiagnostics):
        def capabilities(self):
            row=super().capabilities()
            row.update(binding_status='QUALIFIED_CANDIDATE_READER',
                scope='Finite-qualified fresh shell reader, not an unforgeable native channel; no volume/sewing capability.',
                observation_origin='qualified_candidate_reader_not_unforgeable_native_channel')
            return row
    return QualifiedReaderDiagnostics(binding=dict(bundle_digest=workspace.authority['adapter_target']['bundle_digest'],
        identity=dict(port_id='cipc-upstream-readonly-shell-state-v1')))


def coverage(req):
    from .cipc_adapter_base_validation import CAPABILITIES
    if (req.get('schema_version') not in ('workspace-shell-requirements-v1','workspace-shell-requirements-v2') or
            req.get('objects') or req.get('initial_velocity')!=[0,0,0] or
            req.get('mode')!='dynamic_constraint' or req.get('geometry',{}).get('shape')!='rectangle'):
        raise ValueError('TARGET_CHECK_COVERAGE_GAP: fresh constrained rectangular shell only')
    if type(req.get('collision')) is not bool:
        raise ValueError('explicit collision requirement required')
    caps=list(CAPABILITIES)
    if req['collision']:caps.append('oipc_shell_self_collision')
    return dict(capabilities=sorted(caps),requirements_schema=req['schema_version'],
        scope='Geometry/supports/zero velocity/material/gravity/time/native continuity and declared collision; no full physics certificate.')


class Inspector:
    def __init__(self,workspace,folder,spec,manifest,task):
        from .workspace_scene import reference_vertices,checked_faces,expected_supports
        from .workspace_decisions import execution_requirements
        from .repository_probe_fixtures import _permutation
        from .cipc_adapter_reference import validate_task
        from .native_target_observation import BindingInspector
        from .cipc_diagnostic_adapter import CipcMotionScreen
        req=strict_io.load(workspace.root/'source/task/requirements.json');coverage(req)
        declared=req.get('input_admission',{}).get('objects',[])
        if declared and {v['id'] for v in task['objects']}!={v['object_id'] for v in declared}:
            raise ValueError('target object identities differ from independent requirements')
        effective=execution_requirements(workspace,req,spec)
        asset=task['assets'][task['objects'][0]['asset']]
        mesh=strict_io.confined(folder/'inputs',asset['path'][len('/inputs/'):])
        self.geometry=validate_task(task,mesh)
        vertices=self.geometry['vertices'];faces=self.geometry['faces']
        mapped=checked_faces(req,vertices,faces)
        mapping=_permutation(reference_vertices(req),vertices)
        c=task['configuration']
        if (sorted(mapping[i] for i in c['fixed_vertex_ids'])!=expected_supports(req) or
                c['gravity_m_per_s2']!=req['gravity'] or c['nominal_time_step_s']!=req['dt'] or
                c['collision_enabled']!=req['collision'] or c['initial_velocity_m_per_s']!=req['initial_velocity']):
            raise ValueError('adapter input changes independent target constraints/gravity/clock/collision/velocity')
        fixture={k:effective[k] for k in ('dt','steps','gravity','material','collision','native_parameters','stationary_tolerance_m')}
        fixture['case_id']=task['objects'][0]['id']
        self.binding=BindingInspector(dict(fixture=fixture,expected=dict(vertices=reference_vertices(req),triangles=mapped,
            fixed_ids=expected_supports(req))))
        self.screen=CipcMotionScreen();self.previous=None;self.task=task;self.folder=folder
        self.steps=spec['adapter_target']['step_sizes'];self.name=next(iter(manifest['execution']['observations']))
        self.count=0;self.issues=[];self.first=None;self.last=None

    def decode(self,row):
        from .artifact_geometry import read
        from .repository_adapter_runtime import INITIAL_EXPORT_ATOL_M,INITIAL_EXPORT_RTOL
        info=row['observations'][self.name]
        if info['format']!=FORMAT:raise ValueError('wrong target readback format')
        path=strict_io.confined(self.folder/'snapshots',info['retained_path'])
        if file_digest(path)!=info['sha256']:raise ValueError('readback identity changed')
        state,raw=normalize(strict_io.load(path,max_bytes=32*1024**2))
        out=row['objects'][self.task['objects'][0]['id']]
        path=strict_io.confined(self.folder/'snapshots',out['retained_path'])
        if file_digest(path)!=out['sha256']:raise ValueError('target export changed')
        geo=read(path,out['format'])
        if geo['faces']!=state['triangles'] or len(geo['vertices'])!=len(state['positions']):
            raise ValueError('export/readback topology mismatch')
        if any(abs(a-b)>INITIAL_EXPORT_ATOL_M+INITIAL_EXPORT_RTOL*abs(b)
                for v,w in zip(geo['vertices'],state['positions']) for a,b in zip(v,w)):
            raise ValueError('export/readback coordinates mismatch')
        if abs(state['time']-row['reported_time'])>1e-12:raise ValueError('export/readback time mismatch')
        return state,raw

    def consume(self,row):
        from .cipc_adapter_reference import observed_checks
        state,raw=self.decode(row);index=self.count
        if row['seq']!=index:raise ValueError('noncontiguous target prefix')
        if self.first is None:self.first=state
        self.last=state
        errors=[]
        try:self.binding.inspect(state,raw,index)
        except (ValueError,KeyError,TypeError,IndexError) as exc:errors.append(str(exc))
        checks=observed_checks(state,raw,self.task['configuration'],self.geometry,self.steps,index,self.previous)
        errors.extend(checks['failures'])
        if errors and len(self.issues)<20:self.issues.append(dict(step=index,errors=errors[:32]))
        self.previous=state;self.count+=1
        metric,_=self.screen.consume(dict(run_id=self.folder.name,length_unit='m',coordinate_space='world',
            time=state['time'],integration_trace=raw['trace'],native_terminated=state['terminated'],
            native_snapshot=raw['snapshot'],components=[dict(object_id=self.task['objects'][0]['id'],vertex_count=len(state['positions']))]))
        return state,raw,metric

    def summary(self,expected):
        issues=list(self.issues)
        if self.count!=expected:issues.append(dict(error='incomplete state coverage',actual=self.count,expected=expected))
        return dict(status='BINDING_REJECTED' if issues else 'TARGET_BINDING_VERIFIED',issues=issues,
            states=self.count,expected_states=expected,diagnostic_status=self.screen.status,
            diagnostic_coverage=self.screen.coverage,flags=self.screen.flags,
            solver_activity=self.screen.activity.summary(),maximum_fixed_drift_m=self.binding.max_stationary,
            scene_accepted=False,physics_certified=False,
            observation_origin='qualified_candidate_reader_not_unforgeable_native_channel')
