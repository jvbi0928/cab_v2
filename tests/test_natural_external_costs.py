"""Settled budget continuation across a declared data volume, without replay."""
import copy
import json
from pathlib import Path
import sqlite3

import pytest

from clothbenchagent.contracts.scene_package import immutable_json
from clothbenchagent.stage_token_allocation import development_policy
from tools.run_natural_scene import carry_costs
from tests.test_scene_package_pipeline import tmp_path


def retained_failure(tmp_path):
    base=tmp_path/'volume';base.mkdir();root=base/'prior';root.mkdir()
    request={'original_text':'Synthetic budget test, not a real garment request.'}
    policy={'unit':'test'}
    limits={'tokens':600000,'production_runs':2,'solver_runs':12,'proposal_calls':12,'tool_calls':68,'active_seconds':14000}
    campaign=dict(limits={'max_tokens':600000,'max_calls':12,'max_seconds':5000},
        execution_budget={'limits':limits},token_allocation=development_policy(600000),
        _native_repository='repo',_native_build='build')
    old=dict(request=request,policy=policy,native_repository='repo',native_build='build',
        output_base=str(base),campaign=copy.deepcopy(campaign))
    result={'status':'STOPPED'}
    for name,field,charge in [('execution_budget','work',{k:1 for k in limits}),
            ('proposal_budget','calls',{'tokens':10000,'calls':1,'seconds':1})]:
        folder=root/name;folder.mkdir()
        row=dict(id=1,key='test',request='digest',reserved=charge,charged=charge,status='SETTLED',receipt={})
        db=sqlite3.connect(str(folder/'budget.sqlite'))
        db.execute('CREATE TABLE work (id INTEGER, key TEXT, request TEXT, reserved TEXT, charged TEXT, status TEXT, receipt TEXT)')
        db.execute('INSERT INTO work VALUES (?,?,?,?,?,?,?)',(1,'test','digest',json.dumps(charge),json.dumps(charge),'SETTLED','{}'))
        db.commit();db.close()
        result[name]={field:[row], 'totals':charge}
    immutable_json(root/'authority.json',old);immutable_json(root/'result.json',result)
    return root,base,campaign,request,policy,old,result


def test_external_continuation_charges_settled_costs_not_assets(tmp_path):
    root,base,campaign,request,policy,old,result=retained_failure(tmp_path)
    before={str(p):p.read_bytes() for p in root.rglob('*') if p.is_file()}
    history=carry_costs(root,campaign,request,policy)
    assert campaign['limits']['max_tokens']==590000
    assert campaign['execution_budget']['limits']['tokens']==599999
    assert history['parent']==str(root)
    assert 'no model answer' in history['reuse']
    assert before=={str(p):p.read_bytes() for p in root.rglob('*') if p.is_file()}


@pytest.mark.parametrize('defect',['outside','redirected_base','unsettled','totals','text'])
def test_external_continuation_does_not_weaken_failure_or_budget_validation(tmp_path,defect):
    root,base,campaign,request,policy,old,result=retained_failure(tmp_path)
    if defect=='outside':
        elsewhere=tmp_path/'elsewhere';elsewhere.mkdir();old['output_base']=str(elsewhere)
    elif defect=='redirected_base':
        link=tmp_path/'alias';link.symlink_to(base,target_is_directory=True);old['output_base']=str(link)
    elif defect=='unsettled':result['proposal_budget']['calls'][0]['status']='RESERVED'
    elif defect=='totals':result['proposal_budget']['totals']['tokens']=1
    else:request={'original_text':'changed'}
    (root/'authority.json').write_text(json.dumps(old))
    (root/'result.json').write_text(json.dumps(result))
    with pytest.raises(ValueError):carry_costs(root,campaign,request,policy)
