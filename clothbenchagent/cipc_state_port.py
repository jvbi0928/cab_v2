"""Source-bound fresh-process shell state and native material evidence.

Not an arbitrary restart/checkpoint interface. Only the original OIPC hinge,
pure triangle, gravity-only, fixed/free support driver is covered.
"""
import json
import math
from pathlib import Path
from .contracts.scene_package import digest, file_digest, number
from .contracts.strict_io import exact_fields, load
from .cipc_effective_port import SOURCES

PORT_ID='cipc-ie-fresh-shell-state-v1'
BINARY='fd07a36dabfd76b9b5cba3137e24f7e7c4e4d5ac1d87b55556c7d316461e95f0'
LIBRARY_DIGEST='7af8b62628cbc458327593c7b0f070ac45252b8c33c68746afa99efc760c48d7'
OVERLAY={
    'FEM/Shell/CBA_SHELL_STATE.h':'3aa4791e65787555179647e60207a4bcf08ccb9060930630a0b7be9d23f98bd8',
    'FEM/Shell/DISCRETE_SHELL.h':'ec1ee1c5a484384e2be09f7499307843f5fc03961512b048bb1db2c56d1ebb24',
    'FEM/Shell/IMPLICIT_EULER.h':'07606eb5d81b45f4b54dac66cec6a47eaaf08e053c1be6662a4e39bb110c3419'}

def identity():
    return dict(port_id=PORT_ID,binary_sha256=BINARY,source_hashes=dict(SOURCES),
                library_digest=LIBRARY_DIGEST,overlay_hashes=dict(OVERLAY))

def verify(repository,build):
    repository,build=Path(repository),Path(build)
    binaries=list(build.glob('JGSL*.so'))
    if len(binaries)!=1:raise ValueError('unreviewed state-port binary')
    binary=file_digest(binaries[0]);selected=identity()
    from .cipc_solver_policy import OBSERVER_APPROVED, require_runtime
    if OBSERVER_APPROVED and binary==OBSERVER_APPROVED['binary']:
        return require_runtime(repository,build,'full_state')['port_identity']
    if binary!=BINARY:
        from .cipc_fixed_volume_port import identity as fixed_identity
        selected=fixed_identity()
        if binary!=selected['binary_sha256']:raise ValueError('unreviewed state-port binary')
    manifest=load(build/'build_manifest.json');result=load(build/'build_result.json')
    if (result.get('status')!='BUILT' or result.get('sha256')!=binary or
            result.get('sources_unchanged_during_build') is not True or result.get('original_binary_unchanged') is not True):
        raise ValueError('state-port build provenance invalid')
    for name,sha in SOURCES.items():
        if file_digest(repository/name)!=sha:raise ValueError('native driver/source changed: '+name)
    overlay=Path(manifest['include_overlay'])
    inventory={}
    for path,sha in manifest['source_hashes'].items():
        p=Path(path)
        if p.is_symlink() or file_digest(p)!=sha:raise ValueError('compiled state-port source changed: '+path)
        if repository in p.parents:inventory[p.relative_to(repository).as_posix()]=sha
    if digest(inventory)!=LIBRARY_DIGEST:raise ValueError('unreviewed compiled native library inventory')
    expected_overlay=selected['overlay_hashes']
    if {p.relative_to(overlay).as_posix():file_digest(p) for p in overlay.rglob('*.h')}!=expected_overlay:
        raise ValueError('state-port overlay changed')
    if any(manifest['source_hashes'].get(str(overlay/name))!=sha for name,sha in expected_overlay.items()):
        raise ValueError('overlay was not part of the compiled build')
    return selected

INPUT_FIELDS={'schema','positions','nodes','triangles','constraints','rest_metric','material','mass_matrix','mass_shape',
    'force','edge_to_triangle','edges','edge_info','component_ranges','mu_components','parameters','hinge_stiffness'}
PARAM_FIELDS={'offset','bending','fiber','fiber_limit','s','s_hat','kappa_s','h','tolerance','collision','dhat2',
    'kappa','mu','epsv2','friction_iterations','static_solve','terminate'}
MATERIAL_UNITS={'material.density':'kg/m3','material.thickness':'m','material.youngs_modulus':'Pa',
    'material.poisson_ratio':'1','material.bending_multiplier':'1','material.strain_limit':'1',
    'native.ipc_thickness':'m','native.ipc_offset':'m'}

def _indexed(rows,count,width):
    if (not isinstance(rows,list) or len(rows)!=count or any(not isinstance(r,list) or len(r)!=width for r in rows)
            or [r[0] for r in rows]!=list(range(count))):raise ValueError('incomplete native storage inventory')

def _finite(value):
    if isinstance(value,dict):
        for v in value.values():_finite(v)
    elif isinstance(value,(list,tuple)):
        for v in value:_finite(v)
    elif isinstance(value,(int,float)) and not isinstance(value,bool):number(value)

def validate_input(raw):
    exact_fields(raw,INPUT_FIELDS);exact_fields(raw['parameters'],PARAM_FIELDS);_finite(raw)
    if raw['schema']!='cipc-fresh-shell-input-v1':raise ValueError('unknown complete input contract')
    n=len(raw['positions']);e=len(raw['triangles'])
    if not n or not e:raise ValueError('nonempty shell input required')
    for key,c,w in [('positions',n,2),('nodes',n,4),('triangles',e,2),('rest_metric',e,2),('material',e,4),('constraints',len(raw['constraints']),2)]:
        _indexed(raw[key],c,w)
    for key in ('positions',):
        if any(len(r[1])!=3 for r in raw[key]):raise ValueError('3D storage required')
    if any(len(r[1])!=3 or len(r[2])!=3 or r[3]<=0 for r in raw['nodes']):raise ValueError('invalid native node state')
    if len(raw['force'])!=3*n or raw['mass_shape']!=[3*n,3*n]:raise ValueError('native force/mass dimension mismatch')
    matrix={}
    for r,c,v in raw['mass_matrix']:
        if type(r) is not int or type(c) is not int or not 0<=r<3*n or not 0<=c<3*n or (r,c) in matrix:
            raise ValueError('invalid mass matrix inventory')
        matrix[r,c]=number(v)
        if r!=c and v!=0:raise ValueError('state port only audits lumped diagonal mass')
    for i in range(3*n):
        m=raw['nodes'][i//3][3]
        if abs(matrix.get((i,i),0)-m)>abs(m)*1e-12:raise ValueError('native matrix disagrees with nodal mass')
    p=raw['parameters']
    if p['static_solve'] is not False or p['terminate'] is not False:raise ValueError('alternate/terminated native path')
    if len(raw['edges'])!=len(raw['edge_info']):raise ValueError('incomplete native hinge inventory')
    for _,tri in raw['triangles']:
        if len(tri)!=3 or len(set(tri))!=3 or any(type(v) is not int or not 0<=v<n for v in tri):raise ValueError('invalid native triangle')
    for _,g in raw['rest_metric']:
        if len(g)!=4 or g[0]<=0 or g[3]<=0 or g[1]!=g[2] or g[0]*g[3]-g[1]*g[2]<=0:
            raise ValueError('invalid native rest metric')
    return raw

def read_input(backend,sim,snapshot,fixed_volumes=False):
    # These are actual bound native storages and driver call operands, not the
    # requested scene config. The completed-step path reads inside the solver.
    if any(len(getattr(sim,k)) for k in ('segs','rod','rodInfo','rodHinge','rodHingeInfo','stitchInfo','stitchRatio','discrete_particle')):
        raise ValueError('fresh-shell state proof excludes rods/stitches/particles/segments')
    if not fixed_volumes and (snapshot['tetrahedra'] or snapshot['volume_material']):
        raise ValueError('fresh-shell state proof excludes volume state')
    return read_shell_storage(backend,sim)


def read_shell_storage(backend,sim):
    """Read actual shell storage; caller must enforce its own supported domain.

    This does not relax read_input's fresh-shell gate. The separate sewn-shell
    port also needs this storage plus its independent seam/entry witness.
    """
    raw=backend.CBA_Shell_Input(sim.X,sim.nodeAttr,sim.Elem,sim.DBC,sim.elemAttr,sim.elasticity,
        sim.massMatrix,sim.bodyForce,sim.edge2tri,sim.edgeStencil,sim.edgeInfo,sim.thickness,sim.bendingStiffMult,
        sim.fiberStiffMult,sim.inextLimit,sim.s,sim.sHat,sim.kappa_s,sim.dt,sim.PNTol,sim.withCollision,
        sim.dHat2,sim.kappa,sim.mu,sim.epsv2,sim.fricIterAmt,sim.compNodeRange,sim.muComp,sim.staticSolve)
    return json.loads(json.dumps(raw,allow_nan=False))

def validate_binding(raw,snapshot,fixed_volumes=False):
    """Bind integration inputs to the independently exported runtime storage."""
    if (len(raw['nodes'])!=snapshot['node_count'] or len(raw['nodes'])!=snapshot['node_attribute_count']
            or (not fixed_volumes and (snapshot['tetrahedra'] or snapshot['volume_material']))
            or raw['material']!=[list(r) for r in snapshot['shell_material']]
            or [[i]+tri for i,tri in raw['triangles']]!=[list(r) for r in snapshot['triangles']]
            or [[i]+c for i,c in raw['constraints']]!=[list(r) for r in snapshot['constraints']]):
        raise ValueError('integration input and runtime topology/material/constraint inventories disagree')
    if len(snapshot['nodes'])!=len(raw['nodes']):raise ValueError('incomplete runtime nodes')
    for i,node in enumerate(snapshot['nodes']):
        if (node['id']!=i or node['mass']!=raw['nodes'][i][3] or list(node['body_force'])!=raw['force'][3*i:3*i+3]):
            raise ValueError('integration input and runtime mass/force disagree')
        if not snapshot['step']['available'] and (list(node['position'])!=raw['positions'][i][1] or list(node['velocity'])!=raw['nodes'][i][2]):
            raise ValueError('integration input and initial runtime position/velocity disagree')
    if snapshot['step']['available']:
        for a,b in [('h','h'),('collision_enabled','collision'),('mu','mu'),('thickness','offset'),('dhat2','dhat2')]:
            if snapshot['step'][a]!=raw['parameters'][b]:raise ValueError('entry/completion integrator parameters disagree')
    if fixed_volumes:
        validate_fixed_volumes(snapshot)


def validate_fixed_volumes(snapshot):
    """Narrow extension: fully stationary tetrahedral collision bodies only.

    The overlay exports tet topology/material but not the consumed tet rest
    basis. This is NOT a dynamic-volume input certificate. Every tet node must
    be constrained in all position DOFs, at its actual position, with zero
    velocity and stationary DBC motion. Stream checking also freezes topology,
    geometry and material. Missing volume initialization is rejected.
    """
    tets=snapshot['tetrahedra'];materials=snapshot['volume_material']
    if len(materials)!=len(tets):raise ValueError('incomplete fixed-volume material initialization')
    fixed={int(r[1]):r[2:] for r in snapshot['constraints']}
    n=snapshot['node_count']
    shell_nodes={v for row in snapshot['triangles'] for v in row[1:]}
    for i,row in enumerate(tets):
        if len(row)!=5 or row[0]!=i or len(set(row[1:]))!=4 or any(type(v)is not int or not 0<=v<n for v in row[1:]):
            raise ValueError('invalid fixed-volume topology')
        m=materials[i]
        if len(m)!=4 or m[0]!=i or number(m[1])<=0 or number(m[3])<=0 or number(m[2])+2*m[3]<=0:
            raise ValueError('invalid fixed-volume native material')
        for v in row[1:]:
            node=snapshot['nodes'][v]
            if v in shell_nodes or v not in fixed or list(node['position'])!=list(fixed[v]) or any(node['velocity']):
                raise ValueError('PORT_SCOPE_GAP: volume vertices must be exclusively volume and fully stationary')
    if tets and any(any(number(v)!=0 for v in r[2:]) for r in snapshot['constraint_motions']):
        raise ValueError('fixed-volume port excludes moving constraints')

def fresh_digest(snapshot,port):
    trace=snapshot['integration_trace'];raw=validate_input(snapshot['integration_input'])
    if trace['process_integrator_calls']!=0 or trace['input_json'] or snapshot['step']['sequence']!=0 or snapshot['step']['available']:
        raise ValueError('complete initial state requires a fresh native integrator process')
    if any(any(number(v)!=0 for v in motion[2:]) for motion in snapshot['constraint_motions']):
        raise ValueError('fresh initial-state contract only audits stationary support targets')
    # With zero translation/angular speed, omitted rotation center/axis and
    # motion turn times cannot change targets. Other driver updates are rejected.
    return digest(dict(contract='cipc-fresh-fixed-free-shell-v1',port=port,input=raw))

def material_quantities(raw,component):
    """Complete per-element/per-node extrema; never average away heterogeneity."""
    validate_input(raw)
    start,es,end,ee=component['range'];p=raw['parameters']
    selected=range(es,ee);volumes={r[0]:r[1] for r in raw['material']}
    result={k:[] for k in ('material.youngs_modulus','material.poisson_ratio','material.thickness','material.density','material.bending_multiplier')}
    for i in selected:
        _,vol,lam,mu=raw['material'][i];g=raw['rest_metric'][i][1]
        if mu<=0 or lam+2*mu<=0 or vol<=0:raise ValueError('invalid native elastic coefficients')
        nu=lam/(lam+2*mu);young=2*mu*(1+nu);thickness=2*vol/math.sqrt(g[0]*g[3]-g[1]*g[2])
        if not -1<nu<.5:raise ValueError('unsupported native Poisson ratio')
        result['material.youngs_modulus'].append(young);result['material.poisson_ratio'].append(nu)
        result['material.thickness'].append(thickness)
        result['material.bending_multiplier'].append(p['bending']*raw['hinge_stiffness']/(young*thickness**3/(24*(1-nu*nu))))
    lumped={i:0. for i in range(start,end)}
    for i,tri in raw['triangles']:
        if es<=i<ee:
            for v in tri:
                if v not in lumped:raise ValueError('cross-component material assignment')
                lumped[v]+=volumes[i]/3
    for v,volume in lumped.items():
        if volume<=0:raise ValueError('uncovered material node')
        result['material.density'].append(raw['nodes'][v][3]/volume)
    if p['kappa_s'][0]>0:result['material.strain_limit']=[p['s'][0]]
    result['native.ipc_offset']=[p['offset']]
    if p['dhat2']<0:raise ValueError('negative IPC barrier squared thickness')
    result['native.ipc_thickness']=[math.sqrt(p['dhat2'])]
    return {k:dict(minimum=min(v),maximum=max(v),sample_count=len(v),complete=True) for k,v in result.items()}
