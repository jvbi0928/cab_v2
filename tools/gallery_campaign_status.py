"""Maintain a transparent gallery queue from immutable native result files."""
import argparse
import csv
import html
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined

REGISTRY=ROOT/'output/experiment_handoff_20261008/source/experiment_execution_20261008/registry/scenario_candidates.csv'


def refresh(root):
    root=Path(root).absolute(); root.relative_to(ROOT)
    if any(p.is_symlink() for p in (root,)+tuple(root.parents)): raise ValueError('nonredirected campaign root required')
    root.mkdir(parents=True,exist_ok=True)
    if not (root/'authority.json').exists():
        immutable_json(root/'authority.json',{'schema_version':'gallery-continuation-authority-v1',
            'instruction':'User explicitly requested S05 then all remaining scenes without intermediate questions; archive completed old outputs to 308GB volume when needed.',
            'scope':'owner-authored engineering gallery, no new paid framework model calls implied',
            'starting_scene':'S05','last_scene':'S24','default_cloth_resolution':[80,80],
            'registry_path':str(REGISTRY),'registry_sha256':file_digest(REGISTRY),
            'split_policy':'Any scenario actually debugged here becomes development-exposed. Preserve original split proposal; do not count as untouched confirmatory or transfer holdout.',
            'archive_policy':'Copy completed inactive outputs, verify hashes before reclaiming local space; never move active solver/code/assets or discard failures.'})
    with REGISTRY.open(encoding='utf-8-sig',newline='') as stream: candidates=list(csv.DictReader(stream))
    entries=[]
    for row in candidates:
        cid=row['candidate_id']; attempts=[]; previews=[]; unfinished=[]; rejected=[]
        for failurepath in sorted((ROOT/'output').glob(cid.lower()+'_contact_*/attempt_failure.json')):
            if (failurepath.parent/'result.json').exists(): continue
            failure=load(failurepath); specpath=failurepath.parent/'specification.json'
            attempts.append({'root':str(failurepath.parent),'status':failure.get('status','PREPARATION_FAILED'),
                'resolution':load(specpath)['segments'] if specpath.exists() else None,
                'failure_sha256':file_digest(failurepath),'stage':'pre_native_preparation','reason':failure.get('reason')})
        for specpath in sorted((ROOT/'output').glob(cid.lower()+'_contact_*/specification.json')):
            if not any((specpath.parent/name).exists() for name in ('plan.json','result.json','attempt_failure.json')):
                unfinished.append({'root':str(specpath.parent),'state':'PREPARATION_NO_PLAN_OR_TERMINAL',
                    'note':'A specification alone does not establish completed production or native execution.'})
        for path in sorted((ROOT/'output').glob(cid.lower()+'_contact_*/plan.json')):
            if not (path.parent/'result.json').exists():
                plan=load(path)
                exports=[int(mesh.stem[5:]) for mesh in (path.parent/'execution/native').glob('shell*.obj') if mesh.stem[5:].isdigit()]
                unfinished.append({'root':str(path.parent),'state':'STARTED_NO_TERMINAL_RESULT',
                    'last_exported_step':max(exports) if exports else None,'expected_steps':plan['spec']['steps'],
                    'note':'Export-file progress only, not final checking or proof of current liveness. A frozen plan alone does not establish success.'})
        for resultpath in sorted((ROOT/'output').glob(cid.lower()+'_contact_*/result.json')):
            result=load(resultpath)
            attempts.append({'root':str(resultpath.parent),'status':result['status'],
                'resolution':load(resultpath.parent/'plan.json')['spec']['segments'],
                'native_frame_count':result.get('native_frame_count'),'wall_seconds':result.get('wall_seconds'),
                'result_sha256':file_digest(resultpath),'stage':'native_execution'})
        for path in sorted((ROOT/'output').glob(cid.lower()+'_gallery_preview_*/render_manifest.json')):
            manifest=load(path)
            if manifest.get('candidate_id')==cid and file_digest(path.parent/'index.html')==manifest['index_sha256']:
                review_path=path.parent/'visual_review.json'
                item={'path':str(path.parent/'index.html'),'manifest_sha256':file_digest(path),
                    'fine_resolution':manifest['provenance']['spec']['segments']==80,'visual_review_accepted':False}
                if review_path.exists() and load(review_path)['verdict']=='REJECTED_FOR_REQUESTED_GALLERY_EFFECT':
                    rejected.append(dict(item,review_sha256=file_digest(review_path)))
                else:
                    if review_path.exists():
                        review=load(review_path)
                        item['visual_review_accepted']=(review.get('verdict')=='ACCEPTED_SAMPLED_VISUAL_REVIEW' and
                            review.get('manifest_sha256')==file_digest(path))
                    if item['visual_review_accepted'] and manifest.get('frames'):
                        frame=manifest['frames'][-1]
                        image_path=confined(path.parent,frame['path'])
                        if file_digest(image_path)==frame['sha256']:
                            item['thumbnail']={'path':str(image_path),'sha256':frame['sha256'],
                                'step':frame['step'],'time_s':frame['time_s']}
                        else:
                            item['visual_review_accepted']=False
                            item['integrity_warning']='Published final-frame bytes differ from the reviewed render manifest.'
                    previews.append(item)
        state=('PREVIOUSLY_REVIEWED' if int(cid[1:])<5 else 'GALLERY_READY' if any(p['fine_resolution'] and p['visual_review_accepted'] for p in previews) else
            'RENDERED_AWAITING_VISUAL_REVIEW' if previews else
            'VISUAL_REVISION_REQUIRED' if rejected else
            'NATIVE_PASS_AWAITING_RENDER' if any(a['status']=='PASS' and a['resolution']==80 for a in attempts) else
            'DEVELOPMENT_IN_PROGRESS' if attempts or unfinished else 'PENDING_NOT_CLAIMED_COMPLETE')
        entries.append({'candidate_id':cid,'name':row['name'],'state':state,'attempts':attempts,'unfinished_attempts':unfinished,'previews':previews,'rejected_previews':rejected,
            'holdout_eligible_after_this_development':False if attempts or unfinished else None})
    stamp=time.strftime('%Y%m%d_%H%M%S')
    snapshot=root/('status_'+stamp+'.json')
    if snapshot.exists(): snapshot=root/('status_'+stamp+'_'+str(time.time_ns() if hasattr(time,'time_ns') else int(time.time()*1e9))+'.json')
    immutable_json(snapshot,{'formal_ready':False,'agent_closed_loop_success':False,'entries':entries})
    rows=[]
    state_labels={'PREVIOUSLY_REVIEWED':'前轮已核看，本轮不重做','GALLERY_READY':'已就绪：精细仿真与画面核看完成',
        'RENDERED_AWAITING_VISUAL_REVIEW':'已出图，待实际核看','VISUAL_REVISION_REQUIRED':'画面表现待修订',
        'NATIVE_PASS_AWAITING_RENDER':'精细原生检查通过，待出图','DEVELOPMENT_IN_PROGRESS':'已有开发记录，精细版尚未完成',
        'PENDING_NOT_CLAIMED_COMPLETE':'待构建，尚无完成记录'}
    for entry in entries:
        accepted=[p for p in entry['previews'] if p['fine_resolution'] and p['visual_review_accepted']]
        visible=accepted or entry['previews']
        link=visible[-1]['path'] if visible else None
        label=html.escape(entry['candidate_id']+' '+entry['name'])
        if link: label='<a href="'+html.escape(link)+'">'+label+'</a>'
        thumbnail=accepted[-1].get('thumbnail') if accepted else None
        image_cell=('<a href="'+html.escape(link)+'"><img loading="lazy" width="160" height="160" src="'+
            html.escape(thumbnail['path'])+'" alt="'+html.escape(entry['candidate_id'])+' 原生末帧"></a><br>'+
            ('原生 t = %.2f s'%thumbnail['time_s'])) if thumbnail else '尚无本轮已核看精细图'
        progress=''
        if entry['unfinished_attempts']:
            latest=entry['unfinished_attempts'][-1]
            if latest.get('last_exported_step') is not None:
                progress='<br>最新尝试已导出第 '+str(latest['last_exported_step'])+'/'+str(latest['expected_steps'])+' 步（待最终检查）'
        rows.append('<tr><td>'+label+'</td><td>'+image_cell+'</td><td>'+html.escape(state_labels[entry['state']])+progress+'</td><td>'+str(len(entry['attempts']))+'</td></tr>')
    page=('<!doctype html><meta charset="utf-8"><title>ClothBench 场景进度</title>'
        '<style>body{font:17px sans-serif;max-width:1100px;margin:32px auto}td,th{padding:12px;text-align:left;border-bottom:1px solid #ddd}</style>'
        '<h1>场景展示集：逐项推进</h1><p>本轮为工程开发；PENDING 不表示完成，失败记录保留，不计作 Agent 自主成功或盲测。</p>'
        '<p>本页更新于 '+time.strftime('%Y-%m-%d %H:%M:%S %Z')+'。步数是生成本页时的文件快照，不代表最终检查通过。</p>'
        '<p>缩略图直接取自已核看的精细原生动画末帧；点击查看完整动画。末帧不代表静止平衡，未完成场景不使用示意图冒充结果。</p>'
        '<table><tr><th>场景</th><th>实际末帧</th><th>状态</th><th>已终结尝试（含预检）</th></tr>'+''.join(rows)+'</table>')
    (root/'index.html').write_text(page,encoding='utf-8')
    return entries


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',default=str(ROOT/'output/cipc_gallery_campaign_20261009_001'))
    args=p.parse_args(); entries=refresh(args.root)
    print([(e['candidate_id'],e['state']) for e in entries])
