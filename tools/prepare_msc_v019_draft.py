"""Build an inspectable MSC 0.4.0 candidate, NEVER author approval or a run.

The new checks are executable predicate declarations, but the draft explicitly
retains confirmation, production asset, task-loader and native-binding gaps.
Historical development math is reused as a declared geometry oracle, not as
new simulation evidence. No recipe, mesh, model answer or native output is read.
"""
import argparse
import copy
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json,validate_scene_package
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.asset_formats import inspect_mesh
from tools.prepare_msc_closed_loop import reference_cloth,reference_generated_sphere,physics,objects

SOURCE = 'v019_candidate_not_author_approved_20261104'
ROLES = ['base_support','free_layers','loading_body']


def build_draft():
    original = ROOT/'clothbenchagent/canonical_scenes/packages/multilayer_sphere_compression.draft.json'
    package = copy.deepcopy(load(original))
    package.update(package_version='0.4.0',definition_status='draft',
        notes='Unapproved v0.19 candidate. No registration, production, mapping or simulation acceptance is inferred.')
    choices = {'alignment_tolerance':1e-6,'probe_end_seconds':.1,'formal_end_seconds':2.8,
        'max_sample_gap':.020000000001,'time_tolerance':1e-12,
        'layer_gap_minimum':.099999,'layer_gap_maximum':.100001,'base_drift_tolerance':1e-10,
        'motion_center_definition':'bbox_center','probe_downward_minimum':.024525,
        'probe_downward_maximum':.08829,'contact_metric':'ipc_final_constraint_count',
        'contact_threshold':0,'contact_start_seconds':.02,'max_contact_sample_gap':.020000000001}
    package['sources'][SOURCE] = {'visibility':'construction','kind':'unapproved_candidate',
        'description':'Candidate values proposed for author review, not approved scientific ground truth.',
        'confirmation_needed':'Author must approve the exact new geometry, numerical allowances, windows, materials and finite budgets before registration.',
        'prior_package_sha256':file_digest(original),
        'decision_document_sha256':file_digest(ROOT/'docs/implementation/msc_v019_decisions_20261104.md'),
        'geometry_oracle_code_sha256':file_digest(ROOT/'tools/prepare_msc_closed_loop.py'),
        'scope':'Same-operator engineering mathematical/source reference; not independent human labels or a physical solution.'}
    for key,value in choices.items():
        package['parameters'][key].update(default=value,default_source_refs=[SOURCE],source_refs=[SOURCE],
            confirmation_needed='Candidate only; author has not frozen this value.')
    package['budgets'] = {'max_repair_attempts':3,'max_solver_executions':12,'max_solver_seconds':14400,
                          'max_agent_calls':12,'max_agent_seconds':3600}
    # Remove obsolete input-asset claims, not their remaining implementation
    # obligations. New generated assets must acquire actual production hashes.
    package['assets'], package['references'] = [], []
    package['access']['construction_asset_ids'] = []
    package['asset_gaps'] = [
        'All seven assets must be generated under this exact approved version; output hashes do not exist yet.',
        'C-IPC loader/component/native-binding profile for these generated asset hashes is not registered.',
        'No current-identity loaded/probe/formal evidence or independent acceptance matrix exists yet.']
    old_gaps = {r['requirement_id']:r.pop('gap') for r in package['requirements'] if r.get('gap')}
    for requirement in package['requirements']:
        if requirement['requirement_id'] in old_gaps:
            requirement['gap'] = 'Candidate check declarations now exist, but scientific confirmation and exact-task native/effective-state bindings remain unverified.'
    refs = [dict(reference_cloth(n,a,y),selector={'role':role,'index':index})
            for _,role,index,n,a,y in objects()]
    sphere = reference_generated_sphere(.15,10)
    sphere['vertices'] = [[x,y+1.75,z] for x,y,z in sphere['vertices']]
    sphere['selector'] = {'role':'loading_body','index':0}
    refs.append(sphere)
    volume = inspect_mesh(sphere,'tet')['volume']
    added = []
    def check(cid,requirements,predicate,subjects,parameters,kinds,phase='loaded'):
        stage = package['phases'][phase]['stage']
        item = {'check_id':cid,'requirement_refs':requirements,'predicate_id':predicate,'predicate_version':'1.0',
            'subjects':subjects,'stage':stage,'phase_ref':phase,'parameters':parameters,
            'evidence_requirements':kinds,'mandatory':True,'dependencies':[stage+'_objects_and_modes'],'source_refs':[SOURCE]}
        package['checks'].append(item); added.append(cid)
    check('loaded_complete_reference_geometry',
        ['layer_order_spacing_rotations','fixed_base_and_support_extent','loading_body_geometry_and_initial_state'],
        'geometry.reference_shape',ROLES,{'references':refs,'tolerance':1e-6,'unit':'m'},['vertex_positions','mesh_topology'])
    for role,representation in [('base_support','shell'),('free_layers','shell'),('loading_body','tet')]:
        check('loaded_valid_'+role,['objects_and_modes'],'geometry.mesh_validity',[role],
              {'representation':representation,'unit':'m'},['vertex_positions','mesh_topology'])
    def parameter(cid,roles,name,value,unit,tolerance,phase='loaded',requirement='material_friction_and_time_step'):
        check(cid,[requirement],'physics.parameter_range',roles,
            {'parameter':name,'minimum':value-tolerance,'maximum':value+tolerance,'unit':unit},['effective_parameter'],phase)
    tolerances = {'gravity_acceleration':1e-10,'initial_velocity':1e-12,'lame_relative':1e-10,
                  'cloth_total_mass':1e-6,'ball_total_mass':1e-4,'thickness_bending_dt_friction_collision':0.}
    for axis,value in zip('xyz',[0,-9.81,0]):
        for suffix in ('_min','_max'):
            parameter('loaded_gravity_'+axis+suffix,ROLES,'body_force_per_mass_'+axis+suffix,value,'m/s2',1e-10,
                      requirement='downward_gravity_loading')
            parameter('loaded_velocity_'+axis+suffix,ROLES,'velocity_'+axis+suffix,0.,'m/s',1e-12,
                      requirement='loading_body_geometry_and_initial_state')
    materials = physics()
    for name,roles,mat in [('cloth',ROLES[:2],materials['cloth']),('ball',[ROLES[2]],materials['sphere_material'])]:
        e,nu = mat['youngs_modulus'],mat['poisson_ratio']
        lam = e*nu/(1-nu**2) if name=='cloth' else e*nu/((1+nu)*(1-2*nu))
        for quantity,value in [('lame_lambda',lam),('shear_mu',e/(2*(1+nu)))]:
            for suffix in ('_min','_max'):
                parameter('loaded_'+name+'_'+quantity+suffix,roles,quantity+suffix,value,'Pa',abs(value)*1e-10)
    parameter('loaded_cloth_mass',ROLES[:2],'total_mass',materials['cloth']['density']*materials['cloth']['thickness'],'kg',1e-6)
    parameter('loaded_ball_mass',[ROLES[2]],'total_mass',volume*1000,'kg',1e-4)
    parameter('loaded_shell_thickness',ROLES[:2],'shell_thickness',materials['cloth']['thickness'],'m',0.)
    parameter('loaded_bending_multiplier',ROLES[:2],'shell_bending_multiplier',100.,'1',0.)
    for name,value,unit in [('configured_dt',.02,'s'),('uniform_friction_mu',.1,'1'),('collision_enabled',1,'1')]:
        parameter('loaded_'+name,ROLES,name,value,unit,0.)
    for name,value,unit in [('integrator_dt',.02,'s'),('integrator_uniform_friction_mu',.1,'1'),('integrator_collision_enabled',1,'1')]:
        parameter('formal_'+name,ROLES,name,value,unit,0.,'formal_contact')
    review = {'schema_version':'msc-v019-draft-review-v1','package_digest':digest(package),
        'candidate_choices':choices,'budgets':package['budgets'],'materials':materials,'parameter_tolerances':tolerances,
        'geometry':{'cloth_side_m':1.,'base_segments':20,'free_layer_segments':28,'sphere_radius_m':.15,
            'sphere_segments_per_cube_axis':10,'sphere_center_m':[0.,1.75,0.],
            'support_coverage':'initial centers aligned; rotated corners may extend outside the 1 m base',
            'sphere_clearance_m':1.1,'reference_geometry_digest':digest(refs)},
        'check_count':len(package['checks']),'added_check_ids':added,'prior_gaps':old_gaps,
        'requirement_check_coverage':{r['requirement_id']:[c['check_id'] for c in package['checks'] if r['requirement_id'] in c['requirement_refs']]
                                    for r in package['requirements']},
        'approval_generated':False,'solver_executions':0,'asset_generation_calls':0,
        'definition_validation':validate_scene_package(package)}
    return package,review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True)
    args = parser.parse_args()
    package,review = build_draft()
    root = Path(args.output).resolve(); root.mkdir(parents=True,exist_ok=False)
    immutable_json(root/'multilayer_sphere_compression_0.4.0.draft.json',package)
    immutable_json(root/'draft_review.json',review)
    print({'output':str(root),'checks':review['check_count'],'execution_ready':False,'approval_generated':False})


if __name__=='__main__': main()
