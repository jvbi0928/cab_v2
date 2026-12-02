"""Data-only coordinate/assembly tools; declarations are not native observations.

Rigid placement and unit conversion never rescale embedded material lengths.
Explicit point correspondences, not scene names, determine alignment proposals.
"""
import copy
import math
import re
from pathlib import Path

from .contracts.strict_io import exact_fields,load
from .contracts.scene_package import digest,file_digest,immutable_json
from .asset_formats import read_mesh,inspect_mesh

UNITS={'m':1.,'cm':.01,'mm':.001}
PROFILES=('obj-tri-v1','cipc-unwelded-paper-obj-v1','vtk-legacy-ascii-tet4-v1')
IDENTITY=[[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]]
COORDINATE_FIELDS={'frame_id','length_unit','up_axis','handedness','origin'}
ARTIFACT_FIELDS={'mesh','profile','coordinates','material_reference','poses','panel_mesh'}


def descriptor_contract():
    """Public shape from the same field sets used by the actual validator."""
    return dict(type='object',required=sorted(ARTIFACT_FIELDS),additionalProperties=False,
        properties=dict(mesh=dict(type='string',meaning='existing workspace mesh path, not a directory'),
            profile=dict(type='string',enum=list(PROFILES)),
            coordinates=dict(type='object',required=sorted(COORDINATE_FIELDS),additionalProperties=False,
                properties=dict(frame_id=dict(type='string',pattern='[A-Za-z0-9_.:-]{1,100}'),
                    length_unit=dict(enum=list(UNITS)+[None]),up_axis=dict(enum=['+x','-x','+y','-y','+z','-z',None]),
                    handedness=dict(enum=['right','left',None]),origin=dict(type=['string','null']))),
            material_reference=dict(enum=['none','texture_uv','embedded_rest_m','unknown']),
            poses=dict(type='array',maxItems=128,items=dict(type='object',required=['mesh','time_s'],
                properties=dict(mesh=dict(type='string'),time_s=dict(type='number',minimum=0)),additionalProperties=False)),
            panel_mesh=dict(type=['string','null'])),
        rules=['artifact is an object, not an OBJ filename string',
            'Declare actual coordinate knowledge; null means unknown, never a guessed default',
            'Paper profile requires embedded_rest_m; VTK requires none',
            'Poses are explicit, strictly time-ordered and distinct from the base mesh; panel companion belongs only to paper meshes'])


def number(value):
    if type(value) not in (int,float) or not math.isfinite(value):raise ValueError('finite numeric value required')
    return value


def vector(value):
    if not isinstance(value,list) or len(value)!=3:raise ValueError('explicit three-vector required')
    return [number(v) for v in value]


def sub(a,b):return [x-y for x,y in zip(a,b)]
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def norm(a):return math.sqrt(dot(a,a))
def cross(a,b):return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
def matvec(m,v):return [dot(row,v) for row in m]


def coordinates(row,known=False):
    exact_fields(row,COORDINATE_FIELDS)
    if not isinstance(row['frame_id'],str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}',row['frame_id']):
        raise ValueError('bounded coordinate frame_id required')
    if row['length_unit'] not in tuple(UNITS)+(None,) or row['up_axis'] not in ('+x','-x','+y','-y','+z','-z',None) or row['handedness'] not in ('right','left',None):
        raise ValueError('known units/axis/handedness or explicit null required')
    if row['origin'] is not None and (not isinstance(row['origin'],str) or not row['origin'].strip() or len(row['origin'])>500):
        raise ValueError('bounded origin description or explicit null required')
    if known and any(row[k] is None for k in ('length_unit','up_axis','handedness','origin')):
        raise ValueError('alignment/transform requires explicit coordinate semantics; unknown is not a default')
    return row


def artifact(row):
    """Return every explicit dependency; never scan a directory or trust sidecar paths."""
    exact_fields(row,ARTIFACT_FIELDS)
    coordinates(row['coordinates'])
    if row['profile'] not in PROFILES:raise ValueError('unsupported explicit artifact profile')
    if row['material_reference'] not in ('none','texture_uv','embedded_rest_m','unknown'):
        raise ValueError('explicit material reference interpretation required')
    if row['profile']=='cipc-unwelded-paper-obj-v1' and row['material_reference']!='embedded_rest_m':
        raise ValueError('paper profile has embedded material lengths in metres')
    if row['profile']=='vtk-legacy-ascii-tet4-v1' and row['material_reference']!='none':
        raise ValueError('this VTK profile has no separate material reference')
    if row['panel_mesh'] is not None and row['profile']!='cipc-unwelded-paper-obj-v1':
        raise ValueError('panel companion requires paper mesh profile')
    poses=row['poses']
    if not isinstance(poses,list) or len(poses)>128:raise ValueError('0..128 explicitly ordered motion poses required')
    paths=[row['mesh']];previous=-1.
    for pose in poses:
        exact_fields(pose,{'mesh','time_s'})
        t=number(pose['time_s'])
        if t<0 or t<=previous:raise ValueError('nonnegative strictly increasing pose times required')
        previous=t;paths.append(pose['mesh'])
    if row['panel_mesh'] is not None:paths.append(row['panel_mesh'])
    if any(not isinstance(path,str) or not path for path in paths):raise ValueError('explicit artifact paths required')
    if len(set(paths))!=len(paths):raise ValueError('base, poses and companion must use distinct explicit paths')
    return paths


def rotation(row):
    if not isinstance(row,list) or len(row)!=3:raise ValueError('3x3 rotation matrix required')
    m=[vector(v) for v in row]
    if any(abs(dot(m[i],m[j])-(1 if i==j else 0))>1e-9 for i in range(3) for j in range(3)) or abs(dot(m[0],cross(m[1],m[2]))-1)>1e-9:
        raise ValueError('proper rigid rotation required; reflection, shear and physical scaling are not placement')
    return m


def validate_operation(name,p):
    """Operation-specific fields are checked by the broker before this routine."""
    paths=[]
    if name=='asset.inspect':paths=artifact(p['artifact'])
    elif name=='scene.inspect_initial':
        objects=p['objects'];constraints=p['constraints']
        if not isinstance(objects,list) or not 1<=len(objects)<=16:raise ValueError('1..16 initial objects required')
        ids=[]
        for obj in objects:
            exact_fields(obj,{'object_id','artifact'})
            if not isinstance(obj['object_id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',obj['object_id']):raise ValueError('safe object ID required')
            ids.append(obj['object_id']);paths+=artifact(obj['artifact'])
        if len(set(ids))!=len(ids):raise ValueError('duplicate initial object ID')
        if not isinstance(constraints,list) or len(constraints)>32:raise ValueError('0..32 explicit constraint groups required')
        for row in constraints:
            exact_fields(row,{'object_id','vertex_ids'})
            if row['object_id'] not in ids or not isinstance(row['vertex_ids'],list) or not 1<=len(row['vertex_ids'])<=4096:
                raise ValueError('constraint must identify an initial object and bounded vertex IDs')
            if any(type(i) is not int or i<0 for i in row['vertex_ids']) or len(set(row['vertex_ids']))!=len(row['vertex_ids']):raise ValueError('distinct nonnegative constraint vertex IDs required')
    elif name=='assembly.propose_alignment':
        paths=artifact(p['source'])+artifact(p['target'])
        pairs=p['anchor_pairs']
        if not isinstance(pairs,list) or not 3<=len(pairs)<=16:raise ValueError('3..16 explicit vertex correspondences required')
        for row in pairs:
            if not isinstance(row,list) or len(row)!=2 or any(type(i) is not int or i<0 for i in row):raise ValueError('anchor pair must contain source and target vertex IDs')
        if any(len({r[k] for r in pairs})!=len(pairs) for k in (0,1)):raise ValueError('anchor correspondences must be one-to-one')
        if not 0<number(p['max_error_m'])<=1:raise ValueError('explicit alignment residual limit in metres required')
        coordinates(p['source']['coordinates'],True);coordinates(p['target']['coordinates'],True)
    elif name=='artifact.apply_transform':
        paths=artifact(p['artifact']);rotation(p['rotation']);vector(p['translation_m'])
        coordinates(p['artifact']['coordinates'],True);coordinates(p['target_coordinates'],True)
        if p['artifact']['material_reference']=='unknown':raise ValueError('unknown material reference cannot be transformed safely')
    else:raise ValueError('unknown geometry operation')
    if len(set(paths))>256:raise ValueError('geometry dependency count exceeded')
    return paths


def read(path,profile):
    path=Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size>64*1024**2:raise ValueError('bounded regular mesh required')
    if profile=='cipc-unwelded-paper-obj-v1':
        from .cipc_garment_assets import read_native_obj
        mesh=read_native_obj(path,True)
        mesh.update(tets=[],texcoords=mesh['uv'],face_uv=mesh['faces'])
    else:mesh=read_mesh(path,profile)
    if len(mesh['vertices'])>200000 or len(mesh['faces'])+len(mesh['tets'])>400000:raise ValueError('geometry inventory exceeds bounded tool')
    mesh['stats']=inspect_mesh(mesh,'tet' if mesh['tets'] else 'shell')
    return mesh


def signature(mesh):
    return digest({k:mesh.get(k,[]) for k in ('faces','tets','texcoords','face_uv','stitches')})


def checked_asset(row,source):
    artifact(row);mesh=read(source(row['mesh']),row['profile']);key=signature(mesh)
    for pose in row['poses']:
        actual=read(source(pose['mesh']),row['profile'])
        if len(actual['vertices'])!=len(mesh['vertices']) or signature(actual)!=key:
            raise ValueError('pose topology or embedded material reference differs from base')
    if row['panel_mesh'] is not None:
        panel=load(source(row['panel_mesh']),max_bytes=64*1024**2)
        if (panel.get('schema')!='material-panel-mesh-v1' or panel.get('placed')!=mesh['vertices'] or
                panel.get('rest')!=mesh['texcoords'] or panel.get('faces')!=mesh['faces'] or
                panel.get('constraints')!=[[*ids,t] for ids,t in mesh.get('stitches',[])]):
            raise ValueError('panel companion does not match actual stage geometry/rest/seams')
        if row['coordinates']['length_unit']!='m' or panel.get('placement_units')!='m' or panel.get('rest_units')!='m':
            raise ValueError('panel placement/rest contract requires metre coordinates')
    return mesh


def _bounds(points):
    return dict(min=[min(p[k] for p in points) for k in range(3)],max=[max(p[k] for p in points) for k in range(3)])


def measurement(row,mesh):
    stats=mesh['stats'];points=mesh['vertices'];edges=set()
    for face in stats['surface_faces']:
        edges.update(tuple(sorted((face[i],face[(i+1)%3]))) for i in range(3))
    if mesh['tets']:
        for cell in mesh['tets']:edges.update(tuple(sorted((a,b))) for i,a in enumerate(cell) for b in cell[i+1:])
    lengths=[norm(sub(points[a],points[b])) for a,b in edges]
    scale=UNITS.get(row['coordinates']['length_unit'])
    gaps=[norm(sub(points[i],[(1-t)*x+t*y for x,y in zip(points[k],points[l])])) for (i,k,l),t in mesh.get('stitches',[])]
    def scaled(x):return None if scale is None else x*scale
    return dict(coordinates=dict(row['coordinates']),coordinate_authority='caller declaration, not native readback',
        material_reference=row['material_reference'],vertices=len(points),triangles=len(stats['surface_faces']),
        tetrahedra=len(mesh['tets']),components=stats['components'],boundary_edges=stats['boundary_edges'],
        bounds_raw=stats['bounds'],bounds_m={k:[v*scale for v in a] for k,a in stats['bounds'].items()} if scale else None,
        edge_lengths=dict(count=len(lengths),min_raw=min(lengths),max_raw=max(lengths),mean_raw=sum(lengths)/len(lengths),
            min_m=scaled(min(lengths)),max_m=scaled(max(lengths)),mean_m=scaled(sum(lengths)/len(lengths))),
        seam_constraints=dict(count=len(gaps),max_gap_m=scaled(max(gaps)) if gaps else None,
            scope='geometric point-to-interpolated-seam distance, not a sewing-path clearance or dynamics check'),
        topology_material_sha256=signature(mesh),poses=len(row['poses']),
        unknowns=[k for k,v in row['coordinates'].items() if v is None],scene_accepted=False)


def inspect_initial(p,source):
    meshes={};rows={};descriptors={}
    for obj in p['objects']:
        key=obj['object_id'];desc=obj['artifact'];m=checked_asset(desc,source)
        meshes[key]=m;rows[key]=measurement(desc,m);descriptors[key]=desc
    relations=[];ids=list(rows)
    for i,a in enumerate(ids):
        for b in ids[i+1:]:
            ca,cb=(descriptors[k]['coordinates'] for k in (a,b))
            comparable=(all(ca[k] is not None and ca[k]==cb[k] for k in ('frame_id','up_axis','handedness','origin')) and
                rows[a]['bounds_m'] is not None and rows[b]['bounds_m'] is not None)
            r=dict(objects=[a,b],status='MEASURED_BOUNDS_ONLY' if comparable else 'UNAVAILABLE_COORDINATE_RELATION',surface_clearance_m=None)
            if comparable:
                aa,bb=rows[a]['bounds_m'],rows[b]['bounds_m']
                gaps=[max(0,aa['min'][k]-bb['max'][k],bb['min'][k]-aa['max'][k]) for k in range(3)]
                r.update(aabb_distance_lower_bound_m=norm(gaps),aabb_overlap=not any(gaps),
                    scope='AABB overlap is not penetration or fit; exact surfaces need mesh.surface_audit')
            relations.append(r)
    constraints=[]
    for row in p['constraints']:
        points=meshes[row['object_id']]['vertices']
        if any(i>=len(points) for i in row['vertex_ids']):raise ValueError('constraint index outside actual object')
        constraints.append(dict(object_id=row['object_id'],count=len(row['vertex_ids']),
            vertex_ids_sha256=digest(row['vertex_ids']),bounds_raw=_bounds([points[i] for i in row['vertex_ids']]),
            authority='declared constraints; native enforcement not observed'))
    return dict(objects=rows,relations=relations,constraints=constraints,native_state_verified=False,scene_accepted=False)


def _basis(points):
    a=sub(points[1],points[0]);b=sub(points[2],points[0]);length=norm(a)
    if length<=1e-12 or norm(b)<=1e-12:raise ValueError('degenerate alignment anchors')
    x=[v/length for v in a];z=cross(x,b);nz=norm(z)
    if nz<=1e-8*norm(b):raise ValueError('collinear or ill-conditioned alignment anchors')
    z=[v/nz for v in z];y=cross(z,x)
    return [x,y,z]


def propose_alignment(p,source):
    a,b=p['source'],p['target'];ma=checked_asset(a,source);mb=checked_asset(b,source)
    ca,cb=a['coordinates'],b['coordinates']
    if ca['handedness']!=cb['handedness']:raise ValueError('handedness conversion is not a proper rigid alignment')
    pairs=p['anchor_pairs']
    if any(i>=len(ma['vertices']) or j>=len(mb['vertices']) for i,j in pairs):raise ValueError('anchor index outside actual mesh')
    aa=[[v*UNITS[ca['length_unit']] for v in ma['vertices'][i]] for i,j in pairs]
    bb=[[v*UNITS[cb['length_unit']] for v in mb['vertices'][j]] for i,j in pairs]
    ba,bbasis=_basis(aa),_basis(bb)
    rot=[[sum(bbasis[k][i]*ba[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    rotation(rot);shift=sub(bb[0],matvec(rot,aa[0]))
    errors=[norm(sub([v+t for v,t in zip(matvec(rot,x),shift)],y)) for x,y in zip(aa,bb)]
    return dict(status='ANCHORS_WITHIN_DECLARED_TOLERANCE' if max(errors)<=p['max_error_m'] else 'ANCHOR_RESIDUAL_REVIEW_REQUIRED',
        rotation=rot,translation_m=shift,target_coordinates=cb,anchor_pairs=pairs,
        anchor_errors_m=errors,max_error_m=max(errors),limit_m=p['max_error_m'],
        method='Oriented basis from first three non-collinear correspondences; all pairs verified, not least-squares fitting',
        coordinates_modified=False,fit_verified=False,scene_accepted=False,
        scope='Correspondence semantics belong to the caller; this does not infer body landmarks or certify garment fit')


def transformed_points(points,rotation_matrix,translation_m,from_unit,to_unit):
    return [[(v+t)/UNITS[to_unit] for v,t in zip(matvec(rotation_matrix,[x*UNITS[from_unit] for x in point]),translation_m)] for point in points]


def write_transform(origin,dest,profile,points,rot):
    """Keep OBJ topology/material/seam records verbatim; rotate explicit normals."""
    if profile=='vtk-legacy-ascii-tet4-v1':
        mesh=read(origin,profile)
        with Path(dest).open('x') as out:
            out.write('# vtk DataFile Version 2.0\nrigid coordinate transform\nASCII\nDATASET UNSTRUCTURED_GRID\n')
            out.write('POINTS %d double\n'%len(points))
            for p in points:out.write(' '.join('%.17g'%x for x in p)+'\n')
            out.write('CELLS %d %d\n'%(len(mesh['tets']),5*len(mesh['tets'])))
            for t in mesh['tets']:out.write('4 '+' '.join(map(str,t))+'\n')
            out.write('CELL_TYPES %d\n'%len(mesh['tets']))
            for _ in mesh['tets']:out.write('10\n')
        return
    count=0
    with Path(origin).open() as src,Path(dest).open('x') as out:
        for line in src:
            words=line.split()
            if words and words[0]=='v':
                out.write('v '+' '.join('%.17g'%x for x in points[count])+'\n');count+=1
            elif words and words[0]=='vn':
                normal=vector([float(x) for x in words[1:]])
                out.write('vn '+' '.join('%.17g'%x for x in matvec(rot,normal))+'\n')
            else:out.write(line)
    if count!=len(points):raise ValueError('vertex stream changed during transform')


def apply_transform(p,source,out):
    a=p['artifact'];mesh=checked_asset(a,source);ca=a['coordinates'];cb=p['target_coordinates']
    if ca['handedness']!=cb['handedness']:raise ValueError('reflection changes require a separate explicit profile')
    if a['panel_mesh'] and cb['length_unit']!='m':raise ValueError('material panel placement must remain in metres')
    rot=rotation(p['rotation']);shift=vector(p['translation_m']);out.mkdir()
    records=[];new=copy.deepcopy(a);new['coordinates']=copy.deepcopy(cb);new['poses']=[]
    base_points=None
    for index,item in enumerate([dict(mesh=a['mesh'],time_s=None)]+a['poses']):
        origin=source(item['mesh']);current=read(origin,a['profile'])
        points=transformed_points(current['vertices'],rot,shift,ca['length_unit'],cb['length_unit'])
        name=('mesh' if index==0 else 'pose_%04d'%(index-1))+('.vtk' if current['tets'] else '.obj')
        dest=out/name;write_transform(origin,dest,a['profile'],points,rot)
        reread=read(dest,a['profile'])
        if signature(reread)!=signature(current):raise ValueError('transform changed topology/material/seams')
        records.append(dict(source=item['mesh'],source_sha256=file_digest(origin),output=name,sha256=file_digest(dest),time_s=item['time_s']))
        if index==0:new['mesh']=name;base_points=reread['vertices']
        else:new['poses'].append(dict(mesh=name,time_s=item['time_s']))
    if a['panel_mesh']:
        panel=load(source(a['panel_mesh']),max_bytes=64*1024**2);panel['placed']=base_points
        # Historical audits/placement offsets describe the original generator's
        # coordinates. Preserve them with explicit scope, not as fresh checks.
        historical={}
        for key in ('initial_panel_translations_m','coordinate_transform','placement_receipt'):
            if key in panel:historical[key]=panel.pop(key)
        for item in panel.get('panels',[]):
            if 'audit' in item:item.setdefault('historical_audits',[]).append(item.pop('audit'))
        panel['coordinate_transform']=dict(rotation=rot,translation_m=shift,source_coordinates=ca,target_coordinates=cb,
            source_panel_sha256=file_digest(source(a['panel_mesh'])),historical_placement_metadata=historical,
            audit_scope='Panel historical_audits are pre-transform records, not validation of current placement')
        immutable_json(out/'panel_mesh.json',panel);new['panel_mesh']='panel_mesh.json'
    immutable_json(out/'artifact.json',dict(schema_version='coordinate-artifact-v1',artifact=new,
        path_base='this manifest directory',declared_coordinates=True,inputs=records,
        transform=dict(rotation=rot,translation_m=shift,source_coordinates=ca,target_coordinates=cb),
        material_reference_unchanged=True,scene_accepted=False))
    return dict(artifact_manifest='artifact.json',files=len(records),poses=len(a['poses']),
        same_transform_for_all_poses=True,topology_material_unchanged=True,scene_accepted=False)


def execute(name,p,source,out):
    deps=validate_operation(name,p)
    total=sum(Path(source(k)).stat().st_size for k in set(deps))
    if total>256*1024**2:raise ValueError('coordinate operation exceeds 256 MiB input grant')
    before={k:file_digest(source(k)) for k in sorted(set(deps))}
    if name=='asset.inspect':result=measurement(p['artifact'],checked_asset(p['artifact'],source))
    elif name=='scene.inspect_initial':result=inspect_initial(p,source)
    elif name=='assembly.propose_alignment':result=propose_alignment(p,source)
    else:result=apply_transform(p,source,out)
    if before!={k:file_digest(source(k)) for k in before}:raise ValueError('coordinate input changed during operation')
    if not out.exists():out.mkdir()
    immutable_json(out/'geometry_report.json',dict(result,inputs=before,tool_version='coordinate-tools-v1',
        native_provenance_verified=False))
    return result
