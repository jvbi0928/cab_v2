"""Independent fixed-cylinder geometry oracle; NO asset generator or driver."""
import math

from .asset_formats import inspect_mesh


def audit(mesh,geometry,tolerance=1e-6):
    """Closed inscribed prism surface, arbitrary indexing and triangulation.

    Supports principal-axis cylinders with uniformly sampled circular rings,
    optionally subdivided axially and on planar caps. Checks actual geometry,
    outward winding, closure and surface coverage, not a candidate report.
    """
    radius,length,axis=geometry['radius'],geometry['length'],geometry['axis']
    if axis not in ('x','y','z') or min(radius,length)<=0:raise ValueError('invalid cylinder dimensions/axis')
    stats=inspect_mesh(mesh,'rigid_surface');k='xyz'.index(axis);u=(k+1)%3;v=(k+2)%3
    center=geometry['center'];pts=[[p[d]-center[d] for d in (u,v,k)] for p in mesh['vertices']]
    if stats['components']!=1:raise ValueError('cylinder must have exactly one connected surface')
    tol=tolerance;angles=[];side=[];ends={-1:set(),1:set()}
    for i,(x,y,z) in enumerate(pts):
        r=math.hypot(x,y);on_side=abs(r-radius)<=tol
        sign=next((s for s in (-1,1) if abs(z-s*length/2)<=tol),None)
        if abs(z)>length/2+tol or r>radius+tol or not (on_side or sign is not None):
            raise ValueError('cylinder radius/axis/length/surface differs from task')
        side.append(on_side)
        if on_side:
            angle=math.atan2(y,x)%(2*math.pi);angles.append(angle)
            if sign is not None:ends[sign].add(i)
    # Quantize only within the stated geometry export tolerance, never move
    # vertices or compare with one generator's output hash.
    distinct=[];angle_tol=tol/max(radius,1e-12)*2
    for a in sorted(angles):
        if not distinct or a-distinct[-1]>angle_tol:distinct.append(a)
    if len(distinct)>1 and distinct[0]+2*math.pi-distinct[-1]<=angle_tol:distinct.pop()
    n=len(distinct)
    if not 16<=n<=512:raise ValueError('cylinder needs 16..512 circumferential samples')
    if any(abs((distinct[(i+1)%n]-a)%(2*math.pi)-2*math.pi/n)>angle_tol for i,a in enumerate(distinct)):
        raise ValueError('cylinder circular sampling is not uniform')
    if geometry.get('segments') is not None and n!=geometry['segments']:raise ValueError('explicit cylinder resolution differs')
    labels=[]
    for i,(x,y,z) in enumerate(pts):
        angle=math.atan2(y,x)%(2*math.pi)
        labels.append(min(range(n),key=lambda j:abs((angle-distinct[j]+math.pi)%(2*math.pi)-math.pi)) if side[i] else None)
    if any({labels[i] for i in ids}!=set(range(n)) for ids in ends.values()):raise ValueError('cylinder end rings incomplete')
    # Duplicate points can create sewn-looking but disconnected/overlaid skins.
    keys=[tuple(round(c/tol) for c in p) for p in pts]
    if len(keys)!=len(set(keys)):raise ValueError('duplicate cylinder surface points')
    cap_area={-1:0.,1:0.};volume=0.;edges=set()
    for f in mesh['faces']:
        a,b,c=[pts[i] for i in f];p=[b[j]-a[j] for j in range(3)];q=[c[j]-a[j] for j in range(3)]
        normal=[p[(j+1)%3]*q[(j+2)%3]-p[(j+2)%3]*q[(j+1)%3] for j in range(3)]
        for j in range(3):edges.add(tuple(sorted((f[j],f[(j+1)%3]))))
        cap=next((s for s in (-1,1) if all(abs(t[2]-s*length/2)<=tol for t in (a,b,c))),None)
        if cap is not None:
            if cap*normal[2]<=0:raise ValueError('inward cylinder cap')
            cap_area[cap]+=abs(normal[2])/2
        else:
            inds={labels[i] for i in f}
            if (not all(side[i] for i in f) or len(inds)!=2 or
                    not any((i+1)%n in inds for i in inds) or
                    normal[0]*sum(t[0] for t in (a,b,c))+normal[1]*sum(t[1] for t in (a,b,c))<=0):
                raise ValueError('cylinder face bridges interior or has wrong winding')
        volume+=sum(a[j]*normal[j] for j in range(3))/6
    area=n*radius**2*math.sin(2*math.pi/n)/2
    rel=max(1e-7,20*tol/min(radius,length))
    if (len(pts)-len(edges)+len(mesh['faces'])!=2 or
            any(abs(value-area)>area*rel for value in cap_area.values()) or abs(volume-area*length)>area*length*rel):
        raise ValueError('cylinder closed surface coverage differs')
    return dict(shape='cylinder',axis=axis,radius_m=radius,length_m=length,segments=n,
        vertices=len(pts),triangles=len(mesh['faces']),boundary_edges=0,components=1,
        polygonal_volume_m3=volume,maximum_chord_deficit_m=radius*(1-math.cos(math.pi/n)),
        scope='Fixed polygonal obstacle geometry only, not continuous collision certification')


def signed_distance(point,geometry):
    """Analytic capped-cylinder SDF; not distance to its triangulated mesh."""
    k='xyz'.index(geometry['axis']);p=[x-y for x,y in zip(point,geometry['center'])]
    radial=math.sqrt(sum(p[j]**2 for j in range(3) if j!=k))-geometry['radius']
    axial=abs(p[k])-geometry['length']/2
    return math.hypot(max(radial,0),max(axial,0))+min(max(radial,axial),0)
