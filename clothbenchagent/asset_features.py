"""Bounded geometric features in declared coordinates, never guessed anatomy."""
from .artifact_geometry import artifact,coordinates,number,checked_asset,UNITS,_bounds
from .contracts.strict_io import exact_fields
from .contracts.scene_package import file_digest,immutable_json


def validate(p):
    paths=artifact(p['artifact']);coordinates(p['artifact']['coordinates'],True)
    sections=p['sections'];groups=p['vertex_groups']
    if not isinstance(sections,list) or len(sections)>8 or not isinstance(groups,list) or len(groups)>8 or not sections and not groups:
        raise ValueError('one or more features, at most eight sections and eight vertex groups required')
    ids=[]
    for row in sections+groups:
        key=row.get('id') if isinstance(row,dict) else None
        if not isinstance(key,str) or not key.strip() or len(key)>80:raise ValueError('bounded caller-defined feature ID required')
        ids.append(key)
    if len(set(ids))!=len(ids):raise ValueError('distinct feature IDs required')
    for row in sections:
        exact_fields(row,{'id','axis','level_m','tolerance_m'})
        if type(row['axis']) is not int or row['axis'] not in (0,1,2):raise ValueError('section axis must be integer 0, 1 or 2')
        number(row['level_m'])
        if not 0<number(row['tolerance_m'])<=.001:raise ValueError('explicit positive section tolerance up to 0.001 m required')
    for row in groups:
        exact_fields(row,{'id','vertex_ids'})
        a=row['vertex_ids']
        if not isinstance(a,list) or not 1<=len(a)<=256 or any(type(i) is not int or i<0 for i in a) or len(set(a))!=len(a):
            raise ValueError('1..256 distinct nonnegative explicit vertex IDs required')
    return paths


def measure(p,source,out):
    import numpy as np
    from .garment_geometry import plane_loops,section_summary
    validate(p);desc=p['artifact'];mesh=checked_asset(desc,source)
    scale=UNITS[desc['coordinates']['length_unit']]
    points=np.asarray(mesh['vertices'])*scale;faces=mesh['stats']['surface_faces']
    sections=[];groups=[]
    for request in p['sections']:
        row=dict(request,semantic_authority='caller label, not an inferred anatomical landmark')
        try:loops=plane_loops(points,faces,request['axis'],request['level_m'],request['tolerance_m'])
        except ValueError as exc:
            row.update(status='UNAVAILABLE',reason=str(exc),contours=[],full_contour_count=None)
        else:
            contours=[]
            for loop in loops[:8]:
                count=min(16,len(loop));indices=[i*len(loop)//count for i in range(count)]
                contours.append(dict(section_summary(loop),vertex_average_m=loop.mean(0).tolist(),
                    sampled_points_m=loop[indices].tolist(),sample_scope='index-stratified contour points; vertex average is not an area centroid'))
            row.update(status='MEASURED',contours=contours,full_contour_count=len(loops),contours_truncated=len(loops)>8)
        sections.append(row)
    for request in p['vertex_groups']:
        if any(i>=len(points) for i in request['vertex_ids']):raise ValueError('feature vertex index outside actual mesh')
        selected=points[request['vertex_ids']]
        groups.append(dict(id=request['id'],vertex_ids=request['vertex_ids'],positions_m=selected.tolist(),
            bounds_m=_bounds(selected.tolist()),vertex_average_m=selected.mean(0).tolist(),
            semantic_authority='explicit caller-selected vertices, not automatic anatomical recognition'))
    report=dict(schema_version='asset-geometric-features-v1',source_sha256=file_digest(source(desc['mesh'])),
        coordinates=desc['coordinates'],output_length_unit='m',sections=sections,vertex_groups=groups,
        scene_accepted=False,native_state_verified=False,
        scope='Section dimensions and explicit vertex anchors only. Multiple contours are not silently merged or classified as body parts. These measurements do not prove clothing fit, containment or clearance.')
    out.mkdir();immutable_json(out/'features.json',report)
    return dict(report='features.json',sections=len(sections),unavailable_sections=sum(r['status']=='UNAVAILABLE' for r in sections),
        vertex_groups=len(groups),source_sha256=report['source_sha256'],scene_accepted=False)
