"""Show exported initial assets only; never label these as native frames."""
import argparse
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))


def main():
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d import Axes3D
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    import numpy as np
    from clothbenchagent.asset_formats import read_mesh
    from clothbenchagent.contracts.scene_package import immutable_json,file_digest
    from clothbenchagent.contracts.strict_io import load
    p=argparse.ArgumentParser(); p.add_argument('--study',required=True); p.add_argument('--output',required=True); a=p.parse_args()
    root=Path(a.study).absolute(); output=Path(a.output).absolute(); output.relative_to(ROOT); output.mkdir(parents=True,exist_ok=False)
    plan=load(root/'plan.json'); config=load(root/'config.json'); groups=[]
    for obj in config['objects']:
        if file_digest(obj['path'])!=obj['sha256']: raise ValueError('exported initial geometry changed')
        mesh=read_mesh(obj['path'],'obj-tri-v1'); groups.append((obj,np.array(mesh['vertices'])[:,[0,2,1]],np.array(mesh['faces'])))
    all_points=np.concatenate([points for _,points,_ in groups]); lo=all_points.min(axis=0); hi=all_points.max(axis=0)
    mid=(lo+hi)/2; radius=(hi-lo).max()/2*1.05; fig=plt.figure(figsize=(15,5))
    for i,(elev,azim) in enumerate(((0,-90),(0,0),(20,-60))):
        ax=fig.add_subplot(1,3,i+1,projection='3d')
        for obj,points,faces in groups:
            body=obj['representation']!='cloth'; poly=Poly3DCollection(points[faces],alpha=1 if body else .28,linewidth=0)
            poly.set_facecolor('#cc892f' if body else '#1679a2'); ax.add_collection3d(poly)
        ax.set_xlim(mid[0]-radius,mid[0]+radius); ax.set_ylim(mid[1]-radius,mid[1]+radius); ax.set_zlim(mid[2]-radius,mid[2]+radius)
        ax.set_xlabel('world X'); ax.set_ylabel('world Z'); ax.set_zlabel('world Y'); ax.view_init(elev,azim)
    fig.suptitle(plan['candidate_id']+' INITIAL EXPORTED ASSETS ONLY - transparent cloth diagnostic - NOT SIMULATION')
    target=output/'initial_setup.png'; fig.savefig(str(target),dpi=120); plt.close(fig)
    immutable_json(output/'manifest.json',{'simulation':False,'candidate_id':plan['candidate_id'],
        'input_plan_sha256':file_digest(root/'plan.json'),'assets':config['objects'],
        'source_sha256':file_digest(__file__),'image_sha256':file_digest(target),'cloth_transparency_is_diagnostic_only':True})


if __name__=='__main__': main()
