"""Validate passive storage copies and native log evidence independently.

No solver import, geometry creation, or target parameter choice occurs here.
Caller-boundary storage is explicitly NOT a consumed C++ input witness.
"""
import math

from .contracts import strict_io

FORMAT = 'cipc-passive-storage-v1'
ORIGIN = 'native_storage_at_caller_boundary_not_consumed_input_trace'
FIELDS = {'schema_version','origin','positions','nodes','triangles','tetrahedra',
    'constraints','constraint_motions','shell_rest','volume_rest','shell_material','volume_material',
    'hinge_stiffness','mass_matrix','mass_shape','body_force','component_ranges','mu_components',
    'edges','stitches','stitch_ratio','driver_fields'}


def _number(x):
    if type(x) not in (int,float) or not math.isfinite(x):
        raise ValueError('finite native number required')
    return x


def _vector(row,width):
    if not isinstance(row,list) or len(row)!=width:
        raise ValueError('native vector width differs')
    for v in row:_number(v)
    return row


def _rows(rows,width):
    if not isinstance(rows,list):raise ValueError('native array required')
    for i,row in enumerate(rows):
        if not isinstance(row,list) or len(row)!=width or type(row[0]) is not int or row[0]!=i:
            raise ValueError('complete contiguous native row identity required')
    return rows


def _indices(row,width,n):
    _vector(row,width)
    if len(set(row))!=width or any(type(i) is not int or not 0<=i<n for i in row):
        raise ValueError('native topology has duplicate/out-of-range vertices')


def normalize(value):
    strict_io.validate_data(value)
    strict_io.exact_fields(value,FIELDS)
    if value['schema_version']!=FORMAT or value['origin']!=ORIGIN:
        raise ValueError('passive storage must retain its actual provenance')
    positions=_rows(value['positions'],2);nodes=_rows(value['nodes'],4);n=len(positions)
    if not n or len(nodes)!=n:raise ValueError('complete initialized nodes required')
    for row in positions:_vector(row[1],3)
    for row in nodes:
        _vector(row[1],3);_vector(row[2],3)
        if _number(row[3])<=0:raise ValueError('positive initialized nodal mass required')
    for key,width in (('triangles',3),('tetrahedra',4)):
        for row in _rows(value[key],2):_indices(row[1],width,n)
    for prefix,width in (('shell',4),('volume',9)):
        count=len(value['triangles' if prefix=='shell' else 'tetrahedra'])
        basis=_rows(value[prefix+'_rest'],2);material=_rows(value[prefix+'_material'],4)
        if len(basis)!=count or len(material)!=count:raise ValueError('rest/material coverage differs')
        for row in basis:_vector(row[1],width)
        for row in material:
            if _number(row[1])<=0 or _number(row[3])<=0:raise ValueError('invalid native material volume/shear modulus')
            _number(row[2])
    constraints=[];seen=set()
    for row in _rows(value['constraints'],2):
        c=_vector(row[1],4);v=c[0]
        if int(v)!=v or not 0<=v<n or v in seen:raise ValueError('constraint identity invalid/duplicated')
        seen.add(v);constraints.append(dict(vertex=int(v),target=c[1:],dofs=[0,1,2]))
    _number(value['hinge_stiffness'])
    if value['mass_shape']!=[3*n,3*n] or len(value['body_force'])!=3*n:
        raise ValueError('mass/force dimensions differ')
    entries=set()
    for row in value['mass_matrix']:
        _vector(row,3);i,j,_=row
        if type(i) is not int or type(j) is not int or not (0<=i<3*n and 0<=j<3*n) or (i,j) in entries:
            raise ValueError('invalid or duplicate sparse mass entry')
        entries.add((i,j))
    for f in value['body_force']:_number(f)
    for key,width in (('edges',4),('stitches',3)):
        for row in value[key]:
            _vector(row,width)
            # Boundary hinge sentinels can be -1; stitches may not use them.
            if any(type(i) is not int or i<(-1 if key=='edges' else 0) or i>=n for i in row):
                raise ValueError('invalid native edge/seam index')
    if len(value['stitches'])!=len(value['stitch_ratio']):raise ValueError('seam ratio count differs')
    for r in value['stitch_ratio']:_number(r)
    driver=value['driver_fields']
    for key in ('t','dt','PNTol','PNIterCount'):_number(driver[key])
    if driver['t']<0 or driver['dt']<=0 or type(driver['PNIterCount']) is not int or driver['PNIterCount']<0:
        raise ValueError('invalid driver clock/iteration field')
    if type(driver['withCollision']) is not bool:raise ValueError('explicit driver collision boolean required')
    return dict(positions=[r[1] for r in positions],velocities=[r[2] for r in nodes],
        masses=[r[3] for r in nodes],triangles=[r[1] for r in value['triangles']],
        tetrahedra=[r[1] for r in value['tetrahedra']],constraints=constraints,
        driver_time_s=driver['t'],driver_iterations=driver['PNIterCount'],
        observation_origin=ORIGIN,consumed_input_witness=False,
        native_completion_count=None,native_contact_pairs=None)


def native_counters(text,collision,expected_steps=None):
    """Parse the upstream IE completion log; never manufacture pair identities.

    Upstream writes PNIter and optional constraintSet.size after its solve loop,
    before velocity update. A completed snapshot/returned call is still needed.
    """
    if type(collision) is not bool:raise ValueError('explicit collision mode required')
    rows=[]
    for line in text.splitlines():
        fields=line.split()
        if len(fields)!=(2 if collision else 1):raise ValueError('native counter columns differ')
        if any(not f.isdigit() for f in fields):raise ValueError('nonnegative native counters required')
        values=list(map(int,fields))
        if values[0]<=0:raise ValueError('native solve reported no iteration')
        rows.append(dict(iterations=values[0],contact_stencil_count=values[1] if collision else None))
    if expected_steps is not None and len(rows)!=expected_steps:
        raise ValueError('native counter coverage differs from completed states')
    return dict(origin='upstream_counter_txt',completed_solve_loops=len(rows),
        iterations=sum(r['iterations'] for r in rows),steps=rows,
        native_contact_pairs=None,consumed_input_witness=False)
