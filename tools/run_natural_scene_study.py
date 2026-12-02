"""Frozen serial natural-language study; real models and native solver only.

Normal tests, explicit injected recovery, and interpretation-only boundary
tests have separate denominators. Post-run expectations never enter providers.
"""
import argparse
import fcntl
import html
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest,file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.stage_token_allocation import planned_policy
from tools import run_natural_scene as entry
from tools.natural_scene_study import corpus,evaluate,ModeFaultConstruction,BASE_TEXT
from tools.archive_natural_scene_sources import verify as verify_snapshot


def retry_cases(previous):
    rows={r['case_id']:r for r in previous['cases']}
    ids=['N01','N02','T05','T02']
    if any(rows[k]['passed'] for k in ids):
        raise ValueError('do not rerun passed cases under the failed-only grant')
    by_id={c['case_id']:c for c in corpus()}
    cases=[by_id[k] for k in ids]
    # Explicit test-text revision, not a change to the interpretation machinery.
    c=by_id['T02']
    c['text']=c['text'].replace('所有布边长都是100厘米，初始水平中心重合，',
        '所有布边长都是100厘米，所有物体初始在水平方向中心重合，')
    c['input_revision']='T02 wording v2: explicitly includes the ball in initial horizontal alignment; not an identical-input rerun'
    return cases


def retry_allocation(boundary):
    stages=['author_extract','author_review']+([] if boundary else ['construction','repair'])
    limits={s:dict(max_tokens_per_call=70000,minimum_tokens_per_call=10000,reserved_tokens=10000)
            for s in ('author_extract','author_review')}
    limits.update(construction=dict(max_tokens_per_call=250000,minimum_tokens_per_call=80000,reserved_tokens=80000),
        repair=dict(max_tokens_per_call=250000,minimum_tokens_per_call=110000,reserved_tokens=110000))
    return stages,planned_policy(600000,stages,limits)


def prepare(root,repository,build,prior=None):
    if root!=root.resolve() or root.exists():raise ValueError('new canonical study directory required')
    root.relative_to(ROOT)
    prior_binding=None
    if prior is not None:
        archived=verify_snapshot(prior); old=load(prior/'report.json'); old_protocol=load(prior/'protocol.json')
        if not old['accounting_reconciled'] or not old['all_cases_evaluated']:
            raise ValueError('prior batch is not settled')
        if str(repository)!=old_protocol['repository'] or str(build)!=old_protocol['build']:
            raise ValueError('retest must keep configured native environment')
        cases=retry_cases(old)
        prior_binding=dict(root=str(prior),report_sha256=archived['report_sha256'],
            snapshot_manifest_sha256=file_digest(prior/'source_snapshot/manifest.json'),
            confirmed_tokens=old['budget']['totals']['tokens'],
            accounting='explicit new 600000-token grant; old measured costs retained, old unused balance not carried')
    else:cases=corpus()
    root.mkdir(parents=True)
    specs=[]
    for c in cases:
        path=root/'inputs'/(c['case_id']+'.txt');path.parent.mkdir(exist_ok=True)
        with path.open('x',encoding='utf-8') as f:f.write(c['text']+'\n')
        expected=immutable_json(root/'owner_expectations'/(c['case_id']+'.json'),c['expected'])
        spec=dict(case_id=c['case_id'],kind=c['kind'],text_path=str(path),text_sha256=file_digest(path),
            expected_path=str(expected),expected_sha256=file_digest(expected))
        if prior is not None:
            spec['stage_plan'],spec['token_allocation']=retry_allocation(c['kind']=='boundary')
            spec['previous_input_sha256']=file_digest(prior/'inputs'/(c['case_id']+'.txt'))
            spec['input_revision']=c.get('input_revision','unchanged natural-language input; new autonomous work')
        specs.append(spec)
    total=dict(schema_version='execution-budget-v1',root=str(root/'execution_budget'),task_id=root.name,
        limits=dict(tokens=600000,production_runs=5,solver_runs=26,proposal_calls=32,tool_calls=68,active_seconds=20000))
    rules={s:dict(max_tokens_per_call=70000,minimum_tokens_per_call=10000,reserve_after_tokens=50000)
           for s in ('author_extract','author_review')}
    rules.update(construction=dict(max_tokens_per_call=140000,minimum_tokens_per_call=30000,reserve_after_tokens=30000),
        repair=dict(max_tokens_per_call=140000,minimum_tokens_per_call=30000,reserve_after_tokens=0))
    sources=entry.manifest(repository,build)
    for path in [Path(__file__),ROOT/'tools/natural_scene_study.py',ROOT/'tools/render_msc_closed_loop.py',
                 ROOT/'tools/archive_natural_scene_sources.py',BASE_TEXT]:sources[str(path)]=file_digest(path)
    for spec in specs:
        for key in ('text','expected'):sources[spec[key+'_path']]=spec[key+'_sha256']
    protocol=dict(schema_version='natural-scene-study-v1',repository=str(repository),build=str(build),
        cases=specs,source_files=sources,execution_budget=total,
        token_allocation=dict(schema_version='stage-token-allocation-v1',stages=rules),
        scope='user-approved five independent fresh runs plus two interpretation boundary tests; not a statistical benchmark',
        human_takeover=False,expected_answers_visible_to_models=False,skill_mode='off',
        denominators=dict(normal=4,fault=1,boundary=2),model='gpt-5.6-sol',reasoning_effort='xhigh',
        version_policy='all cases same implementation; preserve failures; no in-place code or candidate fixes',
        fault_policy='T05 changes exactly the unique static singleton cloth mode before native loading; owner intervention, not model-authored error',
        accounting='one new 600000-token leaf-work cap, shared across all cases; no previous campaign balance or hidden per-case reset')
    if prior is not None:
        protocol.update(schema_version='natural-scene-study-v2',prior_study=prior_binding,
            scope='user-approved failed-only retest with an additional 600000-token cap; preserve old failures/costs; no prior answer or asset reuse',
            denominators={k:sum(c['kind']==k for c in cases) for k in ('normal','fault','boundary')})
    immutable_json(root/'protocol.json',protocol)
    ExecutionBudget(total)
    print(json.dumps(dict(status='PREPARED',root=str(root),cases=[c['case_id'] for c in specs])),flush=True)


def verify(root):
    p=load(root/'protocol.json');entry.frozen(p['source_files'])
    if p.get('prior_study'):
        b=p['prior_study'];prior=Path(b['root']); v=verify_snapshot(prior)
        if (v['report_sha256']!=b['report_sha256'] or
                file_digest(prior/'source_snapshot/manifest.json')!=b['snapshot_manifest_sha256']):
            raise ValueError('prior evidence binding changed')
    return p


def run_all(root):
    protocol=verify(root)
    with (root/'study.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        for spec in protocol['cases']:
            verify(root);folder=root/'runs'/spec['case_id'];evaluation=root/'evaluations'/(spec['case_id']+'.json')
            if evaluation.exists():
                row=load(evaluation)
                if row['source_result_sha256']!=file_digest(folder/'result.json'):raise ValueError('completed case changed')
                continue
            if folder.exists():
                if not (folder/'result.json').exists():raise ValueError('interrupted case must be explicitly reconciled; no automatic replay')
            else:
                before=ExecutionBudget(protocol['execution_budget']).summary()
                if any(r['status']=='RESERVED' for r in before['work']):raise ValueError('unreconciled shared work')
                experiment={k:protocol[k] for k in ('execution_budget','token_allocation','source_files','scope')}
                if 'token_allocation' in spec:experiment['token_allocation']=spec['token_allocation']
                print(json.dumps(dict(case_id=spec['case_id'],status='STARTING',tokens_already_used=before['totals']['tokens'])),flush=True)
                entry.run(folder,Path(spec['text_path']),Path(protocol['repository']),Path(protocol['build']),
                    experiment=experiment,construction_class=ModeFaultConstruction if spec['kind']=='fault' else None,
                    interpretation_only=spec['kind']=='boundary')
            verify(root)
            row=evaluate(folder,dict(spec,expected=load(spec['expected_path'])))
            immutable_json(evaluation,row)
            print(json.dumps({k:row[k] for k in ('case_id','kind','status','passed','tokens','repair_attempts')},ensure_ascii=False),flush=True)
        report(root)


def report(root):
    protocol=verify(root);rows=[]
    for c in protocol['cases']:
        path=root/'evaluations'/(c['case_id']+'.json')
        rows.append(load(path) if path.exists() else dict(case_id=c['case_id'],kind=c['kind'],status='NOT_EVALUATED',passed=False,tokens=None))
    budget=ExecutionBudget(protocol['execution_budget']).summary()
    equiv=None
    first=root/'runs/T01/normalized_plan.json'; second=root/'runs/T02/normalized_plan.json'
    if protocol.get('prior_study'):first=Path(protocol['prior_study']['root'])/'runs/T01/normalized_plan.json'
    if first.exists() and second.exists():equiv=load(first)==load(second)
    counted=sum(r['tokens'] for r in rows if r['tokens'] is not None)
    settled=all(r['status']!='NOT_EVALUATED' for r in rows)
    value=dict(schema_version='natural-scene-study-report-v1',protocol_sha256=file_digest(root/'protocol.json'),
        cases=rows,budget=budget,all_cases_evaluated=settled,paraphrase_semantics_identical=equiv,
        per_case_tokens_sum=counted,accounting_reconciled=settled and counted==budget['totals']['tokens'] and budget['token_accounting']['complete'],
        groups={k:dict(passed=sum(r['passed'] for r in rows if r['kind']==k),planned=n) for k,n in protocol['denominators'].items()},
        not_statistical_success_rate=True,not_cross_solver_or_garment_evidence=True)
    if protocol.get('prior_study'):
        prior=protocol['prior_study']
        value.update(prior_study=prior,cumulative_confirmed_tokens=(prior['confirmed_tokens']+counted)
            if value['accounting_reconciled'] else None,
            comparison_scope='T02 wording revision versus retained T01; post-run evaluation only, not an identical-input retry')
    if settled:immutable_json(root/'report.json',value)
    print(json.dumps({k:v for k,v in value.items() if k not in ('budget','cases')},ensure_ascii=False),flush=True)
    return value


def render(root):
    protocol=verify(root)
    for c in protocol['cases']:
        folder=root/'runs'/c['case_id']
        if c['kind']=='boundary' or not (folder/'result.json').exists() or load(folder/'result.json')['status']!='ACCEPTED':continue
        records=[p for p in (folder/'construction/scene_run/execution_records').glob('*.json') if load(p)['stage']=='formal' and load(p)['returncode']==0]
        if len(records)!=1:raise ValueError('ambiguous formal render source')
        preview=folder/'preview'
        if not preview.exists():
            argv=['/usr/local/bin/blender','--background','--factory-startup','--disable-autoexec','--offline-mode','--threads','2',
                '--python-exit-code','19','--python',str(ROOT/'tools/render_msc_closed_loop.py'),'--',
                '--execution',str(records[0]),'--output',str(preview),'--bright-background','--frames','0','20','40','60']
            with (folder/'render_stdout.txt').open('x') as out:
                subprocess.run(argv,stdout=out,stderr=subprocess.STDOUT,check=True,timeout=600)
        m=load(preview/'render_manifest.json')
        if m['execution_record_sha256']!=file_digest(records[0]):raise ValueError('render source changed')
        for frame in m['frames']:
            if file_digest(preview/frame['path'])!=frame['sha256']:raise ValueError('render pixels changed')
        print(json.dumps(dict(case_id=c['case_id'],preview=str(preview/'index.html'))),flush=True)
    value=report(root)
    panels=[]
    for r in value['cases']:
        path=root/'runs'/r['case_id']/'preview/index.html'
        link='<a href="{}">四阶段图</a>'.format(html.escape(path.relative_to(root).as_posix())) if path.exists() else '无仿真预览'
        image='runs/{}/preview/frame_0060.png'.format(r['case_id'])
        panels.append('<section><h2>{}: {}</h2><p>独立核对：{}；token：{}。{}</p>{}</section>'.format(r['case_id'],html.escape(r['status']),r['passed'],r['tokens'],link,
            '<img src="'+image+'">' if path.exists() else ''))
    page='<!doctype html><meta charset="utf-8"><title>自然语言泛化与修复测试</title><style>body{font:16px sans-serif;background:#f7fafc;margin:24px}main{display:grid;grid-template-columns:repeat(2,minmax(300px,700px));gap:20px}section{background:white;padding:16px}img{width:100%}</style><h1>自然语言泛化与自主修复</h1><p>仅实际原生几何后处理；正常、故障与边界测试分开记录；不是统计成功率。</p><main>'+''.join(panels)+'</main>'
    path=root/'index.html'
    if path.exists():
        if path.read_text()!=page:raise ValueError('retained gallery differs')
    else:
        with path.open('x',encoding='utf-8') as f:f.write(page)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('prepare','run','report','render','all'));p.add_argument('--root',required=True)
    p.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    p.add_argument('--build-directory',default=str(ROOT/'output/cipc_native_20260924_CQ3UqC/build'))
    p.add_argument('--prior-study',help='Settled archived batch; explicit additional 600000-token failed-only retest grant')
    a=p.parse_args();root=Path(a.root).absolute()
    if a.prior_study and not (a.action=='prepare' or a.action=='all' and not root.exists()):
        raise ValueError('prior study is only accepted while preparing a new batch')
    if a.action=='prepare' or (a.action=='all' and not root.exists()):prepare(root,Path(a.repository).resolve(),Path(a.build_directory).resolve(),
        Path(a.prior_study).resolve() if a.prior_study else None)
    if a.action in ('run','all'):run_all(root)
    if a.action=='report':report(root)
    if a.action in ('render','all'):render(root)


if __name__=='__main__':main()
