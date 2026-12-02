"""Independent CGAL/SVD measurement of one actual exported garment frame."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.contracts.scene_package import immutable_json, file_digest
from tools.audit_cipc_sewing import intersections


def measure(stage_path, body_path, mesh_path, output, tolerance):
    import numpy as np
    stage=read_native_obj(stage_path,True);body=read_native_obj(body_path);mesh=read_native_obj(mesh_path)
    n=len(stage['vertices']);f=np.asarray(stage['faces']);bf=np.asarray(body['faces']);v=np.asarray(mesh['vertices'])
    if mesh['faces']!=stage['faces']+[[i+n for i in t] for t in body['faces']] or len(v)!=n+len(body['vertices']):
        raise ValueError('export topology differs from the frozen inputs')
    if not np.isfinite(v).all():raise ValueError('nonfinite export')
    uv=np.asarray(stage['uv'])[f];tri=v[f]
    dm=np.stack((uv[:,1]-uv[:,0],uv[:,2]-uv[:,0]),axis=2)
    ds=np.stack((tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=2)
    sigma=np.linalg.svd(ds@np.linalg.inv(dm),compute_uv=False)
    gaps=[float(np.linalg.norm(v[a]-(1-t)*v[b]-t*v[c])) for (a,b,c),t in stage['stitches']]
    result=dict(maximum_stretch=float(sigma.max()), minimum_stretch=float(sigma.min()),
        geometry_seam_tolerance_m=tolerance,
        export_seam_max_m=max(gaps), geometry=intersections(v[:n],f,v[n:],bf,stage['stitches'],tolerance),
        export_sha256=file_digest(mesh_path),stage_sha256=file_digest(stage_path),body_sha256=file_digest(body_path),
        scope='exact-predicate surface crossings and material-space stretches; not closed-body containment proof')
    immutable_json(output,result)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('stage','body','mesh','output'):p.add_argument('--'+k,required=True)
    p.add_argument('--seam-tolerance',type=float,default=.002)
    a=p.parse_args();measure(a.stage,a.body,a.mesh,a.output,a.seam_tolerance)
