"""Licensed welded garment + generated hanger/mannequin research proxies."""
import math
from pathlib import Path
from clothbenchagent.contracts.scene_package import file_digest

ARCSIM=Path('/home/gts/benchmark/projects/arcsim-0.3.1')


def registry():
    return {'arcsim_welded_tshirt':{'path':'meshes/tshirt.obj','sha256':file_digest(ARCSIM/'meshes/tshirt.obj'),
        'profile':'obj-tri-v1','initialized':True,'license':{
            'identifier':'LicenseRef-ARCSim-Research','source':'LICENSE + README Simulation meshes',
            'source_sha256':file_digest(ARCSIM/'LICENSE'),'use_permitted':True,
            'scope':'Local noncommercial research only. Retain UC Regents license and cite Narain et al. 2012/2013; no public asset redistribution authorized here.'}}}


def specification(cid,n,name,material):
    from tools.gallery_extended_specs import matrix
    shirt={'object_id':'cloth','kind':'cloth','shape':'garment','asset_ref':'arcsim_welded_tshirt',
        'refinement_levels':2 if n==80 else 0,'matrix':[[1,0,0,0],[0,0,1,.7],[0,-1,0,0],[0,0,0,1]],
        'mode':'free_dynamics'}
    if cid=='S21':
        points=[[x,1.015-.055*(x/.245)**2,0] for x in [-.245+i*.49/12 for i in range(13)]]
        primitives=[{'kind':'capsule','start':a,'end':b,'radius':.014} for a,b in zip(points,points[1:])]
        bounds=[[-.28,.92,-.04],[.28,1.06,.04]]; spacing=.005; oid='hanger'
        notes=['Generated closed arched shoulder-form hanger, fixed in world; no hidden cloth pins or stitch force.']
    elif cid=='S22':
        primitives=[{'kind':'ellipsoid','center':[0,.73,0],'radii':[.17,.30,.085]},
            {'kind':'capsule','start':[0,.96,0],'end':[0,1.13,0],'radius':.045},
            {'kind':'ellipsoid','center':[0,1.20,0],'radii':[.085,.11,.08]}]
        for sign in (-1,1):
            primitives.append({'kind':'capsule','start':[sign*.10,.955,0],'end':[sign*.39,.93,0],'radius':.044})
        bounds=[[-.48,.38,-.16],[.48,1.35,.16]]; spacing=.015; oid='mannequin'
        notes=['Generated analytic upper-body mannequin in an arm-out pose, not a scanned person, anatomical model, or licensed third-party body scan.']
    else: raise ValueError('unsupported garment gallery candidate')
    body={'object_id':oid,'kind':'rigid_surface','shape':'analytic_union','primitives':primitives,
        'grid_bounds':bounds,'grid_spacing':spacing,'mesh_profile':'analytic-union-tet-surface-v1','matrix':matrix(),'mode':'static'}
    return {'candidate_id':cid,'name':name,'segments':n,'dt':.02,'steps':60,'duration':1.2,
        'objects':[shirt,body],'material':material,'contact_pairs':[['cloth',oid]],'garment_assets':registry(),
        'physical_scope':'Preinitialized welded garment shell with retained UV seams on a generated closed fixed support.',
        'notes':notes+['ARCSim physical vertex welding already represents seams. Do not substitute the unsewn tshirtw mesh.',
            'CIPC isotropic shell uses the 3D initialized rest shape; retained UV coordinates are not claimed to reproduce ARCSim panel-metric mechanics.'],
        'limits':{'solver_seconds':3600,'address_space_bytes':12*1024**3,'output_bytes':2*1024**3}}


def inspect_initial_fit(spec):
    """Prospective sampled clearance diagnostic, not a continuous certificate."""
    import numpy as np
    from clothbenchagent.asset_formats import read_mesh
    from clothbenchagent.implicit_surface import field
    shirt,body=spec['objects']; mesh=read_mesh(ARCSIM/'meshes/tshirt.obj','obj-tri-v1')
    transform=np.array(shirt['matrix']); points=np.array(mesh['vertices'])@transform[:3,:3].T+transform[:3,3]
    faces=np.array(mesh['faces']); p=points[faces]
    samples=np.concatenate([points,p.mean(axis=1),(p[:,0]+p[:,1])/2,(p[:,1]+p[:,2])/2,(p[:,2]+p[:,0])/2])
    distances=field(samples,body['primitives'])
    return {'minimum_sampled_implicit_value_m':float(distances.min()),'sample_count':len(samples),
        'samples_inside_analytic_body':int((distances<0).sum()),'scope':'vertices, edge midpoints and triangle centers only; not continuous no-intersection proof'}
