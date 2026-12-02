"""Collision capability is not collision occurrence.

Native adapters must establish each quantity from their source-bound runtime
path. This consumer does not translate a configuration flag into self-collision
evidence or infer an enabled policy from a nonzero contact count.
"""
from ..contracts.scene_package import number
from ..contracts.strict_io import exact_fields
from .predicates import EvidenceUnavailable, _error


SCOPES={'self':('self',),'external':('external',),'self_and_external':('self','external')}


def validate_parameters(p):
    exact_fields(p,{'enabled','required_scope'})
    if type(p['enabled']) is not bool or not isinstance(p['required_scope'],str) or p['required_scope'] not in SCOPES:
        raise ValueError('explicit Boolean collision state and registered required scope needed')


def evaluate(p, groups, samples):
    observed=[]
    ids=[oid for group in groups for oid in group]
    if not ids or len(ids)!=len(set(ids)):
        raise EvidenceUnavailable('distinct actual collision-policy object identities required')
    for oid in ids:
        for scope in SCOPES[p['required_scope']]:
            metric='collision.'+scope+'_enabled'
            for row in samples('effective_parameter',[oid],metric):
                if row['unit']!='1' or row.get('basis')!='runtime_effective':
                    raise EvidenceUnavailable('source-bound per-scope runtime collision flag required')
                value=number(row['value'])
                if value not in (0,1):raise ValueError('native collision flag must be exactly zero or one')
                if _error(row,'1')!=0:
                    raise EvidenceUnavailable('an uncertain numeric estimate is not a Boolean collision flag')
                observed.append({'object_id':oid,'scope':scope,'time':row['time'],
                    'enabled':bool(value),'status':'PASS' if bool(value)==p['enabled'] else 'FAIL'})
    return ('FAIL' if any(r['status']=='FAIL' for r in observed) else 'PASS'),observed
