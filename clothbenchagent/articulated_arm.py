"""Generated, fixed-topology arm proxy and an open sleeve surface.

No external body scans or motion-capture assets. Angles drive a spatially
varying bend around an elbow, so the resulting vertex sequence is genuinely
deforming and cannot be replaced with one whole-object rigid transform.
"""
import math


def tube(length,radius,axial,circumferential,closed):
    if (type(length) not in (float,int) or type(radius) not in (float,int) or
            not math.isfinite(length) or not math.isfinite(radius) or length<=0 or radius<=0 or
            type(axial) is not int or not 2<=axial<=160 or type(circumferential) is not int or
            not 8<=circumferential<=160 or type(closed) is not bool):
        raise ValueError('bounded positive tube geometry required')
    n=circumferential
    points=[[length*j/axial,radius*math.cos(2*math.pi*i/n),radius*math.sin(2*math.pi*i/n)]
        for j in range(axial+1) for i in range(n)]
    faces=[]
    for j in range(axial):
        for i in range(n):
            a=j*n+i; b=j*n+(i+1)%n
            faces.extend([[a,b,a+n],[b,b+n,a+n]])
    if closed:
        left=len(points); right=left+1; points.extend([[0,0,0],[length,0,0]])
        for i in range(n):
            j=(i+1)%n
            faces.extend([[left,j,i],[right,axial*n+i,axial*n+j]])
    return points,faces


def bend(points,joint_x,blend_width,angle):
    if (any(type(v) not in (float,int) or not math.isfinite(v) for v in (joint_x,blend_width,angle)) or
            blend_width<=0 or abs(angle)>math.pi/2):
        raise ValueError('finite bounded elbow bend required')
    result=[]
    for x,y,z in points:
        u=max(0.,min(1.,(x-joint_x)/blend_width+.5)); weight=u*u*(3-2*u)
        if angle==0 or weight==0:
            result.append([x,y,z]); continue
        c,s=math.cos(angle*weight),math.sin(angle*weight)
        result.append([joint_x+c*(x-joint_x)-s*y,s*(x-joint_x)+c*y,z])
    return result
