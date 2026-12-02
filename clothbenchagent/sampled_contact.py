"""Solver-independent surface proximity at an actually retained sample.

Triangle feature distances plus segment/face intersection, AABB-pruned. Returns
a concrete witness, not continuous collision detection or native pair identity.
No scene labels, analytic ball approximation, or reference trajectory.
"""
import math


def sub(a,b):return tuple(x-y for x,y in zip(a,b))
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def point(a,b,t):return tuple(x+t*(y-x) for x,y in zip(a,b))
def norm2(a):return dot(a,a)
def clamp(x):return max(0.,min(1.,x))


def point_segment(p,a,b):
    d=sub(b,a);den=norm2(d)
    return point(a,b,clamp(dot(sub(p,a),d)/den)) if den else a


def point_triangle(p,t):
    a,b,c=t;u=sub(b,a);v=sub(c,a);n=cross(u,v);nn=norm2(n)
    candidates=[point_segment(p,t[i],t[(i+1)%3]) for i in range(3)]
    if nn:
        q=tuple(p[k]-dot(sub(p,a),n)/nn*n[k] for k in range(3))
        # Oriented edge tests also handle either triangle winding.
        if all(dot(cross(sub(t[(i+1)%3],t[i]),sub(q,t[i])),n)>=-1e-14*nn for i in range(3)):
            candidates.append(q)
    return min(candidates,key=lambda q:norm2(sub(p,q)))


def segments(a,b,c,d):
    u,v,w=sub(b,a),sub(d,c),sub(a,c)
    uu,vv,uv=norm2(u),norm2(v),dot(u,v)
    if not uu:return a,point_segment(a,c,d)
    if not vv:return point_segment(c,a,b),c
    uw,vw=dot(u,w),dot(v,w);den=uu*vv-uv*uv
    s=clamp((uv*vw-vv*uw)/den) if den>1e-15*uu*vv else 0.
    t=(uv*s+vw)/vv
    if t<0:t=0.;s=clamp(-uw/uu)
    elif t>1:t=1.;s=clamp((uv-uw)/uu)
    return point(a,b,s),point(c,d,t)


def segment_triangle(a,b,t):
    n=cross(sub(t[1],t[0]),sub(t[2],t[0]));d=sub(b,a);den=dot(n,d)
    if abs(den)<=1e-15*math.sqrt(norm2(n)*norm2(d)):return None
    s=dot(n,sub(t[0],a))/den
    if not 0<=s<=1:return None
    q=point(a,b,s);nn=norm2(n)
    if all(dot(cross(sub(t[(i+1)%3],t[i]),sub(q,t[i])),n)>=-1e-14*nn for i in range(3)):
        return q


def triangle_distance(a,b):
    for first,second in ((a,b),(b,a)):
        for i in range(3):
            hit=segment_triangle(first[i],first[(i+1)%3],second)
            if hit is not None:return 0.,hit,hit
    candidates=[(p,point_triangle(p,b)) for p in a]+[(point_triangle(q,a),q) for q in b]
    candidates += [segments(a[i],a[(i+1)%3],b[j],b[(j+1)%3]) for i in range(3) for j in range(3)]
    p,q=min(candidates,key=lambda row:norm2(sub(*row)))
    return norm2(sub(p,q)),p,q


def box(points):return ([min(p[k] for p in points) for k in range(3)],[max(p[k] for p in points) for k in range(3)])
def box_gap(a,b):return sum(max(0.,a[0][k]-b[1][k],b[0][k]-a[1][k])**2 for k in range(3))


def within_distance(left_points,left_faces,right_points,right_faces,distance):
    if not math.isfinite(distance) or distance<0 or not left_faces or not right_faces:
        raise ValueError('nonempty surfaces and a finite nonnegative contact distance required')
    for points,faces in ((left_points,left_faces),(right_points,right_faces)):
        if any(len(p)!=3 or any(not math.isfinite(x) for x in p) for p in points):raise ValueError('finite 3D contact vertices required')
        if any(len(f)!=3 or len(set(f))!=3 or any(type(i)is not int or not 0<=i<len(points) for i in f) for f in faces):
            raise ValueError('valid contact triangle indices required')
    threshold=distance**2
    if box_gap(box(left_points),box(right_points))>threshold:return None
    triangles=[tuple(right_points[i] for i in f) for f in right_faces]
    boxes=[box(t) for t in triangles]
    def tree(ids):
        bounds=box([p for i in ids for p in boxes[i]])
        if len(ids)<=8:return bounds,ids,None
        axis=max(range(3),key=lambda k:bounds[1][k]-bounds[0][k])
        ids=sorted(ids,key=lambda i:boxes[i][0][axis]+boxes[i][1][axis]);middle=len(ids)//2
        return bounds,None,(tree(ids[:middle]),tree(ids[middle:]))
    root=tree(list(range(len(triangles))))
    for i,face in enumerate(left_faces):
        tri=tuple(left_points[k] for k in face);bounds=box(tri);stack=[root]
        while stack:
            current,ids,children=stack.pop()
            if box_gap(bounds,current)>threshold:continue
            if ids is None:
                stack.extend(children);continue
            for j in ids:
                if box_gap(bounds,boxes[j])>threshold:continue
                squared,p,q=triangle_distance(tri,triangles[j])
                if squared<=threshold:
                    return dict(distance_m=math.sqrt(squared),left_triangle=i,right_triangle=j,
                        left_point_m=list(p),right_point_m=list(q),global_minimum=False,
                        scope='sampled mesh proximity witness; not native pair identity or continuous intersection certification')
    return None
