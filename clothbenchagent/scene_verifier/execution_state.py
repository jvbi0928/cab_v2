"""Stage obligations use observed clocks and complete state, never config flags.

A restart digest is admissible only with an adapter's complete-integration-state
contract. A digest of rendered positions or a partial snapshot is not enough.
"""
from ..contracts.scene_package import number
from ..contracts.strict_io import exact_fields
from .predicates import EvidenceUnavailable, _require_coverage


POLICIES={'advance_physics','export_every_step','restart_from_initial','complete_sampling'}


def validate_parameters(p):
    exact_fields(p,set(),POLICIES|{'dt'})
    if not set(p).intersection(POLICIES):raise ValueError('at least one sourced stage obligation required')
    if any(type(p[k]) is not bool for k in POLICIES.intersection(p)):raise ValueError('stage flags must be Boolean')
    if any(p.get(k) is False for k in POLICIES-{'advance_physics'}):
        raise ValueError('negative sampling/restart policies are not a registered verification obligation')
    if 'dt' in p and number(p['dt'])<=0:raise ValueError('positive sourced timestep required')


def _rows(observations,oid,stage):
    rows=sorted((r for r in observations if r['kind']=='execution_state' and r['subjects']==[oid]
        and r.get('source_stage')==stage),key=lambda r:r['time'])
    if not rows:raise EvidenceUnavailable('native execution-state stream absent for '+stage)
    times=[r['time'] for r in rows]
    if len(times)!=len(set(times)):raise ValueError('ambiguous duplicate execution clocks')
    for row in rows:
        if row['unit']!='1' or row.get('basis')!='native_completed_step_clock':
            raise EvidenceUnavailable('native completed-step authority required')
        v=row['value'];exact_fields(v,{'sequence','step_dt'},{'initial_state_digest','state_scope'})
        if type(v['sequence']) is not int or v['sequence']<0 or number(v['step_dt'])<0:
            raise ValueError('invalid completed-step state')
        if (v['sequence']==0)!=(v['step_dt']==0):raise ValueError('step zero and nonzero integrator clocks disagree')
    return rows


def evaluate(check,groups,observations,phase):
    p=check['parameters'];used=[];results=[]
    for oid in [oid for group in groups for oid in group]:
        rows=_rows(observations,oid,check['stage']);used+=rows
        first,last=rows[0],rows[-1];tol=phase['time_tolerance'];failures=[]
        if 'advance_physics' in p:
            advanced=any(r['value']['sequence']>0 for r in rows)
            if advanced!=p['advance_physics']:failures.append('advance_physics')
            if p['advance_physics'] is False and phase['start']==phase['end']:
                if (len(rows)!=1 or first['value']['sequence']!=0 or
                        abs(first['time']-phase['start'])>tol):
                    failures.append('point_window_singleton')
        if p.get('complete_sampling') or p.get('export_every_step'):
            _require_coverage(rows,phase)
            if first['time']<phase['start']-tol or last['time']>phase['end']+tol:
                failures.append('outside_declared_window')
        if p.get('export_every_step'):
            if first['value']['sequence']!=0 or abs(first['time'])>tol:failures.append('initial_export_missing')
            for a,b in zip(rows,rows[1:]):
                if b['value']['sequence']!=a['value']['sequence']+1:failures.append('step_export_missing')
                if abs(b['time']-a['time']-b['value']['step_dt'])>tol:failures.append('step_clock_mismatch')
        if 'dt' in p and any(abs(r['value']['step_dt']-p['dt'])>tol for r in rows if r['value']['sequence']>0):
            failures.append('integrator_dt')
        if p.get('restart_from_initial'):
            reference=_rows(observations,oid,'loaded')[0];used.append(reference)
            for row in (reference,first):
                v=row['value'];sha=v.get('initial_state_digest')
                if (v.get('state_scope')!='complete_integration_state_v1' or not isinstance(sha,str)
                        or len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha)):
                    raise EvidenceUnavailable('restart requires complete integration state; partial geometry digest is insufficient')
            if (first['value']['sequence']!=0 or abs(first['time'])>tol or reference['value']['sequence']!=0
                    or abs(reference['time'])>tol or first['value']['initial_state_digest']!=reference['value']['initial_state_digest']):
                failures.append('restart_from_initial')
        results.append(dict(object_id=oid,status='FAIL' if failures else 'PASS',violations=sorted(set(failures))))
    if not results:raise EvidenceUnavailable('actual stage objects missing')
    return ('FAIL' if any(r['status']=='FAIL' for r in results) else 'PASS'),results,used
