"""Development campaign: actual NL parent workflows, fresh papers, retained failures.

No solution assets or model answers are injected. Baseline gates expansion; this
is development/calibration, not an unbiased success-rate or paper ablation study.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import datetime
import html
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load

PYTHON='/home/gts/anaconda3/bin/python3'
REPOSITORY='/home/gts/benchmark/projects/Codim-IPC-main'
BUILD=ROOT/'output/garment_seam_repair_20261108/native_v2/build'
CASES=[('short_ankle','短袖 T 恤','齐踝直筒长裤'),('long_shorts','长袖 T 恤','短裤'),
       ('short_shorts','短袖 T 恤','短裤'),('long_ankle','长袖 T 恤','齐踝直筒长裤'),
       ('short_skirt','短袖 T 恤','短裙'),('long_skirt','长袖 T 恤','短裙')]


def text_for(upper,lower):
    return ('请从零生成一套由'+upper+'和'+lower+'组成的服装，两件衣服相互独立，不要缝成连体衣。'
        '这里的合身只要求参数合理并完成有效仿真，不要求美观或量身定制；长度按对应的登记款式，实际长度要如实记录。'
        '所有服装纸样和网格都必须在本次重新生成，不复用已有布片、衣服或仿真后的网格。'
        '二维纸样目标网格间距为 10 毫米，保持各片材料坐标和显式缝合关系。Y 轴向上，重力向下 9.81 米每二次方秒，初始速度为零。'
        '完成缝合后，人体静止并取得连续 5 秒稳定窗口，允许登记的额外稳定等待；随后连续执行伦巴舞前 80 个原生步，每步 0.04 秒，'
        '阶段之间不能重载衣服或清零速度。采用已登记的 5 毫米人体跟随工程标准；初始化与静置接缝上限为 2 毫米，'
        '动作接缝以 2 毫米为质量目标、3 毫米为停止上限，真实穿插检查不放宽。场景只有这两件衣服和人体，不增加地面、固定点或其他物体。'
        '请自主完成理解、生成、仿真适配和检查，如实保留失败及修复记录，最后输出完整实际动作视频和报告。')


def run_case(base,case_id):
    root=base/case_id;started=time.monotonic();row=dict(case_id=case_id)
    try:
        argv=[PYTHON,'-B',str(ROOT/'tools/run_natural_scene.py'),'--text',str(base/'inputs'/(case_id+'.txt')),
            '--output',str(root),'--output-base',str(base),'--repository',REPOSITORY,
            '--build-directory',str(BUILD),'--garment-runtime',str(base/'runtime.json')]
        with (base/(case_id+'.log')).open('x') as log:
            proc=subprocess.Popen(argv,cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
            row['pid']=proc.pid;immutable_json(base/(case_id+'.started.json'),dict(row,argv=argv,started_at=datetime.datetime.now(datetime.timezone.utc).isoformat()))
            row['returncode']=proc.wait()
        if (root/'result.json').exists():
            terminal=load(root/'result.json');row['status']=terminal['status'];row['error']=terminal.get('error')
            accounting=terminal['proposal_budget'].get('token_accounting',{})
            row['accounted_tokens']=terminal['proposal_budget']['totals']['tokens']
            row['confirmed_tokens']=accounting.get('confirmed_total_tokens')
            row['token_usage_complete']=accounting.get('complete',False)
            row['model_calls']=terminal['proposal_budget']['totals']['calls']
            from tools.archive_natural_trial_sources import archive
            row['source_archive']=archive(root)
            if (root/'simulation/dynamics_audit.json').exists():
                audit=load(root/'simulation/dynamics_audit.json')
                row.update(actual_motion_steps=audit['motion_steps'],engineering_gate_passed=audit['dynamics_gate_passed'])
                if audit['motion_steps']>=2:
                    from tools.make_garment_motion_video import deliver
                    row['delivery']=deliver(root)
        else:row.update(status='NO_TERMINAL_RESULT',error='See retained process log')
    except Exception as exc:
        row['delivery_or_supervision_error']=str(exc);traceback.print_exc()
    row['wall_seconds']=time.monotonic()-started
    immutable_json(base/(case_id+'.summary.json'),row)
    print(json.dumps(row,ensure_ascii=False),flush=True)
    return row


def retry_lineage(previous,case_ids):
    """Select settled failures only; never feed their model answers to a retry."""
    previous=Path(previous).absolute()
    if previous!=previous.resolve() or not previous.is_dir():raise ValueError('canonical prior campaign required')
    result=load(previous/'campaign_result.json')
    known={row['case_id']:row for row in result['cases']}
    selected=list(case_ids or [])
    names={row[0] for row in CASES}
    if not selected or len(set(selected))!=len(selected) or not set(selected)<=names:
        raise ValueError('explicit unique registered failed case ids required')
    for name in selected:
        if name not in known or known[name].get('status') not in ('STOPPED','ERROR','REJECTED','BUDGET_EXHAUSTED'):
            raise ValueError('retry selection must contain settled failures only: '+name)
        terminal=load(previous/name/'result.json')
        if terminal['status']!=known[name]['status']:raise ValueError('prior terminal/summary mismatch')
        _,upper,lower=next(row for row in CASES if row[0]==name)
        text_path=previous/'inputs'/(name+'.txt')
        # Historical prompts are immutable evidence. A new prompt template
        # must not rewrite or invalidate legitimate old-version retries.
        recorded=load(previous/'campaign_plan.json').get('input_hashes',{}).get(name)
        if recorded is None or file_digest(text_path)!=recorded:
            raise ValueError('retry must preserve the exact original natural-language input')
    prior_plan=load(previous/'campaign_plan.json')
    baseline=Path(prior_plan.get('baseline_reference',str(previous/'short_ankle')))
    if baseline!=baseline.resolve():raise ValueError('canonical baseline reference required')
    if load(baseline/'result.json')['status']!='ACCEPTED' or load(baseline/'delivery/receipt.json')['status']!='DELIVERED':
        raise ValueError('accepted baseline and delivered video required before expansion retry')
    return dict(previous_campaign=str(previous),previous_result_sha256=file_digest(previous/'campaign_result.json'),
        previous_runtime_sha256=file_digest(previous/'runtime.json'),
        previous_failed_results={name:file_digest(previous/name/'result.json') for name in selected},
        baseline_reference=str(baseline),baseline_result_sha256=file_digest(baseline/'result.json'),
        grant='New bounded development grants; previous attempt costs stay in aggregate reporting, not reset or represented as exact unknown usage.',
        reuse='Original text and dependency configuration only. No previous model response, garment geometry or simulation state replay.')


def campaign(output,workers=2,retry_of=None,case_ids=None):
    output=Path(output).absolute()
    if output.exists() or output!=output.resolve() or not output.parent.is_dir():raise ValueError('fresh canonical campaign child required')
    if workers not in (1,2):raise ValueError('bounded 1..2 native runs')
    if retry_of is None and case_ids is not None:raise ValueError('case selection requires explicit failed-campaign lineage')
    lineage=retry_lineage(retry_of,case_ids) if retry_of is not None else None
    selected=[row for row in CASES if case_ids is None or row[0] in case_ids]
    if shutil.disk_usage(output.parent).free<60*1024**3:raise ValueError('need 60 GiB reserve')
    if lineage:
        runtime=load(Path(lineage['previous_campaign'])/'runtime.json')
    else:
        from tools.run_natural_scene import installed_garment_runtime
        runtime_path=installed_garment_runtime()
        if runtime_path is None:raise ValueError('install the garment component and default human package first')
        runtime=load(runtime_path)
        if runtime['schema_version']!='paper-garment-runtime-v3':raise ValueError('new campaigns require public garment defaults')
    output.mkdir();(output/'inputs').mkdir()
    immutable_json(output/'runtime.json',runtime)
    for name,upper,lower in selected:
        original=(Path(lineage['previous_campaign'])/'inputs'/(name+'.txt')).read_text() if lineage else text_for(upper,lower)+'\n'
        with (output/'inputs'/(name+'.txt')).open('x',encoding='utf-8') as stream:stream.write(original)
    immutable_json(output/'campaign_plan.json',dict(schema='catalog-nl-development-campaign-v2',
        prompt_policy='retained-original' if lineage else 'public-garment-names-only-v1',
        created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),case_ids=[c[0] for c in selected],workers=workers,
        input_hashes={c[0]:file_digest(output/'inputs'/(c[0]+'.txt')) for c in selected},
        owner_sha256=file_digest(__file__),runtime_sha256=file_digest(output/'runtime.json'),
        scope='development only; actual two model readings + source mapping per run; no manual candidate takeover',
        baseline_gate='expand only after short_ankle parent ACCEPTED and audited video delivered',
        baseline_reference=lineage['baseline_reference'] if lineage else str(output/'short_ankle'),
        retry_lineage=lineage,
        controls='same no-hair wm2, CIPC, material,10mm,static5s,Rumba80,dt0.04,declared seam/body policies',
        terminal_repair='Retain failed runs. Engineering code/design changes require a new versioned run, never rewrite evidence.'))
    rows=[] if lineage else [run_case(output,CASES[0][0])]
    if lineage or (rows[0].get('status')=='ACCEPTED' and rows[0].get('delivery',{}).get('status')=='DELIVERED'):
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for future in as_completed([pool.submit(run_case,output,c[0]) for c in (selected if lineage else selected[1:])]):rows.append(future.result())
    result=dict(cases=rows,all_requested_cases_attempted=len(rows)==len(selected),
        all_accepted=len(rows)==len(selected) and all(r.get('status')=='ACCEPTED' for r in rows),retry_lineage=lineage,
        accounted_tokens=sum(r.get('accounted_tokens',0) for r in rows),
        confirmed_tokens=sum(r['confirmed_tokens'] for r in rows) if all(r.get('confirmed_tokens') is not None for r in rows) else None,
        scope='development engineering trials, not formal physics validation or unbiased benchmark success rate')
    immutable_json(output/'campaign_result.json',result)
    page='<meta charset="utf-8"><title>组合服装自然语言实验</title><h1>开发实验：真实自主流程</h1>'
    page+='<p>不代表正式物理认证；失败和未完成步骤均保留。每个视频为实际原生帧，无插帧修形。</p>'
    for row in rows:
        name=row['case_id'];page+='<h2>'+html.escape(name+' — '+row.get('status','UNKNOWN'))+'</h2>'
        page+='<p><a href="inputs/'+name+'.txt">原始自然语言</a> · <a href="'+name+'.summary.json">结果</a></p>'
        if row.get('delivery',{}).get('status')=='DELIVERED':
            page+='<video controls loop preload="metadata" width="700" src="'+name+'/delivery/slow5x.mp4"></video>'
    with (output/'index.html').open('x',encoding='utf-8') as stream:stream.write(page)
    print(json.dumps(result,ensure_ascii=False),flush=True)
    return 0 if result['all_accepted'] else 2


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True);p.add_argument('--workers',type=int,default=2)
    p.add_argument('--retry-of');p.add_argument('--cases',nargs='+',choices=[row[0] for row in CASES])
    a=p.parse_args();sys.exit(campaign(a.output,a.workers,a.retry_of,a.cases))
