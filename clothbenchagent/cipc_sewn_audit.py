"""Independent retained-data checks; no solver driver or parameter defaults.

Positive boundary results never certify physical garment quality.
"""
from pathlib import Path

from .contracts import strict_io
from .contracts.scene_package import file_digest
from .cipc_sewn_observation import FORMAT, StreamInspector
from .cipc_mixed_observation import equal


def configured_parameters(task):
    """Read explicit adapter choices for probe audits, never choose them."""
    c=task['configuration']
    from .sewn_control_contract import VERSIONS,feedback,validate_feedback
    if c['configuration_version'] not in VERSIONS:
        raise ValueError('uncovered sewn configuration semantics')
    if feedback(c):validate_feedback(c)
    m=c['shell_material'];n=c['contact']
    material=dict(density=m['mass_density_kg_per_m3'],youngs_modulus=m['young_modulus_pa'],
        poisson_ratio=m['poisson_ratio'],thickness=m['thickness_m'],
        bending_multiplier=m['bending_stiffness_multiplier'],strain_limit=m['strain_limiting']['limit'][0])
    native=dict(mu=n['friction_coefficient'],offset=n['surface_offset_m'],
        dhat2=n['barrier_activation_distance_m']**2,kappa_s=m['strain_limiting']['stiffness_pa'])
    return material,native


def assets(task,root):
    from .artifact_geometry import read
    meshes={}
    for aid,item in task['assets'].items():
        if not item['path'].startswith('/inputs/'):raise ValueError('frozen input path required')
        path=strict_io.confined(Path(root),item['path'][8:])
        if file_digest(path)!=item['sha256']:raise ValueError('frozen sewn input changed')
        meshes[aid]=read(path,item['format'])
    return meshes


def exported_state(row,root,state):
    from .artifact_geometry import read
    equal('reported/native time',row['reported_time'],state['time'])
    if set(row['objects'])!={p['object_id'] for p in state['components']}:
        raise ValueError('exported object identities differ')
    for part in state['components']:
        item=row['objects'][part['object_id']]
        path=strict_io.confined(Path(root),item['retained_path'])
        if file_digest(path)!=item['sha256']:raise ValueError('sewn export changed')
        if item['format']!='obj-tri-v1':raise ValueError('surface export required')
        mesh=read(path,item['format']);a,es,b,ee=part['range']
        equal('export/passive coordinates',mesh['vertices'],state['positions'][a:b])
        if mesh['faces']!=[[i-a for i in f] for f in state['triangles'][es:ee]]:
            raise ValueError('export/passive topology differs')


def envelope(row,root,name):
    item=row['observations'][name]
    path=strict_io.confined(Path(root),item['retained_path'])
    if item['format']!=FORMAT or file_digest(path)!=item['sha256']:
        raise ValueError('sewn passive evidence changed')
    return strict_io.load(path,max_bytes=256*1024**2)


def inspect_probe(probe):
    task=probe['task'];c=task['configuration'];meshes=assets(task,probe['input_root'])
    mat,native=configured_parameters(task)
    inspector=StreamInspector(task,{o['id']:meshes[o['asset']] for o in task['objects']},
        mat,native,c['gravity_m_per_s2'],[meshes[a] for a in c['motion']['pose_assets']])
    names=probe['manifest']['execution']['observations']
    if len(names)!=1 or list(names.values())!=[FORMAT]:raise ValueError('wrong sewn observation provider')
    phases=dict(initialization=0,static=0,motion=0)
    for row in probe['rows']:
        raw=envelope(row,probe['snapshot_root'],next(iter(names)))
        state=inspector.consume(raw,row['seq'],row['command'])
        exported_state(row,probe['snapshot_root'],state)
        if row['seq']:phases[state['phase']]+=1
    if not all(phases.values()) or phases['motion']!=len(c['motion']['pose_assets']):
        raise ValueError('probe does not cover initialization, static and all ordered poses')
    return dict(status='CHECKED_CALL_BOUNDARY_SAMPLES',states=inspector.count,phase_steps=phases,
        time_s=inspector.time,native_iterations=state['native_iterations'],
        observed_initialization_controls=inspector.initialization_controls,
        source_permitted_strain_updates=inspector.strain_updates,
        geometry_and_physical_quality_checked=False,scene_accepted=False,physics_certified=False,
        origin='candidate_passive_reader_with_independent_array_checks',
        limitations=['Caller-boundary copies, not an unforgeable integrator-entry witness.',
            'No garment fit, seam closure, collision correctness or solver convergence qualification.'])
