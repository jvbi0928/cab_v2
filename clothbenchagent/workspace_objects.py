"""Independent composition checks for flat shells and fixed tet spheres.

No scene IDs, target drivers, material presets or asset production. Native
loader ranges bind explicit object identities; geometric oracles check each
object before those ranges may be used to render or diagnose the stream.
"""
import copy
import math

from .contracts.scene_package import digest
from .asset_formats import read_mesh,inspect_mesh
from .repository_probe_fixtures import _permutation,_close
from .workspace_admission import representation


def transformed_asset(mesh,component):
    """Independent implementation of the reviewed native loader transform."""
    args=component['operands'];vec=lambda x:x['values']
    if component['loader']=='add_object_3D':
        trans,center,axis=map(vec,args[:3]);angle=args[3];scale=vec(args[4])
    elif component['loader'] in ('add_shell_with_scale_3D','add_garment_3D','add_mannequin'):
        trans,scale,center,axis=map(vec,args[:4]);angle=args[4]
    elif component['loader']=='add_shell_3D':
        trans,center,axis=map(vec,args[:3]);angle=args[3];scale=[1,1,1]
    else:raise ValueError('unknown native loader transform')
    norm=math.sqrt(sum(v*v for v in axis))
    if norm==0:raise ValueError('native rotation axis cannot be zero')
    axis=[v/norm for v in axis];s=math.sin(math.radians(angle));c=math.cos(math.radians(angle));result=[]
    for p in mesh['vertices']:
        q=[(v-o)*f for v,o,f in zip(p,center,scale)];dot=sum(a*b for a,b in zip(axis,q))
        result.append([q[k]*c+(axis[(k+1)%3]*q[(k+2)%3]-axis[(k+2)%3]*q[(k+1)%3])*s+axis[k]*dot*(1-c)+center[k]+trans[k] for k in range(3)])
    return result


def requirements(plan,policy):
    from .workspace_scene import requirements as single
    from .text_scene_plan import objects
    if not plan['closed_world'] or plan['initial_velocity']!=[0,0,0]:
        raise ValueError('CHECK_SCOPE_GAP: closed world and zero initial velocity required')
    groups=plan['groups']
    if any(not isinstance(g.get('role'),str) for g in groups):raise ValueError('normalized object roles required for composition')
    if not groups or sum(g['count'] for g in groups)>8:raise ValueError('one to eight explicit objects required')
    mixed=policy.get('mixed_shell_volume',False)
    if any(g['shape'] not in ('rectangle','solid_sphere','cylinder') or
           (g['shape']=='cylinder' or g['shape']=='solid_sphere' and not mixed) and g['mode']!='static' for g in groups):
        raise ValueError('CHECK_SCOPE_GAP: flat shells and fully stationary sphere/cylinder obstacles only')
    if not mixed and any(g['placement']['yaw'] or g['placement'].get('pitch') or g['placement']['yaw_step'] for g in groups):
        raise ValueError('CHECK_SCOPE_GAP: rotated rectangular reference grids not covered')
    rectangles=[g for g in groups if g['shape']=='rectangle']
    if not rectangles:raise ValueError('CHECK_SCOPE_GAP: at least one shell required')
    first=copy.deepcopy(rectangles[0]);first['count']=1;first['placement']['step']=[0,0,0]
    base=single(dict(plan,groups=[first],relations=[]),policy)
    parts=[];nodes=faces=tets=0
    for obj in objects(plan):
        g=next(g for g in groups if g['role']==obj['role'])
        part=dict(object_id=obj['object_id'],shape=obj['shape'],mode=obj['mode'],
            geometry=dict(obj['geometry'],shape=obj['shape'],center=obj['center']),
            fixed_regions=g.get('fixed_regions',[]),geometry_tolerance_m=base['geometry_tolerance_m'])
        if obj['shape']=='rectangle':
            nu,nv=obj['geometry']['segments'];nodes+=(nu+1)*(nv+1);faces+=2*nu*nv
            part['geometry']['normal']=[0,1,0]
            if mixed:
                part['geometry'].update(yaw=g['placement']['yaw'],pitch=g['placement'].get('pitch',0))
                from .workspace_scene import reference_axes
                bu,bv=reference_axes(part['geometry'])
                part['geometry']['normal']=[bv[(k+1)%3]*bu[(k+2)%3]-bv[(k+2)%3]*bu[(k+1)%3] for k in range(3)]
        elif obj['shape']=='solid_sphere':
            n=obj['geometry']['subdivisions'];nodes+=(n+1)**3;tets+=6*n**3
            part['geometry']['mesh_profile']=representation(obj['shape'])['mesh_profile']
        else:
            part['geometry']['mesh_profile']=representation(obj['shape'])['mesh_profile']
            part['geometry']['discretization']='Agent selects when unspecified; 16..512 circumferential samples; actual counts checked at load, not invented from text.'
        parts.append(part)
    if nodes>20000 or faces>40000 or tets>40000:raise ValueError('aggregate native mesh resource grant exceeded')
    if any(r['kind'] not in ('initial_alignment','contact') for r in plan['relations']):
        raise ValueError('CHECK_SCOPE_GAP: unsupported object relation')
    base.update(schema_version='workspace-object-requirements-v1',plan_digest=digest(plan),objects=parts,
        relations=plan['relations'],vertex_count=nodes,shell_triangle_count=faces,tetrahedron_count=tets,
        object_binding='native_exec objects maps each object_id to a fresh asset; actual native loader ranges are independently captured',
        volume_scope='All volume vertices fixed. Native tet topology/material and stationary geometry checked, not dynamic-volume rest-basis proof.',
        contact_scope='Collision enabled and native total stencils observed. Per-object geometric clearance is sampled, not continuous intersection certification.')
    if tets and base.get('parameter_contract'):
        base['parameter_contract']=dict(base['parameter_contract'],**({'volume_required':True} if mixed else {'fixed_volume_required':True}))
    if mixed:
        base.update(schema_version='workspace-object-requirements-v2',mode='composed',
            object_binding='Agent adapter maps fresh assets; independent geometry and native readback verify every object.',
            volume_scope='Static or dynamic tet spheres; actual rest bases, positive volume, material, mass, load and velocity checked.',
            contact_scope='Actual sampled surface proximity with simultaneous native aggregate contacts; native pair identity remains unavailable.')
    if any(o['shape']=='cylinder' for o in parts):
        base.update(vertex_count=None,shell_triangle_count=None,known_vertex_count=nodes,
            count_scope='Cylinder surface subdivision is agent-selected when unspecified; actual complete inventory bounded and checked at native load.')
    return base


def volume_material(snapshot,component,positions):
    a,es,b,ee=component['range'];vols={v:0. for v in range(a,b)}
    result={k:[] for k in ('density','youngs_modulus','poisson_ratio')}
    for i in range(es,ee):
        _,vol,lam,mu=snapshot['volume_material'][i]
        indices=snapshot['tetrahedra'][i][1:]
        p,q,r,s=[positions[v] for v in indices]
        u,v,w=[[x-y for x,y in zip(pt,p)] for pt in (q,r,s)]
        actual=sum(u[k]*(v[(k+1)%3]*w[(k+2)%3]-v[(k+2)%3]*w[(k+1)%3]) for k in range(3))/6
        if not _close(actual,vol,1e-14,1e-8) or actual<=0:raise ValueError('fixed-volume native reference volume differs from initial mesh')
        result['poisson_ratio'].append(lam/(2*(lam+mu)))
        result['youngs_modulus'].append(mu*(3*lam+2*mu)/(lam+mu))
        for j in indices:vols[j]+=vol/4
    for i,vol in vols.items():
        if vol<=0:raise ValueError('uncovered fixed-volume mass node')
        result['density'].append(snapshot['nodes'][i]['mass']/vol)
    return {k:dict(minimum=min(v),maximum=max(v),sample_count=len(v),complete=True) for k,v in result.items()}


def case(requirements,spec,state,raw):
    """Audit shape/supports, asset ownership and effective fixed-volume inputs."""
    from .workspace_scene import checked_faces,reference_vertices,expected_supports
    from .tet_sphere import audit_tet_sphere
    req=requirements;parts=req['objects'];components=state['components'];bound=spec['objects']
    wanted={o['object_id']:o for o in parts}
    if len(components)!=len(parts) or {c['object_id'] for c in components}!=set(wanted) or set(bound)!=set(wanted):
        raise ValueError('native object identity coverage differs')
    vertices=state['positions'];fixed=[];node_owners=set();elem_owners={'shell':set(),'fixed_volume':set()}
    reports=[]
    for c in components:
        o=wanted[c['object_id']];a,es,b,ee=c['range'];kind=representation(o['shape'])['kind']
        if c['kind']!=kind or c['asset']!=bound[c['object_id']]:raise ValueError('object asset/representation binding differs')
        entry=spec['native_assets'][c['asset']]
        if not 0<=a<b<=len(vertices) or not 0<=es<ee or b-a!=entry['vertices']:raise ValueError('native object range differs')
        if node_owners.intersection(range(a,b)) or elem_owners[kind].intersection(range(es,ee)):raise ValueError('overlapping native object ownership')
        node_owners.update(range(a,b));elem_owners[kind].update(range(es,ee))
        topology=state['triangles'] if kind=='shell' else state['tetrahedra']
        if ee>len(topology):raise ValueError('element range exceeds actual native topology')
        mesh=read_mesh(entry['path'],entry['profile'])
        local=[[v-a for v in t] for t in topology[es:ee]]
        if local!=mesh['faces' if kind=='shell' else 'tets']:raise ValueError('native topology differs from frozen object asset')
        coords=vertices[a:b]
        if any(not _close(x,y,1e-10,1e-10) for p,q in zip(coords,transformed_asset(mesh,c)) for x,y in zip(p,q)):
            raise ValueError('native initial coordinates differ from frozen asset and captured loader transform')
        if o['shape']=='cylinder':
            from .cylinder_geometry import audit
            shape_audit=audit(dict(vertices=coords,faces=local,tets=[]),o['geometry'],o['geometry_tolerance_m'])
            fixed.extend(range(a,b))
            report=dict(object_id=c['object_id'],kind=kind,geometry=shape_audit)
        elif kind=='shell':
            checked_faces(o,coords,local)
            mapping=_permutation(reference_vertices(o),coords)
            supports=set(expected_supports(o));fixed.extend(a+i for i,j in mapping.items() if j in supports)
            report=dict(object_id=c['object_id'],vertices=b-a,triangles=ee-es,kind=kind)
        else:
            centered=[[x-y for x,y in zip(p,o['geometry']['center'])] for p in coords]
            audit=audit_tet_sphere(dict(vertices=centered,faces=[],tets=local),o['geometry']['radius'],o['geometry']['subdivisions'])
            fixed.extend(range(a,b));stats=volume_material(raw['snapshot'],c,vertices)
            for name,value in req['fixed_volume_material'].items():
                if not _close(stats[name]['minimum'],value) or not _close(stats[name]['maximum'],value):raise ValueError('fixed-volume effective material differs: '+name)
            report=dict(object_id=c['object_id'],kind=kind,geometry=audit,material=stats)
        reports.append(report)
    if node_owners!=set(range(len(vertices))) or elem_owners['shell']!=set(range(len(state['triangles']))) or elem_owners['fixed_volume']!=set(range(len(state['tetrahedra']))):
        raise ValueError('unowned native geometry or hidden object')
    # Contact relations mean enabled interaction and recorded actual evidence,
    # not a fabricated event. Alignment has an independently checked geometry.
    for r in req.get('relations',[]):
        if r['kind']=='initial_alignment':
            selected=[o for o in parts if any(o['object_id'].startswith(g+'_') for g in r['groups'])]
            if not selected or any(any(abs(o['geometry']['center'][k]-selected[0]['geometry']['center'][k])>req['geometry_tolerance_m'] for k in (0,2)) for o in selected):
                raise ValueError('requested initial center alignment differs')
    fixture={k:req[k] for k in ('dt','steps','gravity','material','collision','native_parameters','stationary_tolerance_m')}
    fixture.update(case_id='scene',object_requirements=parts)
    return dict(fixture=fixture,expected=dict(vertices=vertices,triangles=state['triangles'],
        tetrahedra=state['tetrahedra'],components=components,fixed_ids=sorted(fixed)),object_reports=reports)


def sampled_metrics(state,initial,parts):
    """Small factual per-object metrics; no target drape or prescribed bounce.

    Sphere gaps use the analytic sphere (not its faceted boundary). Plane gaps
    sample vertices inside the rectangle. Neither is a continuous mesh contact
    or a signed triangle-triangle penetration certificate.
    """
    objects={o['object_id']:o for o in parts};points={};metrics={};gaps=[]
    for c in state['components']:
        a,_,b,_=c['range'];oid=c['object_id'];p=state['positions'][a:b];points[oid]=p
        metrics[oid]=dict(centroid_m=[sum(v[k] for v in p)/len(p) for k in range(3)],
            minimum_height_m=min(v[1] for v in p),
            maximum_displacement_m=max(math.sqrt(sum((x-y)**2 for x,y in zip(v,w))) for v,w in zip(p,initial['positions'][a:b])))
    for oid,o in objects.items():
        if o['mode']=='static':continue
        for bid,body in objects.items():
            if body['mode']!='static':continue
            g=body['geometry'];cx,cy,cz=g['center'];values=[];kind=None
            if body['shape']=='solid_sphere':
                values=[math.sqrt((v[0]-cx)**2+(v[1]-cy)**2+(v[2]-cz)**2)-g['radius'] for v in points[oid]]
                kind='vertex_to_analytic_sphere_not_faceted_mesh'
            elif body['shape']=='rectangle':
                sx,sz=g['size'];values=[v[1]-cy for v in points[oid] if abs(v[0]-cx)<=sx/2 and abs(v[2]-cz)<=sz/2]
                kind='vertex_height_above_finite_horizontal_rectangle'
            elif body['shape']=='cylinder':
                from .cylinder_geometry import signed_distance
                values=[signed_distance(v,g) for v in points[oid]]
                kind='vertex_to_analytic_capped_cylinder_not_faceted_mesh'
            gaps.append(dict(object_id=oid,obstacle_id=bid,definition=kind,sample_count=len(values),
                minimum_signed_gap_m=min(values) if values else None,continuous_contact_certified=False))
    return dict(objects=metrics,sampled_clearances=gaps)


def frame_groups(state):
    """Renderer uses real native geometry and boundary faces, not ideal spheres."""
    groups=[]
    for c in state['components']:
        a,es,b,ee=c['range'];points=state['positions'][a:b]
        if c['kind'] in ('shell','garment','body'):faces=[[i-a for i in t] for t in state['triangles'][es:ee]]
        elif c['kind'] in ('fixed_volume','volume'):
            tets=[[i-a for i in t] for t in state['tetrahedra'][es:ee]]
            faces=inspect_mesh(dict(vertices=points,faces=[],tets=tets),'tet')['surface_faces']
        else:raise ValueError('unknown native component representation')
        groups.append((c['object_id'],points,faces))
    return groups
