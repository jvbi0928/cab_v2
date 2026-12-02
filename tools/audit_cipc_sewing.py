"""Independent exported-mesh sewing diagnostics, including incomplete prefixes."""
import argparse
import json
from pathlib import Path
import sys
from collections import Counter
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.garment_sewing_checks import sewing_checks
from clothbenchagent.garment_geometry import sewn_vertex_classes


def triangle_soup(points,faces):
    from CGAL.CGAL_Kernel import Point_3,Triangle_3
    p=[Point_3(*v) for v in points]
    return [Triangle_3(*(p[i] for i in f)) for f in faces]


def intersections(v,f,body,bf,stitches=(),seam_tolerance_m=.002,stop_after_first=False):
    if type(stop_after_first) is not bool:raise ValueError('explicit early-rejection flag required')
    from CGAL.CGAL_AABB_tree import AABB_tree_Triangle_3_soup
    cloth=triangle_soup(v,f); body_soup=triangle_soup(body,bf)
    bt=AABB_tree_Triangle_3_soup(body_soup);ct=AABB_tree_Triangle_3_soup(cloth)
    related=set()
    for ids,ratio in stitches:
        a,b,c=ids
        # Match the native direct seam-neighbour exclusion, not a geometric
        # proximity guess. Classification does NOT exempt an intersection.
        related.update(((a,b),(b,a),(a,c),(c,a)))
    logical,unsupported=sewn_vertex_classes(v,stitches,seam_tolerance_m)
    q=[{logical[i] for i in face} for face in f]
    bcount=0;scount=0;seam_related=0;logical_adjacent=0;examples=[];complete=True
    for i,tri in enumerate(cloth):
        hits=[];bt.all_intersected_primitives(tri,hits);bcount+=len(hits)
        for j in hits[:max(0,10-len(examples))]:examples.append(['body',i,int(j)])
        if stop_after_first and bcount:
            complete=False;break
        hits=[];ct.all_intersected_primitives(tri,hits)
        for j in hits:
            if j>i and not set(f[i]) & set(f[j]):
                scount+=1
                is_seam=any((int(a),int(b)) in related for a in f[i] for b in f[j])
                seam_related+=int(is_seam)
                adjacent=bool(q[i]&q[j]);logical_adjacent+=int(adjacent)
                if not adjacent and len(examples)<10:examples.append(['cloth_seam_related' if is_seam else 'cloth',i,int(j)])
        if stop_after_first and scount>logical_adjacent:
            complete=False;break
    result=dict(body_triangle_intersections=bcount,nonadjacent_cloth_intersections=scount-logical_adjacent,examples=examples,
        raw_separate_panel_intersections=scount,closed_seam_logical_adjacencies=logical_adjacent,
        fractional_seams_not_classified=unsupported,
        seam_related_intersections=seam_related,non_seam_intersections=scount-seam_related,
        scope='exact-predicate triangle intersections; physical or explicit closed endpoint-seam vertex adjacency excluded; no proximity weld')
    if stop_after_first:result.update(complete_scan=complete,counts_are_lower_bounds=not complete)
    return result


def initial_serialization_geometry(v,f,body,bf,stitches,serialization_format,stop_after_first=False):
    """Initial proposal guard for a declared lossy export, never a post hoc waiver.

    Both the native-coordinate and serialized-coordinate geometry must pass.
    Keep each observation separate: their maximum is a conservative decision
    count, not a claim that the two sets of triangle pairs are identical.
    """
    if serialization_format not in ('.6e','.16e'):
        raise ValueError('reviewed scientific OBJ serialization format required')
    rounded=lambda points:[[float(format(float(x),serialization_format)) for x in row] for row in points]
    exact=intersections(v,f,body,bf,stitches,stop_after_first=stop_after_first)
    exported=intersections(rounded(v),f,rounded(body),bf,stitches,stop_after_first=stop_after_first)
    return dict(body_triangle_intersections=max(exact['body_triangle_intersections'],exported['body_triangle_intersections']),
        nonadjacent_cloth_intersections=max(exact['nonadjacent_cloth_intersections'],exported['nonadjacent_cloth_intersections']),
        native_coordinates=exact,serialized_coordinates=exported,serialization_format=serialization_format,
        scope='Conservative initial-placement decision: native AND declared export precision must pass; separate counts retained')


def audit(root,report_name='sewing_audit.json'):
    import numpy as np
    import igl
    root=Path(root).absolute();req=json.loads((root/'request.json').read_text())
    if Path(report_name).name!=report_name or not report_name.endswith('.json'):raise ValueError('local JSON report name required')
    execution=json.loads((root/'execution.json').read_text())
    if any(file_digest(root/p)!=sha for p,sha in execution['artifacts'].items()):
        raise ValueError('execution artifacts changed')
    if any(file_digest(p)!=sha for p,sha in req['inputs'].items()):raise ValueError('execution inputs changed')
    stage=read_native_obj(req['stage'],True);original_body=read_native_obj(req['body'])
    n=len(stage['vertices']);cf=np.asarray(stage['faces']);bf=np.asarray(original_body['faces'])
    body_edges=Counter(tuple(sorted((int(a),int(b)))) for tri in bf for a,b in zip(tri,np.roll(tri,-1)))
    body_closed=all(count==2 for count in body_edges.values())
    expect=np.vstack((cf,bf+n)).tolist();rest=np.asarray(stage['uv']); uv=rest[cf]
    dm=np.stack((uv[:,1]-uv[:,0],uv[:,2]-uv[:,0]),axis=2);inv=np.linalg.inv(dm)
    records=[];errors=[]
    samples=sorted(root.glob('sample_*.json'))
    for index,path in enumerate(samples):
        row=json.loads(path.read_text());step=row['step'];obj=root/'native'/('shell%d.obj'%step)
        if step!=index or not obj.exists():errors.append('missing ordered native export at '+str(index));break
        exported=read_native_obj(obj)
        if exported['faces']!=expect or len(exported['vertices'])!=n+len(original_body['vertices']):
            errors.append('native topology differs at '+str(step));break
        v=np.asarray(exported['vertices']);tri=v[cf]
        stitch_errors=[]
        for ids,t in stage['stitches']:
            a,b,c=ids;stitch_errors.append(float(np.linalg.norm(v[a]-(1-t)*v[b]-t*v[c])))
        if abs(max(stitch_errors)-row['seam_max_m'])>2e-6:
            errors.append('export and native seam readback disagree at '+str(step))
        ds=np.stack((tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=2)
        sigma=np.linalg.svd(ds@inv,compute_uv=False)
        # Full triangle-pair audits for the initial and final completed prefix.
        geometry=intersections(v[:n],cf,v[n:],bf,stage['stitches'],req['gates']['seam_max_m']) if index in (0,len(samples)-1) else None
        winding=igl.fast_winding_number_for_meshes(v[n:],bf,v[:n]) if geometry else None
        record=dict(step=step,time_s=row['time_s'],maximum_stretch=float(sigma.max()),minimum_stretch=float(sigma.min()),
            seam_max_m=row['seam_max_m'],body_max_error_m=row['body_max_error_m'],cloth_max_speed_m_s=row['cloth_max_speed_m_s'],
            export_seam_max_m=max(stitch_errors),native_step=row['native_step'],
            geometry=geometry,body_interior_vertices_diagnostic=int((abs(winding)>.5).sum()) if winding is not None else None,
            export_sha256=file_digest(obj))
        records.append(record)
    complete=execution['status']=='EXECUTION_COMPLETE_NOT_ACCEPTED' and len(records)==req['steps']+1 and not errors
    gates=req['gates'];last=records[-1] if records else None
    binding=root/'initial_binding.json'
    checks=sewing_checks(records,req['steps'],req['dt'],gates,complete,
        json.loads(binding.read_text())['passed'] if binding.exists() else False)
    if body_closed:
        checks['no_detected_body_interior_vertices']=bool(last and last['body_interior_vertices_diagnostic']==0)
    result=dict(schema='cipc-sewing-engineering-audit-v1',checks=checks,sewing_gate_passed=all(checks.values()),
        samples=records,errors=errors,physics_accepted=False,autonomous_nl=False,
        body_surface_closed=body_closed,body_boundary_edges=sum(n==1 for n in body_edges.values()),
        body_interior_classification='winding diagnostic only; not a hard gate for an open surface',
        scope='Zero-gravity sewing initialization only, no gravity drape/motion acceptance. Winding is a diagnostic, not a closed-body proof.',
        auditor_sha256=file_digest(__file__),checks_sha256=file_digest(ROOT/'clothbenchagent/garment_sewing_checks.py'),
        execution_sha256=file_digest(root/'execution.json'))
    immutable_json(root/report_name,result)
    print(json.dumps(dict(sewing_gate_passed=result['sewing_gate_passed'],checks=checks,last=last,errors=errors)))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True)
    p.add_argument('--report-name',default='sewing_audit.json');a=p.parse_args();audit(a.root,a.report_name)
