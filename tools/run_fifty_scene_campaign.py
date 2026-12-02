"""Versioned 50-scene development registry and sequential real-NL batches.

Only original text reaches interpretation. No successful candidate, old mesh or
expected semantic answer is supplied. Unsupported cases remain NOT_STARTED;
they are not counted as solver failures or silently approximated.
"""
import argparse
import datetime
import fcntl
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.contracts.strict_io import load
from tools import run_natural_scene as entry

FIRST_BATCH=('B01','B02','B03','B06')
CATALOG=Path('/home/gts/桌面/ClothBenchAgent_50场景自然语言清单_v2_20261110.md')


def catalog(path):
    text=Path(path).read_text(encoding='utf-8')
    def prefix(title):
        section=text.split('### '+title+'\n',1)[1].split('\n### ',1)[0]
        return '\n'.join(line[2:] for line in section.splitlines() if line.startswith('> '))
    common=prefix('普通布料公共前缀');garment=prefix('完整服装公共前缀')
    rows=[]
    for match in re.finditer(r'^### ([BNGX]\d{2}) ([^\n]+)\n(.*?)(?=^### |^## |\Z)',text,re.M|re.S):
        name,title,body=match.groups()
        content='\n'.join(line[2:] for line in body.splitlines() if line.startswith('> '))
        if not content:raise ValueError('missing natural-language input: '+name)
        wearable=(name.startswith('G') and name!='G08') or name in ('X07','X08')
        rows.append(dict(case_id=name,title=title,original_text=(garment if wearable else common)+'\n\n'+content,
            documented_gap=next((s for s in body.splitlines() if s.startswith('当前差距：')),'')))
    if len(rows)!=50 or len({r['case_id'] for r in rows})!=50:raise ValueError('exactly 50 unique scene IDs required')
    return rows


def atomic_text(path,text):
    temporary=path.with_name(path.name+'.pending')
    with temporary.open('x',encoding='utf-8') as stream:stream.write(text)
    os.replace(str(temporary),str(path))


def publish(root,plan,states,finished=False):
    esc=lambda value:html.escape(str(value),quote=True)
    style='<style>body{font:17px sans-serif;max-width:1100px;margin:32px auto;padding:0 16px;background:#fafcff;color:#20323c}td,th{padding:10px;border-bottom:1px solid #ddd;text-align:left}table{width:100%;border-collapse:collapse}pre{white-space:pre-wrap}iframe{width:100%;height:1080px;border:0}</style>'
    page=['<!doctype html><html lang="zh"><meta charset="utf-8"><title>50 场景实验</title>',style,
        '<h1>50 场景自然语言开发实验</h1><p>按能力分批扩展；未开始不算失败，通过不等于物理真值。各轮失败和消耗保留。数据位于固态盘。</p>',
        '<p>本批顺序：'+esc(', '.join(plan['selected']))+'。每场景上限 600,000 token；不自动重试或重置失败预算。</p>',
        '<table><tr><th>场景</th><th>状态</th><th>动态演示与原文</th></tr>']
    if plan.get('prior_campaign'):
        prior=plan['prior_campaign'];link=os.path.relpath(str(Path(prior['root'])/'index.html'),str(root))
        page.insert(-1,'<p><a href="'+esc(link)+'">上一轮失败与全部记录</a>；此前保守记账 '+esc(prior['prior_accounted_tokens'])+
            ' token，缺失用量不当作零，也不将预留数冒充实际消耗。本批为显式新尝试。</p>')
    for case in plan['cases']:
        name=case['case_id'];row=states.get(name,dict(status='NOT_STARTED'))
        status=row['status'];detail=row.get('error',row.get('delivery_error',''))
        content=['<!doctype html><html lang="zh"><meta charset="utf-8"><title>'+esc(name)+'</title>',style,
            '<h1>'+esc(name+' '+case['title'])+'</h1><p>状态：'+esc(status)+'</p>',
            '<details><summary>完整自然语言输入</summary><pre>'+esc(case['original_text'])+'</pre></details>']
        if row.get('delivery')=='DELIVERED':
            content.append('<iframe title="真实原生帧动态演示" src="../runs/'+name+'/delivery/index.html"></iframe>')
        else:content.append('<p>尚无已交付的完整动态演示；不以旧结果或静态图片冒充本轮动画。</p>')
        if detail:content.append('<pre>'+esc(detail)+'</pre>')
        if (root/'runs'/name/'result.json').exists():content.append('<p><a href="../runs/'+name+'/result.json">本轮原始结果</a></p>')
        content.append('<p><a href="../index.html">返回总览</a></p></html>')
        atomic_text(root/'pages'/(name+'.html'),'\n'.join(content))
        page.append('<tr><td>'+esc(name+' '+case['title'])+'</td><td>'+esc(status)+'</td><td><a href="pages/'+name+'.html">打开</a></td></tr>')
    page.append('</table><p>'+('本批已停止或完成。' if finished else '本页为运行状态快照，刷新查看更新。')+'</p></html>')
    atomic_text(root/'index.html','\n'.join(page))


def prepare(root,selected,catalog_path,prior_campaign=None):
    if root!=root.resolve() or root.exists() or not root.parent.is_dir():raise ValueError('fresh canonical campaign directory required')
    if shutil.disk_usage(root.parent).free<60*1024**3:raise ValueError('60 GiB disk reserve required')
    if not selected or len(set(selected))!=len(selected) or not set(selected)<=set(FIRST_BATCH):
        raise ValueError('initial validated batch only: B01,B02,B03,B06')
    rows=catalog(catalog_path);runtime=entry.installed_garment_runtime();lineage=None
    if prior_campaign is not None:
        prior_campaign=Path(prior_campaign)
        if prior_campaign!=prior_campaign.resolve():raise ValueError('canonical prior campaign required')
        old=load(prior_campaign/'campaign_plan.json');terminal=load(prior_campaign/'campaign_result.json')
        old_rows={r['case_id']:r for r in terminal['cases']}
        if old['cases']!=rows:raise ValueError('retry must preserve exact catalog text and recorded gaps')
        if any(old_rows.get(name,{}).get('status')=='ACCEPTED' for name in selected):
            raise ValueError('do not rerun accepted scenes in a failed-only continuation')
        for row in terminal['cases']:
            trial=prior_campaign/'runs'/row['case_id']
            if row.get('result_sha256')!=file_digest(trial/'result.json'):raise ValueError('prior result changed')
            archive=load(trial/'frozen_sources.json')
            if archive['archive_sha256']!=file_digest(trial/'frozen_sources.zip'):raise ValueError('prior source snapshot changed')
        lineage=dict(root=str(prior_campaign),result_sha256=file_digest(prior_campaign/'campaign_result.json'),
            prior_accounted_tokens=terminal['total_accounted_tokens']+terminal.get('prior_accounted_tokens',0),
            scope='Explicit new implementation/environment trial; no old outputs reused; previous unknown usage remains unknown')
    repository,build=entry.cli_dependencies(None,None,runtime)
    hashes=entry.manifest(repository,build,catalog_path)
    for name in ('tools/run_fifty_scene_campaign.py','tools/launch_fifty_scene_campaign.py','tools/deliver_natural_scene.py','tools/natural_scene_study.py',
                 'tools/archive_natural_trial_sources.py','tools/render_cipc_gallery.py','tools/render_gallery_bright.py',
                 'tools/render_shell_expansion.py','tools/render_cipc_shell_trial.py'):
        hashes[str(ROOT/name)]=file_digest(ROOT/name)
    if runtime:hashes[str(runtime)]=file_digest(runtime)
    root.mkdir();(root/'inputs').mkdir();(root/'pages').mkdir();(root/'runs').mkdir();(root/'summaries').mkdir()
    for case in rows:
        with (root/'inputs'/(case['case_id']+'.txt')).open('x',encoding='utf-8') as stream:stream.write(case['original_text']+'\n')
    plan=dict(schema_version='fifty-scene-development-v1',created_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        cases=rows,selected=selected,catalog_path=str(catalog_path),catalog_sha256=file_digest(catalog_path),
        input_hashes={r['case_id']:file_digest(root/'inputs'/(r['case_id']+'.txt')) for r in rows},
        repository=str(repository),build=str(build),garment_runtime=str(runtime) if runtime else None,source_files=hashes,
        scope='Development, not held-out statistical evaluation; no owner candidate takeover or asset replay',
        token_grant_per_trial=600000,maximum_batch_token_grants=len(selected)*600000,
        fail_policy='Stop serial batch on first non-accepted, failed audit or failed delivery; retain all earlier outcomes',
        outputs='actual all-frame local HTML playback and original-rate MP4; no interpolated or fabricated frames',
        prior_campaign=lineage)
    immutable_json(root/'campaign_plan.json',plan);publish(root,plan,{})
    return plan


def run(root):
    plan=load(root/'campaign_plan.json');states={};started=time.monotonic()
    with (root/'campaign.lock').open('a+b') as lock:
        fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (root/'campaign_result.json').exists():raise ValueError('terminal campaign cannot be rerun')
        for name in plan['selected']:
            entry.frozen(plan['source_files'])
            summary_path=root/'summaries'/(name+'.json')
            if summary_path.exists():
                row=load(summary_path);states[name]=row
                if row['status']!='ACCEPTED' or row.get('delivery')!='DELIVERED':break
                continue
            trial=root/'runs'/name
            if trial.exists():raise ValueError('interrupted trial needs explicit reconciliation; no blind rerun')
            text=root/'inputs'/(name+'.txt')
            if file_digest(text)!=plan['input_hashes'][name]:raise ValueError('input changed')
            row=dict(case_id=name,status='RUNNING');states[name]=row;publish(root,plan,states)
            print(json.dumps(dict(case_id=name,status='STARTING'),ensure_ascii=False),flush=True)
            try:
                argv=['/home/gts/anaconda3/bin/python3','-B',str(ROOT/'tools/run_natural_scene.py'),
                    '--text',str(text),'--output',str(trial),'--output-base',str(root),
                    '--repository',plan['repository'],'--build-directory',plan['build']]
                if plan['garment_runtime']:argv+=['--garment-runtime',plan['garment_runtime']]
                with (root/(name+'.log')).open('x') as log:
                    proc=subprocess.Popen(argv,cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,
                        env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
                    immutable_json(root/(name+'.started.json'),dict(pid=proc.pid,argv=argv))
                    row['returncode']=proc.wait()
                entry.frozen(plan['source_files'])
                result=load(trial/'result.json');row.update(status=result['status'],error=result.get('error'),
                    tokens=result['proposal_budget']['totals']['tokens'],model_calls=result['proposal_budget']['totals']['calls'],
                    token_accounting=result['proposal_budget'].get('token_accounting',{}),result_sha256=file_digest(trial/'result.json'))
                from tools.archive_natural_trial_sources import archive
                row['archive']=archive(trial)
                if row['status']=='ACCEPTED':
                    normalized=load(trial/'normalized_plan.json')
                    # Independent post-run check of the first batch's explicit
                    # 4-second request; never delivered to the interpretation.
                    if normalized['duration']!=4.:raise ValueError('first-batch input requested 4 seconds')
                    from tools.natural_scene_study import audit_native
                    audit=audit_native(trial,expected_steps=200,expected_seconds=4.)
                    immutable_json(trial/'campaign_native_audit.json',audit)
                    if not audit['passed']:raise ValueError('independent native audit failed')
                    row['status']='RENDERING';publish(root,plan,states)
                    with (root/(name+'.render.log')).open('x') as log:
                        rendered=subprocess.run(['/usr/local/bin/blender','-b','-t','2','--python-exit-code','1','--python',str(ROOT/'tools/deliver_natural_scene.py'),
                            '--','--root',str(trial)],cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,timeout=10800)
                    if rendered.returncode:raise ValueError('rendering failed; see '+name+'.render.log')
                    from tools.deliver_natural_scene import verify_delivery
                    manifest=verify_delivery(trial)
                    if manifest['native_frames']!=201 or manifest['physical_duration_s']!=4.:raise ValueError('delivery does not cover all frames')
                    row.update(status='ACCEPTED',delivery='DELIVERED',frames=201,physical_seconds=4.)
            except Exception as exc:
                row['delivery_or_supervision_error']=type(exc).__name__+': '+str(exc)
                row['error']=row['delivery_or_supervision_error']
                if row['status'] in ('RUNNING','RENDERING'):row['status']='INTERRUPTED_OR_DELIVERY_ERROR'
            immutable_json(summary_path,row);publish(root,plan,states)
            print(json.dumps(row,ensure_ascii=False),flush=True)
            if row['status']!='ACCEPTED' or row.get('delivery')!='DELIVERED':break
        entry.frozen(plan['source_files'])
        immutable_json(root/'campaign_result.json',dict(cases=list(states.values()),selected=plan['selected'],
            all_selected_delivered=len(states)==len(plan['selected']) and all(r.get('delivery')=='DELIVERED' for r in states.values()),
            total_accounted_tokens=sum(r.get('tokens',0) for r in states.values()),
            prior_accounted_tokens=(plan.get('prior_campaign') or {}).get('prior_accounted_tokens',0),
            wall_seconds=time.monotonic()-started,
            retained_not_started=50-len(states),protocol_sha256=file_digest(root/'campaign_plan.json')))
        publish(root,plan,states,True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('prepare','run','all'))
    p.add_argument('--root',required=True,type=Path);p.add_argument('--catalog',type=Path,default=CATALOG)
    p.add_argument('--prior-campaign',type=Path)
    p.add_argument('--cases',nargs='+',default=list(FIRST_BATCH));a=p.parse_args();root=a.root.absolute()
    if a.action in ('prepare','all'):prepare(root,a.cases,a.catalog,a.prior_campaign)
    if a.action in ('run','all'):run(root)
