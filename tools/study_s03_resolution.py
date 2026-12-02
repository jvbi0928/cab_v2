"""S03 mesh-density controls using native C-IPC, no new proposal/model calls.

Refine the rest mesh BEFORE simulation. Preserve the 10 cm discrete support
footprint, not the number of constrained vertices or the coarse selector padding.
Old frozen protocols/results remain untouched; this is not an autonomous trial.
"""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.asset_formats import read_mesh
from clothbenchagent.cipc_materials import export_sources
from clothbenchagent.cipc_shell_driver import selected_regions
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.contracts.strict_io import confined, load
from tools.study_cipc_materials import refined_mesh, execute, audit_inputs


def resolution_cases():
    cases = []
    for n in (20,40,80):
        half_window = .05+.5/n
        first, last = n//2-n//20, n//2+n//20
        fixed = [j*(n+1)+i for j in range(first,last+1) for i in range(first,last+1)]
        cases.append({'id':'s03_mesh_'+str(n),'scene':'S03','segments':n,'duration':.6,'dt':.02,'steps':30,
            'vertex_count':(n+1)**2,'triangle_count':2*n*n,'bend_scale':1.,'stretch_scale':1.,
            'task_variant':'resolution_only_same_discrete_support_footprint',
            'support_bounds_m':{'min':[-.05,1.,-.05],'max':[.05,1.,.05]},
            'constraint_box':{'minimum':[.5-half_window,0,.5-half_window],
                'maximum':[.5+half_window,1,.5+half_window],
                'coordinate_space':'native_normalized_component_bounds'},
            'expected_fixed_regions':[fixed]})
    return cases


def freeze(root, predecessor, repository, build, resolutions=None, case_seconds=180):
    if (type(case_seconds) is not int or not 1 <= case_seconds <= 600 or
            (resolutions is not None and (not resolutions or len(set(resolutions))!=len(resolutions) or
                any(type(n) is not int or n not in (20,40,80) for n in resolutions)))):
        raise ValueError('known unique resolutions and bounded execution time required')
    root, predecessor = Path(root).absolute(), Path(predecessor).absolute()
    if root.exists() or any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        raise ValueError('new nonredirected resolution-study directory required')
    root.relative_to(ROOT)
    prior = load(predecessor/'result.json')
    def verified(relative):
        path = confined(predecessor,relative)
        if file_digest(path)!=prior['artifacts'][relative]:
            raise ValueError('original engineering evidence changed')
        return path
    authority = load(verified('authority.json'))
    normal = load(verified('normal/result.json'))
    if (prior['status']!='PASS' or prior['candidate_id']!='S03' or
            prior['agent_closed_loop_success'] is not False or authority['model_calls']!=0 or
            authority['evidence_level']!='owner_authored_native_integration_test' or not normal['control_passed']):
        raise ValueError('passing explicitly owner-authored S03 fixture required')
    config_path = verified('normal/config.json'); original_config = load(config_path)
    if original_config['schema']!='cipc-world-shell-regions-v1' or len(original_config['objects'])!=1:
        raise ValueError('single central-support v1 fixture required')
    obj = original_config['objects'][0]
    mesh_path = verified(Path(obj['path']).relative_to(predecessor).as_posix())
    mesh = read_mesh(mesh_path,'obj-tri-v1')
    if mesh['sha256']!=obj['sha256'] or len(mesh['vertices'])!=441 or len(mesh['faces'])!=800:
        raise ValueError('original rest mesh differs')
    expected = [[i/20-.5,1.,j/20-.5] for j in range(21) for i in range(21)]
    if max(abs(a-b) for v,w in zip(mesh['vertices'],expected) for a,b in zip(v,w))>1e-6:
        raise ValueError('original mesh is not the declared 1 m horizontal patch')
    cases = resolution_cases()
    if selected_regions(mesh['vertices'],[obj['constraint_box']])!=cases[0]['expected_fixed_regions']:
        raise ValueError('original support is not the nine central nodes')
    if resolutions is not None:
        cases=[c for c in cases if c['segments'] in resolutions]
    binaries = list(Path(build).glob('JGSL*.so'))
    if len(binaries)!=1: raise ValueError('one configured native binary required')
    root.mkdir(parents=True)
    report,_ = export_sources(repository,root/'native_material_sources')
    for case in cases:
        folder = root/case['id']; folder.mkdir()
        config = copy.deepcopy(original_config)
        if case['segments']!=20:
            refined_mesh(mesh,folder/'cloth.obj',case['segments'])
            config['objects'][0].update(path=str(folder/'cloth.obj'),sha256=file_digest(folder/'cloth.obj'))
        config['objects'][0]['constraint_box'] = copy.deepcopy(case['constraint_box'])
        actual = read_mesh(config['objects'][0]['path'],'obj-tri-v1')
        case['fixed_regions'] = selected_regions(actual['vertices'],[case['constraint_box']])
        if (case['fixed_regions']!=case['expected_fixed_regions'] or
                len(actual['vertices'])!=case['vertex_count'] or len(actual['faces'])!=case['triangle_count']):
            raise ValueError('refinement identity or support membership differs')
        selected = [actual['vertices'][i] for i in case['fixed_regions'][0]]
        for key,reduction in (('min',min),('max',max)):
            if any(abs(reduction(p[k] for p in selected)-case['support_bounds_m'][key][k])>1e-6 for k in range(3)):
                raise ValueError('refinement changed actual support footprint')
        case['config_sha256'] = digest(config)
        immutable_json(folder/'config.json',config)
    sources = ('tools/study_s03_resolution.py','tools/study_cipc_materials.py',
        'clothbenchagent/cipc_shell_driver.py','clothbenchagent/native_cipc.py',
        'clothbenchagent/cipc_materials.py','clothbenchagent/asset_formats.py')
    plan = {'schema_version':'cipc-material-study-v1','study_family':'s03_resolution',
        'root':str(root),'authorization':'User feedback: 布料网格太大了，不够细腻; bounded mesh-refinement development comparison.',
        'agent_model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,'fresh_assets':False,
        'evidence_level':'owner_authored_native_resolution_controls',
        'asset_origin':'Original owner-authored engineering rest mesh; deterministic linear refinement before simulation.',
        'repository':str(Path(repository).absolute()),'build':str(Path(build).absolute()),
        'python':'/home/gts/anaconda3/envs/IPC/bin/python3.10',
        'binary':{'path':str(binaries[0].absolute()),'sha256':file_digest(binaries[0])},
        'native_sources':report['sources'],'source_hashes':{str(ROOT/p):file_digest(ROOT/p) for p in sources},
        'predecessors':{'S03':{'root':str(predecessor),'result_sha256':file_digest(predecessor/'result.json'),
            'config_path':str(config_path),'config_sha256':file_digest(config_path),
            'mesh_path':str(mesh_path),'mesh_sha256':mesh['sha256']}},'cases':cases,
        'limits':{'per_case_seconds':case_seconds,'per_case_address_space_bytes':8*1024**3,'study_disk_bytes':2*1024**3},
        'comparisons':['Only rest-mesh discretization and its corresponding constraint indices change.',
            'Preserve actual central supported footprint 10 x 10 cm; constrain 9/25/81 nodes, not always 9.',
            'Selector padding shrinks from 7.5 to 6.25 to 5.625 cm half-width to remain between grid rows.',
            'Same constitutive values, density/thickness, gravity, contact settings, dt=.02 and 0.6 s duration.',
            'Denser meshes can alter trajectories; this is not a convergence or target-fabric accuracy certificate.'],
        'acceptance_scope':'Complete finite native states, actual material/gravity/mass/selection and support tracking; no invented realism threshold.'}
    immutable_json(root/'plan.json',plan)
    for path,sha in plan['source_hashes'].items():
        target = root/'implementation_snapshot'/Path(path).relative_to(ROOT)
        target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as stream: stream.write(Path(path).read_bytes())
        if file_digest(target)!=sha: raise ValueError('source changed during snapshot')
    audit_inputs(plan)
    return plan


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',required=True)
    parser.add_argument('--predecessor',default=str(ROOT/'output/paper_three_track_20261009/s03_native_integration_001'))
    parser.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    parser.add_argument('--build',default=str(ROOT/'output/cipc_native_20260924_CQ3UqC/build'))
    parser.add_argument('--resolution',type=int,choices=(20,40,80),action='append')
    parser.add_argument('--case-seconds',type=int,default=180)
    parser.add_argument('--execute',action='store_true'); args=parser.parse_args()
    if not args.execute: parser.error('--execute required for engineering-only controls')
    plan=freeze(args.root,args.predecessor,args.repository,args.build,args.resolution,args.case_seconds)
    result=execute(plan)
    print(json.dumps({'status':result['status'],'cases':len(result['results']),'model_calls':0}),flush=True)
    return 0 if result['status']=='PASS' else 1


if __name__=='__main__': sys.exit(main())
