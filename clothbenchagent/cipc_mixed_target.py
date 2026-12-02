"""Independent mixed-shell/volume target observation provider.

Geometry/intent checks consume independently extracted requirements. Native
array checks consume the internally authored adapter's passive observations.
This code never constructs a native driver or chooses physical parameters.
"""
from .contracts import strict_io
from .contracts.scene_package import file_digest
from .cipc_mixed_observation import StreamInspector,equal,FORMAT
from .motion_diagnostics import MotionDiagnostics,key
from .diagnostic_contract import validate_catalog,measurement

CAPABILITIES=['external_triangle_shell','external_tetrahedral_volume','stationary_vertex_constraints',
              'dynamic_shell_volume','passive_storage_readback','same_session_step_control']


class Diagnostics:
    def __init__(self,binding=None):
        self.binding=binding
        def item(quantity,definition,availability='supported',reason=None):
            result=dict(quantity=quantity,unit='1',definition=definition,value_type='integer',norm='none',
                normalization='none',stage='returned_native_step',scope='mixed shell/volume implicit Euler',
                source='Pinned upstream counter.txt plus separately pinned passive native storage copies',
                availability=availability,nonnegative=True)
            if reason:result['reason']=reason
            return result
        self.catalog=validate_catalog(dict(
            iterations=item('nonlinear_iteration_count','Upstream completion-log PNIter for this step, not a linear residual.'),
            contact_stencil_count=item('cipc_contact_stencil_count','Native aggregate stencil count; no object-pair identity.'),
            convergence=item('algorithm_convergence','Stopping decision is not exposed by this passive reader.',
                'unsupported','Native iterations and returned states do not establish convergence.'),
            residual=item('native_solver_residual','No residual norm or stopping variable readback.',
                'unsupported','Do not infer a residual from positions or iteration counts.')))

    def capabilities(self):
        return dict(schema_version='solver-diagnostic-capabilities-v1',adapter='cipc-mixed-passive-diagnostics-v1',
            binding=self.binding,binding_status='SOURCE_BOUND_CANDIDATE_READER',catalog=self.catalog,
            observation_origin='candidate_passive_reader_with_independent_array_checks',
            scope='Returned native storage and aggregate logs, not an unforgeable integrator-entry witness.',
            limits=['No direct native pair identity','No solver residual/convergence or total-energy certificate'])

    def parameters(self,state,raw):
        return {k:v for k,v in raw['after']['driver_fields'].items() if k not in ('t','dt','PNIterCount')}

    def adapt(self,state,raw,job):
        i=state['sequence'];c=state['last_native_counter'];values={}
        for name in ('iterations','contact_stencil_count'):
            values[name]=measurement(self.catalog,name,c[name]) if i and c[name] is not None else measurement(
                self.catalog,name,status='not_applicable',reason='No completed solve at initial sample or collision disabled.')
        return dict(run_id=job,sequence=i,time=state['time'],length_unit='m',time_unit='s',coordinate_space='world',
            vertex_ids=list(range(len(state['positions']))),topology_identity=key([state['triangles'],state['tetrahedra']]),
            positions=state['positions'],velocities=state['velocities'],masses=state['masses'],forces=state['forces'],
            constraints=state['constraints'],numerical=values,
            integration_activity=dict(source='Upstream completion log checked against returned passive arrays; not C++ entry instrumentation',
                integrator_calls=state['completed_solve_loops'],dt_s=raw['after']['driver_fields']['dt'] if i else None,
                nonlinear_iterations=c['iterations'] if i else None,terminated=None))

    def decorate(self,row,flags,previous):pass


def diagnostics(workspace):return Diagnostics(workspace.authority['adapter_target']['bundle_digest'])


def coverage(req):
    if req.get('schema_version')!='workspace-object-requirements-v2' or req.get('initial_velocity')!=[0,0,0]:
        raise ValueError('TARGET_CHECK_COVERAGE_GAP: mixed initial-flat shells and tet spheres require independent v2 requirements')
    if not req.get('objects') or any(p['shape'] not in ('rectangle','solid_sphere') for p in req['objects']):
        raise ValueError('TARGET_CHECK_COVERAGE_GAP: no mixed target oracle for this shape')
    if not any(p['shape']=='rectangle' for p in req['objects']):raise ValueError('at least one shell required')
    return dict(capabilities=CAPABILITIES,requirements_schema=req['schema_version'],
        scope='Source-bound passive observations, independent input matching, sampled contact and complete trajectory checks; not physics certification.')


class Inspector:
    def __init__(self,workspace,folder,spec,manifest,task):
        from .workspace_decisions import execution_requirements
        from .workspace_scene import checked_faces,reference_vertices,expected_supports
        from .repository_probe_fixtures import _permutation
        from .artifact_geometry import read
        from .tet_sphere import audit_tet_sphere
        from .asset_formats import inspect_mesh
        req=strict_io.load(workspace.root/'source/task/requirements.json');coverage(req)
        self.req=execution_requirements(workspace,req,spec);req=self.req
        self.folder=folder;self.task=task;self.steps=spec['adapter_target']['step_sizes']
        if self.steps!=[req['dt']]*req['steps']:raise ValueError('execution clock differs from committed source-linked clock')
        wanted={p['object_id']:p for p in req['objects']};configs={p['object_id']:p for p in task['configuration']['objects']}
        if {o['id'] for o in task['objects']}!=set(wanted) or set(configs)!=set(wanted):
            raise ValueError('native task object identities differ from independently extracted requirements')
        meshes={};self.faces={};self.object_reports=[]
        for obj in task['objects']:
            oid=obj['id'];p=wanted[oid];asset=task['assets'][obj['asset']]
            mesh=read(strict_io.confined(folder/'inputs',asset['path'][len('/inputs/'):]),asset['format']);meshes[oid]=mesh
            if p['shape']=='rectangle':
                if obj['role']!='deformable_shell':raise ValueError('rectangle must load as a shell')
                checked_faces(p,mesh['vertices'],mesh['faces']);mapping=_permutation(reference_vertices(p),mesh['vertices'])
                required=set(expected_supports(p));pins=sorted(i for i,j in mapping.items() if j in required)
                self.faces[oid]=mesh['faces']
            else:
                if obj['role']!='deformable_volume':raise ValueError('deformable solid must load a volume mesh')
                g=p['geometry'];centered=[[x-y for x,y in zip(v,g['center'])] for v in mesh['vertices']]
                audit_tet_sphere(dict(vertices=centered,faces=[],tets=mesh['tets']),g['radius'],g['subdivisions'])
                if p['mode'] not in ('static','free_dynamics'):raise ValueError('unsupported partially constrained volume')
                pins=list(range(len(mesh['vertices']))) if p['mode']=='static' else []
                self.faces[oid]=inspect_mesh(mesh,'tet')['surface_faces']
            if sorted(configs[oid]['fixed_vertex_ids'])!=pins:raise ValueError('native task constraints differ for '+oid)
            self.object_reports.append(dict(object_id=oid,vertices=len(mesh['vertices']),surface_triangles=len(self.faces[oid]),fixed_vertices=len(pins)))
        c=task['configuration'];mat=req['material'];contact=c['contact'];native=req['native_parameters']
        if c['gravity_m_per_s2']!=req['gravity'] or c['initial_velocity_m_per_s']!=req['initial_velocity'] or contact['enabled']!=req['collision']:
            raise ValueError('task gravity/initial velocity/collision differs from user requirement')
        equal('committed nominal clock',c['nominal_time_step_s'],req['dt'])
        for source,target in [('density','mass_density_kg_per_m3'),('youngs_modulus','young_modulus_pa'),
                              ('poisson_ratio','poisson_ratio'),('thickness','thickness_m'),('bending_multiplier','bending_stiffness_multiplier')]:
            equal('committed shell material '+source,c['shell_material'][target],mat[source])
        strain=c['shell_material'].get('strain_limiting')
        if not strain:raise ValueError('source-selected strain limiting must be mapped through the adapter configuration')
        # The neutral material contract specifies the upper stretch limit,
        # not the solver's lower limit or activation thresholds. The Agent
        # selects those remaining controls in the immutable adapter task;
        # StreamInspector checks their actual readback without inventing
        # hidden owner defaults for them.
        equal('committed upper strain limit',strain['limit'][0],mat['strain_limit'])
        equal('committed strain stiffness',strain['stiffness'],native['kappa_s'])
        for name,key_ in [('mu','friction_coefficient'),('offset','surface_offset_m')]:equal('committed contact '+name,contact[key_],native[name])
        equal('committed activation',contact['barrier_activation_distance_m']**2,native['dhat2'])
        if req.get('volume_material'):
            for source,target in [('density','mass_density_kg_per_m3'),('youngs_modulus','young_modulus_pa'),('poisson_ratio','poisson_ratio')]:
                equal('committed volume '+source,c['volume_material'][target],req['volume_material'][source])
        self.native=StreamInspector(task,meshes,self.steps);self.adapter=Diagnostics();self.screen=MotionDiagnostics(self.adapter.catalog)
        self.name=next(iter(manifest['execution']['observations']));self.count=0;self.issues=[]
        self.contacts=[];self.contact_first={};self.contact_rows=[]
        for relation in req.get('relations',[]):
            ids=[next(oid for oid in wanted if oid.startswith(g+'_')) for g in relation['groups']]
            if relation['kind']=='contact':
                if len(ids)!=2:raise ValueError('contact must identify two objects')
                self.contacts.append(tuple(ids))
            elif relation['kind']=='initial_alignment':
                centers=[wanted[oid]['geometry']['center'] for oid in ids]
                if any(abs(p[k]-centers[0][k])>req['geometry_tolerance_m'] for p in centers for k in (0,2)):
                    raise ValueError('initial center alignment differs')

    def consume(self,row):
        from .artifact_geometry import read
        from .sampled_contact import within_distance
        info=row['observations'][self.name]
        if info['format']!=FORMAT or row['seq']!=self.count:raise ValueError('wrong or discontinuous passive target evidence')
        path=strict_io.confined(self.folder/'snapshots',info['retained_path'])
        if file_digest(path)!=info['sha256']:raise ValueError('passive observation changed')
        envelope=strict_io.load(path,max_bytes=64*1024**2)
        state=self.native.consume(envelope,row['seq']);parts=state['components'];display=[];points={}
        equal('reported/native time',row['reported_time'],state['time'])
        for part in parts:
            oid=part['object_id'];out=row['objects'][oid];path=strict_io.confined(self.folder/'snapshots',out['retained_path'])
            if file_digest(path)!=out['sha256']:raise ValueError('object export changed')
            mesh=read(path,out['format']);a,b=part['vertex_range'];ta,tb=part['triangle_range'];va,vb=part['tetrahedron_range']
            points[oid]=state['positions'][a:b];equal('export/readback '+oid,mesh['vertices'],points[oid])
            if mesh['faces']!=[[i-a for i in f] for f in state['triangles'][ta:tb]] or mesh['tets']!=[[i-a for i in t] for t in state['tetrahedra'][va:vb]]:
                raise ValueError('export/passive topology differs')
            kind='volume' if vb>va else 'shell';es,ee=(va,vb) if kind=='volume' else (ta,tb)
            display.append(dict(object_id=oid,kind=kind,range=[a,es,b,ee]))
        if row['seq'] and state['contact_stencil_count']:
            for pair in self.contacts:
                if pair in self.contact_first:continue
                left,right=pair
                witness=within_distance(points[left],self.faces[left],points[right],self.faces[right],
                    self.task['configuration']['contact']['barrier_activation_distance_m'])
                if witness is not None:
                    self.contact_first[pair]=row['seq'];self.contact_rows.append(dict(subjects=list(pair),step=row['seq'],
                        time_s=state['time'],native_total_stencils=state['contact_stencil_count'],native_pair_identity=None,geometry=witness))
        raw=envelope['after'];state.update(components=display,
            forces=[raw['body_force'][i:i+3] for i in range(0,len(raw['body_force']),3)],
            last_native_counter=self.native.counters[-1] if row['seq'] else None)
        metric,_=self.screen.consume(self.adapter.adapt(state,envelope,self.folder.name))
        self.count+=1
        return state,envelope,metric

    def short_ready(self,index,minimum,total):
        # The requested prefix is a minimum. Continue normal computation to a
        # required interaction plus one returned step; do not stop too early
        # and blame the still-falling body for "missing contact".
        return index>=minimum and (all(p in self.contact_first and index>self.contact_first[p] for p in self.contacts) or index==total)

    def summary(self,expected):
        issues=list(self.issues)
        if self.count!=expected:issues.append(dict(error='incomplete state coverage'))
        for pair in self.contacts:
            if pair not in self.contact_first or self.count-1<=self.contact_first[pair]:
                issues.append(dict(error='required sampled contact and subsequent solve not established',subjects=list(pair)))
        return dict(status='BINDING_REJECTED' if issues else 'TARGET_BINDING_VERIFIED',issues=issues,
            states=self.count,expected_states=expected,object_reports=self.object_reports,contact_evidence=self.contact_rows,
            diagnostic_status=self.screen.status,diagnostic_coverage=self.screen.coverage,flags=self.screen.flags,
            solver_activity=self.screen.activity.summary(),maximum_fixed_drift_m=self.native.max_fixed_drift,
            native_state_checks=self.native.summary(),scene_accepted=False,physics_certified=False,
            observation_origin='candidate_passive_reader_with_independent_array_checks')
