"""Point-stage equivalence requires real runtime consumers, not default facts."""
import copy

import pytest

from clothbenchagent.intent_ir import normalize
from clothbenchagent.intent_compiler_v2 import compilation_gaps, compile_draft, derive
from clothbenchagent.intent_scope import point_phase_proof, initial_anchor_proof
from clothbenchagent.text_owner_review import review_facts
from clothbenchagent.scene_verifier.predicates import EvidenceUnavailable
from tests.test_intent_compiler_v2 import compiler_fixture
from tests.test_intent_ir import fixture
from tests.test_execution_state import fixture as clock_fixture, evaluate


def point_compiler():
    request,raw,_,response,_=compiler_fixture();_,_,row=fixture()
    raw['facts']=[f for f in raw['facts'] if f[1]!='time.max_sample_gap']
    raw['facts'] += [row('time.step',.02,'s',subject='scene'),
                     row('time.advance_physics',False,subject='scene')]
    intent=normalize(request,raw);facts={f['field']:f for f in intent['facts']}
    response['scene_package']['phases']['loaded']['max_sample_gap']=dict(derive='point_window_gap',
        facts=[facts[k]['fact_id'] for k in ('time.start','time.end','time.step','time.advance_physics')])
    check=copy.deepcopy(response['scene_package']['checks'][0])
    check.update(check_id='clock',predicate_id='execution.stage_policy',evidence_requirements=['execution_state'],
        parameters={k:{'fact':facts[f]['fact_id']} for k,f in [('advance_physics','time.advance_physics'),('dt','time.step')]})
    response['scene_package']['checks'].append(check)
    return request,intent,response


def test_point_compiles_without_inventing_a_threshold_fact():
    request,intent,response=point_compiler();before=copy.deepcopy(intent)
    assert not compilation_gaps(intent)
    proposal,review=compile_draft(request,intent,response)
    assert not review['canonical_outlet_issues'] and review['definition_review']['definition_valid']
    assert proposal['scene_package']['phases']['loaded']['max_sample_gap']==.02
    assert intent==before and not any(f['field']=='time.max_sample_gap' for f in intent['facts'])


def test_explicit_positive_point_gap_is_retained_and_requires_all_role_runtime_consumers():
    from clothbenchagent.intent_compiler_v2 import point_sampling_coverage
    request,intent,response=point_compiler()
    gap=copy.deepcopy(next(f for f in intent['facts'] if f['field']=='time.step'))
    gap.update(field='time.max_sample_gap',value=.020000000001,fact_id='explicit_gap')
    intent['facts'].append(gap);before=copy.deepcopy(intent)
    proposal,review=compile_draft(request,intent,response)
    assert not review['canonical_outlet_issues'] and intent==before
    package=proposal['scene_package']; record=package['intent_compilation']
    assert record['point_sampling_coverage'][0]['fact_id']=='explicit_gap'
    resolved=dict(scene_package=package)
    assert point_sampling_coverage(intent,resolved,record['trace'])
    package['roles']['other']=copy.deepcopy(package['roles']['cloth'])
    assert not point_sampling_coverage(intent,resolved,record['trace'])
    package['roles'].pop('other')
    next(c for c in package['checks'] if c['predicate_id']=='execution.stage_policy')['mandatory']=False
    assert not point_sampling_coverage(intent,resolved,record['trace'])


@pytest.mark.parametrize('mutation',['advance','duration','phase','remove_clock','optional'])
def test_singleton_cannot_be_claimed_for_advancing_or_unverified_stages(mutation):
    request,intent,response=point_compiler()
    if mutation=='advance':next(f for f in intent['facts'] if f['field']=='time.advance_physics')['value']=True
    if mutation=='duration':next(f for f in intent['facts'] if f['field']=='time.end')['value']=.1
    if mutation=='phase':next(f for f in intent['facts'] if f['field']=='time.step')['phases']=['formal']
    if mutation=='optional':next(f for f in intent['facts'] if f['field']=='time.advance_physics')['mandatory']=False
    if mutation=='remove_clock':
        response['scene_package']['checks'].pop()
        _,review=compile_draft(request,intent,response)
        assert not review['canonical_outlets_complete']
    else:
        with pytest.raises(ValueError):compile_draft(request,intent,response)


def anchor_case():
    request,intent,_=point_compiler()
    from clothbenchagent.contracts.scene_package import digest
    raw={k:copy.deepcopy(intent[k]) for k in ('context','choices','investigations','gaps')}
    from clothbenchagent.intent_ir import COLUMNS
    raw.update(schema_version='intent-extraction-v2',request_digest=digest(request),
        facts=[[f[k] for k in COLUMNS] for f in intent['facts']])
    _,_,row=fixture()
    raw['facts'] += [row('time.start',0,'s',subject='scene',phases=['formal']),
        row('time.restart_from_initial',True,subject='scene',phases=['formal']),
        row('time.export_every_step',True,subject='scene',phases=['formal'])]
    intent=normalize(request,raw)
    labels=dict(schema_version='independent-text-review-labels-v1',columns=['subject','field','value','unit','frame','phases'],
        physical_roles=['cloth'],global_physical_fields=[],facts=[[copy.deepcopy(f[k]) for k in
            ('subject','field','value','unit','frame','phases')] for f in intent['facts']])
    labels['facts'] += [['scene','time.max_sample_gap',.020000000001,'s','none',['loaded']],
        ['scene','time.export_every_step',True,'1','none',['loaded']],
        ['scene','time.restart_from_initial',True,'1','none',['loaded']]]
    return request,intent,labels


def test_independent_annotations_kept_with_explicit_point_and_anchor_proofs():
    request,intent,labels=anchor_case();before=copy.deepcopy(labels)
    result=review_facts(request,intent,labels)
    assert result['status']=='PASS' and len(result['proved_equivalences'])==3 and labels==before


@pytest.mark.parametrize('mutation',['duration','advance','restart','origin','optional','wrong_unit','false_flag'])
def test_missing_phase_conditions_not_generally_excused(mutation):
    request,intent,labels=anchor_case()
    if mutation=='duration':next(f for f in intent['facts'] if f['field']=='time.end')['value']=.1
    if mutation=='advance':next(f for f in intent['facts'] if f['field']=='time.advance_physics')['value']=True
    if mutation=='restart':next(f for f in intent['facts'] if f['field']=='time.restart_from_initial')['value']=False
    if mutation=='origin':next(f for f in intent['facts'] if f['field']=='time.start')['value']=.1
    if mutation=='optional':next(f for f in intent['facts'] if f['field']=='time.restart_from_initial')['mandatory']=False
    if mutation=='wrong_unit':labels['facts'][-3][3]='m'
    if mutation=='false_flag':labels['facts'][-1][2]=False
    assert review_facts(request,intent,labels)['status']=='FAIL'


@pytest.mark.parametrize('gap',[1e-20,.02,10000])
def test_actual_singleton_has_no_interval_gap(gap):
    check,rows,phase=clock_fixture()
    check.update(stage='loaded',parameters={'advance_physics':False})
    phase.update(end=0,max_sample_gap=gap)
    assert evaluate(check,rows,phase)[0]=='PASS'


@pytest.mark.parametrize('mutation',['late','extra_zero_step','missing','advanced'])
def test_native_point_consumer_rejects_fake_or_absent_singletons(mutation):
    check,rows,phase=clock_fixture();check.update(stage='loaded',parameters={'advance_physics':False});phase.update(end=0)
    if mutation=='late':rows[0]['time']=.01
    if mutation=='extra_zero_step':rows.append(dict(copy.deepcopy(rows[0]),time=.01))
    if mutation=='advanced':rows[0]['value'].update(sequence=1,step_dt=.1)
    if mutation=='missing':
        rows.pop(0)
        with pytest.raises(EvidenceUnavailable):evaluate(check,rows,phase)
    else:assert evaluate(check,rows,phase)[0]=='FAIL'
