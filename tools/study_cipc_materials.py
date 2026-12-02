"""Bounded owner-authored development controls, NOT autonomous/paper trials.

Reuses the two immutable generated cloths as diagnostic fixtures. Freezes all
variants before execution; emits native observations, measurements and failures.
No model calls, success relabeling, rest-shape changes or post-hoc geometry edits.
"""
import argparse
import copy
import json
import math
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.cipc_materials import export_sources
from clothbenchagent.cipc_shell_driver import selected_regions
from clothbenchagent.contracts.scene_package import file_digest, immutable_json, digest
from clothbenchagent.contracts.strict_io import load, loads
from clothbenchagent.native_cipc import validate_snapshot_clock


def variants():
    cases = []
    for scene in ('S01', 'S02'):
        for label, factor in (('baseline', {}), ('bend_0p1', {'bend_scale': .1}),
                              ('stretch_0p1', {'stretch_scale': .1}),
                              ('mesh_40', {'segments': 40}), ('dt_0p01', {'dt': .01})):
            cases.append(dict({'id': scene.lower()+'_'+label, 'scene': scene, 'duration': 2.,
                'segments': 20, 'dt': .02, 'bend_scale': 1., 'stretch_scale': 1.,
                'task_variant': 'unchanged_geometry_and_supports'}, **factor))
    cases.append(dict(cases[5], id='s02_support_inset', task_variant='new_task_move_supports_inward',
                      motion={'velocities': [[.15,0,0],[-.15,0,0]], 'steps': 25}))
    return cases


def boundary_variants():
    """Same supports/trajectory within each row; shrink only selected regions.

    Cutoffs lie halfway between the known 5 cm grid rows. A one-node selection
    is a positional pin, not a finite-area clamp, and is labelled as such.
    """
    cases = []
    for mode, dt in (('static', .02), ('inset', .01)):
        for label, width, depth, expected in (
                ('patch8', .075, .075, [[0,1,21,22],[19,20,40,41]]),
                ('edge4', .075, .025, [[0,1],[19,20]]),
                ('pins2', .025, .025, [[0],[20]])):
            boxes = [{'minimum':[0,1-depth,0], 'maximum':[width,1,1],
                      'coordinate_space':'native_normalized_component_bounds'},
                     {'minimum':[1-width,1-depth,0], 'maximum':[1,1,1],
                      'coordinate_space':'native_normalized_component_bounds'}]
            case = {'id':'s02_'+mode+'_'+label, 'scene':'S02', 'duration':2., 'segments':20,
                'dt':dt, 'bend_scale':1., 'stretch_scale':1., 'constraint_boxes':boxes,
                'expected_fixed_regions':expected, 'support_variant':label,
                'task_variant':'user_requested_smaller_supports_'+mode}
            if mode == 'inset':
                case['motion'] = {'velocities':[[.15,0,0],[-.15,0,0]], 'steps':50}
            cases.append(case)
    return cases


def refined_mesh(original, path, segments):
    """Linear subdivision of the original plane, same extent and orientation."""
    p, q, r = original['vertices'][0], original['vertices'][20], original['vertices'][420]
    vertices = [[p[k]+(q[k]-p[k])*i/segments+(r[k]-p[k])*j/segments for k in range(3)]
                for j in range(segments+1) for i in range(segments+1)]
    faces = []
    for j in range(segments):
        for i in range(segments):
            a = j*(segments+1)+i
            faces.extend([[a,a+segments+1,a+1], [a+1,a+segments+1,a+segments+2]])
    with Path(path).open('x') as stream:
        for v in vertices:
            stream.write('v '+' '.join(format(x, '.17g') for x in v)+'\n')
        for f in faces:
            stream.write('f '+' '.join(str(x+1) for x in f)+'\n')


def freeze(root, predecessors, repository, build, case_ids=None, newton_tolerance=None, time_step=None, case_family='materials'):
    if case_family not in ('materials', 's02_boundaries'):
        raise ValueError('unknown diagnostic case family')
    root = Path(root).absolute()
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        raise ValueError('new nonredirected study root required')
    root.mkdir(parents=True)
    report, sources = export_sources(repository, root/'native_material_sources')
    binaries = list(Path(build).glob('JGSL*.so'))
    if len(binaries) != 1:
        raise ValueError('one configured native binary required')
    originals = {}; configs = {}
    for scene, predecessor in predecessors.items():
        predecessor = Path(predecessor).absolute()
        result = load(predecessor/'result.json')
        if result['status'] != 'ACCEPTED' or result['candidate_id'] != scene:
            raise ValueError('accepted original development fixture required')
        candidate = load(predecessor/'construction/construction_record.json')['candidate']
        config_path = Path(candidate['input_files']['config']['path'])
        config = load(config_path); configs[scene] = config
        originals[scene] = {'root': str(predecessor), 'result_sha256': file_digest(predecessor/'result.json'),
            'config_path': str(config_path), 'config_sha256': file_digest(config_path),
            'mesh_path': config['objects'][0]['path'], 'mesh_sha256': config['objects'][0]['sha256']}
    cases = variants() if case_family == 'materials' else boundary_variants()
    if case_ids:
        if not set(case_ids).issubset({c['id'] for c in cases}) or len(set(case_ids)) != len(case_ids):
            raise ValueError('unique known diagnostic cases required')
        cases = [c for c in cases if c['id'] in case_ids]
    if newton_tolerance is not None:
        if not 0 < newton_tolerance <= 1e-3:
            raise ValueError('only bounded tighter Newton tolerance allowed')
        for case in cases:
            case['newton_tolerance'] = newton_tolerance
    if time_step is not None:
        if time_step not in (.02, .01, .005):
            raise ValueError('study time step must be one of the bounded diagnostic values')
        for case in cases:
            if 'motion' in case:
                motion_duration = case['motion']['steps']*case['dt']
                case['motion']['steps'] = int(round(motion_duration/time_step))
            case['dt'] = time_step
    for case in cases:
        folder = root/case['id']; folder.mkdir()
        config = copy.deepcopy(configs[case['scene']])
        mesh = read_mesh(config['objects'][0]['path'], 'obj-tri-v1')
        if mesh['sha256'] != config['objects'][0]['sha256'] or len(mesh['vertices']) != 441:
            raise ValueError('old fixture differs or unsupported resolution')
        if case['segments'] != 20:
            refined_mesh(mesh, folder/'cloth.obj', case['segments'])
            config['objects'][0].update(path=str(folder/'cloth.obj'), sha256=file_digest(folder/'cloth.obj'))
            mesh = read_mesh(folder/'cloth.obj', 'obj-tri-v1')
        config['dt'] = case['dt']
        config['cloth']['youngs_modulus'] *= case['stretch_scale']
        # Isolate one PHYSICAL factor: E changes must be compensated in bending.
        config['cloth']['bending_multiplier'] *= case['bend_scale']/case['stretch_scale']
        if 'constraint_boxes' in case:
            config['objects'][0]['constraint_boxes'] = copy.deepcopy(case['constraint_boxes'])
        boxes = config['objects'][0].get('constraint_boxes', [config['objects'][0].get('constraint_box')])
        case['fixed_regions'] = selected_regions(mesh['vertices'], boxes)
        if 'expected_fixed_regions' in case and case['fixed_regions'] != case['expected_fixed_regions']:
            raise ValueError('support region does not select the predeclared material points')
        case['steps'] = int(round(case['duration']/case['dt']))
        case['config_sha256'] = digest(config)
        case['vertex_count'] = len(mesh['vertices'])
        immutable_json(folder/'config.json', config)
    plan = {'schema_version': 'cipc-material-study-v1', 'root': str(root), 'study_family':case_family,
        'authorization': ('User requested shrinking S02 fixed areas/point counts, keeping other conditions unchanged.'
            if case_family == 's02_boundaries' else
            'User approved native material survey, controlled S01/S02 development comparisons and Skill/framework updates.'),
        'evidence_level': 'owner_authored_native_material_controls', 'agent_model_calls': 0,
        'agent_closed_loop_success': False, 'formal_ready': False, 'fresh_assets': False,
        'asset_origin': 'Reuse immutable autonomous S01/S02 meshes as diagnostic fixtures; fine mesh is deterministic subdivision.',
        'repository': str(Path(repository).absolute()), 'build': str(Path(build).absolute()),
        'binary': {'path': str(binaries[0].absolute()), 'sha256': file_digest(binaries[0])},
        'python': '/home/gts/anaconda3/envs/IPC/bin/python3.10',
        'source_hashes': {str(ROOT/p): file_digest(ROOT/p) for p in ('tools/study_cipc_materials.py',
            'clothbenchagent/cipc_shell_driver.py', 'clothbenchagent/native_cipc.py', 'clothbenchagent/cipc_materials.py')},
        'native_sources': report['sources'], 'predecessors': originals, 'cases': cases,
        'limits': {'per_case_seconds': 180, 'per_case_address_space_bytes': 8*1024**3, 'study_disk_bytes': 2*1024**3},
        'comparisons': ['Extend unchanged baseline from 0.6 to 2 seconds; no equilibrium claim.',
            'Each baseline contrast changes one physical factor; stretching contrast compensates bending E coupling.',
            'Mesh-40 is a discretization comparison, not identical fixed-node membership: same physical support boxes.',
            'Support inset is a separately labeled task: flat rest cloth, native supports move 7.5 cm each in 0.5 s then stop.',
            '0.1x factors are controlled hypotheses, not experimentally calibrated fabric presets.'],
        'acceptance_scope': 'Input mapping, complete native observations, finite states and exact prescribed support paths only. '
                            'Shape metrics are diagnostic; no invented realism/wrinkle threshold.'}
    if case_family == 's02_boundaries':
        plan['comparisons'] = [
            'Within static or inset row only fixed-region membership changes: 4, 2, 1 nodes per corner.',
            'Static row preserves original support positions and dt=.02; inset row preserves prior .5 s/7.5 cm motion and dt=.01.',
            'Do not compare rows as if their task and timestep were identical.',
            'Same immutable 441-node mesh, gravity, mass, constitutive parameters, contact distance and 2 s window.',
            'One vertex per corner is an ideal positional pin, not a finite-sized physical clamp.',
            'Do not relabel earlier frozen scene checks or claim an autonomous construction.']
    immutable_json(root/'plan.json', plan)
    for path, sha in plan['source_hashes'].items():
        target = root/'implementation_snapshot'/Path(path).relative_to(ROOT)
        target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as stream:
            stream.write(Path(path).read_bytes())
        if file_digest(target) != sha:
            raise ValueError('study source changed during snapshot')
    return plan


def audit_inputs(plan):
    for path, sha in plan['source_hashes'].items():
        if file_digest(path) != sha:
            raise ValueError('study source changed during execution')
    for entry in list(plan['native_sources'].values())+[plan['binary']]:
        if file_digest(entry['path']) != entry['sha256']:
            raise ValueError('native source/binary changed')
    for entry in plan['predecessors'].values():
        for key, path in (('result_sha256', Path(entry['root'])/'result.json'),
                          ('config_sha256', entry['config_path']), ('mesh_sha256', entry['mesh_path'])):
            if file_digest(path) != entry[key]:
                raise ValueError('original trial fixture changed')


def metric_setup(rest, faces):
    import numpy as np
    rest = np.asarray(rest, dtype=float); faces = np.asarray(faces, dtype=int)
    e1 = rest[faces[:,1]]-rest[faces[:,0]]; e2 = rest[faces[:,2]]-rest[faces[:,0]]
    lengths = np.linalg.norm(e1, axis=1); x = np.sum(e1*e2, axis=1)/lengths
    heights = np.sqrt(np.sum(e2*e2, axis=1)-x*x)
    dm = np.zeros((len(faces),2,2)); dm[:,0,0] = lengths; dm[:,0,1] = x; dm[:,1,1] = heights
    edges = {}; adjacent = []
    for i, f in enumerate(faces):
        for a,b in ((f[0],f[1]),(f[1],f[2]),(f[2],f[0])):
            key = tuple(sorted((int(a),int(b))))
            if key in edges: adjacent.append((edges[key],i))
            else: edges[key] = i
    return faces, np.linalg.inv(dm), np.asarray(adjacent, dtype=int), .5*lengths*heights


def shape_metrics(points, velocities, masses, setup):
    import numpy as np
    points, velocities, masses = np.asarray(points,dtype=float), np.asarray(velocities,dtype=float), np.asarray(masses,dtype=float)
    faces, inverse, adjacent, areas = setup
    a = points[faces[:,1]]-points[faces[:,0]]; b = points[faces[:,2]]-points[faces[:,0]]
    ds = np.stack((a,b), axis=2); f = np.matmul(ds,inverse)
    stretches = np.linalg.svd(f, compute_uv=False)
    normals = np.cross(a,b); lengths = np.linalg.norm(normals, axis=1)
    if np.any(lengths <= 1e-15) or not all(np.isfinite(v).all() for v in (points,velocities,masses,stretches)):
        raise ValueError('degenerate or nonfinite raw state')
    normals /= lengths[:,None]
    angles = np.degrees(np.arccos(np.clip(np.sum(normals[adjacent[:,0]]*normals[adjacent[:,1]],axis=1),-1,1)))
    speed2 = np.sum(velocities*velocities,axis=1)
    return {'max_speed_m_s': float(np.sqrt(speed2.max())),
        'mass_weighted_rms_speed_m_s': float(np.sqrt(np.sum(masses*speed2)/masses.sum())),
        'kinetic_energy_j': float(.5*np.sum(masses*speed2)),
        'max_principal_stretch': float(stretches.max()), 'min_principal_stretch': float(stretches.min()),
        'adjacent_normal_angle_max_deg': float(angles.max()), 'adjacent_normal_angle_p95_deg': float(np.percentile(angles,95)),
        'bbox_center_y_m': float((points[:,1].min()+points[:,1].max())/2),
        'z_span_m': float(np.ptp(points[:,2])), 'mass_kg': float(masses.sum())}


def measure(root, case, write=True):
    import numpy as np
    folder = Path(root)/case['id']; config = load(folder/'config.json')
    mesh = read_mesh(config['objects'][0]['path'], 'obj-tri-v1')
    rest = np.array(mesh['vertices']); setup = metric_setup(rest,mesh['faces'])
    fixed = sorted(v for group in case['fixed_regions'] for v in group)
    raw = folder/'execution/observations/observations.jsonl'
    history = []; previous = None; seq = 0; drift = 0.; observed_material = None
    c = config['cloth']; expected_lambda = c['youngs_modulus']*c['poisson_ratio']/(1-c['poisson_ratio']**2)
    expected_mu = c['youngs_modulus']/(2*(1+c['poisson_ratio']))
    material_ok = True; converged = True
    with raw.open() as stream:
        for index, line in enumerate(stream):
            row = loads(line); snapshot = row['native_snapshot']; nodes = snapshot['nodes']
            if (row['run_id'] != case['id'] or row['coordinate_space'] != 'world' or row['length_unit'] != 'm' or
                    abs(row['time']-index*case['dt']) > 1e-10 or len(nodes) != case['vertex_count'] or
                    [n['id'] for n in nodes] != list(range(case['vertex_count'])) or
                    snapshot['triangles'] != [[i]+face for i,face in enumerate(mesh['faces'])]):
                raise ValueError('raw time, topology or identity mismatch')
            seq = validate_snapshot_clock(snapshot['step'], row['time'], previous, seq); previous = row['time']
            if index and abs(snapshot['step']['h']-case['dt']) > 1e-12:
                raise ValueError('native integrator timestep changed')
            if index: converged = converged and bool(snapshot['step']['converged'])
            p = np.array([n['position'] for n in nodes]); v = [n['velocity'] for n in nodes]
            mass = np.array([n['mass'] for n in nodes]); force = np.array([n['body_force'] for n in nodes])
            if np.any(mass <= 0) or not np.allclose(force/mass[:,None],config['gravity'],rtol=0,atol=1e-9):
                raise ValueError('native mass/gravity mismatch')
            if index == 0 and not np.allclose(p,rest,rtol=0,atol=1e-6):
                raise ValueError('native initial geometry differs')
            expected = rest[fixed].copy()
            if 'motion' in case:
                for region, velocity in zip(case['fixed_regions'],case['motion']['velocities']):
                    for vertex in region:
                        expected[fixed.index(vertex)] += np.array(velocity)*min(index,case['motion']['steps'])*case['dt']
            constraints = snapshot['constraints']
            if sorted(int(r[1]) for r in constraints) != fixed:
                raise ValueError('native fixed region mismatch')
            drift = max(drift,float(np.linalg.norm(p[fixed]-expected,axis=1).max()))
            material = snapshot['shell_material']
            material_ok = material_ok and len(material)==len(mesh['faces']) and all(
                math.isclose(r[2],expected_lambda,rel_tol=1e-10) and math.isclose(r[3],expected_mu,rel_tol=1e-10) for r in material)
            material_ok = material_ok and row['settings']['shell_thickness']==c['thickness'] and row['settings']['shell_bending_multiplier']==c['bending_multiplier']
            if index == 0:
                observed_material = {'lame_lambda_pa': material[0][2], 'shear_mu_pa': material[0][3],
                    'driver_bending_multiplier': row['settings']['shell_bending_multiplier'],
                    'driver_shell_thickness_m': row['settings']['shell_thickness'],
                    'hinge_coefficient_source_derived_not_native_measurement': c['youngs_modulus']*c['thickness']**3*c['bending_multiplier']/(24*(1-c['poisson_ratio']**2))}
            metrics = shape_metrics(p,v,mass,setup)
            metrics.update(step=index,time_s=row['time'],top_center_y_m=float(p[case['segments']//2,1]))
            history.append(metrics)
    if len(history) != case['steps']+1 or drift > 1e-6 or not material_ok or not converged:
        raise ValueError('native validation: frames={}, support_error_m={}, material_ok={}, converged={}'.format(
            len(history),drift,material_ok,converged))
    expected_mass = float(setup[3].sum()*c['density']*c['thickness'])
    if not math.isclose(history[0]['mass_kg'],expected_mass,rel_tol=1e-8):
        raise ValueError('native total mass mismatch')
    measured = {'frames':history,'native_material':observed_material,
        'max_support_path_error_m':drift,'native_material_matches':material_ok,'converged_steps':converged,
        'metrics_scope':'Adjacent-normal angle is a mesh-dependent bending diagnostic, not bending energy or realism score.'}
    if write:
        immutable_json(folder/'metrics.json', measured)
    elif load(folder/'metrics.json') != measured:
        raise ValueError('independent material-study remeasurement differs from retained metrics')
    return {'frames':len(history),'final':history[-1],
        'at_0p6':history[int(round(.6/case['dt']))], 'max_support_path_error_m':drift,
        'max_principal_stretch':max(r['max_principal_stretch'] for r in history),
        'max_z_span_m':max(r['z_span_m'] for r in history),
        'max_top_center_sag_m':history[0]['top_center_y_m']-min(r['top_center_y_m'] for r in history),
        'native_material':observed_material, 'raw_sha256':file_digest(raw), 'metrics_sha256':file_digest(folder/'metrics.json')}


def child(root, case_id):
    from clothbenchagent.cipc_shell_driver import run
    plan = load(Path(root)/'plan.json'); audit_inputs(plan)
    case = next(c for c in plan['cases'] if c['id'] == case_id)
    config = load(Path(root)/case_id/'config.json')
    if digest(config) != case['config_sha256']:
        raise ValueError('study configuration changed')
    resource.setrlimit(resource.RLIMIT_AS,(8*1024**3,8*1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE,(256*1024**2,256*1024**2))
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    run(config,plan['repository'],plan['build'],Path(root)/case_id/'execution',case['steps'],case.get('motion'),case.get('newton_tolerance'))


def execute(plan):
    root = Path(plan['root']); results = []
    for case in plan['cases']:
        audit_inputs(plan)
        if sum(p.stat().st_size for p in root.rglob('*') if p.is_file()) > plan['limits']['study_disk_bytes']:
            raise ValueError('study disk budget exhausted')
        folder = root/case['id']
        argv = [plan['python'],'-B',str(Path(__file__).resolve()),'--root',str(root),'--child',case['id']]
        env = dict(os.environ,CBA_RUN_ID=case['id'],CBA_STAGE='material_study',
                   OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',PYTHONPATH=str(ROOT))
        started = time.monotonic(); result = {'id':case['id'],'status':'ERROR','argv':argv}
        with (folder/'stdout.txt').open('xb') as out, (folder/'stderr.txt').open('xb') as err:
            try:
                run = subprocess.run(argv,cwd=str(ROOT),env=env,stdout=out,stderr=err,timeout=plan['limits']['per_case_seconds'])
                result['returncode'] = run.returncode
                if run.returncode == 0:
                    result['measurement'] = measure(root,case); result['status'] = 'PASS'
            except (subprocess.TimeoutExpired, ValueError, KeyError, OSError) as exc:
                result['error'] = type(exc).__name__+': '+str(exc)
        result['wall_seconds'] = time.monotonic()-started
        result['config_sha256'] = file_digest(folder/'config.json')
        result['artifacts'] = {p.relative_to(folder).as_posix():file_digest(p) for p in folder.rglob('*') if p.is_file()}
        immutable_json(folder/'result.json',result); results.append(result)
        print(json.dumps({'id':case['id'],'status':result['status'],'wall_seconds':result['wall_seconds'],
                          'error':result.get('error')}),flush=True)
    audit_inputs(plan)
    summary = {'schema_version':'cipc-material-study-result-v1','plan_sha256':file_digest(root/'plan.json'),
        'model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,
        'status':'PASS' if all(r['status']=='PASS' for r in results) else 'INCOMPLETE',
        'scope':'Engineering comparisons, not target-material accuracy acceptance.',
        'results':[{'id':r['id'],'status':r['status'],'result_sha256':file_digest(root/r['id']/'result.json'),
                    'measurement':r.get('measurement')} for r in results]}
    immutable_json(root/'summary.json',summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',required=True); parser.add_argument('--child')
    parser.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    parser.add_argument('--build',default=str(ROOT/'output/cipc_native_20260924_CQ3UqC/build'))
    parser.add_argument('--s01',default=str(ROOT/'output/paper_three_track_20261008/s01_live_004'))
    parser.add_argument('--s02',default=str(ROOT/'output/paper_three_track_20261009/s02_live_001'))
    parser.add_argument('--execute',action='store_true')
    parser.add_argument('--case',action='append',dest='cases')
    parser.add_argument('--newton-tolerance',type=float)
    parser.add_argument('--time-step',type=float)
    parser.add_argument('--case-family',choices=('materials','s02_boundaries'),default='materials')
    args = parser.parse_args()
    if args.child:
        child(args.root,args.child); return
    if not args.execute: parser.error('--execute required for native controls')
    predecessors = {'S02':args.s02} if args.case_family == 's02_boundaries' else {'S01':args.s01,'S02':args.s02}
    plan = freeze(args.root,predecessors,args.repository,args.build,args.cases,args.newton_tolerance,args.time_step,args.case_family)
    result = execute(plan)
    print(json.dumps({'status':result['status'],'cases':len(result['results']),'root':args.root}),flush=True)


if __name__ == '__main__': main()
