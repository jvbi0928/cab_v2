"""Synthetic policy checks, not evidence of a native self-contact experiment."""
import pytest

from clothbenchagent.scene_verifier.predicates import evaluate_predicate, EvidenceUnavailable, validate_check
from clothbenchagent.native_cipc import snapshot_rows
from tests.test_native_observations import native_fixture, with_step


def fixture(scope='self',enabled=True):
    check={'check_id':'collision','predicate_id':'physics.collision_policy','predicate_version':'1.0',
        'subjects':['cloth'],'parameters':{'enabled':enabled,'required_scope':scope}}
    rows=[dict(kind='effective_parameter',subjects=['cloth:0'],metric='collision.self_enabled',
        time=t,value=1,unit='1',basis='runtime_effective') for t in (0,.1,.2)]
    phase={'start':0,'end':.2,'time_tolerance':1e-12,'max_sample_gap':.1}
    return check,rows,phase


def evaluate(check,rows,phase):
    return evaluate_predicate(check,rows,{'cloth':{'object_ids':['cloth:0']}},{},phase)


def test_self_collision_enable_does_not_require_contact_events_or_disable_external():
    check,rows,phase=fixture()
    rows += [dict(r,metric='collision.external_enabled',value=1) for r in rows]
    status,observed,used=evaluate(check,rows,phase)
    assert status=='PASS' and len(used)==3
    assert not any(r['kind']=='contact' for r in used)


def test_disabled_self_policy_does_not_disable_other_scopes():
    check,rows,phase=fixture(enabled=False)
    rows=[dict(r,value=0) for r in rows]+[dict(r,metric='collision.external_enabled') for r in rows]
    assert evaluate(check,rows,phase)[0]=='PASS'


def test_both_scopes_require_independent_evidence():
    check,rows,phase=fixture('self_and_external')
    with pytest.raises(EvidenceUnavailable):evaluate(check,rows,phase)
    rows += [dict(r,metric='collision.external_enabled') for r in rows]
    assert evaluate(check,rows,phase)[0]=='PASS'
    rows[-1]['value']=0
    assert evaluate(check,rows,phase)[0]=='FAIL'


@pytest.mark.parametrize('case',['global','requested','contact','missing_middle','missing_end','wrong_object','uncertainty'])
def test_incomplete_or_wrong_authority_never_proves_self_collision(case):
    check,rows,phase=fixture()
    if case=='global':rows=[dict(r,metric='collision_enabled') for r in rows]
    if case=='requested':rows=[dict(r,basis='configuration') for r in rows]
    if case=='contact':rows=[dict(r,kind='contact',value=99) for r in rows]
    if case=='missing_middle':rows.pop(1)
    if case=='missing_end':rows.pop()
    if case=='wrong_object':rows=[dict(r,subjects=['another:0']) for r in rows]
    if case=='uncertainty':rows[0].update(error_bound=.1,error_source_ref='synthetic-uncertainty')
    with pytest.raises(EvidenceUnavailable):evaluate(check,rows,phase)


def test_one_disabled_native_sample_is_failure():
    check,rows,phase=fixture();rows[1]['value']=0
    assert evaluate(check,rows,phase)[0]=='FAIL'


@pytest.mark.parametrize('value',[.5,2,-1,True,'1',float('nan')])
def test_malformed_native_flags_are_not_coerced_to_true(value):
    check,rows,phase=fixture();rows[1]['value']=value
    with pytest.raises(ValueError):evaluate(check,rows,phase)


@pytest.mark.parametrize('key,value',[('enabled',1),('enabled','true'),('required_scope','all'),
    ('required_scope',[]),('extra','ignored')])
def test_policy_requires_exact_explicit_contract(key,value):
    check,_,_=fixture();check['parameters'][key]=value
    with pytest.raises(ValueError):validate_check(check)


@pytest.mark.parametrize('completed',[False,True])
def test_legacy_cipc_global_flag_does_not_gain_scope_evidence(completed):
    raw,components,settings=native_fixture()
    if completed:with_step(raw)
    rows=snapshot_rows(raw,components,.1 if completed else 0,settings,'centroid')
    # Actual exporter behavior: both old Python and integrator flags may exist,
    # neither is silently renamed to a per-scope observation by this predicate.
    assert any(r.get('metric')=='collision_enabled' and r['value']==1 for r in rows)
    check,_,phase=fixture();phase.update(start=.1 if completed else 0,end=.1 if completed else 0)
    with pytest.raises(EvidenceUnavailable):
        evaluate_predicate(check,rows,{'cloth':{'object_ids':['shell:1']}},{},phase)


def test_collision_checker_is_bound_into_the_acceptance_code_identity(monkeypatch):
    from clothbenchagent.scene_verifier import versioning
    monkeypatch.setattr(versioning,'file_digest',lambda p:'a'*64)
    before=versioning.checker_code_digest()
    monkeypatch.setattr(versioning,'file_digest',lambda p:'b'*64 if p.name=='collision_policy.py' else 'a'*64)
    assert versioning.checker_code_digest()!=before
