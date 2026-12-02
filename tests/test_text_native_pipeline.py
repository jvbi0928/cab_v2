import copy
from pathlib import Path

import pytest

from clothbenchagent.contracts.strict_io import load
from clothbenchagent.python_runtime import validate_driver
from tools.run_text_native_pipeline import DELEGATE, material_from_facts
from tools.retry_text_compilation import continuation_campaign


def test_material_projection_has_no_hidden_defaults():
    labels=load(Path(__file__).resolve().parents[1]/'docs/development_texts/two_pins_review_v1.json')
    intent={'facts':[dict(zip(labels['columns'],row)) for row in labels['facts']]}
    material=material_from_facts(intent)
    assert material['cloth']['youngs_modulus']==8210 and material['gravity']==[0,-9.81,0]
    changed=copy.deepcopy(intent)
    changed['facts']=[f for f in changed['facts'] if f['field']!='material.density']
    with pytest.raises(ValueError,match='explicit common value'):
        material_from_facts(changed)
    intent['facts'].append(dict(field='time.step',value=.01))
    with pytest.raises(ValueError,match='explicit common value'):
        material_from_facts(intent)


def test_native_delegate_is_not_an_arbitrary_candidate_program():
    good='from clothbenchagent.cipc_shell_driver import main\nif __name__ == "__main__":\n    main()\n'
    assert validate_driver(good,DELEGATE)['entry_function']=='main'
    for text in (good+'print("extra")\n',good.replace('main()','main(60)'),
                 good.replace('cipc_shell_driver','another_driver')):
        with pytest.raises(ValueError):
            validate_driver(text,DELEGATE)


def test_continuation_subtracts_prior_costs_and_preserves_downstream_reserve():
    plan={'campaign':{'limits':dict(max_tokens=600000,max_calls=12,max_seconds=4500),
        'execution_budget':{'limits':dict(tokens=600000,active_seconds=12000)},
        'token_allocation':{'stages':{'author_compile':dict(max_tokens_per_call=200000,
            minimum_tokens_per_call=12000,reserve_after_tokens=240000)}}}}
    previous={'proposal_budget':{'totals':dict(tokens=294240,calls=4,seconds=882)},
              'execution_budget':{'totals':dict(tokens=294240,active_seconds=882)}}
    before=copy.deepcopy((plan,previous))
    campaign=continuation_campaign(plan,previous,Path('/tmp/bounded-example'))
    assert campaign['limits']==dict(max_calls=1,max_seconds=900,max_tokens=65760)
    assert campaign['execution_budget']['limits']['solver_runs']==0
    assert (plan,previous)==before
    previous['proposal_budget']['totals']['tokens']=350000
    with pytest.raises(ValueError,match='remaining original allowance'):
        continuation_campaign(plan,previous,Path('/tmp/bounded-example'))
