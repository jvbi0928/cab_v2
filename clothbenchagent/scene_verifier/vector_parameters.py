"""Whole-vector, per-component extrema checks without averaging away errors.

Initial velocity describes an initial condition, not a constraint on every
later velocity. Gravity is a distinct effective quantity, not measured motion
acceleration or an arbitrary sum of applied forces.
"""
from ..contracts.scene_package import convert, number
from ..contracts.strict_io import exact_fields
from .predicates import EvidenceUnavailable, PredicateUnsupported, _error, _range, _samples, _window_samples


QUANTITIES={'physics.gravity':'m/s2','motion.initial_velocity':'m/s'}


def vector(value):
    if not isinstance(value,list) or len(value)!=3:raise ValueError('all three vector components required')
    return [number(v) for v in value]


def validate_parameters(p):
    exact_fields(p,{'parameter','expected','tolerance','unit','frame'})
    if p['parameter'] not in QUANTITIES:raise PredicateUnsupported('vector quantity not registered')
    vector(p['expected'])
    if number(p['tolerance'])<0:raise ValueError('nonnegative explicit vector tolerance required')
    convert(1,p['unit'],QUANTITIES[p['parameter']])
    if p['frame']!='world':raise PredicateUnsupported('effective vector observer requires explicit world frame')


def evaluate(p,groups,observations,phase):
    used=[];results=[];statuses=[]
    for oid in [oid for group in groups for oid in group]:
        if p['parameter']=='motion.initial_velocity':
            rows=_window_samples(observations,'effective_vector',[oid],dict(phase,end=phase['start']),p['parameter'])
            if len(rows)!=1:raise EvidenceUnavailable('one actual phase-initial velocity sample required')
            if rows[0].get('state_epoch')!='initial':raise EvidenceUnavailable('velocity sample is not a verified initial state')
        else:
            rows=_samples(observations,'effective_vector',[oid],phase,p['parameter'])
        used.extend(rows)
        for row in rows:
            if row.get('basis')!='runtime_effective' or row.get('coordinate_space')!=p['frame']:
                raise EvidenceUnavailable('vector lacks effective-state authority or matching world frame')
            value=row['value'];exact_fields(value,{'minimum','maximum','sample_count','complete'})
            if value['complete'] is not True or type(value['sample_count']) is not int or value['sample_count']<1:
                raise EvidenceUnavailable('complete positive native vector inventory required')
            lower=[convert(v,row['unit'],p['unit']) for v in vector(value['minimum'])]
            upper=[convert(v,row['unit'],p['unit']) for v in vector(value['maximum'])]
            if any(lo>hi for lo,hi in zip(lower,upper)):raise ValueError('inverted native vector extrema')
            uncertainty=_error(row,p['unit'])
            axis_status=[]
            for k in range(3):
                lo,hi=p['expected'][k]-p['tolerance'],p['expected'][k]+p['tolerance']
                axis_status.extend(_range(v,lo,hi,uncertainty) for v in (lower[k],upper[k]))
            status='FAIL' if 'FAIL' in axis_status else 'UNAVAILABLE' if 'UNAVAILABLE' in axis_status else 'PASS'
            statuses.append(status)
            results.append(dict(object_id=oid,time=row['time'],minimum=lower,maximum=upper,status=status))
    if not results:raise EvidenceUnavailable('no actual vector objects')
    return ('FAIL' if 'FAIL' in statuses else 'UNAVAILABLE' if 'UNAVAILABLE' in statuses else 'PASS'),results,used
