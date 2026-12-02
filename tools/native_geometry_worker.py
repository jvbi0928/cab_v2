"""Trusted finite snapshot -> exact-predicate CGAL counts; no candidate code."""
from pathlib import Path
import resource
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import digest,immutable_json


def main(request,output):
    q=load(request,max_bytes=64*1024**2)
    resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    for kind,value in [(resource.RLIMIT_AS,q['memory_bytes']),(resource.RLIMIT_CPU,q['seconds']+5),(resource.RLIMIT_FSIZE,1024**2)]:
        resource.setrlimit(kind,(value,value))
    from tools.audit_cipc_sewing import intersections
    data=q['query']
    if digest(data)!=q['input_sha256']:raise ValueError('native geometry input changed')
    result=intersections(data['surface']['vertices'],data['surface']['triangles'],
        data['obstacles']['vertices'],data['obstacles']['triangles'],data['seams'],data['seam_tolerance_m'])
    immutable_json(output,dict(status='MEASURED',geometry=result,input_sha256=q['input_sha256'],
        identity=q['identity'],position=q['position'],scene_accepted=False,coordinates_modified=False,
        scope='Actual supplied native surface snapshot only; no trajectory coverage or containment proof.'))


if __name__=='__main__':main(sys.argv[1],sys.argv[2])
