"""Pre-run engineering protocols for three exposed, non-MSC mechanisms.

Owner supplies semantics/checks; real providers author recipes and native
candidates. This is NOT a test of arbitrary text-to-protocol compilation.
"""
import copy
import math

from clothbenchagent.contracts.scene_package import digest, validate_scene_package
from clothbenchagent.scene_verifier.predicates import validate_check
from tools.run_cipc_gallery_pilot import material
from tools.gallery_extended_specs import matrix

CASES = ('two_pins', 'sphere_drape', 'incline_slide')
DESCRIPTIONS = {
    'two_pins': '生成一块竖直的正方形布，只固定最上方左右两个角点，其余顶点自由，在重力下悬挂。固定的是两个点，不是两片区域，也不是整条边。',
    'sphere_drape': '生成水平正方形布和一个固定球形障碍物，布在球的正上方自由下落并发生曲面接触。球是固定接触面，不是弹性球；布不能预制成动画。',
    'incline_slide': '生成一块平行于斜面的正方形布和一个固定的圆角斜台，布料从斜台上方静止释放，在重力和摩擦下发生接触及向下坡方向的运动。不给布施加规定速度。',
}


def specification(case):
    if case not in CASES: raise ValueError('unknown development mechanism')
    n = 80
    cloth = {'object_id':'cloth','kind':'cloth','shape':'rectangle','size':[1.,1.],
             'segments':[n,n],'matrix':matrix((0,1.,0)),'mode':'free_dynamics'}
    objects = [cloth]
    mat = material()
    if case == 'two_pins':
        cloth.update(mode='dynamic_constraint', matrix=[[1,0,0,0],[0,0,-1,1],[0,1,0,0],[0,0,0,1]])
    elif case == 'sphere_drape':
        objects.append({'object_id':'sphere','kind':'rigid_surface','shape':'sphere','radius':.25,
                        'segments':64,'rings':32,'matrix':matrix((0,.5,0)),'mode':'static'})
    else:
        angle = math.radians(25)
        cloth['matrix'] = matrix((-.085*math.sin(angle), .5+.085*math.cos(angle),0),angle)
        objects.append({'object_id':'incline','kind':'rigid_surface','shape':'rounded_box','size':[3.,.12,2.],
            'rounding_radius':.025,'rounding_segments':6,'mesh_profile':'rounded-box-surface-v1',
            'matrix':matrix((0,.5,0),angle),'mode':'static'})
        mat['mu'] = .2
    return {'schema_version':'shell-expansion-spec-v1','case_id':case,'objects':objects,'material':mat,
        'fixed_cloth_vertex_ids':[0,n] if case=='two_pins' else [],
        'steps':{'loaded':0,'probe':5,'formal':60},'dt':.02,'cloth_vertices':6561,'cloth_triangles':12800,
        'geometry_tolerance_m':1e-6,'static_drift_tolerance_m':1e-10,'motion_witness_m':.001,
        'minimum_free_disk_bytes':5*1024**3,'output_limit_bytes':1024**3,
        'scope':'Engineering integration; exposed scene families, no held-out accuracy or speed claims.',
        'material_basis':'Retain accepted 20261009 S02 two-pin and fine-gallery development profile; native preset is not measured fabric truth.',
        'parameter_selection':'Predeclared engineering reuse, no outcome-dependent material or geometry tuning.'}


def cloth_reference(obj):
    """Independent grid enumeration; no producer code or output is consumed."""
    nx,nz = obj['segments']; width,depth = obj['size']; transform = obj['matrix']
    vertices,faces = [],[]
    for j in range(nz+1):
        for i in range(nx+1):
            local = [(i/nx-.5)*width,0.,(j/nz-.5)*depth]
            vertices.append([sum(transform[k][a]*local[a] for a in range(3))+transform[k][3] for k in range(3)])
    for j in range(nz):
        for i in range(nx):
            a=j*(nx+1)+i
            faces.extend([[a,a+nx+1,a+1],[a+1,a+nx+1,a+nx+2]])
    return {'selector':{'role':obj['object_id'],'index':0},'vertices':vertices,'faces':faces,'tets':[]}


def analytic_parameters(obj):
    if obj['shape']=='sphere':
        radius=obj['radius']; size=[2*radius]*3; count=obj['segments']*(obj['rings']-1)+2
    else:
        # Count is a tessellation convention, not a reference surface. Surface
        # residual/extent checks use independent analytic equations.
        from clothbenchagent.rounded_box import generate_rounded_box
        radius=obj['rounding_radius']; size=obj['size']
        count=len(generate_rounded_box(size,radius,obj['rounding_segments'])[0])
    return {'shape':obj['shape'],'center':[row[3] for row in obj['matrix'][:3]],
        'rotation':[row[:3] for row in obj['matrix'][:3]],'size':size,'radius':radius,
        'vertex_count':count,'tolerance':1e-6,'unit':'m'}


def protocol(case, request_id):
    spec=specification(case); source='shell_expansion_engineering_20261104'
    import json
    text=(DESCRIPTIONS[case]+' 所有素材从零生成，不导入旧网格；布网格为80×80个小格，每格两个三角形，'
          '共6561个顶点和12800个三角形。沿用已验收画面的开发材料，不代表实测织物标定。'
          '探测0.1秒，正式仿真1.2秒，时间步0.02秒，初速度为零。'
          '尺寸、坐标和开发验收细则在运行前指定如下；模型不能修改这些条件来求通过：'+
          json.dumps(spec,ensure_ascii=False,sort_keys=True))
    request={'schema_version':'production-request-v1','request_id':request_id,'original_text':text,
             'units':'m-s-kg','up_axis':'y','handedness':'right','source_refs':[source]}
    roles={o['object_id']:{'count':1,'mode':o['mode'],'representations':[o['kind']],'source_refs':[source]} for o in spec['objects']}
    checks=[]
    def add(cid,predicate,stage,subjects,parameters,evidence,requirement,version='1.0'):
        checks.append({'check_id':cid,'predicate_id':predicate,'predicate_version':version,'stage':stage,'phase_ref':stage,
            'subjects':subjects,'parameters':parameters,'evidence_requirements':evidence,'requirement_refs':[requirement],
            'mandatory':True,'dependencies':[],'source_refs':[source]})
    for stage in ('loaded','probe','formal'):
        add(stage+'_inventory','object.inventory',stage,list(roles),{},['object_state'],'objects')
        add(stage+'_finite','numerical.finite_state',stage,list(roles),
            {'fields':['position','velocity','mass','body_force']},['numerical_state'],'finite_states')
        for obj in spec['objects']:
            oid=obj['object_id']
            if obj['mode']=='dynamic_constraint':
                add(stage+'_'+oid+'_constraints','boundary.selection',stage,[oid],
                    {'vertex_ids':spec['fixed_cloth_vertex_ids'],'constraint_type':'dirichlet'},['constraint'],'constraints')
                if stage!='loaded':
                    add(stage+'_pins_hold','boundary.stationary',stage,[oid],
                        {'vertex_ids':spec['fixed_cloth_vertex_ids'],'tolerance':1e-10,'unit':'m'},['vertex_positions'],'constraints')
            else:
                add(stage+'_'+oid+'_constraints','boundary.component_selection',stage,[oid],
                    {'selection':'all' if obj['mode']=='static' else 'none','constraint_type':'dirichlet'},
                    ['constraint','vertex_positions'],'constraints')
                if obj['mode']=='static' and stage!='loaded':
                    add(stage+'_'+oid+'_stationary','boundary.component_stationary',stage,[oid],
                        {'tolerance':1e-10,'unit':'m'},['vertex_positions'],'constraints')
        if stage!='loaded':
            add(stage+'_coverage','evidence.coverage',stage,list(roles),{'kind':'vertex_positions'},['vertex_positions'],'finite_states')
    for obj in spec['objects']:
        oid=obj['object_id']
        add('loaded_'+oid+'_mesh','geometry.mesh_validity','loaded',[oid],
            {'representation':'shell' if obj['kind']=='cloth' else obj['kind'],'unit':'m'},['vertex_positions','mesh_topology'],'geometry')
        if obj['kind']=='cloth':
            add('loaded_'+oid+'_geometry','geometry.reference_shape','loaded',[oid],
                {'references':[cloth_reference(obj)],'tolerance':1e-6,'unit':'m'},['vertex_positions','mesh_topology'],'geometry')
        else:
            add('loaded_'+oid+'_shape','geometry.analytic_surface','loaded',[oid],analytic_parameters(obj),['vertex_positions'],'geometry')
    add('formal_gravity_motion','motion.displacement','formal',['cloth'],
        {'axis':'y','sign':-1,'minimum':.001,'maximum':2.,'unit':'m','reduction':'excursion','center_definition':'bbox_center'},['position'],'response')
    if case=='incline_slide':
        add('formal_downhill_motion','motion.displacement','formal',['cloth'],
            {'axis':'x','sign':-1,'minimum':.001,'maximum':2.,'unit':'m','reduction':'net','center_definition':'bbox_center'},['position'],'response')
    for obj in spec['objects'][1:]:
        oid=obj['object_id']; pairs=[[{'role':'cloth','index':0},{'role':oid,'index':0}]]
        add('formal_contact_'+oid,'interaction.contact_occurrence','formal',['cloth',oid],
            {'metric':'ipc_final_constraint_count','threshold':0,'scope':'sampled','pairs':pairs},['contact'],'contact','1.1')
        add('formal_pair_coverage_'+oid,'evidence.pair_coverage','formal',['cloth',oid],
            {'metric':'ipc_final_constraint_count','pairs':pairs},['contact'],'contact')
    mat=spec['material']; c=mat['cloth']; lam=c['youngs_modulus']*c['poisson_ratio']/(1-c['poisson_ratio']**2)
    shear=c['youngs_modulus']/(2*(1+c['poisson_ratio']))
    parameters=[('configured_dt',mat['dt'],'s'),('total_mass',c['density']*c['thickness'],'kg'),
        ('shell_thickness',c['thickness'],'m'),('shell_bending_multiplier',c['bending_multiplier'],'1'),
        ('collision_enabled',1,'1'),('uniform_friction_mu',mat['mu'],'1')]
    for axis,value in zip('xyz',mat['gravity']):
        for end in ('min','max'):
            parameters.extend([('body_force_per_mass_'+axis+'_'+end,value,'m/s2'),('velocity_'+axis+'_'+end,0.,'m/s')])
    for name,value in (('lame_lambda',lam),('shear_mu',shear)):
        parameters.extend([(name+'_min',value,'Pa'),(name+'_max',value,'Pa')])
    for name,value,unit in parameters:
        add('loaded_'+name,'physics.parameter_range','loaded',['cloth'],
            {'parameter':name,'minimum':value-1e-8,'maximum':value+1e-8,'unit':unit},['effective_parameter'],'physics')
    for name,value,unit in (('integrator_dt',mat['dt'],'s'),('integrator_uniform_friction_mu',mat['mu'],'1'),('integrator_collision_enabled',1,'1')):
        add('formal_'+name,'physics.parameter_range','formal',['cloth'],
            {'parameter':name,'minimum':value-1e-8,'maximum':value+1e-8,'unit':unit},['effective_parameter'],'physics')
    ids=sorted({r for row in checks for r in row['requirement_refs']})
    package={'schema_version':'1.0','package_id':'shell_expansion_'+case,'package_version':'0.1.0','definition_status':'draft',
        'notes':'Owner-frozen development semantics; autonomous model recipe and mapping, not arbitrary text compilation or held-out evaluation.',
        'sources':{source:{'kind':'development_protocol','visibility':'construction','description':text,
            'tolerance_basis':'1e-6 m float32 geometry; 1e-10 m stationary targets; 1 mm motion existence only, not physical-trajectory accuracy.'}},
        'parameters':{},'roles':roles,'requirements':[{'requirement_id':r,'mandatory':True,'source_refs':[source]} for r in ids],
        'phases':{stage:{'stage':stage,'start':.02 if stage=='formal' else 0.,'end':spec['steps'][stage]*.02,
            'time_unit':'s','max_sample_gap':.020000000001,'time_tolerance':1e-12,'dependencies':[],'source_refs':[source]}
            for stage in ('loaded','probe','formal')},'checks':checks,'assets':[],'references':[],'metrics':[],
        'access':{'cohort':'shared_task','construction_asset_ids':[]},
        'budgets':{'max_repair_attempts':3,'max_solver_executions':9,'max_solver_seconds':5400,
                   'max_agent_calls':6,'max_agent_seconds':3600}}
    review=validate_scene_package(package)
    if not review['definition_valid']: raise ValueError(str(review['issues']))
    for check in checks: validate_check(check)
    ref=cloth_reference(spec['objects'][0]); points=ref['vertices']
    intent={'request_digest':digest(request),'reviewer':'engineering owner under approved development scope, not independent paper adjudication',
        'approval':'confirmed','requirements':[{'requirement_id':r,'source_span':[0,len(text)],'kind':'evidence','subjects':list(roles),
            'value':{'checks':[c['check_id'] for c in checks if r in c['requirement_refs']]},'unit':'1','frame':'world',
            'phase':'development_protocol','mandatory':True,'allowed_deviation':'frozen public development check parameters',
            'override_allowed':False,'source_refs':[source]} for r in ids], 'checks':copy.deepcopy(checks),
        'asset_assertions':[{'object_id':'cloth','field':'vertex_count','value':6561,'tolerance':0},
            {'object_id':'cloth','field':'components','value':1,'tolerance':0},
            {'object_id':'cloth','field':'bounds','value':{'min':[min(v[k] for v in points) for k in range(3)],
                'max':[max(v[k] for v in points) for k in range(3)]},'tolerance':1e-6}]}
    return spec,request,package,intent
