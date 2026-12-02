"""Triangulate real paper panels without welding away material coordinates.

Engineering worker, not a fitted-garment or autonomous-pipeline verdict. Uses
the pinned upstream CGAL panel mesher and its explicit seam orientation.
"""
import argparse
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys
ROOT = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(ROOT))
from clothbenchagent.garment_library import REVISION, audit_pattern
from clothbenchagent.garment_geometry import validate_panel_mesh, paired_stitches, validate_curve_loop
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.contracts.scene_package import immutable_json, file_digest


def mesh(repository, pattern, output, spacing_cm, floor_y=-.75, placement_path=None):
    import numpy as np
    repository, pattern, output = Path(repository).resolve(), Path(pattern).resolve(), Path(output).absolute()
    if output.exists() or output != output.resolve():
        raise ValueError('fresh canonical output required')
    if not .25 <= spacing_cm <= 1.0 or not np.isfinite(floor_y):
        raise ValueError('reviewed worker spacing is 0.25..1 cm, finite floor required')
    if (subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=str(repository), text=True).strip() != REVISION
            or subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=all'], cwd=str(repository), text=True)):
        raise ValueError('clean pinned upstream required')
    source = json.loads(pattern.read_text()); audit_pattern(source)
    from clothbenchagent.garment_outfit import validate_composition,mesh_garment_owners
    composition=validate_composition(source) if 'garment_composition' in source else None
    inputs = {str(p):file_digest(p) for p in [pattern, Path(__file__).resolve(), ROOT/'clothbenchagent/garment_geometry.py']}
    inputs[str(ROOT/'clothbenchagent/garment_outfit.py')]=file_digest(ROOT/'clothbenchagent/garment_outfit.py')
    inputs.update({str(p):file_digest(p) for p in sorted((repository/'pygarment').rglob('*.py'))})
    shifts = {}
    if placement_path is not None:
        placement_path = Path(placement_path).resolve()
        shifts = json.loads(placement_path.read_text())
        inputs[str(placement_path)] = file_digest(placement_path)
        if set(shifts) != set(source['pattern']['panels']):
            raise ValueError('explicit placement translation for every panel required')
        for delta in shifts.values():
            if len(delta) != 3 or any(type(v) not in (int,float) for v in delta) or not np.isfinite(delta).all():
                raise ValueError('finite panel translation required')
    sys.path.insert(0, str(repository))
    from pygarment.meshgen.boxmeshgen import BoxMesh
    obj = BoxMesh(str(pattern), res=spacing_cm)
    obj.load_panels()
    # Inherited VisPattern.is_self_intersecting flips curve control Y for SVG
    # display. BoxMesh.Edge uses unflipped material-space controls. Reusing
    # the display checker here can reject a valid hood or certify wrong curves.
    curve_audits={name:validate_curve_loop([e.curve for e in panel.edges]) for name,panel in obj.panels.items()}
    obj.gen_panel_meshes()
    # DO NOT call BoxMesh.load()/collapse_stitch_vertices(): CIPC needs the
    # separate panel identities plus undeformed material coordinates.
    rest, placed, faces, panels, offsets = [], [], [], [], {}
    for name in sorted(obj.panels):
        panel = obj.panels[name]; offsets[name] = len(rest)
        r = np.asarray(panel.panel_vertices, float)/100
        g = np.asarray(panel.rot_trans_panel(panel.panel_vertices), float)/100
        # Both GarmentCode and rotated native mannequin are Y-up, +Z front.
        g[:, 1] += floor_y
        if name in shifts: g += np.asarray(shifts[name])
        f = np.asarray(panel.panel_faces, int)
        chains = [[int(i) for i in e.vertex_range] for e in panel.edges]
        from CGAL.CGAL_Kernel import Point_2,Polygon_2
        polygon=Polygon_2([Point_2(*r[i]) for chain in chains for i in chain[:-1]])
        if not polygon.is_simple():raise ValueError('self-intersecting discretized material boundary')
        audit = validate_panel_mesh(r, g, f, chains)
        audit['curves']=curve_audits[name]
        start = len(rest); first_face = len(faces)
        rest.extend(r.tolist()); placed.extend(g.tolist()); faces.extend((f+start).tolist())
        panels.append(dict(name=name, vertex_start=start, vertex_count=len(r), face_start=first_face,
                           face_count=len(f), boundary_chains=[[i+start for i in c] for c in chains], audit=audit))
        if composition:panels[-1]['garment_id']=composition['panel_sources'][name]['garment_id']
    seams, constraints = [], []
    for i, seam in enumerate(obj.stitches):
        a, b = obj._swap_stitch_ranges(seam)
        a = [int(v)+offsets[seam.panel_1] for v in a]; b = [int(v)+offsets[seam.panel_2] for v in b]
        same_panel=seam.panel_1==seam.panel_2
        rows = paired_stitches(a, b,allow_shared_endpoints=same_panel)
        seams.append(dict(id=i, panels=[seam.panel_1, seam.panel_2], edges=[seam.edge_1, seam.edge_2],
                          chain_a=a, chain_b=b, reversed_first=seam.swap,
                          constraint_start=len(constraints), constraint_count=len(rows)))
        if same_panel:seams[-1]['shared_material_apices_without_self_constraint']=sorted(set(a)&set(b))
        constraints.extend(rows)
    output.mkdir(parents=True)
    data = dict(schema='material-panel-mesh-v1', rest_units='m', placement_units='m',
        rest=rest, placed=placed, faces=faces, panels=panels, seams=seams, constraints=constraints,
        target_spacing_m=spacing_cm/100, source_pattern_sha256=inputs[str(pattern)],
        initial_panel_translations_m=shifts)
    if composition:
        data['garment_composition']=composition
        mesh_garment_owners(data)
    immutable_json(output/'panel_mesh.json', data)
    with (output/'stage.obj').open('x') as stream:
        stream.write('# generated unwelded panels; vt are rest metres, stitch indices are zero based\n')
        for p in placed: stream.write('v '+' '.join('%.17g'%x for x in p)+'\n')
        for p in rest: stream.write('vt '+' '.join('%.17g'%x for x in p)+'\n')
        for f in faces: stream.write('f '+' '.join('%d/%d'%(i+1, i+1) for i in f)+'\n')
        for a, b, c, t in constraints: stream.write('stitch %d %d %d %.17g\n'%(a, b, c, t))
    parsed = read_native_obj(output/'stage.obj', stage=True)
    if (parsed['vertices'] != placed or parsed['uv'] != rest or parsed['faces'] != faces
            or [[*ids, t] for ids, t in parsed['stitches']] != constraints):
        raise ValueError('native stage did not round-trip')
    unchanged = all(file_digest(p) == sha for p, sha in inputs.items())
    if not unchanged: raise ValueError('meshing input changed')
    result = dict(schema='material-panel-meshing-receipt-v1', status='MESHED_NOT_FITTED',
        vertices=len(rest), triangles=len(faces), panels=len(panels), seam_pairs=len(seams),
        constraints=len(constraints), source_revision=REVISION, inputs=inputs,
        packages={n:importlib.metadata.version(n) for n in ('cgal', 'libigl', 'numpy')},
        target_spacing_m=spacing_cm/100, actual_panels=[p['audit'] for p in panels],
        artifacts={p.name:file_digest(p) for p in output.iterdir() if p.is_file()},
        body_fit_verified=False, simulated=False, autonomous_nl=False, inputs_unchanged=unchanged,
        initial_placement='Rigid upstream panel placements, converted to native Y-up; no fitted drape reused')
    immutable_json(output/'receipt.json', result)
    print(json.dumps({k:result[k] for k in ('status','vertices','triangles','panels','seam_pairs','constraints')}))
    return result


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--repository',required=True)
    p.add_argument('--pattern',required=True); p.add_argument('--output',required=True)
    p.add_argument('--spacing-cm',type=float,default=1.0);p.add_argument('--placement-json'); a=p.parse_args()
    mesh(a.repository,a.pattern,a.output,a.spacing_cm,placement_path=a.placement_json)
