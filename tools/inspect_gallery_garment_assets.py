"""Diagnostic source-asset views, explicitly NOT simulation output."""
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
    p=argparse.ArgumentParser(); p.add_argument('--output',required=True); args=p.parse_args()
    root=Path(args.output).absolute(); root.relative_to(ROOT); root.mkdir(parents=True,exist_ok=False)
    repo=Path('/home/gts/benchmark/projects/arcsim-0.3.1'); rows=[]
    for name in ('tshirt.obj','guy_mannequin/body0000.obj'):
        path=repo/'meshes'/name; mesh=read_mesh(path,'obj-tri-v1'); points=np.array(mesh['vertices']); faces=np.array(mesh['faces'])
        fig=plt.figure(figsize=(15,5)); lo=points.min(axis=0); hi=points.max(axis=0); mid=(lo+hi)/2; radius=(hi-lo).max()/2*1.1
        for i,(elev,azim) in enumerate(((0,-90),(0,0),(20,-60))):
            ax=fig.add_subplot(1,3,i+1,projection='3d'); poly=Poly3DCollection(points[faces],alpha=.7,linewidth=.18)
            poly.set_facecolor('#3985a8'); poly.set_edgecolor('#14323e'); ax.add_collection3d(poly)
            ax.set_xlim(mid[0]-radius,mid[0]+radius); ax.set_ylim(mid[1]-radius,mid[1]+radius); ax.set_zlim(mid[2]-radius,mid[2]+radius)
            ax.set_xlabel('source X'); ax.set_ylabel('source Y'); ax.set_zlabel('source Z'); ax.view_init(elev,azim)
        fig.suptitle('SOURCE ASSET DIAGNOSTIC - NOT SIMULATION: '+name)
        target=root/(name.replace('/','_')+'.png'); fig.savefig(str(target),dpi=110); plt.close(fig)
        rows.append({'source':str(path),'sha256':file_digest(path),'bounds':[lo.tolist(),hi.tolist()],
            'vertices':len(points),'faces':len(faces),'diagnostic':str(target)})
    immutable_json(root/'manifest.json',{'simulation':False,'assets':rows,'source_sha256':file_digest(__file__)})


if __name__=='__main__': main()
