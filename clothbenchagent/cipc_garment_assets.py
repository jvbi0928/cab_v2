"""Read-only preflight of the native CIPC stage/drape/mannequin/sequence contract.

Not a general OBJ importer: custom zero-based stitch records and one-to-one UV
indices are essential to Add_Garment_3D. Never feed this format to an ordinary
surface loader and silently lose its rest metric or seams.
"""
import math
from pathlib import Path
from .contracts.scene_package import file_digest


def read_native_obj(path, stage=False):
    path = Path(path)
    if path.stat().st_size > 64*1024**2:
        raise ValueError('native garment input exceeds bounded profile')
    vertices, uv, faces, tex_faces, stitches = [], [], [], [], []
    with path.open() as stream:
        for line in stream:
            a = line.split()
            if not a or a[0].startswith('#') or a[0] in ('g', 's', 'seam', 'o', 'usemtl', 'mtllib', 'vn'):
                continue
            if a[0] in ('v', 'vt'):
                n = 3 if a[0] == 'v' else 2
                p = [float(v) for v in a[1:]]
                if len(p) not in ((3,) if n == 3 else (2,3)) or not all(math.isfinite(v) for v in p):
                    raise ValueError('invalid finite coordinates')
                (vertices if n == 3 else uv).append(p[:n])
            elif a[0] == 'f':
                if len(a) != 4:
                    raise ValueError('native input must be triangulated')
                fields = [v.split('/') for v in a[1:]]
                faces.append([int(v[0])-1 for v in fields])
                if stage:
                    if any(len(v) < 2 or not v[1] for v in fields):
                        raise ValueError('stage requires material coordinates')
                    tex_faces.append([int(v[1])-1 for v in fields])
            elif a[0] == 'stitch' and stage:
                if len(a) != 5:
                    raise ValueError('native stitch requires three IDs and ratio')
                stitches.append(([int(v) for v in a[1:4]], float(a[4])))
            else:
                raise ValueError('unsupported native OBJ record: ' + a[0])
    if not vertices or not faces or any(len(set(f)) != 3 or any(i < 0 or i >= len(vertices) for i in f) for f in faces):
        raise ValueError('invalid native triangle indices')
    if stage:
        if len(uv) != len(vertices) or tex_faces != faces:
            raise ValueError('CIPC Add_Garment_3D requires matching material and physical vertex indexing')
        for face in faces:
            a,b,c = [uv[i] for i in face]
            if abs((b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])) <= 1e-16:
                raise ValueError('degenerate paper triangle')
        for ids, ratio in stitches:
            if (len(set(ids)) != 3 or any(i < 0 or i >= len(vertices) for i in ids)
                    or not math.isfinite(ratio) or not 0 <= ratio <= 1):
                raise ValueError('invalid zero-based stitch or interpolation ratio')
    return dict(vertices=vertices, uv=uv, faces=faces, stitches=stitches)


def max_error(a, b):
    if len(a) != len(b):
        raise ValueError('vertex count mismatch')
    return max(abs(x-y) for p,q in zip(a,b) for x,y in zip(p,q))


def inspect_bundle(repository, garment, sequence, steps):
    if garment not in ('dress_knife','multilayer') or sequence not in ('Kick','Rumba_Dancing'):
        raise ValueError('unreviewed native asset family')
    if type(steps) is not int or steps < 1:
        raise ValueError('positive native step count required')
    base = Path(repository).resolve()/'Projects/FEMShell/input'
    paths = dict(stage=base/garment/'stage.obj', drape=base/garment/'drape.obj', body=base/'wm2_15k.obj')
    stage = read_native_obj(paths['stage'], True)
    drape, body = read_native_obj(paths['drape']), read_native_obj(paths['body'])
    n = len(stage['vertices'])
    expected_faces = stage['faces'] + [[i+n for i in f] for f in body['faces']]
    if len(drape['vertices']) != n+len(body['vertices']) or drape['faces'] != expected_faces:
        raise ValueError('drape must retain garment+body identity and ordered connectivity')
    # The native driver rotates the Z-up mannequin by -90 degrees about X.
    world_body = [[x,z,-y] for x,y,z in body['vertices']]
    body_error = max_error(drape['vertices'][n:], world_body)
    if body_error > 2e-6:
        raise ValueError('drape body differs from native initial mannequin')
    available = {int(p.stem[5:]):p for p in (base/sequence).glob('shell*.obj') if p.stem[5:].isdigit()}
    if sorted(available) != list(range(len(available))) or steps > len(available):
        raise ValueError('requested steps exceed a contiguous available body sequence')
    frames = []
    for i in range(steps):
        mesh = read_native_obj(available[i])
        if len(mesh['vertices']) != len(world_body) or mesh['faces'] != body['faces']:
            raise ValueError('body motion changed vertex identity/connectivity')
        if i == 0 and max_error([[x,y-.75,z] for x,y,z in mesh['vertices']],world_body) > 2e-6:
            raise ValueError('motion frame zero does not match initial body')
        frames.append(dict(native_step=i+1, source_frame=i, path=str(available[i]), sha256=file_digest(available[i])))
    return dict(schema='cipc-native-garment-assets-v1', garment=garment, sequence=sequence,
                status='PREFLIGHT_PASSED_NOT_SIMULATED',
                reused_assets=True, garment_vertices=n, garment_triangles=len(stage['faces']),
                stitch_constraints=len(stage['stitches']), body_vertices=len(world_body),
                body_triangles=len(body['faces']), drape_body_max_error_m=body_error,
                native_dt_s=.04, available_motion_frames=len(available), requested_steps=steps,
                motion_target_transform='[x, y-0.75, z]; step 1 consumes shell0 (native convention)',
                initial_body_transform='[x, z, -y] (Rx -90 degrees)',
                material_coordinate_source='stage.obj vt, in metres, not normalized texture UV',
                inputs={k:dict(path=str(p),sha256=file_digest(p)) for k,p in paths.items()}, frames=frames)
