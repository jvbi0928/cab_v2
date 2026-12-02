"""Bounded triangle-surface diagnosis; never certifies native provenance.

Reusable by ordinary cloth and paper garments. Optional seam adjacency comes
from an explicit same-topology paper reference, never proximity welding.
"""
import math
from pathlib import Path

from .asset_formats import read_mesh
from .cipc_garment_assets import read_native_obj
from .contracts.scene_package import file_digest


SURFACE_PROFILES=('obj-tri-v1','arcsim-obj-geometry-v1','cipc-unwelded-paper-obj-v1')


def audit_surfaces(surface, obstacles, seam_reference=None, seam_tolerance_m=.002,
                   surface_profile=None, obstacle_profiles=None):
    if (type(seam_tolerance_m) not in (int,float) or not math.isfinite(seam_tolerance_m)
            or not 0<=seam_tolerance_m<=.05 or not isinstance(obstacles,list) or len(obstacles)>8):
        raise ValueError('bounded explicit geometric diagnostic parameters required')
    # The same explicitly supplied seam reference identifies paper semantics.
    # Otherwise require an explicit profile; never guess from filenames or
    # silently drop unknown OBJ records to get a successful audit.
    if surface_profile is None:
        surface_profile='cipc-unwelded-paper-obj-v1' if seam_reference is not None and Path(surface)==Path(seam_reference) else 'obj-tri-v1'
    if obstacle_profiles is None:obstacle_profiles=['obj-tri-v1']*len(obstacles)
    if (surface_profile not in SURFACE_PROFILES or not isinstance(obstacle_profiles,list) or
            len(obstacle_profiles)!=len(obstacles) or any(p not in SURFACE_PROFILES for p in obstacle_profiles)):
        raise ValueError('explicit supported surface profiles must match the obstacle list')
    inventory=[]
    def read(path,profile):
        if profile=='cipc-unwelded-paper-obj-v1':
            from .artifact_geometry import read as read_artifact
            mesh=read_artifact(path,profile)
        else:mesh=read_mesh(path,profile)
        v=mesh['vertices'];f=mesh['faces']
        if not v or not f or len(v)>100000 or len(f)>200000:
            raise ValueError('triangle diagnostic inventory exceeded')
        for face in f:
            if len(set(face))!=3 or any(not 0<=i<len(v) for i in face):
                raise ValueError('invalid triangle diagnostic indices')
            a,b,c=[v[i] for i in face];u=[x-y for x,y in zip(b,a)];w=[x-y for x,y in zip(c,a)]
            cross=[u[1]*w[2]-u[2]*w[1],u[2]*w[0]-u[0]*w[2],u[0]*w[1]-u[1]*w[0]]
            if sum(x*x for x in cross)<=1e-30:raise ValueError('degenerate triangle cannot be classified')
        inventory.append(dict(sha256=file_digest(path),vertices=len(v),triangles=len(f),profile=profile,
            interpretation='Triangle coordinates only; material and stitch records are validated but not discarded from source assets.'))
        return mesh
    cloth=read(surface,surface_profile);bv=[];bf=[];ranges=[]
    for path,profile in zip(obstacles,obstacle_profiles):
        mesh=read(path,profile);offset=len(bv);start=len(bf)
        bv.extend(mesh['vertices']);bf.extend([[i+offset for i in face] for face in mesh['faces']])
        ranges.append(dict(obstacle_index=len(ranges),triangle_start=start,triangle_stop=len(bf)))
        if len(bv)>100000 or len(bf)>200000:raise ValueError('combined obstacle diagnostic inventory exceeded')
    seams=[]
    if seam_reference is not None:
        path=Path(seam_reference)
        if path.is_symlink() or not path.is_file():raise ValueError('regular explicit seam reference required')
        paper=read_native_obj(path,True)
        if len(paper['vertices'])!=len(cloth['vertices']) or paper['faces']!=cloth['faces']:
            raise ValueError('seam reference does not match diagnostic surface topology')
        seams=paper['stitches']
    from tools.audit_cipc_sewing import intersections
    result=intersections(cloth['vertices'],cloth['faces'],bv,bf,seams,seam_tolerance_m)
    return dict(geometry=result,inputs=inventory,obstacle_triangle_ranges=ranges,
        seam_reference_sha256=file_digest(seam_reference) if seam_reference is not None else None,
        seam_tolerance_m=seam_tolerance_m,coordinates_modified=False,native_provenance_verified=False,
        scope='Supplied triangle coordinates only. Legacy body_* fields mean all supplied obstacles. '
              'Seam-related is a classification, not a waiver. No inside/outside containment proof, '
              'no task acceptance, and no automatic guarantee that candidate-exported coordinates are native states.')
