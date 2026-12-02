"""Audited geometry-only encoding, units/axes and explicit node reindexing.

No remeshing, welding, nearest-point identity recovery, tetrahedralization or
lossy field stripping is hidden in this interface. Native loading is separate.
"""
import math
from pathlib import Path

from .asset_formats import read_mesh, inspect_mesh, remap_region
from .contracts.scene_package import digest, file_digest, number, convert, immutable_json
from .contracts.strict_io import exact_fields, load

VERSION = 'geometry-conversion-v1'
PROFILES = {'obj-tri-v1','vtk-legacy-ascii-tet4-v1'}


def code_identity():
    return digest({name:file_digest(Path(__file__).with_name(name)) for name in ('asset_conversion.py','asset_formats.py')})


def validate_policy(policy, count):
    exact_fields(policy, {'operation','source_profile','target_profile','representation','source_unit','target_unit',
                         'axis_matrix','translation','old_to_new','material_coordinates','position_tolerance'})
    if policy['operation'] != 'encoding_units_axes_reindex':
        raise ValueError('discretization changes require separate authorization/audit; not a lossless conversion')
    if policy['source_profile'] not in PROFILES or policy['target_profile'] not in PROFILES:
        raise ValueError('unregistered geometry conversion profile; extension alone is insufficient')
    if policy['representation'] not in ('shell','rigid_surface','kinematic_surface','tet'):
        raise ValueError('unregistered conversion representation')
    is_tet = policy['representation']=='tet'
    if (is_tet != (policy['source_profile']=='vtk-legacy-ascii-tet4-v1') or
            is_tet != (policy['target_profile']=='vtk-legacy-ascii-tet4-v1')):
        raise ValueError('conversion cannot change shell/volume representation or invent volume cells')
    matrix = policy['axis_matrix']
    if (not isinstance(matrix,list) or len(matrix)!=3 or any(not isinstance(r,list) or len(r)!=3 for r in matrix) or
            any(type(x) is not int or x not in (-1,0,1) for r in matrix for x in r) or
            any(sum(abs(matrix[i][j]) for j in range(3))!=1 or sum(abs(matrix[j][i]) for j in range(3))!=1 for i in range(3))):
        raise ValueError('explicit signed orthogonal axis permutation required')
    scale=convert(1,policy['source_unit'],policy['target_unit'])
    if policy['source_unit'] not in ('m','cm','mm') or policy['target_unit'] not in ('m','cm','mm') or scale <= 0:
        raise ValueError('explicit supported length units required')
    if len(policy['translation'])!=3:
        raise ValueError('three target-unit translation components required')
    for v in policy['translation']: number(v)
    permutation=policy['old_to_new']
    if (not isinstance(permutation,list) or len(permutation)!=count or any(type(i) is not int for i in permutation) or
            sorted(permutation)!=list(range(count))):
        raise ValueError('exact old-to-new bijection required; duplicate positions do not imply shared IDs')
    if policy['material_coordinates'] not in ('none','dimensionless','length') or number(policy['position_tolerance']) < 0:
        raise ValueError('material coordinate semantics and finite nonnegative frozen tolerance required')
    det = sum(matrix[0][i]*(matrix[1][(i+1)%3]*matrix[2][(i+2)%3]-matrix[1][(i+2)%3]*matrix[2][(i+1)%3]) for i in range(3))
    return scale,det


def _source(path, profile):
    mesh=read_mesh(path,profile)
    if profile=='obj-tri-v1':
        # General OBJ reader can ignore preview normals/material names; this
        # stricter converter may not silently drop them and call it lossless.
        for line in Path(path).read_text().splitlines():
            fields=line.split()
            if fields and not fields[0].startswith('#'):
                if fields[0] not in ('v','vt','f') or fields[0]=='f' and any(len(v.split('/'))>2 for v in fields[1:]):
                    raise ValueError('OBJ contains extra fields outside geometry/material-coordinate conversion scope')
    return mesh


def transformed_mesh(mesh, policy):
    scale,det=validate_policy(policy,len(mesh['vertices']))
    result={key:[] for key in ('vertices','faces','tets','texcoords','face_uv')}
    result['vertices']=[None]*len(mesh['vertices'])
    permutation=policy['old_to_new']
    for i,v in enumerate(mesh['vertices']):
        result['vertices'][permutation[i]]=[scale*sum(a*b for a,b in zip(r,v))+shift
            for r,shift in zip(policy['axis_matrix'],policy['translation'])]
    for key in ('faces','tets'):
        for cell in mesh[key]:
            mapped=[permutation[i] for i in cell]
            if det < 0: mapped[0],mapped[1]=mapped[1],mapped[0]
            result[key].append(mapped)
    if mesh['texcoords'] and policy['material_coordinates']=='none':
        raise ValueError('cannot discard actual material coordinates')
    uv_scale=scale if policy['material_coordinates']=='length' else 1
    result['texcoords']=[[x*uv_scale for x in uv] for uv in mesh['texcoords']]
    for face in mesh['face_uv']:
        face=list(face)
        if det < 0 and face: face[0],face[1]=face[1],face[0]
        result['face_uv'].append(face)
    return result


def transform_world_vector(vector, policy, quantity):
    """Seconds unchanged. Caller must apply to actual gravity/velocity inputs."""
    if quantity not in ('velocity','acceleration') or len(vector)!=3:
        raise ValueError('registered three-component velocity or acceleration required')
    scale,_=validate_policy(policy,len(policy['old_to_new']))
    return [scale*sum(a*number(b) for a,b in zip(row,vector)) for row in policy['axis_matrix']]


def audit_conversion(source, target, policy):
    original=_source(source,policy['source_profile'])
    actual=_source(target,policy['target_profile'])
    old_info=inspect_mesh(original,policy['representation'])
    new_info=inspect_mesh(actual,policy['representation'])
    # Deliberately do NOT call the producer's transformed_mesh implementation:
    # an indexing/axis/winding bug there must be detectable by rereading.
    scale,det=validate_policy(policy,len(original['vertices']))
    permutation=policy['old_to_new']
    if len(actual['vertices'])!=len(original['vertices']):
        raise ValueError('converted vertex count changed')
    for old,point in enumerate(original['vertices']):
        loaded_point=actual['vertices'][permutation[old]]
        for axis,row in enumerate(policy['axis_matrix']):
            column=next(i for i,sign in enumerate(row) if sign)
            expected=point[column]*scale*row[column]+policy['translation'][axis]
            if abs(loaded_point[axis]-expected)>policy['position_tolerance']:
                raise ValueError('converted vertex geometry differs from declared units/axes/index mapping')
    inverse={new:old for old,new in enumerate(permutation)}
    for key in ('faces','tets'):
        restored=[]
        for cell in actual[key]:
            mapped=[inverse[i] for i in cell]
            if det < 0:
                mapped=mapped[1::-1]+mapped[2:]
            restored.append(mapped)
        if restored!=original[key]:
            raise ValueError('converted connectivity/winding differs: '+key)
    uv_scale=scale if policy['material_coordinates']=='length' else 1
    if original['texcoords'] and policy['material_coordinates']=='none':
        raise ValueError('cannot discard actual material coordinates')
    if actual['texcoords'] != [[x*uv_scale for x in uv] for uv in original['texcoords']]:
        raise ValueError('converted material coordinates differ')
    restored_uv=[face[1::-1]+face[2:] if det<0 and face else face for face in actual['face_uv']]
    if restored_uv != original['face_uv']:
        raise ValueError('converted face material identity differs')
    if old_info['components']!=new_info['components']:
        raise ValueError('conversion changed component identity')
    return {'status':'PASS','operation':policy['operation'],'topology_changed':False,
        'vertex_bijection_verified':True,'components_preserved':True,
        'source_sha256':file_digest(source),'target_sha256':file_digest(target),
        'scope':'declared geometry/UV transform only; not native loading, constraints, motion or physics acceptance'}


def convert_geometry(source, target, policy, regions=None, vectors=None):
    """Produce a new file and replayable receipt; never overwrite frozen source."""
    source,target=Path(source).absolute(),Path(target).absolute()
    if source==target or target.exists() or any(p.is_symlink() for p in (target,)+tuple(target.parents)):
        raise ValueError('new independent nonredirected conversion target required')
    original=_source(source,policy['source_profile'])
    expected=transformed_mesh(original,policy)
    inspect_mesh(expected,policy['representation'])
    if not target.parent.is_dir(): raise ValueError('owner-created target directory required')
    source_sha=file_digest(source)
    with target.open('x',encoding='utf-8') as stream:
        if policy['target_profile']=='obj-tri-v1':
            for v in expected['vertices']: stream.write('v '+' '.join(format(x,'.17g') for x in v)+'\n')
            for uv in expected['texcoords']: stream.write('vt '+' '.join(format(x,'.17g') for x in uv)+'\n')
            for i,face in enumerate(expected['faces']):
                uv=expected['face_uv'][i]
                stream.write('f '+' '.join(str(v+1)+('/'+str(uv[k]+1) if uv else '') for k,v in enumerate(face))+'\n')
        else:
            stream.write('# vtk DataFile Version 3.0\nCBA explicit geometry conversion\nASCII\nDATASET UNSTRUCTURED_GRID\n')
            stream.write('POINTS {} double\n'.format(len(expected['vertices'])))
            for v in expected['vertices']: stream.write(' '.join(format(x,'.17g') for x in v)+'\n')
            stream.write('CELLS {} {}\n'.format(len(expected['tets']),len(expected['tets'])*5))
            for cell in expected['tets']: stream.write('4 '+' '.join(str(i) for i in cell)+'\n')
            stream.write('CELL_TYPES {}\n'.format(len(expected['tets']))+'10\n'*len(expected['tets']))
    if file_digest(source)!=source_sha: raise ValueError('source changed during conversion')
    audit=audit_conversion(source,target,policy)
    target_sha=file_digest(target)
    mapped={key:remap_region(value,source_sha,target_sha,policy['old_to_new']) for key,value in (regions or {}).items()}
    updated_vectors={key:dict(value,after=transform_world_vector(value['before'],policy,value['quantity']))
                     for key,value in (vectors or {}).items()}
    identity={'source_sha256':source_sha,'policy_digest':digest(policy),'conversion_code_digest':code_identity()}
    receipt={'schema_version':VERSION,'source':{'path':str(source),'sha256':source_sha},
        'target':{'path':str(target),'sha256':target_sha},'policy':policy,'identity':identity,'cache_key':digest(identity),
        'regions_before':regions or {},'regions_after':mapped,'world_vector_updates':updated_vectors,
        'audit':audit,'native_load_status':'UNAVAILABLE',
        'downstream_obligations':['Bind target to a source-verified native loader, then verify loaded geometry/indices.',
                                 'Apply vector changes to effective native parameters; this receipt does not modify a solver.',
                                 'Prescribed motion sidecars require their own explicit time/axis/index conversion.']}
    immutable_json(target.with_name(target.name+'.conversion.json'),receipt)
    return receipt


def verify_receipt(receipt, frozen_policy):
    if not isinstance(receipt,dict): receipt=load(receipt)
    if receipt['schema_version']!=VERSION or receipt['policy']!=frozen_policy:
        raise ValueError('conversion receipt differs from frozen operation/policy')
    identity={'source_sha256':file_digest(receipt['source']['path']),'policy_digest':digest(frozen_policy),
              'conversion_code_digest':code_identity()}
    if (identity!=receipt['identity'] or digest(identity)!=receipt['cache_key'] or
            identity['source_sha256']!=receipt['source']['sha256'] or
            file_digest(receipt['target']['path'])!=receipt['target']['sha256']):
        raise ValueError('stale conversion source/target/tool/policy cache')
    audit=audit_conversion(receipt['source']['path'],receipt['target']['path'],frozen_policy)
    expected={key:remap_region(value,receipt['source']['sha256'],receipt['target']['sha256'],frozen_policy['old_to_new'])
              for key,value in receipt['regions_before'].items()}
    if receipt['regions_after']!=expected:
        raise ValueError('converted region reused stale or incorrect vertex identities')
    for value in receipt['world_vector_updates'].values():
        if value['after']!=transform_world_vector(value['before'],frozen_policy,value['quantity']):
            raise ValueError('world vector did not follow the declared axis/unit transform')
    return audit


def validate_session_conversions(plan, files, instance):
    """Optional owner-frozen receipts are rechecked before every run/permit use."""
    results=[]
    for binding in plan.get('asset_conversions',[]):
        exact_fields(binding,{'receipt_file_id','source_file_id','target_file_id','policy','loaded_check_ids'})
        entries=[files[key] for key in (binding['receipt_file_id'],binding['source_file_id'],binding['target_file_id'])]
        if [entry['category'] for entry in entries]!=['conversion_receipt','asset','asset']:
            raise ValueError('conversion receipt and both distinct asset inputs must be inventoried')
        receipt=load(entries[0]['path'])
        if (Path(receipt['source']['path']).resolve()!=Path(entries[1]['path']).resolve() or
                Path(receipt['target']['path']).resolve()!=Path(entries[2]['path']).resolve()):
            raise ValueError('conversion input inventory differs from receipt')
        checks={check['check_id']:check for check in instance['checks']}
        selected=[checks.get(key) for key in binding['loaded_check_ids']]
        if (not selected or any(not check or not check['mandatory'] or check['stage']!='loaded' for check in selected) or
                not any(check['predicate_id']=='geometry.reference_shape' for check in selected)):
            raise ValueError('conversion needs explicit mandatory loaded reference geometry checks; file reread is insufficient')
        report=verify_receipt(receipt,binding['policy'])
        results.append(dict(report,loaded_check_ids=binding['loaded_check_ids'],native_load_status='PENDING_CHECKER'))
    return results
