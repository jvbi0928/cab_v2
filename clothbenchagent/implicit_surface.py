"""Closed research contact proxies from a bounded analytic implicit union.

Generated geometry, not a scanned human or calibrated anatomical model.
Marching tetrahedra uses shared grid-edge vertices; no separate overlapping
collision meshes are silently presented as one watertight boundary.
"""
import math

PROFILE='analytic-union-tet-surface-v1'
# Explicit 10-micrometre outward iso offset avoids exact grid/primitive zero
# coincidences collapsing to duplicate coordinates in Blender's float32 mesh.
# This is part of generated proxy geometry, not a weakened validity check.
ISO=1e-5


def validate_parameters(primitives,bounds,spacing):
    from .contracts.scene_package import number
    from .contracts.strict_io import exact_fields
    if not isinstance(primitives,list) or not 1<=len(primitives)<=32: raise ValueError('one to 32 analytic primitives required')
    if len(bounds)!=2 or any(len(v)!=3 for v in bounds): raise ValueError('explicit XYZ sampling bounds required')
    for p in bounds:
        for v in p: number(v)
    if not .002<=number(spacing)<=.05 or any(b<=a for a,b in zip(*bounds)):
        raise ValueError('bounded positive sampling grid required')
    counts=[int(math.ceil((b-a)/spacing))+1 for a,b in zip(*bounds)]
    if counts[0]*counts[1]*counts[2]>2000000: raise ValueError('sampling grid exceeds 2 million nodes')
    for primitive in primitives:
        kind=primitive.get('kind')
        if kind=='ellipsoid':
            exact_fields(primitive,{'kind','center','radii'})
            values=(primitive['center'],primitive['radii'])
            if any(number(v)<=0 for v in primitive['radii']): raise ValueError('positive ellipsoid radii required')
        elif kind=='capsule':
            exact_fields(primitive,{'kind','start','end','radius'})
            values=(primitive['start'],primitive['end'])
            if number(primitive['radius'])<=0 or primitive['start']==primitive['end']: raise ValueError('nonzero capsule axis and radius required')
        else: raise ValueError('unknown analytic primitive')
        for vector in values:
            if len(vector)!=3: raise ValueError('XYZ primitive coordinates required')
            for value in vector: number(value)
    return counts


def field(points,primitives):
    import numpy as np
    points=np.asarray(points,dtype=float); values=[]
    for primitive in primitives:
        if primitive['kind']=='ellipsoid':
            radii=np.array(primitive['radii']); center=np.array(primitive['center'])
            values.append((np.linalg.norm((points-center)/radii,axis=-1)-1)*min(radii))
        elif primitive['kind']=='capsule':
            start=np.array(primitive['start']); axis=np.array(primitive['end'])-start
            t=np.clip(np.sum((points-start)*axis,axis=-1)/np.dot(axis,axis),0,1)
            values.append(np.linalg.norm(points-start-t[...,None]*axis,axis=-1)-primitive['radius'])
        else: raise ValueError('unregistered primitive field')
    return np.minimum.reduce(values)


def generate(primitives,bounds,spacing):
    import numpy as np
    nx,ny,nz=validate_parameters(primitives,bounds,spacing)
    axes=[np.linspace(a,b,n) for a,b,n in zip(bounds[0],bounds[1],(nx,ny,nz))]
    z,y,x=np.meshgrid(axes[2],axes[1],axes[0],indexing='ij'); points=np.stack((x,y,z),axis=-1).reshape(-1,3)
    values=field(points,primitives)-ISO; grid=values.reshape(nz,ny,nx)
    if min(grid[0].min(),grid[-1].min(),grid[:,0].min(),grid[:,-1].min(),grid[:,:,0].min(),grid[:,:,-1].min())<=0:
        raise ValueError('analytic body meets sampling boundary; refusing an open clipped surface')
    offsets=np.array([0,1,nx,nx+1,nx*ny,nx*ny+1,nx*ny+nx,nx*ny+nx+1])
    k,j,i=np.meshgrid(np.arange(nz-1),np.arange(ny-1),np.arange(nx-1),indexing='ij')
    starts=((k*ny+j)*nx+i).reshape(-1); corners=starts[:,None]+offsets
    active=corners[(values[corners].min(axis=1)<0)&(values[corners].max(axis=1)>0)]
    split=((0,1,3,7),(0,3,2,7),(0,2,6,7),(0,6,4,7),(0,4,5,7),(0,5,1,7))
    vertices=[]; faces=[]; edge_ids={}
    def vertex(a,b):
        key=tuple(sorted((int(a),int(b))))
        if key not in edge_ids:
            a,b=key; t=values[a]/(values[a]-values[b]); edge_ids[key]=len(vertices)
            vertices.append((points[a]+t*(points[b]-points[a])).tolist())
        return edge_ids[key]
    for cube in active:
        for part in split:
            ids=[int(cube[index]) for index in part]
            inside=[v for v in ids if values[v]<0]; outside=[v for v in ids if values[v]>=0]
            if not inside or not outside: continue
            if len(inside)==2:
                a,b=inside; c,d=outside; poly=[vertex(a,c),vertex(a,d),vertex(b,d),vertex(b,c)]
                triangles=[poly[:3],[poly[0],poly[2],poly[3]]]
            else:
                single,many=(inside[0],outside) if len(inside)==1 else (outside[0],inside)
                triangles=[[vertex(single,v) for v in many]]
            direction=points[outside].mean(axis=0)-points[inside].mean(axis=0)
            for face in triangles:
                p=np.array([vertices[v] for v in face]); normal=np.cross(p[1]-p[0],p[2]-p[0])
                if np.dot(normal,direction)<0: face=[face[0],face[2],face[1]]
                faces.append(face)
    if not faces: raise ValueError('sampling grid did not resolve a surface')
    return vertices,faces
