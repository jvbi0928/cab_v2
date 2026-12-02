"""Real, small CPU registry integration probe; NOT the formal MSC protocol.

Uses explicit pre-existing tiny development assets. This is not a from-scratch
asset-generation experiment, a model evaluation, or evidence for GPU support.
"""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clothbenchagent.contracts.repository_profile import register_repository_profile
from clothbenchagent.contracts.scene_package import (
    digest, file_digest, immutable_json, instantiate_task, register_scene_package,
)
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.strict_io import content_hash
from clothbenchagent.scene_verifier.session import SceneSession


def development_package(assets):
    source = ['development_protocol']
    roles = {'base': {'count': 1, 'mode': 'static', 'representations': ['cloth'], 'source_refs': source},
             'layer': {'count': 1, 'mode': 'free_dynamics', 'representations': ['cloth'], 'source_refs': source},
             'body': {'count': 1, 'mode': 'free_dynamics', 'representations': ['deformable'], 'source_refs': source}}
    checks = []
    def add(cid, predicate, subjects, stage, params, kinds, version='1.0'):
        checks.append({'check_id': cid, 'requirement_refs': [cid], 'predicate_id': predicate,
            'predicate_version': version, 'subjects': subjects, 'stage': stage, 'phase_ref': stage,
            'parameters': params, 'evidence_requirements': kinds, 'mandatory': True,
            'dependencies': [], 'source_refs': source})
    for stage in ('loaded', 'probe', 'formal'):
        add(stage+'_inventory', 'object.inventory', list(roles), stage, {}, ['object_state'])
        add(stage+'_fixed_base', 'boundary.component_selection', ['base'], stage,
            {'selection': 'all', 'constraint_type': 'dirichlet'}, ['constraint', 'vertex_positions'])
        add(stage+'_free_components', 'boundary.component_selection', ['layer', 'body'], stage,
            {'selection': 'none', 'constraint_type': 'dirichlet'}, ['constraint', 'vertex_positions'])
    add('base_stationary', 'boundary.component_stationary', ['base'], 'formal',
        {'tolerance': 0, 'unit': 'm'}, ['vertex_positions'])
    add('body_volume', 'geometry.mesh_validity', ['body'], 'loaded',
        {'representation': 'tet', 'unit': 'm'}, ['vertex_positions', 'mesh_topology'])
    # Independently authored coordinates/connectivity, not loader-produced
    # expected data. Scope is the exact known tiny assets only.
    floor = [[-1., 0., -1.], [-1., 0., 1.], [1., 0., 1.], [1., 0., -1.]]
    references = [
        {'selector': {'role':'base','index':0}, 'vertices':floor,
         'faces':[[0,1,2],[0,2,3]],'tets':[]},
        {'selector': {'role':'layer','index':0}, 'vertices':[[x,3.,z] for x,_,z in floor],
         'faces':[[0,1,2],[0,2,3]],'tets':[]},
        {'selector': {'role':'body','index':0},
         'vertices':[[-.05,.005,-.05],[.05,.005,-.05],[0.,.005,.05],[0.,.1+.005,0.]],
         'faces':[],'tets':[[0,2,1,3]]},
    ]
    add('loaded_known_geometry', 'geometry.reference_shape', list(roles), 'loaded',
        {'references':references,'tolerance':0.,'unit':'m'}, ['vertex_positions','mesh_topology'])
    return {'schema_version': '1.0', 'package_id': 'cipc_registry_development_probe',
        'package_version': '1.2.0', 'definition_status': 'confirmed',
        'sources': {'development_protocol': {'visibility': 'construction', 'kind': 'engineering_port_test',
            'description': 'Small authored loader/constraint/clock test. Not MSC scientific acceptance.'}},
        'requirements': [{'requirement_id': check['check_id'], 'mandatory': True, 'source_refs': source}
                         for check in checks], 'parameters': {}, 'roles': roles,
        'phases': {stage: {'stage': stage, 'time_unit': 's', 'start': 0, 'end': end,
            'max_sample_gap': .02, 'time_tolerance': 1e-12, 'source_refs': source}
            for stage, end in [('loaded', 0), ('probe', .04), ('formal', .04)]},
        'checks': checks, 'assets': assets, 'references': [], 'metrics': [],
        'access': {'cohort': 'shared_task', 'construction_asset_ids': [a['asset_id'] for a in assets]},
        'budgets': {'max_repair_attempts': 3, 'max_solver_executions': 4, 'max_solver_seconds': 120,
                    'max_agent_calls': 1, 'max_agent_seconds': 1}}


def run(args):
    root, repo = Path(args.output).resolve(), Path(args.repository).resolve()
    root.mkdir(parents=True, exist_ok=False)
    profile = load(args.profile)
    registry = root/'repository_registry'
    receipt = register_repository_profile(profile, registry, {'repository': repo, 'framework': ROOT})
    build_id = next(key for key, value in profile['builds'].items() if value['backend']['actual'] == 'cpu')
    binary_sha = profile['builds'][build_id]['binary']['sha256']
    binary_record = next(value for value in profile['artifacts'].values() if value['sha256'] == binary_sha)
    binary = ROOT/binary_record['path']
    driver = repo/'Projects/FEMShell/multilayer_sphere_contact_benchmark.py'
    launcher = ROOT/'tools/launch_cipc_native.py'
    assets = {'base': Path(args.asset_root).resolve()/'contact_floor.obj',
              'body': Path(args.asset_root).resolve()/'contact_tet.vtk'}
    package = development_package([{'asset_id': key, 'path': path.name, 'sha256': file_digest(path),
        'visibility': 'construction', 'kind': 'development_mesh'} for key, path in assets.items()])
    confirmation = {'author': 'execution-owner engineering regression; not scientific protocol approval',
                    'confirmed_at': '2026-11-03', 'package_digest': digest(package)}
    registered = register_scene_package(package, root/'scene_registry', confirmation)
    instance = instantiate_task(registered, asset_root=Path(args.asset_root).resolve())
    files = {'python': {'path': str(Path(args.python).resolve()), 'category': 'executable'},
             'binary': {'path': str(binary), 'category': 'library'},
             'driver': {'path': str(driver), 'category': 'source'},
             'launcher': {'path': str(launcher), 'category': 'source'}}
    for name in ('build_manifest','build_result','exporter','ctcd','link'):
        files[name] = {'path':str(binary.parent/(name+'.json')),'category':'build_receipt'}
    for key, path in assets.items():
        files['asset_'+key] = {'path': str(path), 'category': 'asset'}
    # Profile-cited sources plus repository Python dependencies used by Drivers.
    for index, path in enumerate(sorted((repo/'Python').rglob('*.py'))):
        files['native_python_'+str(index)] = {'path': str(path), 'category': 'source'}
    stages = {}
    for stage, frames in [('loaded', 0), ('probe', 2), ('formal', 2)]:
        config = {'base_cloth_mesh': str(assets['base']), 'layer_cloth_mesh': str(assets['base']),
            'sphere_mesh': str(assets['body']), 'layer_count': 1, 'layer_spacing': 3,
            'rotation_max_deg': 0, 'base_fixed': not args.inject_base_unfixed, 'sphere_translate': [0, .005, 0],
            'sphere_scale': [1, 1, 1], 'sphere_initial_velocity': [0, 0, 0],
            'frame_num': frames, 'dt': .02, 'frame_dt': .02}
        path = immutable_json(root/'inputs'/(stage+'.json'), config)
        files[stage+'_config'] = {'path': str(path), 'category': 'config'}
        stages[stage] = {'argv': [files['python']['path'], str(launcher), '--repository', str(repo),
            '--binary', str(binary), '--binary-sha256', binary_sha, '--driver', driver.relative_to(repo).as_posix(),
            '--config', str(path)], 'cwd': str(repo), 'timeout_seconds': 40,
            'sources': [{'path': 'native/observations.jsonl', 'origin': 'runtime_export',
                         'adapter_id': 'cipc-native-jsonl-v1'}]}
    identity = profile['repository']['version_identity']['value']
    mapping = {'instance_digest': instance['instance_digest'], 'repository_version': identity, 'roles': {}}
    capabilities = {'repository_version': identity, 'capabilities': []}
    lines = driver.read_text().splitlines()
    for role, oid, field, symbol in [('base', 'shell:0', 'base_cloth_mesh', 'base_counter = sim.add_shell_3D('),
                                    ('layer', 'shell:1', 'layer_cloth_mesh', 'layer_counter = sim.add_shell_3D('),
                                    ('body', 'volume:0', 'sphere_mesh', 'sphere_counter = sim.add_object_3D(')]:
        declaration = package['roles'][role]
        common = {'capability_id': role+'.loader', 'field_path': field, 'data_type': 'mesh_path',
                  'unit': 'm', 'entrypoint': driver.name}
        mapping['roles'][role] = dict(common, object_ids=[oid], mode=declaration['mode'],
            representation=declaration['representations'][0], verified_features=[])
        capabilities['capabilities'].append(dict(common, status='supported', modes=[declaration['mode']],
            representations=declaration['representations'], features=[], source_refs=[{
                'path': driver.relative_to(repo).as_posix(), 'sha256': file_digest(driver), 'symbol': symbol,
                'line': next(i for i, text in enumerate(lines, 1) if symbol in text)}]))
    native_requirements = []
    for check in instance['checks']:
        cid = check['check_id']
        boundary = check['predicate_id'].startswith('boundary.')
        interface_id = 'tiny_probe_constraints' if boundary else 'tiny_probe_loader'
        if interface_id not in profile['interfaces']:
            raise ValueError('profile lacks the independently verified tiny-asset/driver scope; do not promote partial loader support')
        interface = profile['interfaces'][interface_id]
        symbol = 'sim.set_DBC(' if boundary else 'sphere_counter = sim.add_object_3D('
        source = {'path': driver.relative_to(repo).as_posix(), 'sha256': file_digest(driver),
                  'symbol': symbol, 'line': next(i for i, text in enumerate(lines, 1) if symbol in text)}
        native_requirements.append({'requirement_id': cid, 'gap': None,
            'operations': [{'operation_id': 'boundary.apply@1' if boundary else 'asset.load@1',
                'interface_id': interface_id, 'native_binding': interface['native_binding'], 'call_stage': 'initialize',
                'effect_chain': [{'action': 'native_update' if boundary else 'loader_return',
                                  'source_ref_ids': interface['source_refs']}],
                'source_refs': [source], 'effective_check_ids': [cid]}],
            'observations': [{'check_id': cid, 'interface_id': 'native_snapshot_stream',
                'observer_key': 'cipc_native_v1', 'reader_id': 'cipc-native-jsonl-v1',
                'evidence_kinds': check['evidence_requirements'], 'metric_id': None}]})
    mapping['native_binding'] = {'schema_version': 'native-task-binding-v1',
                                'profile_digest': content_hash(profile), 'requirements': native_requirements}
    plan = {'evidence_basis': 'measured_solver_run', 'dependency_inventory_confirmed': True, 'stages': stages,
        'asset_loaders': [
            {'loader_id':loader,'interface_id':'tiny_probe_loader','asset_file_id':asset,
             'role':role,'format_profile':fmt,'loaded_check_ids':['loaded_known_geometry']}
            for loader,asset,role,fmt in [
                ('cipc-shell-obj-v1','asset_base','base','obj-tri-v1'),
                ('cipc-shell-obj-v1','asset_base','layer','obj-tri-v1'),
                ('cipc-volume-vtk-v1','asset_body','body','vtk-legacy-ascii-tet4-v1')]],
        'execution_contract': {'schema_version':'native-execution-contract-v1','requested_backend':'cpu',
            'precision':'double','binary_file_id':'binary','proof_id':'cipc-cpu-native-v1',
            'build_reference': {'kind':'cipc-isolated-build-v1','manifest_file_id':'build_manifest',
                'result_file_id':'build_result','command_file_ids':['exporter','ctcd','link']}},
        'repair_policy': {'allowed_json_fields': {stage+'_config': ['/base_fixed'] for stage in stages}},
        'native_observer': {'adapter': 'cipc-native-v1', 'center_definition': 'bbox_center', 'length_unit': 'm'},
        'repository_profile': {'registry_root': str(registry), 'profile_id': profile['profile_id'],
            'profile_version': profile['profile_version'], 'profile_digest': receipt['profile_digest'],
            'roots': {'repository': str(repo), 'framework': str(ROOT)},
            'observer_key': 'cipc_native_v1', 'build_id': build_id},
        'execution_environment': {'cohort': 'development_not_paper', 'os': sys.platform,
            'hardware': 'host CPU; no GPU execution claimed', 'threads': 1, 'gpu': 'not_applicable_CPU',
            'time_step': .02, 'resolution': {k: file_digest(v) for k, v in assets.items()},
            'stopping_criteria': 'unchanged native solver; 0/2/2 completed frames'}}
    for name in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS'):
        os.environ[name] = '1'
    owner = SceneSession(root/'scene_run', instance, files, mapping, capabilities, plan, repo, skill_mode='off')
    def controlled_correction(context):
        targets = [issue['check_id'] for issue in context['feedback']['issues']
                   if issue['status'] == 'FAIL' and issue['check_id'] in ('loaded_inventory', 'loaded_fixed_base')]
        if not targets:
            return {'type': 'investigation', 'reason': 'Controlled injected fault is not supported by actual check failures.'}
        return {'type': 'patch', 'candidate_digest': context['feedback']['candidate_digest'],
            'check_report_digest': context['feedback']['check_report_digest'], 'check_ids': targets,
            'selection_reason': 'Controlled development intervention, not autonomous model diagnosis.', 'alternatives': [],
            'cause': 'The development harness explicitly injected base_fixed=false.',
            'cause_evidence': [{'path': driver.relative_to(repo).as_posix(), 'sha256': file_digest(driver),
                                'locator': 'if bool(config.get("base_fixed", True))'}],
            'causal_argument': 'The pinned driver gates actual native DBC activation on this exact config flag; observed base DBC is absent.',
            'expected_effect': 'Restore the frozen static base while keeping other components unconstrained.',
            'recheck_ids': [check['check_id'] for check in instance['checks']],
            'operations': [{'operation': 'json_field_replace', 'file_id': stage+'_config', 'pointer': '/base_fixed',
                            'before': False, 'after': True} for stage in stages]}
    immutable_json(root/'development_intervention.json', {'injected_base_unfixed': args.inject_base_unfixed,
        'scripted_correction': args.repair_controlled_fault, 'real_model_used': False,
        'scope': 'Independent development fault/control. Never add this to model repair success counts.'})
    result = owner.run(controlled_correction if args.repair_controlled_fault else None)
    print(json.dumps({key: result[key] for key in ('status', 'reason', 'repair_attempts', 'solver_executions', 'observer_identity')}))
    return 0 if result['status'] == 'ACCEPTED' else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('repository', 'profile', 'python', 'asset-root', 'output'):
        parser.add_argument('--'+field, required=True)
    parser.add_argument('--inject-base-unfixed', action='store_true')
    parser.add_argument('--repair-controlled-fault', action='store_true')
    args = parser.parse_args()
    if args.repair_controlled_fault and not args.inject_base_unfixed:
        parser.error('controlled correction requires explicit development fault injection')
    return run(args)


if __name__ == '__main__':
    sys.exit(main())
