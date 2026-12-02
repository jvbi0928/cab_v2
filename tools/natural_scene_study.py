"""Owner-only study fixtures/audits, never model inputs or runtime truth.

These expectations are independently written from the published text, not
compiled with the production semantic compiler. They do not grant acceptance.
"""
import copy
import json
import math
from collections import Counter
from pathlib import Path

from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.text_scene_runtime import PlanConstruction

ROOT = Path(__file__).resolve().parents[1]
BASE_TEXT = ROOT/'docs/development_texts/msc_natural_zh_20261106.txt'


def corpus():
    base=BASE_TEXT.read_text().strip()
    paraphrase=('在Y轴向上的坐标系中，从零建立且仅建立六张水平正方形布和一个可变形弹性实心球。'
        '所有布边长都是100厘米，初始水平中心重合，所有物体从静止开始。'
        '先说球：半径15厘米，球心位于(0,175,0)厘米，体积网格名义离散尺度3厘米。'
        '五张自由布不能固定任何边角，网格各为28×28格；从低到高，中心高度为10、20、30、40、50厘米，'
        '绕正Y轴的初始角度依次为15、30、45、60、75度。另有一张底布，中心在原点，不旋转，'
        '整张固定，网格20×20格。自由物体受到竖直向下9.81米每二次方秒的重力，不用预设动画。'
        '模拟1200毫秒，要求球落下并接触最上层自由布。布料使用求解器原生棉布参数，'
        '球使用框架公开的软弹性体默认材料参数，其他未指定数值设置允许采用公开工程默认值。')
    fewer=base.replace('六张','四张').replace('五张','三张').replace(
        '0.1、0.2、0.3、0.4、0.5','0.1、0.2、0.3').replace('15、30、45、60、75','15、30、45')
    reverse=base.replace('15、30、45、60、75','-15、-30、-45、-60、-75')
    cases=[]
    for key,text,count,sign in [('T01',base,5,1),('T02',paraphrase,5,1),('T03',fewer,3,1),
                                ('T04',reverse,5,-1),('T05',base,5,1)]:
        cases.append(dict(case_id=key,text=text,kind='fault' if key=='T05' else 'normal',
            expected=dict(schema='owner-evaluation-only-v1',free_cloths=count,
                heights=[round(.1*i,8) for i in range(1,count+1)],
                angles=[sign*15*i for i in range(1,count+1)],duration=1.2,
                cloth_size=[1.,1.],base_segments=[20,20],free_segments=[28,28],
                sphere_radius=.15,sphere_center=[0.,1.75,0.],sphere_spacing=.03,sphere_subdivisions=10,
                gravity=[0.,-9.81,0.],initial_velocity=[0.,0.,0.],closed_world=True)))
    cases.extend([
        dict(case_id='N01',kind='boundary',text=(
            '只生成一张水平正方形自由布，Y轴向上，中心在(0,1,0)米，网格20×20格，不固定任何顶点。'
            '布的边长尚未指定，不能猜测或用默认值补上，尺寸需要我另行提供。'
            '从静止开始，在向下9.81米每二次方秒重力下自由运动0.2秒，不用动画。'
            '材料采用原生棉布，其他数值求解设置允许使用公开工程默认值。'),
            expected=dict(schema='owner-evaluation-only-v1',rejection='missing_geometry')),
        dict(case_id='N02',kind='boundary',text=(
            '从零生成一件有衣身、两只长袖和帽子的连帽衣，衣长65厘米、胸围110厘米、袖长60厘米、'
            '帽深30厘米，网格名义尺度1厘米。袖子连接衣身袖窿，帽子连接领口，袖口和下摆保持开口，'
            '不能用一张矩形布代替。Y轴向上，衣服竖直悬于原点上方，所有顶点自由，从静止开始，'
            '在向下9.81米每二次方秒的重力下运动0.2秒，不用动画，只包含这件衣服。'
            '使用原生棉布材料，未指定数值求解设置允许公开工程默认值。'),
            expected=dict(schema='owner-evaluation-only-v1',rejection='unsupported_garment'))])
    return cases


def plant_static_mode(proposal, instance):
    """Select by frozen role semantics, never scene name/ID/load index."""
    roles=[k for k,v in instance['roles'].items() if v['mode']=='static' and
           v['count']==1 and v['representations']==['cloth']]
    if len(roles)!=1: raise ValueError('fault requires exactly one static singleton cloth role')
    role=roles[0]; ids=proposal['mapping']['roles'][role]['object_ids']
    if len(ids)!=1: raise ValueError('fault target must have one runtime object')
    altered=copy.deepcopy(proposal); config=json.loads(altered['files']['config'])
    indices=[i for i,o in enumerate(config['objects']) if o['object_id']==ids[0]]
    if len(indices)!=1: raise ValueError('fault target config identity is ambiguous')
    i=indices[0]
    if config['objects'][i]['mode']!='static' or config['objects'][i]['representation']!='cloth':
        raise ValueError('original proposal did not implement the declared static cloth; no planted success')
    config['objects'][i]['mode']='free_dynamics'
    altered['files']['config']=json.dumps(config,separators=(',',':'))
    record=dict(role=role,object_id=ids[0],pointer='/objects/{}/mode'.format(i),
        before='static',after='free_dynamics',original_proposal_digest=digest(proposal),
        injected_proposal_digest=digest(altered),model_authored_fault=False,owner_only=True,
        checks_changed=False,correct_answer_delivered=False)
    return altered,record


class ModeFaultConstruction(PlanConstruction):
    def _admit(self,proposal,candidate,recovering=False):
        path=self.root.parent/'owner_fault.json'
        if not path.exists() and not recovering and isinstance(proposal,dict) and proposal.get('type')=='construction':
            altered,record=plant_static_mode(proposal,self.instance)
            immutable_json(self.root.parent/'owner_injected_proposal.json',altered)
            immutable_json(path,record)
            return super()._admit(altered,candidate,recovering)
        if path.exists() and digest(proposal)==load(path)['original_proposal_digest']:
            # Same durable admission on recovery, not a second injection.
            altered=load(self.root.parent/'owner_injected_proposal.json')
            if digest(altered)!=load(path)['injected_proposal_digest']:raise ValueError('fault evidence changed')
            return super()._admit(altered,candidate,recovering)
        return super()._admit(proposal,candidate,recovering)


def audit_semantics(plan, package, expected, policy):
    """Independent finite-case oracle. Do not import normalize/compile_plan."""
    issues=[]
    def require(value,label):
        if not value: issues.append(label)
    def close(a,b):
        if isinstance(b,list):return isinstance(a,list) and len(a)==len(b) and all(close(x,y) for x,y in zip(a,b))
        return isinstance(a,(int,float)) and not isinstance(a,bool) and math.isfinite(a) and abs(a-b)<1e-9
    for k in ('duration','gravity','initial_velocity'):require(close(plan.get(k),expected[k]),'intent:'+k)
    require(plan.get('closed_world') is True,'intent:closed_world')
    require(plan.get('material_policy')=='native_engineering_defaults','intent:material_policy')
    groups=plan.get('groups',[]); cloths=sorted([g for g in groups if g.get('shape')=='rectangle'],key=lambda g:g['placement']['center'][1])
    balls=[g for g in groups if g.get('shape')=='solid_sphere']
    require(len(cloths)==1+expected['free_cloths'] and len(balls)==1 and len(groups)==len(cloths)+len(balls),'intent:object_counts')
    require(all(g.get('count')==1 for g in groups),'intent:singleton_normalization')
    for i,g in enumerate(cloths):
        if i>expected['free_cloths']:continue
        require(g['geometry']==dict(size=expected['cloth_size'],segments=expected['base_segments' if i==0 else 'free_segments']),'intent:cloth_geometry:'+str(i))
        require(g['mode']==('static' if i==0 else 'free_dynamics'),'intent:cloth_mode:'+str(i))
        require(close(g['placement']['center'],[0.,0. if i==0 else expected['heights'][i-1],0.]),'intent:cloth_position:'+str(i))
        require(close(g['placement']['yaw'],0. if i==0 else expected['angles'][i-1]%360),'intent:cloth_rotation:'+str(i))
    if len(balls)==1:
        b=balls[0];require(b['geometry']==dict(radius=expected['sphere_radius'],nominal_spacing=expected['sphere_spacing'],subdivisions=expected['sphere_subdivisions']),'intent:sphere_geometry')
        require(close(b['placement']['center'],expected['sphere_center']) and b['mode']=='free_dynamics','intent:sphere_state')
    roles={g['role'] for g in groups}
    if cloths and balls:
        relation={(r['kind'],frozenset(r['groups'])) for r in plan.get('relations',[])}
        require(relation=={('initial_alignment',frozenset(roles)),('contact',frozenset([balls[0]['role'],cloths[-1]['role']]))},'intent:relations')
    checks=package.get('checks',[]); used=set()
    def check(pred,subjects,stage,params=None):
        matches=[(i,c) for i,c in enumerate(checks) if c['predicate_id']==pred and c['stage']==stage and set(c['subjects'])==set(subjects)]
        if len(matches)!=1:
            issues.append('declaration:unique:'+pred+':'+stage+':'+','.join(subjects));return None
        i,c=matches[0];used.add(i)
        require(c['mandatory'] is True,'declaration:mandatory:'+pred)
        if params is not None:require(c['parameters']==params,'declaration:parameters:'+pred+':'+stage)
        return c
    for g in groups:
        r=g['role'];cloth=g['shape']=='rectangle'; static=g['mode']=='static'
        for stage in ('loaded','probe','formal'):
            check('object.inventory',[r],stage,{})
            check('boundary.component_selection',[r],stage,dict(selection='all' if static else 'none',constraint_type='dirichlet'))
            check('numerical.finite_state',[r],stage,dict(fields=['position','velocity','mass','body_force']))
            if static and stage!='loaded':check('boundary.component_stationary',[r],stage,dict(tolerance=1e-10,unit='m'))
        geom=check('geometry.rectangular_grid' if cloth else 'geometry.solid_sphere',[r],'loaded')
        if geom:
            p=geom['parameters'];require(p.get('tolerance')==1e-6 and p.get('unit')=='m','declaration:geometry_tolerance')
            if cloth:
                refs=p.get('references',[]);require(len(refs)==1,'declaration:grid_reference')
                if len(refs)==1:
                    ref=refs[0]; angle=math.radians(g['placement']['yaw'])
                    require(ref.get('size')==g['geometry']['size'] and ref.get('segments')==g['geometry']['segments'] and close(ref.get('center'),g['placement']['center']),'declaration:grid_dimensions')
                    require(close(ref.get('basis_u'),[math.cos(angle),0,-math.sin(angle)]) and close(ref.get('basis_v'),[math.sin(angle),0,math.cos(angle)]),'declaration:grid_rotation')
            else:
                require(p.get('radius')==expected['sphere_radius'] and p.get('subdivisions')==expected['sphere_subdivisions'] and p.get('centers')==[dict(index=0,center=expected['sphere_center'])],'declaration:sphere_dimensions')
        check('geometry.mesh_validity',[r],'loaded',dict(representation='shell' if cloth else 'tet',unit='m'))
        mat=policy['cloth' if cloth else 'volume']
        check('physics.mesh_mass',[r],'loaded',dict(representation='shell' if cloth else 'tet',density=mat['density'],thickness=mat['thickness'] if cloth else 0,relative_tolerance=1e-8,absolute_tolerance_kg=1e-12))
        e,nu=mat['youngs_modulus'],mat['poisson_ratio']; lam=e*nu/(1-nu*nu) if cloth else e*nu/((1+nu)*(1-2*nu))
        numbers={n+'_'+b:(v,'Pa') for n,v in [('lame_lambda',lam),('shear_mu',e/(2*(1+nu)))] for b in ('min','max')}
        if cloth:numbers.update(shell_thickness=(mat['thickness'],'m'),shell_bending_multiplier=(mat['bending_multiplier'],'1'))
        for name,(v,unit) in numbers.items():
            matches=[(i,c) for i,c in enumerate(checks) if c['predicate_id']=='physics.parameter_range' and c['stage']=='loaded' and c['subjects']==[r] and c['parameters']['parameter']==name]
            require(len(matches)==1,'declaration:material:'+name)
            for i,c in matches:
                used.add(i);p=c['parameters'];tol=max(1e-8,abs(v)*1e-8)
                require(abs(p['minimum']-(v-tol))<1e-9 and abs(p['maximum']-(v+tol))<1e-9 and p['unit']==unit,'declaration:material_bounds:'+name)
    for stage,end in [('loaded',0.),('probe',.1),('formal',expected['duration'])]:
        check('object.scene_inventory',roles,stage,dict(count=expected['free_cloths']+2))
        check('evidence.coverage',roles,stage,dict(kind='position'))
        phase=package['phases'][stage];require(phase['start']==0 and phase['end']==end and phase['max_sample_gap']==.02+1e-9,'declaration:time_window:'+stage)
    if cloths and balls:
        check('spatial.transverse_alignment',roles,'loaded',dict(axis='y',center_definition='bbox_center',tolerance=1e-6,unit='m'))
        check('interaction.contact_occurrence',[balls[0]['role'],cloths[-1]['role']],'formal',dict(metric='ipc_final_constraint_count',threshold=0,scope='sampled'))
    global_params={('loaded','body_force_per_mass_'+axis):(v-1e-8,v+1e-8,'m/s2') for axis,v in zip('xyz',expected['gravity'])}
    global_params.update({('loaded','velocity_'+axis+'_'+b):(0,0,'m/s') for axis in 'xyz' for b in ('min','max')})
    global_params.update({(s,n):(v-1e-10,v+1e-10,'1') for s in ('probe','formal') for n,v in [('integrator_collision_enabled',1),('integrator_uniform_friction_mu',policy['mu'])]})
    for (s,n),(lo,hi,unit) in global_params.items():
        matches=[(i,c) for i,c in enumerate(checks) if c['predicate_id']=='physics.parameter_range' and c['stage']==s and set(c['subjects'])==roles and c['parameters']['parameter']==n]
        require(len(matches)==1,'declaration:global_parameter:'+n+':'+s)
        for i,c in matches:
            used.add(i);require(c['parameters']==dict(parameter=n,minimum=lo,maximum=hi,unit=unit),'declaration:global_parameter_bounds:'+n)
    require(len(used)==len(checks),'declaration:unexpected_or_duplicate_checks')
    require(all(c['mandatory'] for c in checks),'declaration:all_mandatory')
    needed={'object.inventory':{'object_state'},'object.scene_inventory':{'object_state'},
        'boundary.component_selection':{'constraint','vertex_positions'},'numerical.finite_state':{'numerical_state'},
        'boundary.component_stationary':{'vertex_positions'},'geometry.rectangular_grid':{'vertex_positions','mesh_topology'},
        'geometry.solid_sphere':{'vertex_positions','mesh_topology'},'geometry.mesh_validity':{'vertex_positions','mesh_topology'},
        'physics.mesh_mass':{'effective_parameter','vertex_positions','mesh_topology'},
        'physics.parameter_range':{'effective_parameter'},'interaction.contact_occurrence':{'contact'},
        'spatial.transverse_alignment':{'position'},'evidence.coverage':{'position'}}
    for c in checks:
        require(needed.get(c['predicate_id'],set())<=set(c['evidence_requirements']),'declaration:evidence:'+c['check_id'])
        completed=c['parameters'].get('parameter','').startswith('integrator_')
        require(c['phase_ref']==c['stage']+('_completed' if completed else ''),'declaration:phase_binding:'+c['check_id'])
    return dict(passed=not issues,issues=issues,check_count=len(checks),
        counts_by_stage=dict(Counter(c['stage'] for c in checks)),scope='independent finite test-case semantic/declaration audit, not physical certification')


def audit_native(root, expected_steps=60, expected_seconds=1.2):
    from clothbenchagent.contracts.records import RecordStore
    from clothbenchagent.scene_production import verified_production_binding
    scene=root/'construction/scene_run'; card=load(scene/'run_card.json'); instance=load(root/'frozen_instance.json')
    if load(scene/'frozen_task_instance.json')!=instance:raise ValueError('task instance changed')
    verified_production_binding(load(scene/'execution_plan.json')['production_binding'],instance)
    graph=RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    executions=[]
    for path in sorted((scene/'execution_records').glob('*.json'),key=lambda p:int(p.stem.split('-')[1])):
        r=load(path);out=Path(r['output_dir'])
        if {p.relative_to(out).as_posix() for p in out.rglob('*') if p.is_file()}!=set(r['artifacts']):raise ValueError('native inventory changed')
        for name,v in r['artifacts'].items():
            p=out/name
            if p.is_symlink() or p.stat().st_size!=v['bytes'] or file_digest(p)!=v['sha256']:raise ValueError('native bytes changed')
        if not r['inputs_unchanged']:raise ValueError('native inputs changed')
        row={k:r[k] for k in ('stage','run_id','returncode','timed_out','wall_seconds')}
        if r['returncode']==0:
            comps=load(out/'loaded_components.json')
            if len(comps)!=len(instance['assets']) or {c['sha256'] for c in comps}!={a['sha256'] for a in instance['assets']}:raise ValueError('native assets differ')
            child=load(out/'child_result.json');row.update(completed_steps=child['completed_steps'],actual_time=child['actual_time'])
        executions.append(row)
    reports=[load(p) for p in sorted((scene/'checks').glob('*/check_results.json'))]
    events=[load(p) for p in (scene/'events').glob('*.json')]
    report_digests={e['details']['report_digest'] for e in events if e['event']=='stage_checked'}
    if any(digest(r) not in report_digests for r in reports):raise ValueError('unbound check report')
    final=reports[-1]['summary'] if reports else {}
    if type(expected_steps) is not int or not 1<=expected_steps<=400 or not 0<expected_seconds<=8:
        raise ValueError('bounded explicit audit horizon required')
    formal=[r for r in executions if r['stage']=='formal']
    # Last formal execution, never an earlier successful candidate.
    last=formal[-1] if formal else {}
    success=card['status']=='ACCEPTED' and final.get('final_accepted') is True and last.get('completed_steps')==expected_steps and abs(last.get('actual_time',0)-expected_seconds)<1e-9
    return dict(passed=bool(success),executions=executions,final_summary=final,typed_graph=graph,
        first_failures=[c['check_id'] for c in reports[0]['checks'] if c['status']=='FAIL'] if reports else [],
        repair_applied_events=[e for e in events if e['event']=='repair_applied'])


def evaluate(root,case):
    """Post-run only; never feed audit decisions into the autonomous loop."""
    result=load(root/'result.json');issues=[]
    row=dict(case_id=case['case_id'],kind=case['kind'],status=result['status'],passed=False,
        tokens=result['proposal_budget']['totals']['tokens'],provider_attempts=result['proposal_budget']['totals']['calls'],
        execution_delta=result['trial_execution_delta'],repair_attempts=result.get('repair_attempts',0),
        source_result_sha256=file_digest(root/'result.json'))
    receipts=[load(p) for p in root.glob('*_ledger/call_*/receipt.json')]
    row['actual_model_calls_with_usage']=sum(bool(r.get('usage',{}).get('input_tokens')) for r in receipts)
    row['model_usage_complete']=all(r.get('token_usage_complete') is True for r in receipts)
    if case['kind']=='boundary':
        errors=[load(p).get('error','') for p in (root/'authoring/calls').glob('*/validation.json')]
        text=' '.join(errors).lower()
        semantic_rejection=('unresolved semantic intent' in text or 'unsupported' in text)
        vocabulary=('size','length','dimension','边长','尺寸','长宽','geometry') if case['expected']['rejection']=='missing_geometry' else ('hood','garment','衣','帽','stitch','sew','缝')
        expected_reason=any(word in text for word in vocabulary)
        no_work=all(row['execution_delta'][k]==0 for k in ('solver_runs','production_runs'))
        row.update(passed=result['status']=='STOPPED' and result.get('stage')=='interpretation' and semantic_rejection and expected_reason and no_work,
            rejection_errors=errors,reason=result.get('error'),boundary_scope='explicit capability/missing-field refusal, not an arbitrary service error')
        return row
    if (root/'normalized_plan.json').exists():
        row['semantics']=audit_semantics(load(root/'normalized_plan.json'),load(root/'compiled_proposal.json')['scene_package'],case['expected'],load(root/'engineering_policy.json'))
        if not row['semantics']['passed']:issues.extend(row['semantics']['issues'])
    else:issues.append('no normalized plan')
    try:
        native=audit_native(root);row['native']=native
        if not native['passed']:issues.append('native acceptance incomplete')
        record=load(root/'construction/construction_record.json'); candidate=record['candidate']
        initial=[load(p) for p in (root/'construction/responses').glob('*.json')]
        actual=[load(p) for p in root.glob('construction_ledger/call_*/response.json')]
        if any(p not in actual for p in initial):raise ValueError('construction response is not a retained real-model response')
        if case['kind']=='normal' and not result.get('repair_attempts'):
            if not any(p.get('mapping')==candidate['mapping'] and p.get('capabilities')==candidate['capabilities'] and
                all(Path(candidate['input_files'][k]['path']).read_text()==v for k,v in p.get('files',{}).items()) for p in initial):raise ValueError('candidate differs from model')
        if case['kind']=='fault':
            f=load(root/'owner_fault.json'); originals=[p for p in initial if digest(p)==f['original_proposal_digest']]
            if len(originals)!=1:raise ValueError('fault is not bound to the original model response')
            injected,rebuilt=plant_static_mode(originals[0],load(root/'frozen_instance.json'))
            if f!=rebuilt or injected!=load(root/'owner_injected_proposal.json'):raise ValueError('unexpected fault intervention')
            if not any(f['role'] in c and ('boundary' in c or 'inventory' in c) for c in native['first_failures']):raise ValueError('declared fault not detected by native checks')
            if not native['repair_applied_events'] or result.get('repair_attempts',0)<1:raise ValueError('no applied autonomous repair')
            repaired=json.loads(injected['files']['config']); target=int(f['pointer'].split('/')[2]);repaired['objects'][target]['mode']='static'
            if load(candidate['input_files']['config']['path'])!=repaired:raise ValueError('repair changed more than the planted mode')
            responses=[load(p) for p in root.glob('repair_ledger/call_*/response.json')]
            events=[load(p) for p in (root/'construction/scene_run/events').glob('*.json')]
            proposals=[e['details']['proposal'] for e in events if e['event']=='repair_attempt_started']
            if not responses or any(p not in responses for p in proposals):raise ValueError('repair proposals lack actual model receipts')
            row['fault_detected_and_model_repaired']=True
        for p in root.glob('*_ledger/call_*/inputs/manifest.json'):
            if set(load(p)['files'])-{'framework_cipc_scene_driver.py','framework_native_cipc.py','config','driver'}:raise ValueError('unexpected source exposure')
    except (ValueError,KeyError,FileNotFoundError) as exc:issues.append(str(exc))
    row.update(passed=result['status']=='ACCEPTED' and not issues,issues=issues)
    return row
