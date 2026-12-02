"""MSC gallery specification and actual volume-state measurements."""
import math


def msc_specification(n,name):
    from tools.prepare_msc_closed_loop import physics,matrix
    objects=[]
    for i in range(6):
        objects.append({'object_id':'base' if i==0 else 'layer_'+str(i),'kind':'cloth','shape':'rectangle',
            'size':[1.,1.],'segments':[n,n],'matrix':matrix(15.*i,.1*i),
            'mode':'static' if i==0 else 'free_dynamics'})
    objects.append({'object_id':'ball','kind':'deformable','shape':'sphere','radius':.15,'subdivisions':10,
        'mesh_profile':'spherified-cube-tet4-v1','matrix':matrix(0,1.75),'mode':'free_dynamics'})
    pairs=[['ball','layer_5']]+[[objects[i]['object_id'],objects[i+1]['object_id']] for i in range(5)]
    return {'candidate_id':'S17','name':name,'segments':n,'dt':.02,'steps':60,'duration':1.2,
        'objects':objects,'contact_pairs':pairs,'material':physics(),'fall_subjects':['ball'],
        'physical_scope':'One fully fixed base, five independent free shells, one freely falling finite-element elastic volume ball.',
        'notes':['Retain MSC physical inputs: 1 m cloths; 0.1 m layer spacing; 15 degree successive rotations; centered 0.15 m radius ball at Y=1.75 m; zero initial velocities.',
            'The only intended MSC protocol revision is cloth discretization for the engineering gallery; this is not a paper replication.'],
        'limits':{'solver_seconds':7200,'address_space_bytes':20*1024**3,'output_bytes':3*1024**3}}


def volume_setup(mesh):
    import numpy as np
    points=np.array(mesh['vertices']); cells=np.array(mesh['tets']); p=points[cells]
    matrix=np.stack([p[:,i]-p[:,0] for i in (1,2,3)],axis=2)
    volumes=np.linalg.det(matrix)/6
    if np.any(volumes<=0): raise ValueError('nonpositive rest tetrahedron')
    return cells,np.linalg.inv(matrix),volumes


def volume_frame(points,velocity,masses,force,material_rows,setup,config):
    import numpy as np
    cells,inverse,volumes=setup; p=points[cells]
    ds=np.stack([p[:,i]-p[:,0] for i in (1,2,3)],axis=2); deformation=np.matmul(ds,inverse)
    determinants=np.linalg.det(deformation); stretches=np.linalg.svd(deformation,compute_uv=False)
    mat=config['sphere_material']; lam=mat['youngs_modulus']*mat['poisson_ratio']/((1+mat['poisson_ratio'])*(1-2*mat['poisson_ratio']))
    mu=mat['youngs_modulus']/(2*(1+mat['poisson_ratio']))
    valid={'native_volume_positive':bool(np.all(determinants>0)),
        'native_volume_material':len(material_rows)==len(cells) and all(math.isclose(r[2],lam,rel_tol=1e-10) and math.isclose(r[3],mu,rel_tol=1e-10) for r in material_rows),
        'native_volume_mass_gravity':bool(np.all(masses>0) and
            np.allclose(force/masses[:,None],config['gravity'],rtol=0,atol=1e-9) and
            math.isclose(float(masses.sum()),float(volumes.sum())*mat['density'],rel_tol=1e-8))}
    metrics={'minimum_relative_tet_volume':float(determinants.min()),'maximum_relative_tet_volume':float(determinants.max()),
        'maximum_principal_stretch':float(stretches.max()),'minimum_principal_stretch':float(stretches.min()),
        'mass_kg':float(masses.sum()),'bbox_center_y_m':float((points[:,1].min()+points[:,1].max())/2),
        'kinetic_energy_j':float(.5*np.sum(masses*np.sum(velocity**2,axis=1)))}
    return valid,metrics
