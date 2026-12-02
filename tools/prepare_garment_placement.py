"""Make collision-checked rigid initial placement proposals, preserving rest/seams."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.garment_placement import (planar_support_translation,seam_objective,INITIAL_PLACEMENT_POLICY,
    REGISTERED_INITIAL_PLACEMENT_POLICIES,separate_coplanar_papers)
from clothbenchagent.garment_geometry import validate_panel_mesh
from tools.audit_cipc_sewing import intersections,initial_serialization_geometry
from clothbenchagent.garment_seam_paths import SeamPathQuery,route_initial_seams


def placement_summary(result,output):
    """Bounded stdout; complete candidate/geometry evidence stays in the receipt."""
    paths=result['seam_paths'];geometry=result['final_geometry']
    return dict(receipt=str(Path(output)/'placement_receipt.json'),status=paths['status'],
        initial_blocked_seams=len(paths['initial_blocked']),remaining_blocked_seams=len(paths['final_blocked']),
        candidates_evaluated=paths.get('candidates_evaluated',0),geometry_checks=paths.get('geometry_checks',0),
        body_triangle_intersections=geometry['body_triangle_intersections'],
        nonadjacent_cloth_intersections=geometry['nonadjacent_cloth_intersections'],
        inputs_unchanged=result['inputs_unchanged'],rest_topology_seams_unchanged=result['rest_topology_seams_unchanged'],
        simulated=False,physics_accepted=False)


def prepare(panel_mesh,initial_native,reference_request,output,clearance,initialization_policy=None,body_geometry=None):
    import numpy as np
    out=Path(output).absolute()
    if out.exists() or out!=out.resolve():raise ValueError('fresh canonical placement output required')
    if initialization_policy is not None and initialization_policy not in REGISTERED_INITIAL_PLACEMENT_POLICIES:
        raise ValueError('unregistered initial-placement policy')
    mesh=json.loads(Path(panel_mesh).read_text())
    req=json.loads(Path(reference_request).read_text());stage=read_native_obj(req['stage'],True);body=read_native_obj(req['body'])
    if mesh['placed']!=stage['vertices'] or mesh['rest']!=stage['uv'] or mesh['faces']!=stage['faces']:
        raise ValueError('panel metadata and native stage disagree')
    if mesh['constraints']!=[[*ids,t] for ids,t in stage['stitches']]:raise ValueError('seam mapping mismatch')
    n=len(stage['vertices']);v=np.asarray(mesh['placed']);rest=np.asarray(mesh['rest']);faces=np.asarray(mesh['faces']);bf=np.asarray(body['faces'])
    if body_geometry is None:
        snap=json.loads(Path(initial_native).read_text())
        if len(snap['nodes'])!=n+len(body['vertices']) or snap['step'].get('available'):
            raise ValueError('fresh initial native body placement required')
        if np.max(abs(np.asarray([node['position'] for node in snap['nodes'][:n]])-v))>1e-12:
            raise ValueError('initial native cloth differs')
        b=np.asarray([node['position'] for node in snap['nodes'][n:]])
        if [list(t[1:]) for t in snap['triangles']]!=stage['faces']+[[i+n for i in f] for f in body['faces']]:
            raise ValueError('native topology mismatch')
        placement_basis='caller supplied initial native readback; caller must separately verify its provenance'
        evidence_file=Path(initial_native)
    else:
        if initial_native is not None:raise ValueError('choose geometric proposal OR native-state basis, never disguise one as the other')
        placed_body=read_native_obj(body_geometry)
        if placed_body['faces']!=body['faces'] or len(placed_body['vertices'])!=len(body['vertices']):raise ValueError('geometric body placement changed topology')
        b=np.asarray(placed_body['vertices']);evidence_file=Path(body_geometry)
        placement_basis='geometric proposal from explicitly transformed body; NOT native readback or simulation evidence'
    frozen=[Path(panel_mesh),evidence_file,Path(reference_request),Path(req['stage']),Path(req['body']),
        Path(__file__).resolve(),ROOT/'clothbenchagent/garment_placement.py',ROOT/'clothbenchagent/garment_geometry.py',
        ROOT/'clothbenchagent/garment_seam_paths.py',ROOT/'tools/audit_cipc_sewing.py']
    inputs={str(p.resolve()):file_digest(p) for p in frozen}
    export_profile=req.get('initial_export_profile')
    if export_profile is not None:
        if (set(export_profile)!={'float_format','source','sha256'} or
                file_digest(export_profile['source'])!=export_profile['sha256']):
            raise ValueError('changed initial export format evidence')
        inputs[str(Path(export_profile['source']).resolve())]=export_profile['sha256']
    def geometry_query(points,triangles=faces,constraints=stage['stitches'],early_reject=False):
        if export_profile is None:return intersections(points,triangles,b,bf,constraints,stop_after_first=early_reject)
        return initial_serialization_geometry(points,triangles,b,bf,constraints,export_profile['float_format'],stop_after_first=early_reject)
    geometry=geometry_query(v)
    original=seam_objective(v,mesh['constraints']);clearance_events=[]
    covered=set()
    for panel in mesh['panels']:
        start=panel['vertex_start'];end=start+panel['vertex_count']
        if start<0 or end>n or covered.intersection(range(start,end)):raise ValueError('invalid panel ownership')
        covered.update(range(start,end))
    if covered!=set(range(n)):raise ValueError('incomplete panel ownership')
    separation=None
    if geometry['nonadjacent_cloth_intersections'] and initialization_policy is not None and initialization_policy['garment_overlap']=='bounded-coplanar-paper-separation-v1':
        bound=initialization_policy['maximum_translation_body_diagonal_fraction']*float(np.linalg.norm(b.max(axis=0)-b.min(axis=0)))
        v,separation=separate_coplanar_papers(v,mesh['panels'],
            geometry_query,clearance,bound,
            initialization_policy['maximum_separation_operations'])
    current_geometry=separation['final_geometry'] if separation else geometry
    if current_geometry['nonadjacent_cloth_intersections'] or (current_geometry['body_triangle_intersections'] and initialization_policy is None):
        immutable_json(out/'failure.json',dict(status='INITIAL_PAPER_OVERLAP_REJECTED',initial_geometry=geometry,
            paper_separation=separation,inputs=inputs,integrated_steps=0))
        raise ValueError('initial intersections need separate repair, not silent relocation')
    if current_geometry['body_triangle_intersections']:
        bound=INITIAL_PLACEMENT_POLICY['maximum_translation_body_diagonal_fraction']*float(np.linalg.norm(b.max(axis=0)-b.min(axis=0)))
        candidate=v.copy()
        for panel in mesh['panels']:
            start=panel['vertex_start'];end=start+panel['vertex_count']
            local=faces[panel['face_start']:panel['face_start']+panel['face_count']]-start
            before=geometry_query(v[start:end],local,())
            if not before['body_triangle_intersections']:continue
            proposal=planar_support_translation(v[start:end],b,bf,clearance,allow_inside=True)
            if np.linalg.norm(proposal['translation_m'])>bound:raise ValueError('initial clearance exceeds registered body-relative bound')
            candidate[start:end]+=proposal['translation_m']
            audit=validate_panel_mesh(rest[start:end],candidate[start:end],local,[[i-start for i in c] for c in panel['boundary_chains']])
            clearance_events.append(dict(panel_id=panel['name'],before_geometry=before,proposal=proposal,
                preserved_material_geometry=audit,maximum_translation_m=bound))
        cleared=geometry_query(candidate)
        if cleared['body_triangle_intersections'] or cleared['nonadjacent_cloth_intersections']:
            immutable_json(out/'failure.json',dict(status='INITIAL_CLEARANCE_REJECTED',initial_geometry=geometry,
                candidate_geometry=cleared,events=clearance_events,inputs=inputs,integrated_steps=0))
            raise ValueError('initial rigid clearance leaves intersections; no simulation permitted')
        v=candidate
    events=[];covered=set()
    for panel in mesh['panels']:
        start=panel['vertex_start'];end=start+panel['vertex_count']
        if start<0 or end>n or covered.intersection(range(start,end)):raise ValueError('invalid panel ownership')
        covered.update(range(start,end))
        proposal=planar_support_translation(v[start:end],b,bf,clearance)
        candidate=v.copy();candidate[start:end]+=proposal['translation_m']
        before=seam_objective(v,mesh['constraints']);after=seam_objective(candidate,mesh['constraints'])
        accepted=False;candidate_geometry=None
        if after['rms_m']<before['rms_m']-1e-10 and after['maximum_m']<=before['maximum_m']+1e-10:
            candidate_geometry=geometry_query(candidate)
            accepted=not candidate_geometry['body_triangle_intersections'] and not candidate_geometry['nonadjacent_cloth_intersections']
            if accepted:v=candidate
        local=faces[panel['face_start']:panel['face_start']+panel['face_count']]-start
        audit=validate_panel_mesh(rest[start:end],v[start:end],local,[[i-start for i in c] for c in panel['boundary_chains']])
        events.append(dict(panel_id=panel['name'],proposal=proposal,accepted=accepted,before=before,after=after,
            candidate_geometry=candidate_geometry,preserved_material_geometry=audit))
    if covered!=set(range(n)):raise ValueError('incomplete panel ownership')
    immutable_json(out/'routing_input.json',dict(positions=v.tolist(),panel_mesh=str(panel_mesh),
        initial_native=str(initial_native) if initial_native is not None else None,
        body_geometry=str(body_geometry) if body_geometry is not None else None,
        placement_basis=placement_basis,reference_request=str(reference_request),inputs=inputs,
        clearance_m=clearance,initialization_policy=initialization_policy,integrated_steps=0))
    query=SeamPathQuery(b,bf)
    if initialization_policy is not None:
        bound=INITIAL_PLACEMENT_POLICY['maximum_translation_body_diagonal_fraction']*float(np.linalg.norm(b.max(axis=0)-b.min(axis=0)))
        v,path_report=route_initial_seams(v,mesh['panels'],mesh['constraints'],query,
            lambda q:geometry_query(q,early_reject=True),clearance,bound,**initialization_policy.get('seam_path_search',{}))
    else:
        blocked=query.blocked(v,mesh['constraints'])
        path_report=dict(status='UNRESOLVED_PATH_RISK' if blocked else 'INITIAL_STRAIGHT_PATHS_CLEAR',
            initial_blocked=blocked,final_blocked=blocked,events=[],integrated_steps=0,
            scope='diagnostic only; caller did not authorize seam-path relocation')
    path_report['routing_input_sha256']=file_digest(out/'routing_input.json')
    if path_report['final_blocked'] and initialization_policy is not None:
        immutable_json(out/'failure.json',dict(status='SEAM_PATH_CAPABILITY_UNRESOLVED',seam_paths=path_report,
            inputs=inputs,integrated_steps=0,scope='Cannot safely initialize direct-pull sewing; not proof of impossible garment'))
        raise ValueError('initial seam paths remain obstructed; bounded rigid placement cannot establish this initialization capability')
    for panel in mesh['panels']:
        start=panel['vertex_start'];end=start+panel['vertex_count']
        local=faces[panel['face_start']:panel['face_start']+panel['face_count']]-start
        validate_panel_mesh(rest[start:end],v[start:end],local,[[i-start for i in c] for c in panel['boundary_chains']])
    final_geometry=geometry_query(v)
    # Only v changes. Exact original vt/f/stitch lines and all other text stay.
    index=0;lines=[]
    for line in Path(req['stage']).read_text().splitlines(keepends=True):
        if line.startswith('v '):
            line='v '+' '.join('%.17g'%x for x in v[index])+'\n';index+=1
        lines.append(line)
    if index!=n:raise ValueError('stage vertex count mismatch')
    with (out/'stage.obj').open('x') as stream:stream.writelines(lines)
    parsed=read_native_obj(out/'stage.obj',True)
    if parsed['uv']!=stage['uv'] or parsed['faces']!=stage['faces'] or parsed['stitches']!=stage['stitches'] or parsed['vertices']!=v.tolist():
        raise ValueError('placement damaged native material/topology/seam data')
    mesh['placed']=v.tolist();mesh['placement_provenance']='rigid conservative body support, independently collision checked'
    immutable_json(out/'panel_mesh.json',mesh)
    # A derived engineering request, not a rewritten historical execution.
    reference=dict(req,stage=str(out/'stage.obj'),inputs=dict(req['inputs']),
        placement_receipt=str(out/'placement_receipt.json'),derived_from_request_sha256=file_digest(reference_request))
    reference['inputs'][str(out/'stage.obj')]=file_digest(out/'stage.obj')
    immutable_json(out/'reference_request.json',reference)
    result=dict(schema='rigid-panel-placement-v1',initial_seams=original,final_seams=seam_objective(v,mesh['constraints']),
        initial_geometry=geometry,initial_clearance_policy=initialization_policy,
        initial_paper_separation=separation,
        initial_clearance_events=clearance_events,integrated_steps=0,seam_paths=path_report,
        final_geometry=final_geometry,events=events,inputs=inputs,inputs_unchanged=all(file_digest(p)==sha for p,sha in inputs.items()),
        artifacts={p.name:file_digest(p) for p in out.iterdir() if p.is_file()},
        simulated=False,physics_accepted=False,autonomous_nl=False,rest_topology_seams_unchanged=True,
        placement_basis=placement_basis,
        scope='initial placement refinement of existing generated paper; no fitted mesh, material distortion or simulation frames reused')
    immutable_json(out/'placement_receipt.json',result)
    print(json.dumps(placement_summary(result,out)))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('panel-mesh','initial-native','reference-request','output'):p.add_argument('--'+k,required=True)
    p.add_argument('--clearance-m',type=float,default=.008)
    a=p.parse_args();prepare(a.panel_mesh,a.initial_native,a.reference_request,a.output,a.clearance_m)
