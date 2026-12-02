"""Requested versus evidenced execution backend, never hardware-label inference.

The owner freezes build receipts and the static observer supplies the proof.
These receipts are an audit chain, not authentication against a same-UID actor.
"""
from pathlib import Path

from ..contracts.scene_package import digest, file_digest, number
from ..contracts.strict_io import exact_fields, load, confined


def _entry(files, key, categories):
    value = files.get(key)
    if not value or value['category'] not in categories:
        raise ValueError('backend contract needs inventoried ' + key)
    path = Path(value['path']).absolute()
    if any(p.is_symlink() for p in (path,)+tuple(path.parents)) or not path.is_file():
        raise ValueError('backend dependency is missing or redirected')
    return path


def verify_build(reference, files, binary):
    exact_fields(reference, {'kind','manifest_file_id','result_file_id','command_file_ids'})
    manifest_path = _entry(files,reference['manifest_file_id'],('build_receipt',))
    result_path = _entry(files,reference['result_file_id'],('build_receipt',))
    manifest, result = load(manifest_path), load(result_path)
    if result.get('status') != 'BUILT' or Path(result['binary']).resolve() != binary.resolve():
        raise ValueError('selected binary does not belong to a successful build receipt')
    if reference['kind'] == 'stiffgipc-fresh-build-v1':
        if (manifest.get('schema_version') != reference['kind'] or result.get('schema_version') != 'stiffgipc-fresh-build-result-v1' or
                result['build_manifest_sha256'] != file_digest(manifest_path) or result['returncode'] != 0 or
                result['timed_out'] or result['sources_and_configuration_unchanged'] is not True or reference['command_file_ids']):
            raise ValueError('GPU build failed, stale or incompletely receipted')
        port = Path(__file__).resolve().parents[1]/'native_ports/stiffgipc_snapshot_v1.hpp'
        if (manifest.get('instrumentation_sha256') != file_digest(port) or not manifest.get('source_hashes') or
                not manifest.get('compiler_hashes') or not manifest.get('build_configuration_hashes')):
            raise ValueError('GPU build requires the registered observation port and actual source/compiler/options inventory')
        if file_digest(binary) != result['binary_sha256'] or digest(manifest['source_hashes']) != manifest['source_digest']:
            raise ValueError('GPU build source/binary identity changed')
        for relative, expected in manifest['source_hashes'].items():
            if file_digest(confined(manifest['source_root'],relative)) != expected:
                raise ValueError('GPU source changed after build; old binary is not current')
        for path, expected in dict(manifest['build_configuration_hashes'], **manifest['compiler_hashes']).items():
            if file_digest(path) != expected:
                raise ValueError('GPU compiler or build options changed')
        for path, expected in manifest.get('dependency_hashes',{}).items():
            if file_digest(path) != expected:
                raise ValueError('GPU build dependency changed')
        cmake = Path(manifest['command'][0])
        if file_digest(cmake) != manifest['cmake_sha256']:
            raise ValueError('build tool changed')
    elif reference['kind'] == 'cipc-isolated-build-v1':
        if (manifest.get('schema_version') != reference['kind'] or
                result['sources_unchanged_during_build'] is not True or result['original_binary_unchanged'] is not True or
                file_digest(binary) != result['sha256']):
            raise ValueError('CPU build failed, changed or missing exact binary')
        if not isinstance(reference['command_file_ids'],list) or len(reference['command_file_ids']) != 3:
            raise ValueError('CPU build requires both compile receipts and its actual link receipt')
        commands = [load(_entry(files,k,('build_receipt',))) for k in reference['command_file_ids']]
        if any(c['returncode'] != 0 or c['timed_out'] for c in commands):
            raise ValueError('native compilation/link did not complete')
        if sum('-c' in c['argv'] for c in commands) != 2 or not any(str(binary) in c['argv'] and '-shared' in c['argv'] for c in commands):
            raise ValueError('compile/link receipts do not produce this native binary')
        for path, expected in dict(manifest['source_hashes'], **manifest['dependency_hashes']).items():
            if file_digest(path) != expected:
                raise ValueError('CPU source or linked dependency changed after build')
    else:
        raise ValueError('unregistered build-receipt validator')
    return {'build_kind':reference['kind'],'manifest_sha256':file_digest(manifest_path),
            'result_sha256':file_digest(result_path),'binary_sha256':file_digest(binary),
            'source_to_build_to_binary':'verified_recorded_scope',
            'limitations':manifest.get('limitations',['Historical CPU build receipt; system toolchain was not hermetically captured.'])}


def validate_execution_contract(plan, files):
    contract = plan.get('execution_contract')
    observer = (plan.get('native_observer') or {}).get('adapter')
    if contract is None:
        if observer == 'stiffgipc-device-v1':
            raise ValueError('GPU native observer requires explicit execution/backend contract')
        return None
    exact_fields(contract, {'schema_version','requested_backend','precision','binary_file_id','build_reference','proof_id'})
    if contract['schema_version'] != 'native-execution-contract-v1' or contract['precision'] != 'double':
        raise ValueError('registered execution contract and explicit precision required')
    proofs = {'cipc-cpu-native-v1':('cpu','cipc-native-v1','cipc-isolated-build-v1'),
              'cipc-shell-state-cpu-v1':('cpu','cipc-shell-state-v1','cipc-isolated-build-v1'),
              'stiffgipc-device-v1':('gpu','stiffgipc-device-v1','stiffgipc-fresh-build-v1')}
    proof = proofs.get(contract['proof_id'])
    if not proof or (contract['requested_backend'],observer,contract['build_reference']['kind']) != proof:
        raise ValueError('requested backend disagrees with registered observer/proof/build; fallback forbidden')
    binary = _entry(files,contract['binary_file_id'],('library','executable'))
    build = verify_build(contract['build_reference'],files,binary)
    for stage in plan['stages'].values():
        for config in [stage]+stage.get('extensions',[]):
            argv = config['argv']
            if proof[0] == 'gpu':
                if Path(argv[0]).resolve() != binary.resolve():
                    raise ValueError('GPU execution must directly launch the build-receipted binary')
            else:
                launcher = Path(__file__).resolve().parents[2]/'tools/launch_cipc_native.py'
                if (len(argv)<2 or Path(argv[1]).resolve() != launcher or '--binary' not in argv or '--binary-sha256' not in argv or
                        Path(argv[argv.index('--binary')+1]).resolve() != binary.resolve() or
                        argv[argv.index('--binary-sha256')+1] != build['binary_sha256'] or
                        not any(Path(f['path']).resolve()==launcher and f['category']=='source' for f in files.values())):
                    raise ValueError('CPU proof requires registered exact-module launcher and inventoried source')
    return dict(build,contract_digest=digest(contract),proof_id=contract['proof_id'],requested_backend=contract['requested_backend'])


def verify_backend_execution(plan, files, execution):
    identity = validate_execution_contract(plan,files)
    if identity is None:
        return {'status':'UNAVAILABLE','actual_backend':'unknown','reason':'legacy execution has no backend proof contract'}
    if execution['returncode'] != 0 or execution['timed_out'] or execution.get('inputs_unchanged') is False:
        return dict(identity,status='ERROR',actual_backend='unknown',reason='execution did not complete with unchanged inputs')
    from .observer_registry import observer_manifest
    manifest = observer_manifest(plan['native_observer']['adapter'])
    relative = manifest['artifacts'][0]['path']
    path = confined(execution['output_dir'],relative)
    if file_digest(path) != execution['artifacts'][relative]['sha256']:
        raise ValueError('backend proof raw bytes changed')
    if identity['proof_id'] == 'stiffgipc-device-v1':
        from ..native_stiffgipc import read_snapshots
        steps, device, last, sums = 0,None,None,{}
        for row, _ in read_snapshots(path,execution['run_id']):
            steps += 1
            device,last = row['device'],row
            for key,value in row['timing'].items():
                if key.endswith('_seconds'): sums[key] = sums.get(key,0)+number(value)
        if last['native_completed_step'] != plan['native_observer']['frame_limit']:
            raise ValueError('GPU process returned without the requested native completed steps')
        timing_path = confined(execution['output_dir'],'observer_export_times.jsonl')
        if file_digest(timing_path) != execution['artifacts']['observer_export_times.jsonl']['sha256']:
            raise ValueError('GPU observer timing bytes changed')
        from ..contracts.strict_io import loads
        count = 0
        with timing_path.open() as stream:
            for i,text in enumerate(stream):
                timing = loads(text)
                exact_fields(timing,{'step','export_wall_seconds','total_observer_seconds'})
                if timing['step'] != i or any(number(timing[k]) < 0 for k in ('export_wall_seconds','total_observer_seconds')):
                    raise ValueError('GPU observer timing sequence or value invalid')
                sums['observer_export_seconds'] = sums.get('observer_export_seconds',0)+timing['export_wall_seconds']
                sums['observer_total_seconds'] = sums.get('observer_total_seconds',0)+timing['total_observer_seconds']
                count += 1
        if count != steps: raise ValueError('GPU observer timing incomplete')
        sums.update(initialization_seconds=None,rendering_seconds=None)
        actual, precision = last['actual_backend'],last['precision']
        completion = last['snapshot']
        end = last['time']
    else:
        from .observations import _cipc_frames
        steps = sum(1 for _ in _cipc_frames(path,{'run_id':execution['run_id'],'expected_subjects':[]}))
        if not steps: raise ValueError('CPU port produced no validated native state')
        actual, precision, device, sums, end = 'cpu','double',None,{},None
        completion = {'owner':'host_native_arrays','completion':'synchronous exact-module return with native step clock',
                      'basis':'audited CPU build + exact imported module launcher + actual native arrays, not hardware label'}
    if actual != identity['requested_backend'] or precision != plan['execution_contract']['precision']:
        raise ValueError('actual backend/precision differs from frozen request')
    return dict(identity,status='VERIFIED',actual_backend=actual,precision=precision,device=device,
                snapshot_count=steps,final_time=end,completion=completion,timing=sums,
                raw_reference={'path':relative,'sha256':file_digest(path),'run_id':execution['run_id']},
                scope='execution provenance/completed snapshot only; not task or numerical quality acceptance')


def native_execution_diagnostics(plan, files, execution):
    """Parse a source-audited numeric CUDA error record, not keyword guessing.

    A CUDA error's report site is not necessarily the faulty kernel (async
    errors may surface on a later API call). No unique root cause is claimed.
    """
    if (plan.get('execution_contract') or {}).get('proof_id') != 'stiffgipc-device-v1':
        return []
    reference = plan['execution_contract']['build_reference']
    manifest = load(_entry(files,reference['manifest_file_id'],('build_receipt',)))
    formatter_rel = 'StiffGIPC/cuda_tools/cuda_tools.h'
    formatter = confined(manifest['source_root'],formatter_rel)
    if file_digest(formatter) != manifest['source_hashes'].get(formatter_rel):
        raise ValueError('CUDA error formatter differs from actual build')
    raw_path = confined(execution['output_dir'],'stderr.txt')
    if file_digest(raw_path) != execution['artifacts']['stderr.txt']['sha256']:
        raise ValueError('CUDA diagnostic output changed')
    if raw_path.stat().st_size > 4*1024**2:
        return []  # no unbounded log ingestion or inferred category
    import re
    pattern = re.compile(r'^(.+)\[([0-9]+)\]: CUDA Running API error\[([0-9]+)\]: (.+)$')
    codes = {2:'gpu_out_of_memory',35:'gpu_driver_incompatible',100:'gpu_device_unavailable',
             700:'gpu_illegal_memory_access',719:'gpu_launch_failure'}
    records = []
    for number_line,text in enumerate(raw_path.read_text().splitlines(),1):
        match = pattern.match(text)
        if not match: continue
        location,source_line,code,_ = match.groups()
        source = Path(location)
        try: relative = source.relative_to(Path(manifest['source_root'])).as_posix()
        except ValueError: continue
        if (relative not in manifest['source_hashes'] or
                file_digest(confined(manifest['source_root'],relative)) != manifest['source_hashes'][relative]):
            raise ValueError('native CUDA report site no longer matches compiled source')
        records.append({'category':codes.get(int(code),'gpu_runtime_error_unclassified'),'native_error_code':int(code),
            'raw_ref':{'path':'stderr.txt','sha256':file_digest(raw_path),'line':number_line},
            'source_ref':{'path':relative,'sha256':manifest['source_hashes'][relative],'line':int(source_line)},
            'formatter_source_ref':{'path':formatter_rel,'sha256':file_digest(formatter)},
            'scope':'native numeric runtime error, report site is not proof of originating kernel/root cause',
            'automatic_fallback_authorized':False})
    return records
