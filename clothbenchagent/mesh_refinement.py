"""Uniform triangle splitting that preserves physical seams and UV seams.

This is asset discretization before native loading, not a render modifier.
Original material vertex IDs remain a prefix. Geometrically coincident but
mechanically separate vertices are never welded. Existing welded seams remain
shared. UV midpoint IDs are tracked separately from physical midpoint IDs.
"""
import copy


def refine_shell(mesh,levels):
    if type(levels) is not int or not 0<=levels<=3 or mesh.get('tets'):
        raise ValueError('zero to three explicit shell subdivision levels required')
    from .asset_formats import inspect_mesh
    inspect_mesh(mesh,'shell')
    result=copy.deepcopy(mesh)
    for _ in range(levels):
        points=result['vertices']; faces=result['faces']; uv=result.get('texcoords',[]); face_uv=result.get('face_uv',[])
        if len(faces)*4>1000000: raise ValueError('refined shell exceeds bounded triangle count')
        edges=sorted({tuple(sorted((a,b))) for f in faces for a,b in zip(f,f[1:]+f[:1])})
        midpoint={e:len(points)+i for i,e in enumerate(edges)}
        new_points=points+[[.5*(a+b) for a,b in zip(points[i],points[j])] for i,j in edges]
        new_faces=[]; new_face_uv=[]; new_uv=copy.deepcopy(uv); uv_midpoints={}
        def midpoint_uv(a,b):
            key=tuple(sorted((a,b)))
            if key not in uv_midpoints:
                if len(uv[a])!=len(uv[b]): raise ValueError('incompatible source UV dimensions')
                uv_midpoints[key]=len(new_uv)
                new_uv.append([.5*(x+y) for x,y in zip(uv[a],uv[b])])
            return uv_midpoints[key]
        def split(a,b,c,ab,bc,ca): return [[a,ab,ca],[ab,b,bc],[ca,bc,c],[ab,bc,ca]]
        for index,(a,b,c) in enumerate(faces):
            ab,bc,ca=(midpoint[tuple(sorted(e))] for e in ((a,b),(b,c),(c,a)))
            new_faces.extend(split(a,b,c,ab,bc,ca))
            source_uv=face_uv[index] if face_uv else []
            if source_uv:
                u,v,w=source_uv
                new_face_uv.extend(split(u,v,w,midpoint_uv(u,v),midpoint_uv(v,w),midpoint_uv(w,u)))
            else: new_face_uv.extend([[],[],[],[]])
        result.update(vertices=new_points,faces=new_faces,texcoords=new_uv,face_uv=new_face_uv)
    result.pop('sha256',None); result.pop('path',None)
    inspect_mesh(result,'shell')
    return result
