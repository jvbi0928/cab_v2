"""Assemble settled development evidence, retaining failed trials and real videos.

Read-only with respect to campaign inputs. Writes only a fresh report directory;
no geometry copying, uploading, outcome relabeling, or model-answer replay.
"""
import argparse
import csv
import html
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from tools.report_catalog_nl_campaign import summarize
from tools.run_catalog_nl_campaign import CASES


def collect(campaigns):
    roots=[Path(p).absolute() for p in campaigns]
    if not roots or len(set(roots))!=len(roots) or any(p!=p.resolve() for p in roots):
        raise ValueError('unique canonical settled campaigns required')
    records=[];campaign_evidence={}
    for root in roots:
        plan=load(root/'campaign_plan.json');result=load(root/'campaign_result.json')
        campaign_evidence[str(root)]={name:file_digest(root/name) for name in ('campaign_plan.json','campaign_result.json')}
        for row in result['cases']:
            name=row['case_id']
            if name not in {c[0] for c in CASES}:raise ValueError('unregistered case id in campaign')
            case=root/name;record=summarize(case);source=root/'inputs'/(name+'.txt')
            if record['status']!=row['status'] or file_digest(source)!=plan['input_hashes'][name] or source.read_text().strip()!=record['original_text']:
                raise ValueError('campaign/prompt/terminal mismatch')
            record.update(run_directory=str(case),created_at=load(case/'authority.json')['created_at'])
            for name in ('frozen_sources.zip','frozen_sources.json'):
                if (case/name).exists():record['evidence'][str(case/name)]=file_digest(case/name)
            records.append(record)
    if len({r['trial_id'] for r in records})!=len(records):raise ValueError('ambiguous trial ids')
    return sorted(records,key=lambda r:(r['created_at'],r['trial_id'])),campaign_evidence


def select_cases(records):
    selected={}
    for row in records:
        old=selected.get(row['case_id'])
        if old is None or row['status']=='ACCEPTED' or old['status']!='ACCEPTED':selected[row['case_id']]=row
    return selected


def assemble(campaigns,output):
    output=Path(output).absolute()
    if output.exists() or output!=output.resolve():raise ValueError('fresh canonical report directory required')
    records,evidence=collect(campaigns);selected=select_cases(records)
    complete=all(row.get('token_usage_complete') for row in records)
    totals=dict(attempts=len(records),accepted_attempts=sum(r['status']=='ACCEPTED' for r in records),
        requested_cases=len(CASES),accepted_cases=sum(r['status']=='ACCEPTED' for r in selected.values()),
        accounted_tokens=sum(r['accounted_tokens'] for r in records),
        confirmed_tokens=sum(r['confirmed_tokens'] for r in records) if complete else None,
        confirmed_tokens_in_complete_trials=sum(r['confirmed_tokens'] for r in records if r.get('token_usage_complete')),
        token_usage_complete=complete)
    output.mkdir(parents=True);(output/'supplement_inputs').mkdir()
    limitations=[
        'Development/calibration trials, not held-out evaluations or an unbiased success rate.',
        'Registered designs, one projected wm2 body, CIPC and Rumba80 only; not arbitrary garment/body support.',
        'Acceptance is the declared engineering checks, not proof of physical ground truth or aesthetic fit.',
        'Failed attempts remain in all_attempts; the gallery chooses accepted trials without deleting failures.',
        'Unknown interrupted token tails remain unknown. Accounted reservations are not exact actual consumption.',
        'Token totals cover framework ledger calls, not the supervising Codex conversation or independently verified billing.',
        'Original text is the scene input; configured generators, profiles and default policies are implementation inputs.',
        'Body/motion/generator licenses and local paths need review before a public paper supplement. No uploads performed.',
    ]
    immutable_json(output/'all_attempts.json',dict(records=records,totals=totals,campaign_evidence=evidence,
        assembler_sha256=file_digest(__file__),reporter_sha256=file_digest(ROOT/'tools/report_catalog_nl_campaign.py'),
        limitations=limitations))
    columns=['trial_id','case_id','status','model_calls','accounted_tokens','confirmed_tokens','token_usage_complete',
        'actual_motion_steps','continuous_stable_seconds','motion_seam_peak_mm','motion_frames_over_2mm',
        'body_coordinate_error_peak_mm','body_intersections','cloth_intersections','error','run_directory']
    with (output/'all_attempts.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore');writer.writeheader();writer.writerows(records)
    compact_files=('normalized_plan.json','compiled_proposal.json','primary_provenance.json','independent_provenance.json',
        'native_binding.json','production/garment_dimensions.json','production/body_profile_receipt.json',
        'production/production_receipt.json','workflow_acceptance.json')
    for record in records:
        case=Path(record['run_directory']);documents={}
        for name in compact_files:
            p=case/name
            if p.is_file():
                if p.stat().st_size>2*1024**2:raise ValueError('unexpected bulky supplement document: '+name)
                documents[name]=load(p)
        immutable_json(output/'supplement_inputs'/(record['trial_id']+'.json'),dict(record=record,documents=documents))
    def link(path):return html.escape(os.path.relpath(str(path),str(output)),quote=True)
    page=['<!doctype html><meta charset="utf-8"><title>组合服装自然语言实验</title>',
        '<style>body{max-width:1100px;margin:40px auto;background:#fafafa;color:#222;font:16px sans-serif}video{max-width:100%}td,th{padding:8px;border:1px solid #ddd}table{border-collapse:collapse}pre{white-space:pre-wrap}section{padding:20px;background:white;margin:20px 0}</style>',
        '<h1>六组组合服装：自然语言全流程开发实验</h1>',
        '<p>视频来自实际原生动作帧，无插帧、修形或旧服装复用。80个原生步对应3.2秒仿真；慢放视频为16秒。</p>',
        '<p>这是登记版型、同一人体/动作/求解器下的工程试验，不代表任意服装能力或无偏成功率。跨轮代码修复属于开发维护，不冒称模型在旧轮次中自动修好了框架。</p>',
        '<p><a href="all_attempts.csv">全部尝试 CSV</a> · <a href="all_attempts.json">完整账本与证据索引</a></p>']
    for name,upper,lower in CASES:
        row=selected.get(name)
        page.append('<section><h2>'+html.escape(upper+'＋'+lower)+'</h2>')
        if row is None:page.append('<p>尚无终结结果</p></section>');continue
        case=Path(row['run_directory']);page.append('<p>'+html.escape(row['trial_id']+' — '+row['status'])+'</p>')
        if (case/'delivery/receipt.json').is_file():
            page.append('<video controls preload="metadata" width="700" src="'+link(case/'delivery/slow5x.mp4')+'"></video>')
            page.append('<p><a href="'+link(case/'delivery/original.mp4')+'">原速视频</a> · <a href="'+link(case/'delivery/slow5x.mp4')+'">五倍慢放</a></p>')
        page.append('<p><a href="supplement_inputs/'+html.escape(row['trial_id'],quote=True)+'.json">原文、提取参数、检查声明及来源</a></p>')
        page.append('<details><summary>原始自然语言</summary><pre>'+html.escape(row['original_text'])+'</pre></details></section>')
    page.append('<h2>全部尝试（包括失败，不删除）</h2><table><tr><th>轮次</th><th>状态</th><th>记账 token</th><th>精确回报完整</th><th>错误</th></tr>')
    for row in records:
        page.append('<tr>'+''.join('<td>'+html.escape(str(row.get(key,'')))+'</td>' for key in ('trial_id','status','accounted_tokens','token_usage_complete','error'))+'</tr>')
    page.append('</table><h2>范围说明</h2><ul>'+''.join('<li>'+html.escape(x)+'</li>' for x in limitations)+'</ul>')
    with (output/'index.html').open('x',encoding='utf-8') as stream:stream.write('\n'.join(page))
    return dict(output=str(output),totals=totals)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--campaigns',nargs='+',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();print(json.dumps(assemble(args.campaigns,args.output),ensure_ascii=False))
