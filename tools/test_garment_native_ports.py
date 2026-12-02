"""Opt-in real native seam-reader and CGAL geometry integration checks."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest


def check(build,seams,output):
    build,seams,output=Path(build).resolve(),Path(seams).resolve(),Path(output).absolute()
    code='''import sys
sys.path[:0]=sys.argv[1:3]
from JGSL import StdVectorVector3i,StdVectorXd,Vector3i
import CBA_SEAMS
v=StdVectorVector3i();v.append(Vector3i(2,8,9));r=StdVectorXd();r.append(.25)
assert CBA_SEAMS.snapshot(v,r)==CBA_SEAMS.snapshot(v,r)==[(2,8,9,.25)]
r.append(.5)
try:CBA_SEAMS.snapshot(v,r)
except RuntimeError:pass
else:raise AssertionError('mismatched counts accepted')
v.append(Vector3i(10,11,12));r[1]=float('nan')
try:CBA_SEAMS.snapshot(v,r)
except RuntimeError:pass
else:raise AssertionError('nonfinite ratio accepted')
print('native ordered seam identity, repeat read, count mismatch, nonfinite ratio: PASS')
'''
    a=subprocess.run(['/home/gts/anaconda3/envs/IPC/bin/python','-B','-c',code,str(build),str(seams)],
        capture_output=True,text=True,timeout=30)
    code='''from tools.audit_cipc_sewing import intersections
v=[[0.,0.,0.],[1.,0.,0.],[0.,1.,0.]];f=[[0,1,2]]
b=[[.2,.2,-1.],[.2,.2,1.],[.4,.2,0.]]
r=intersections(v,f,b,f);assert r['body_triangle_intersections']==1
r=intersections(v,f,[[p[0],p[1],p[2]+3] for p in b],f)
assert r['body_triangle_intersections']==0
cross=[[.2,.2,-1.],[.2,.2,1.],[.4,.2,0.]]
r=intersections(v+cross,f+[[3,4,5]],[[5,5,0],[6,5,0],[5,6,0]],f)
assert r['nonadjacent_cloth_intersections']==1
print('CGAL intersecting/disjoint cloth-body and nonadjacent self-intersection: PASS')
'''
    b=subprocess.run(['/home/gts/garmentcode_env/bin/python','-B','-c',code],cwd=str(ROOT),capture_output=True,text=True,timeout=30)
    curve_code='''from clothbenchagent.garment_geometry import validate_curve_loop
from svgpathtools import Line,QuadraticBezier
good=[Line(0,1),Line(1,1+1j),Line(1+1j,1j),Line(1j,0)]
validate_curve_loop(good)
validate_curve_loop([QuadraticBezier(0,.5-.2j,1)]+good[1:])
bad=[Line(0,1+1j),Line(1+1j,1j),Line(1j,1),Line(1,0)]
try:validate_curve_loop(bad)
except ValueError:pass
else:raise AssertionError('crossing boundary accepted')
try:validate_curve_loop([Line(0,1),Line(2,1j),Line(1j,0)])
except ValueError:pass
else:raise AssertionError('disconnected boundary accepted')
print('material-space line/Bezier valid, crossing, disconnected boundaries: PASS')
'''
    c=subprocess.run(['/home/gts/garmentcode_env/bin/python','-B','-c',curve_code],cwd=str(ROOT),capture_output=True,text=True,timeout=30)
    result=dict(passed=a.returncode==b.returncode==c.returncode==0,native=dict(returncode=a.returncode,stdout=a.stdout,stderr=a.stderr),
        geometry=dict(returncode=b.returncode,stdout=b.stdout,stderr=b.stderr),test_source_sha256=file_digest(__file__),
        curves=dict(returncode=c.returncode,stdout=c.stdout,stderr=c.stderr),
        binaries={str(p):file_digest(p) for p in list(build.glob('JGSL*.so'))+list(seams.glob('CBA_SEAMS*.so'))})
    immutable_json(output,result);print(json.dumps(result));return 0 if result['passed'] else 1


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('build','seams','output'):p.add_argument('--'+n,required=True)
    a=p.parse_args();sys.exit(check(a.build,a.seams,a.output))
