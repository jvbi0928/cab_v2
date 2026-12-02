"""Audited CIPC body/motion submesh assets, not skeletal motion retargeting."""
import json
from pathlib import Path

from .body_mesh_projection import retained_vertices, project_mesh, verify_pose_topology
from .cipc_garment_assets import read_native_obj, max_error
from .contracts.scene_package import immutable_json, file_digest

SCHEMA = 'cipc-body-component-variant-v1'
SEQUENCES = ('Kick', 'Rumba_Dancing')


def write_surface(path, mesh):
    with Path(path).open('x') as stream:
        stream.write('# Explicit body-component projection; coordinates preserved.\n')
        for p in mesh['vertices']:
            stream.write('v ' + ' '.join('%.17g' % x for x in p) + '\n')
        for face in mesh['faces']:
            stream.write('f ' + ' '.join(str(i+1) for i in face) + '\n')
    actual = read_native_obj(path)
    if actual['vertices'] != mesh['vertices'] or actual['faces'] != mesh['faces']:
        raise ValueError('derived surface did not round-trip exactly')


def file_record(path):
    p = Path(path).resolve()
    return dict(path=str(p), sha256=file_digest(p))


def checked_file(record):
    if set(record) != {'path', 'sha256'}:
        raise ValueError('explicit hashed asset record required')
    p = Path(record['path'])
    if not p.is_absolute() or p != p.resolve() or not p.is_file() or file_digest(p) != record['sha256']:
        raise ValueError('body/motion asset changed or redirected: ' + str(p))
    return p


def create(repository, body_path, expected_sha256, removed_seeds, sequences, frames, output):
    repo = Path(repository).resolve(); body_path = Path(body_path).resolve()
    out = Path(output).absolute()
    if out.exists() or out != out.resolve():
        raise ValueError('fresh canonical body-variant output required')
    if file_digest(body_path) != expected_sha256:
        raise ValueError('reviewed parent body identity changed')
    if type(frames) is not int or not 2 <= frames <= 121:
        raise ValueError('bounded native motion frame count required')
    if not sequences or len(set(sequences)) != len(sequences) or any(s not in SEQUENCES for s in sequences):
        raise ValueError('explicit reviewed native motion sequences required')
    source = read_native_obj(body_path)
    keep = retained_vertices(len(source['vertices']), source['faces'], removed_seeds)
    body = project_mesh(source, keep)
    out.mkdir(parents=True)
    write_surface(out/'body.obj', body)
    records = {}
    inputs = {str(body_path): expected_sha256}
    sources = [Path(__file__).resolve(), Path(__file__).with_name('body_mesh_projection.py'),
               Path(__file__).with_name('cipc_garment_assets.py')]
    inputs.update({str(p):file_digest(p) for p in sources})
    for seq in sequences:
        folder = out/seq; folder.mkdir()
        rows = []
        for i in range(frames):
            path = repo/'Projects/FEMShell/input'/seq/('shell%d.obj' % i)
            record = file_record(path); pose = read_native_obj(path)
            verify_pose_topology(source, pose)
            if i == 0 and max_error([[x,y-.75,z] for x,y,z in pose['vertices']],
                                    [[x,z,-y] for x,y,z in source['vertices']]) > 2e-6:
                raise ValueError('motion frame zero differs from the parent initial body')
            projected = project_mesh(pose, keep)
            derived = folder/('shell%d.obj' % i); write_surface(derived, projected)
            if file_digest(path) != record['sha256']:
                raise ValueError('source pose changed while projecting')
            rows.append(dict(source_frame=i, source=record, derived=file_record(derived)))
            inputs[str(path)] = record['sha256']
        records[seq] = rows
    if not all(file_digest(p) == sha for p,sha in inputs.items()):
        raise ValueError('parent source changed during bundle generation')
    result = dict(schema_version=SCHEMA, source_body=file_record(body_path), body=file_record(out/'body.obj'),
        removed_component_seeds=list(removed_seeds), new_to_source_vertices=keep,
        source_vertices=len(source['vertices']), source_triangles=len(source['faces']),
        vertices=len(body['vertices']), triangles=len(body['faces']), sequences=records,
        inputs=inputs, simulated=False, motion_retargeted=False,
        scope='Whole explicitly selected components removed from every pose; retained coordinates and topology unchanged. No body smoothing, shape change, pose interpolation or garment reuse.')
    immutable_json(out/'body_motion_bundle.json', result)
    return result


def verify(bundle_path, body_path, sequence, frames, repository):
    """Reconstruct the actual projection, not just trust a producer receipt."""
    path = Path(bundle_path).resolve(); root = path.parent
    native_folder = Path(repository).resolve()/'Projects/FEMShell/input'/sequence
    r = json.loads(path.read_text())
    from .body_asset_package import BUNDLE_SCHEMA,load_package
    if r.get('schema_version')==BUNDLE_SCHEMA:
        package=load_package(root/'manifest.json')
        if package['bundle']!=path:raise ValueError('body package bundle mismatch')
        native_folder=root/'reference/Projects/FEMShell/input'/sequence
    else:package=None
    if (r.get('schema_version') not in (SCHEMA,BUNDLE_SCHEMA) or r.get('simulated') is not False
            or r.get('motion_retargeted') is not False or sequence not in SEQUENCES
            or type(frames) is not int or not 1 <= frames <= 121):
        raise ValueError('unsupported body projection bundle')
    parent_path = checked_file(r['source_body']); projected_path = checked_file(r['body'])
    if projected_path != root/'body.obj' or projected_path != Path(body_path).resolve():
        raise ValueError('bundle refers to a different initial body')
    source = read_native_obj(parent_path); actual = read_native_obj(projected_path)
    keep = retained_vertices(len(source['vertices']), source['faces'], r['removed_component_seeds'])
    if r['new_to_source_vertices'] != keep:
        raise ValueError('body mapping differs from explicit component selection')
    expected = project_mesh(source, keep)
    if actual['vertices'] != expected['vertices'] or actual['faces'] != expected['faces']:
        raise ValueError('retained body coordinates or topology changed')
    if (r['source_vertices'] != len(source['vertices']) or r['source_triangles'] != len(source['faces'])
            or r['vertices'] != len(expected['vertices']) or r['triangles'] != len(expected['faces'])):
        raise ValueError('body count metadata mismatch')
    rows = r['sequences'].get(sequence)
    if not isinstance(rows, list) or len(rows) < frames or len(rows) > 121:
        raise ValueError('requested motion is unavailable in body bundle')
    inputs = dict(r['inputs']); inputs.update({str(path):file_digest(path),str(projected_path):file_digest(projected_path)})
    if package is not None:inputs.update(package['files'])
    selected = []
    for i,row in enumerate(rows[:frames]):
        if row['source_frame'] != i:
            raise ValueError('noncontiguous body source frames')
        parent = checked_file(row['source']); derived = checked_file(row['derived'])
        if parent != native_folder/('shell%d.obj' % i):
            raise ValueError('body pose source differs from the configured native sequence')
        if derived != root/sequence/('shell%d.obj' % i):
            raise ValueError('redirected body pose artifact')
        pose = read_native_obj(parent); projected = read_native_obj(derived)
        verify_pose_topology(source, pose)
        expected_pose = project_mesh(pose, keep)
        if projected['vertices'] != expected_pose['vertices'] or projected['faces'] != actual['faces']:
            raise ValueError('motion does not use the same exact vertex projection')
        if i == 0 and max_error([[x,y-.75,z] for x,y,z in projected['vertices']],
                                [[x,z,-y] for x,y,z in actual['vertices']]) > 2e-6:
            raise ValueError('derived motion frame zero mismatch')
        inputs.update({str(parent):row['source']['sha256'],str(derived):row['derived']['sha256']})
        selected.append(derived)
    # Source implementations are kept as provenance; runtime source equality is
    # separately frozen by the caller. All original geometry inputs must match.
    for p,sha in inputs.items():
        if Path(p).suffix not in ('.py', '.h', '.cpp') and file_digest(p) != sha:
            raise ValueError('body bundle source geometry changed')
    return dict(paths=selected, inputs=inputs, bundle_sha256=file_digest(path),
                mapping_verified=True, retained_vertices=len(keep), removed_vertices=len(source['vertices'])-len(keep))
