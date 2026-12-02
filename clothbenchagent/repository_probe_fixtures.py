"""Independent, small interface fixtures and solver-neutral observations.

These are onboarding tests, not a coarse B01 simulation, material recommendation
or task acceptance rule. No native API appears in the fixture or checker.
"""
import copy
import math
from pathlib import Path

from .contracts.scene_package import digest, file_digest, immutable_json, number
from .geometric_regions import select_vertices

FAMILIES = ('loaded_geometry', 'constraint_membership', 'effective_material_loads', 'time_advancement')


class CheckMismatch(ValueError):
    def __init__(self,message,details):
        super().__init__(message);self.details=details


def make_suite(root):
    root = Path(root); root.mkdir(parents=True, exist_ok=False)
    result = []
    # Change dimensions, indexing, fixed edge, material, load and time interval.
    # Values belong to explicit interface fixtures, never the target task.
    for i, (nx, nz, size, center, scale, region) in enumerate([
            (5, 4, [.4, .3], [.13, .8, -.21], [1.2, 1., .8], [[0., 0.], [.26, 1.]]),
            (4, 6, [.27, .46], [-.31, 1.1, .17], [.8, 1., 1.1], [[0., .79], [1., 1.]])]):
        folder = root / ('case_' + str(i)); folder.mkdir()
        local = [[size[0]*(x/(nx-1)-.5), 0., size[1]*(z/(nz-1)-.5)]
                 for z in range(nz) for x in range(nx)]
        faces = []
        for z in range(nz-1):
            for x in range(nx-1):
                a = z*nx+x
                faces += [[a, a+nx, a+1], [a+1, a+nx, a+nx+1]]
        if i:
            local.reverse()
            faces = [[len(local)-1-v for v in t] for t in faces]
        asset = folder/'mesh.obj'
        with asset.open('x') as stream:
            for point in local: stream.write('v ' + ' '.join(format(v, '.17g') for v in point) + '\n')
            for triangle in faces: stream.write('f ' + ' '.join(str(v+1) for v in triangle) + '\n')
        world = [[v*scale[k]+center[k] for k, v in enumerate(p)] for p in local]
        selector = dict(frame=dict(center=center, basis_u=[1.,0.,0.], basis_v=[0.,0.,1.],
            size=[size[0]*scale[0], size[1]*scale[2]]),
            regions=[dict(minimum=region[0], maximum=region[1])], tolerance_m=1e-9)
        spec = dict(case_id='case_'+str(i), asset=str(asset), asset_sha256=file_digest(asset),
            translation=center, scale=scale, selector=selector,
            material=dict(density=500.+100*i, youngs_modulus=20000.+10000*i,
                          poisson_ratio=.25+.05*i, thickness=.001+.0002*i),
            gravity=[0., -3.-i, 0.], dt=.005+.002*i, steps=3, collision=False,
            zero_initial_velocity=True, requirements=list(FAMILIES))
        expected = dict(vertices=world, triangles=faces, fixed_ids=select_vertices(world, selector))
        immutable_json(folder/'fixture.json', spec)
        immutable_json(folder/'expected.json', expected)
        result.append(dict(fixture=spec, expected=expected))
    return result


def _close(a, b, atol=1e-9, rtol=1e-8):
    return abs(number(a)-number(b)) <= atol+rtol*abs(number(b))


def _permutation(expected, actual):
    if len(expected) != len(actual): raise ValueError('vertex count differs')
    # Spatial candidates, followed by the SAME component-wise tolerance test.
    # Avoid an O(N**2) all-pairs scan at actual cloth resolutions. Ambiguous
    # coordinates are still rejected; nearest-neighbor guessing is forbidden.
    import itertools
    if any(len(p)!=3 for p in expected+actual): raise ValueError('3D positions required')
    width=max(1e-9+1e-8*abs(number(v)) for p in expected for v in p)
    bins={}
    def key(point):return tuple(int(math.floor(number(v)/width)) for v in point)
    for j,p in enumerate(expected):bins.setdefault(key(p),[]).append(j)
    result, seen = {}, set()
    for i, point in enumerate(actual):
        base=key(point)
        candidates=(j for delta in itertools.product((-1,0,1),repeat=3)
                    for j in bins.get(tuple(a+b for a,b in zip(base,delta)),[]))
        hits = [j for j in candidates if all(_close(a,b) for a,b in zip(point,expected[j]))]
        if len(hits)!=1 or hits[0] in seen: raise ValueError('geometry has no unique coordinate correspondence')
        result[i]=hits[0]; seen.add(hits[0])
    return result


def _faces(faces, mapping):
    result = []
    for face in faces:
        if len(face)!=3 or len(set(face))!=3 or any(type(v) is not int or v not in mapping for v in face):
            raise ValueError('invalid triangle inventory')
        mapped = [mapping[v] for v in face]
        result.append(min(tuple(mapped[n:]+mapped[:n]) for n in range(3)))
    return sorted(result)


def evaluate(case, observations, identity):
    """Identity/evidence absence -> UNAVAILABLE; witnessed mismatch -> FAIL.

    No per-scene bounce curve, energy conservation assumption or self-reported
    success is used. A PASS covers these interface fixtures only.
    """
    fixture, expected = case['fixture'], case['expected']
    rows=[]
    def check(name, fn):
        try:
            fn(); rows.append(dict(check=name,status='PASS'))
        except (KeyError, TypeError, IndexError) as exc:
            rows.append(dict(check=name,status='UNAVAILABLE',reason=str(exc)))
        except ValueError as exc:
            row=dict(check=name,status='FAIL',reason=str(exc))
            if isinstance(exc,CheckMismatch):row['details']=exc.details
            rows.append(row)
    def require(ok, message):
        if not ok: raise ValueError(message)
    def evidence():
        require(observations['identity']==identity, 'run/input/program/binary identity mismatch')
        require(len(observations['states'])==fixture['steps']+1,'missing actual state coverage')
        require(observations['observer_origin']=='owner_native_readback', 'self-reported observation rejected')
    check('evidence_identity', evidence)
    if rows[0]['status']!='PASS':
        rows.extend(dict(check=k,status='UNAVAILABLE',reason='evidence identity not established') for k in FAMILIES)
        return dict(status='NOT_VERIFIED',checks=rows,scene_accepted=False)
    states=observations['states']; first=states[0]; mapping={}
    def geometry():
        mapping.update(_permutation(expected['vertices'], first['positions']))
        require(_faces(first['triangles'],mapping)==_faces(expected['triangles'],dict(enumerate(range(len(expected['vertices']))))),
                'topology or orientation differs')
        require(all(all(number(v)==0 for v in row) for row in first['velocities']), 'initial velocity differs')
    check('loaded_geometry',geometry)
    def constraints():
        if len(mapping)!=len(expected['vertices']): raise KeyError('geometry correspondence unavailable')
        for state in states:
            actual=state['constraints']; ids=[row['vertex'] for row in actual]
            require(len(ids)==len(set(ids)), 'duplicate native constraints')
            actual_ref=sorted(mapping[v] for v in ids)
            if actual_ref!=expected['fixed_ids']:
                def bounded(values):
                    return dict(count=len(values),first_ids=values[:64],complete=len(values)<=64,sha256=digest(values))
                raise CheckMismatch('wrong fixed vertex set',dict(
                    expected_reference_ids=bounded(expected['fixed_ids']),actual_native_ids=bounded(sorted(ids)),
                    actual_reference_ids=bounded(actual_ref),missing_reference_ids=bounded(sorted(set(expected['fixed_ids'])-set(actual_ref))),
                    unexpected_reference_ids=bounded(sorted(set(actual_ref)-set(expected['fixed_ids']))),
                    basis='Independent geometry selection and owner native readback; not a prescribed API repair'))
            for row in actual:
                require(row['dofs']==[0,1,2], 'wrong fixed degrees of freedom')
                require(all(_close(a,b) for a,b in zip(row['target'],expected['vertices'][mapping[row['vertex']]])),
                        'stationary target changed')
    check('constraint_membership',constraints)
    def loads():
        require(first['input_consumed_by_first_step'] is True,'loaded state not bound to actual integrator input')
        for state in states:
            require(len(state['masses'])==len(expected['vertices']) and len(state['forces'])==len(state['masses']),
                    'incomplete mass/force inventory')
            require(all(number(m)>0 for m in state['masses']), 'nonpositive native mass')
            for mass, force in zip(state['masses'],state['forces']):
                require(len(force)==3 and all(_close(f,mass*g,1e-11) for f,g in zip(force,fixture['gravity'])),
                        'effective gravity force differs')
            for name,wanted in fixture['material'].items():
                stats=state['material'][name]
                require(stats['complete'] is True and stats['sample_count']>0,'incomplete material evidence')
                require(_close(stats['minimum'],wanted) and _close(stats['maximum'],wanted),'effective material differs: '+name)
            require(state['collision']==fixture['collision'],'contact switch differs from fixture')
    check('effective_material_loads', loads)
    def clock():
        previous=0.
        for i,state in enumerate(states):
            require(state['sequence']==i and state['process_integrator_calls']==i,'wrong native invocation count')
            require(_close(state['time'],previous,1e-12,1e-12),'wrong physical time')
            require(_close(state['native_dt'],fixture['dt'],1e-12,1e-12),'wrong consumed time step')
            require(state['terminated'] is False,'native termination flag')
            if i: require(state['completed'] is True,'native step did not complete')
            require(len(state['positions'])==len(expected['vertices']) and len(state['velocities'])==len(expected['vertices']),
                    'missing dynamic inventory')
            for p in state['positions']+state['velocities']:
                require(len(p)==3,'wrong dynamic vector dimensions')
                for v in p: number(v)
            previous+=fixture['dt']
        # Only these gravity-loaded partial-support fixtures require motion.
        # This is not a generic rule rejecting legitimate static equilibria.
        require(max(abs(a-b) for p,q in zip(first['positions'],states[-1]['positions']) for a,b in zip(p,q))>1e-10,
                'fixture state did not advance')
    check('time_advancement', clock)
    return dict(status='FIXTURE_VERIFIED' if all(r['status']=='PASS' for r in rows) else 'NOT_VERIFIED',
                checks=rows,scene_accepted=False,scope='Small interface fixtures only; not target dynamics acceptance')


def noninterference(on, off):
    """Same code/fixture with capture off during stepping; compare full final state."""
    keys=('positions','velocities','masses','forces','constraints','triangles','material','time','native_dt')
    a,b=on['states'][-1],off['final_state']
    return dict(status='PASS' if all(a[k]==b[k] for k in keys) else 'FAIL',
                compared_fields=list(keys),scope='Exact parity for this same-build small deterministic fixture only')


def negative_controls(case, observations, identity):
    """Reparse copied records with planted defects; NEVER called native trials."""
    results=[]
    for defect in ('stale_identity','missing_state','wrong_geometry','wrong_pin_same_count','wrong_material','wrong_dt'):
        changed=copy.deepcopy(observations)
        if defect=='stale_identity': changed['identity']['run_id']='old_run'
        elif defect=='missing_state': changed['states'].pop()
        elif defect=='wrong_geometry': changed['states'][0]['positions'][0][0]+=.01
        elif defect=='wrong_pin_same_count':
            fixed={r['vertex'] for r in changed['states'][0]['constraints']}
            changed['states'][0]['constraints'][0]['vertex']=next(v for v in range(len(case['expected']['vertices'])) if v not in fixed)
        elif defect=='wrong_material': changed['states'][0]['material']['density']['maximum']*=2
        else: changed['states'][1]['native_dt']*=2
        result=evaluate(case,changed,identity)
        results.append(dict(defect=defect,detected=result['status']!='FIXTURE_VERIFIED',report=result))
    return dict(origin='synthetic_corruption_of_retained_records_not_native_fault_injection',
                status='PASS' if all(r['detected'] for r in results) else 'FAIL',results=results)
