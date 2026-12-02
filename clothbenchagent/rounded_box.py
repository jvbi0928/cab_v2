"""Deterministic watertight rounded-box contact surface, in SI local XYZ.

The surface is the boundary of (an inner box + a sphere of radius r).
Project a shared cube-face lattice onto that boundary. This produces genuine
rounded collision geometry, not a rendering bevel or a smoothed sharp box.
"""
import math


PROFILE = 'rounded-box-surface-v1'


def validate_parameters(size, radius, segments):
    if (not isinstance(size, list) or len(size) != 3 or
            any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in size)):
        raise ValueError('three positive finite full dimensions required')
    if (type(radius) not in (int, float) or not math.isfinite(radius) or
            not 0 < radius < min(size)/2):
        raise ValueError('rounding radius must be positive and smaller than every half-size')
    if type(segments) is not int or not 2 <= segments <= 16:
        raise ValueError('bounded 2..16 rounding segments required')


def generate_rounded_box(size, radius, segments):
    validate_parameters(size, radius, segments)
    axes=[]
    for length in size:
        half=length/2
        negative=[-half+radius*i/segments for i in range(segments+1)]
        axes.append(negative+[-v for v in reversed(negative)])
    last=len(axes[0])-1
    vertices=[]; faces=[]; index={}
    def vertex(key):
        key=tuple(key)
        if key not in index:
            point=[axes[k][key[k]] for k in range(3)]
            inner=[max(-size[k]/2+radius,min(size[k]/2-radius,point[k])) for k in range(3)]
            delta=[p-q for p,q in zip(point,inner)]
            norm=math.sqrt(sum(v*v for v in delta))
            if norm <= 0: raise ValueError('surface point is inside inner box')
            index[key]=len(vertices)
            vertices.append([q+radius*v/norm for q,v in zip(inner,delta)])
        return index[key]
    for axis in range(3):
        u,v=(axis+1)%3,(axis+2)%3
        for side in (0,last):
            for j in range(last):
                for i in range(last):
                    corners=[]
                    for x,y in ((i,j),(i+1,j),(i+1,j+1),(i,j+1)):
                        key=[0,0,0]; key[axis]=side; key[u]=x; key[v]=y
                        corners.append(vertex(key))
                    if side==0: corners.reverse()
                    a,b,c,d=corners; faces.extend([[a,b,c],[a,c,d]])
    return vertices,faces
