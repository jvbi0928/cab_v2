import copy

import pytest

from clothbenchagent.contracts.scene_package import digest
from clothbenchagent.intent_authoring import source_units
from clothbenchagent.text_owner_review import review_facts


def sample():
    request = {'original_text': 'One cloth with gravity [0,-9.81,0].'}
    labels = dict(schema_version='independent-text-review-labels-v1',
        columns=['subject','field','value','unit','frame','phases'], physical_roles=['cloth'],
        global_physical_fields=['physics.gravity'],
        facts=[['cloth','physics.gravity',[0,-9.81,0],'m/s2','world',['loaded','probe','formal']]],
        set_equivalence_fields=[], allowed_set_supersets={})
    intent = dict(schema_version='canonical-intent-v2', request_digest=digest(request), approval=False, issues=[],
        facts=[dict(subject='cloth', field='physics.gravity', value=[0,-9.81,0], unit='m/s2', frame='world',
            phases=['loaded','probe','formal'], mandatory=True, override_allowed=False,
            source_units=[source_units(request['original_text'])[0]['unit_id']], fact_id='gravity')])
    return request, intent, labels


def test_global_and_split_phase_equivalence():
    r, i, l = sample()
    assert review_facts(r, i, l)['status'] == 'PASS'
    i['facts'][0]['subject'] = 'scene'
    original = i['facts'].pop()
    i['facts'] = [dict(original, phases=[p], fact_id=p) for p in original['phases']]
    assert review_facts(r, i, l)['status'] == 'PASS'


@pytest.mark.parametrize('field,value', [('value',[0,-1,0]),('frame','local'),('unit','m/s'),
    ('phases',['loaded']),('mandatory',False),('override_allowed',True),('source_units',['invented'])])
def test_no_silent_repair(field, value):
    r, i, l = sample()
    i['facts'][0][field] = value
    before = copy.deepcopy(i)
    assert review_facts(r, i, l)['status'] == 'FAIL'
    assert i == before


def test_extra_requirement_and_false_numeric_equivalence_rejected():
    r, i, l = sample()
    i['facts'].append(dict(i['facts'][0], field='witness.minimum', fact_id='added', value=1))
    assert review_facts(r, i, l)['status'] == 'FAIL'
    r, i, l = sample()
    l['facts'][0][2] = [False, -9.81, False]
    assert review_facts(r, i, l)['status'] == 'FAIL'


def test_set_supersets_only_prospectively_allowed():
    r, i, l = sample()
    l['facts'][0][1:5] = ['evidence.runtime_effective',['time.step'],'1',None]
    i['facts'][0].update(field='evidence.runtime_effective', value=['physics.gravity','time.step'], unit='1')
    l['set_equivalence_fields'] = ['evidence.runtime_effective']
    assert review_facts(r, i, l)['status'] == 'FAIL'
    l['allowed_set_supersets'] = {'evidence.runtime_effective':['physics.gravity']}
    assert review_facts(r, i, l)['status'] == 'PASS'
    i['facts'][0]['value'].append('physics.gravity')
    assert review_facts(r, i, l)['status'] == 'FAIL'


def test_prospective_role_asset_binding_never_copies_candidate_geometry():
    from clothbenchagent.text_owner_review import bind_asset_assertions
    labels=dict(physical_roles=['cloth'],asset_assertions=[dict(object_id='cloth',field='vertex_count',value=15,tolerance=0)])
    proposal=dict(recipe=[dict(operation_id='create',parameters=dict(task_role='cloth',object_id='generated_mesh'))],
                  scene_package=dict(roles=dict(cloth=dict(count=1))))
    before=copy.deepcopy(labels)
    assertions,bindings=bind_asset_assertions(labels,proposal)
    assert labels==before and assertions==[dict(object_id='generated_mesh',field='vertex_count',value=15,tolerance=0)]
    assert bindings[0]['role']=='cloth'
    proposal['recipe'].append(copy.deepcopy(proposal['recipe'][0]))
    with pytest.raises(ValueError,match='unambiguous'):bind_asset_assertions(labels,proposal)


@pytest.mark.parametrize('phase',['loaded','probe','formal'])
def test_shared_step_export_proves_redundant_complete_sampling_without_editing_labels(phase):
    r,i,l=sample(); prototype=i['facts'][0]
    export=dict(prototype,subject='scene',field='time.export_every_step',fact_id='export',
                value=True,unit='1',frame='none',phases=[phase])
    complete=dict(export,field='evidence.complete_sampling',fact_id='complete')
    i['facts'] += [export,complete]
    l['facts'].append(['scene','time.export_every_step',True,'1',None,[phase]])
    before=copy.deepcopy(l)
    report=review_facts(r,i,l)
    assert report['status']=='PASS' and l==before
    assert report['proved_equivalences'][0]['proof']['consumer']=='execution.stage_policy@1.0'
    export['mandatory']=False
    assert review_facts(r,i,l)['status']=='FAIL'
    export['mandatory']=True; l['facts'].pop()
    assert review_facts(r,i,l)['status']=='FAIL'  # candidate cannot invent its own proof premise
