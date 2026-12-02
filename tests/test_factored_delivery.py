"""Lossless construction delivery and work-conserving bounded reads, offline."""
import copy
import hashlib
import json
import random

import pytest

from clothbenchagent.codex_monitor import (BoundedReader, decode_factored_records, dump,
    factor_context_records, factored_records, initial_briefing)
from tests.test_scene_package_pipeline import tmp_path


@pytest.mark.parametrize('mapping', [False,True])
@pytest.mark.parametrize('roles,phases', [(1,3),(4,3),(8,5)])
def test_shared_records_preserve_all_values_and_presence(mapping, roles, phases):
    rows = [dict(id='c{}_{}'.format(i,j), role='role'+str(i), phase='phase'+str(j),
        mandatory=True, limitations=['exact limitation '+('界'*100)],
        parameters={'value':1e-12,'unit':'m','allowed':None},
        evidence_requirements=['native_position','native_constraints'],
        source_refs=[{'path':'approved.py','sha256':'a'*64}])
        for i in range(roles) for j in range(phases)]
    rows += [{'id':'missing'}, {'id':'null','nullable':None},
             {'id':'boolean','value':True}, {'id':'integer','value':1},
             {'id':'float','value':1.0}, {'id':'zero','value':-0.0},
             {'id':'literal','value':{'encoding':'factored-records-v1','count':'not a codec'}}]
    value = {'odd/~'+str(i):row for i,row in enumerate(rows)} if mapping else rows
    before = copy.deepcopy(value)
    packed = factored_records(value)
    assert packed['encoding']=='factored-records-v1'
    assert dump(decode_factored_records(packed)) == dump(before) == dump(value)
    assert len(dump(packed).encode()) < len(dump(value).encode())


def test_nonprofitable_and_literal_encodings_are_not_transformed():
    for value in ([], {}, [{'a':1}], [{'a':1},{'a':2}], [True,1,1.0]):
        assert factored_records(value) is value
    literal={'encoding':'factored-records-v1', 'count':'literal user data'}
    reader=BoundedReader({'data':literal},{'documentation_paths':[]})
    reader.mark_context_bootstrap({'data':literal})
    assert reader.read_one({'kind':'context','path':'/data'})['delivery_status']=='already_delivered'


@pytest.mark.parametrize('fault', ['missing','repeated','bool_index','overlap','row_size','keys'])
def test_malformed_tables_never_count_as_delivered(fault):
    original=[dict(id=i,rule='a'*1000) for i in range(10)]
    table=factored_records(original)
    group=table['groups'][0]
    if fault=='missing': group['indices'].pop();group['rows'].pop()
    if fault=='repeated': group['indices'][1]=group['indices'][0]
    if fault=='bool_index': group['indices'][0]=False
    if fault=='overlap': group['common'][group['columns'][0]]='collision'
    if fault=='row_size': group['rows'][0].append('extra')
    if fault=='keys': table['record_keys']=['repeated']*10
    reader=BoundedReader({'rows':original},{'documentation_paths':[]})
    with pytest.raises(ValueError): reader.mark_context_bootstrap({'rows':table})
    assert not reader.bootstrap_context


def test_partitioning_is_deterministic_and_only_uses_exact_json_equality():
    generator=random.Random(419)
    for unused in range(40):
        rows=[]
        for index in range(40):
            row={'id':index,'common':'shared '*80,'group':index%4,
                 'parameters':{'tolerance':(index%4)*1e-8, 'scope':['initial','phase'][index%2]},
                 'value':generator.choice([True,1,1.0,False,0,-0.0,None,'1'])}
            if generator.random()<0.4: row['optional']=None
            rows.append(row)
        first=factored_records(rows)
        assert dump(first)==dump(factored_records(copy.deepcopy(rows)))
        assert dump(decode_factored_records(first))==dump(rows)
        assert len(first['groups'])>1


@pytest.mark.parametrize('task',['initial_scene_construction','unregistered_task','repair'])
def test_codec_is_solver_neutral_and_does_not_modify_authority(task):
    context={'task_type':task,'odd/~':{'tables':[dict(id=i,rule='restriction '*150) for i in range(10)]}}
    before=copy.deepcopy(context); receipts=[]
    packed=factor_context_records(context,receipts)
    assert receipts[0]['path']=='/odd~1~0/tables'
    assert receipts[0]['original_sha256']==hashlib.sha256(dump(context['odd/~']['tables']).encode()).hexdigest()
    assert context==before
    reader=BoundedReader(context,{'documentation_paths':[]})
    reader.mark_context_bootstrap(packed)
    assert reader.read_one({'kind':'context','path':'/odd~1~0/tables'})['delivery_status']=='already_delivered'
    context['odd/~']['tables'][0]['rule']='changed'
    assert 'value' in reader.read_one({'kind':'context','path':'/odd~1~0/tables','count':1})


def test_bootstrap_does_not_credit_deferred_or_factored_but_withheld_data():
    checks=[dict(id=i,scope='initial',mandatory=True,rule='unchanged '*100) for i in range(30)]
    context={'task_type':'initial_scene_construction','mapping_contract':{'version':1},
        'construction_view':{'checks':checks,'references':[{'private':'not preloaded'}]}}
    reader=BoundedReader(context,{'documentation_paths':[]})
    brief=json.loads(initial_briefing(reader))
    assert brief['lossless_record_tables']
    assert reader.read_one({'kind':'context','path':'/construction_view/checks/0'})['delivery_status']=='already_delivered'
    assert 'value' in reader.read_one({'kind':'context','path':'/construction_view/references'})
    assert reader.bytes==len(dump(brief).encode()) and reader.calls==0


@pytest.mark.parametrize('task',['repair','scene_repair','unregistered_task'])
def test_large_nonconstruction_briefing_is_lossless_and_keeps_failure_authority(task):
    checks=[dict(id=i,mandatory=True,stage='loaded',unit='m',
                 rule='fixed immutable constraint '*40, tolerance=1e-10) for i in range(120)]
    context=dict(task_type=task,construction_view=dict(checks=checks),
        feedback={'failed_checks':[{'id':3,'measured':.2,'expected':0}]},
        repair_policy={'allowed':['config'],'forbidden':['checks','source']})
    original=copy.deepcopy(context)
    assert len(dump(context).encode())>96*1024
    reader=BoundedReader(context,{'documentation_paths':[]})
    brief=json.loads(initial_briefing(reader))
    assert len(dump(brief).encode())<96*1024 and context==original
    assert brief['context']['feedback']==original['feedback']
    assert brief['context']['repair_policy']==original['repair_policy']
    assert decode_factored_records(brief['context']['construction_view']['checks'])==checks
    assert reader.read_one({'kind':'context','path':'/construction_view/checks/3'})['delivery_status']=='already_delivered'


def test_unused_batch_space_completes_an_earlier_read_without_starvation(tmp_path):
    source=tmp_path/'large.py'; source.write_text(''.join('line {} {}\n'.format(i,'x'*50) for i in range(90)))
    reader=BoundedReader({'small':True},{'documentation_paths':[str(source)]},per_call=8000)
    args={'requests':[{'kind':'file','path':str(source),'count':90}, {'kind':'context','path':'/small'}]}
    raw=reader.call(args,commit=False); rows=json.loads(raw)
    assert len(raw.encode())<=8000 and len(rows)==2
    assert rows[0]['delivery_status']=='complete' and rows[0]['delivered_ranges']==[[1,90]]
    assert rows[1]['value'] is True
    assert not reader.delivered_lines and not reader.delivered_context
    reader.mark_delivered(rows)
    assert reader.delivered_lines[(str(source),hashlib.sha256(source.read_bytes()).hexdigest())]==set(range(1,91))


def test_redistributed_overlapping_pages_do_not_duplicate_or_hide_source(tmp_path):
    source=tmp_path/'source.py'; source.write_text(''.join('line {} {}\n'.format(i,'z'*60) for i in range(100)))
    reader=BoundedReader({'small':1},{'documentation_paths':[str(source)]},per_call=11000)
    args={'requests':[{'kind':'file','path':str(source),'start':1,'count':100},
        {'kind':'file','path':str(source),'start':70,'count':31},
        {'kind':'context','path':'/small'}]}
    rows=json.loads(reader.call(args))
    assert all(row['delivery_status']=='complete' for row in rows)
    lines=[int(line.partition(':')[0]) for row in rows for line in row.get('text','').splitlines()]
    assert sorted(lines)==list(range(1,101)) and len(lines)==len(set(lines))
    assert rows[2]['value']==1
