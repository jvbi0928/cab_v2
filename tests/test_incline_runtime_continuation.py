"""Synthetic accounting controls, not model or physics success trials."""
import copy
from pathlib import Path

import pytest

from clothbenchagent.contracts.scene_package import immutable_json
from tools import continue_incline_runtime as mod


def fixture(tmpdir,monkeypatch):
    root=Path(str(tmpdir));old=root/'old';original=root/'original';failed=root/'failure'
    limits={'solver_runs':9,'proposal_calls':6,'production_runs':0,'tool_calls':20,
            'tokens':600000,'active_seconds':10000}
    totals={'solver_runs':1,'proposal_calls':1,'production_runs':0,'tool_calls':1,
            'tokens':1000,'active_seconds':101.1}
    prior={'status':'ERROR','solver_executions':1,'repair_attempts':0,'solver_seconds':.1,
           'agent_calls':1,'agent_seconds':101.,'execution_budget':{'totals':totals},
           'proposal_budget':{'totals':{'calls':1,'seconds':101.,'tokens':1000}}}
    authority={'continuation_origin':str(original),'execution_budget':{'limits':limits},
               'campaign':{'limits':{'max_calls':5,'max_seconds':3500,'max_tokens':600000}}}
    immutable_json(original/'result.json',{'agent_calls':1,'agent_seconds':50.})
    immutable_json(old/'result.json',prior);immutable_json(old/'authority.json',authority)
    immutable_json(old/'frozen_instance.json',{'budgets':{'max_agent_calls':6,'max_agent_seconds':3600,'max_solver_seconds':5400}})
    immutable_json(old/'construction/scene_run/run_card.json',{'repair_attempts':0,'solver_executions':1})
    case=failed/'runs/incline_slide';output=case/'session/executions/loaded-1'
    record={'stage':'loaded','python_readiness':{'status':'ERROR'},'returncode':65,
            'output_dir':str(output),'wall_seconds':2.1}
    immutable_json(case/'session/execution_records/loaded-1.json',record)
    spent={k:0 for k in limits};spent.update(solver_runs=1,active_seconds=2.1)
    result={'status':'ERROR','solver_executions':1,'repair_attempts':0,'agent_calls':0,'solver_seconds':2.1,
        'execution_budget':{'totals':spent,'work':[{'charged':spent}]},
        'proposal_budget':{'totals':{'calls':0,'seconds':0,'tokens':0},'calls':[]}}
    immutable_json(case/'result.json',result)
    monkeypatch.setattr(mod,'verify_retained_plan',lambda p:{'schema_version':'shell-runtime-continuation-v1','prior_case':str(old)})
    # Only archive/SQLite machinery is stubbed. Persisted amounts, stage and
    # unchanged-file comparisons below execute the real accounting logic.
    monkeypatch.setattr(mod,'settled_rows',lambda p:copy.deepcopy(result[p.name]['work' if p.name=='execution_budget' else 'calls']))
    return root,old,failed,case,record,result


def test_owner_readiness_failure_is_debited_without_refunding_model_calls(tmpdir,monkeypatch):
    root,old,failed,case,record,result=fixture(tmpdir,monkeypatch)
    total,campaign=mod.carry_limits(old,root/'next',[failed])
    assert total['limits']['solver_runs']==7  # original import failure AND owner preflight failure
    assert total['limits']['active_seconds']==5397  # conservative remaining solver-time intersection
    assert campaign['limits']['max_calls']==4
    assert campaign['limits']['max_seconds']==3399
    assert total['token_mode']==campaign['token_mode']=='observe_only'
    assert mod.load(case/'result.json')==result


@pytest.mark.parametrize('change',['stage','ready','physics','seconds','total','model_work','exhausted'])
def test_runtime_revision_cannot_conceal_work_or_refund_costs(tmpdir,monkeypatch,change):
    import json
    root,old,failed,case,record,result=fixture(tmpdir,monkeypatch)
    if change=='stage':record['stage']='formal'
    elif change=='ready':record['python_readiness']['status']='READY'
    elif change=='physics':immutable_json(Path(record['output_dir'])/'child_result.json',{'completed_steps':5})
    elif change=='seconds':result['solver_seconds']=0
    elif change=='total':result['execution_budget']['totals']=dict(result['execution_budget']['totals'],solver_runs=0)
    elif change=='model_work':result['agent_calls']=1
    else:
        authority=mod.load(old/'authority.json');authority['execution_budget']['limits']['solver_runs']=2
        (old/'authority.json').write_text(json.dumps(authority))
    (case/'session/execution_records/loaded-1.json').write_text(json.dumps(record))
    (case/'result.json').write_text(json.dumps(result))
    with pytest.raises(ValueError):mod.carry_limits(old,root/'next',[failed])
