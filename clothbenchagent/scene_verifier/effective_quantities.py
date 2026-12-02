"""Required effective quantities are an explicit evidence obligation."""
from ..contracts.scene_package import number
from ..contracts.strict_io import exact_fields
from .predicates import EvidenceUnavailable, _samples, _window_samples
from .vector_parameters import QUANTITIES, vector


SCALARS={'time.step':'s','material.density':'kg/m3','material.thickness':'m','material.youngs_modulus':'Pa',
    'material.poisson_ratio':'1','material.bending_multiplier':'1','material.strain_limit':'1','collision.enabled':'1',
    'collision.friction':'1','native.ipc_thickness':'m','native.ipc_offset':'m'}


def required_kinds(p):
    return {'effective_vector' if q in QUANTITIES else 'effective_parameter' for q in p['quantities']}


def validate_parameters(p):
    exact_fields(p,{'quantities'})
    q=p['quantities']
    if not isinstance(q,list) or not q or any(not isinstance(v,str) for v in q) or len(q)!=len(set(q)) or not set(q).issubset(set(SCALARS)|set(QUANTITIES)):
        raise ValueError('distinct registered effective quantities required')


def evaluate(p,groups,observations,phase):
    used=[];result=[]
    for oid in [oid for group in groups for oid in group]:
        for quantity in p['quantities']:
            kind='effective_vector' if quantity in QUANTITIES else 'effective_parameter'
            if quantity=='motion.initial_velocity':
                rows=_window_samples(observations,kind,[oid],dict(phase,end=phase['start']),quantity)
                if len(rows)!=1 or rows[0].get('state_epoch')!='initial':
                    raise EvidenceUnavailable('effective initial velocity missing at phase initial state')
            else:rows=_samples(observations,kind,[oid],phase,quantity)
            for r in rows:
                unit=(QUANTITIES if quantity in QUANTITIES else SCALARS)[quantity]
                if r.get('basis')!='runtime_effective' or r['unit']!=unit:
                    raise EvidenceUnavailable('effective quantity lacks authority/canonical units: '+quantity)
                if kind=='effective_vector':
                    v=r['value'];exact_fields(v,{'minimum','maximum','sample_count','complete'})
                    lo,hi=vector(v['minimum']),vector(v['maximum'])
                    if r.get('coordinate_space')!='world' or v['complete'] is not True or type(v['sample_count']) is not int or v['sample_count']<1:
                        raise EvidenceUnavailable('complete native vector fields required')
                    if any(a>b for a,b in zip(lo,hi)):raise ValueError('inverted vector inventory')
                else:
                    from ..contracts.scalar_samples import scalar_bounds
                    scalar_bounds(r['value'])
            used+=rows;result.append(dict(object_id=oid,quantity=quantity,samples=len(rows)))
    if not result:raise EvidenceUnavailable('actual effective-quantity objects missing')
    return 'PASS',result,used
