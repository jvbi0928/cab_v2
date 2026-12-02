"""Arrange hash-bound native images; layout/resizing only, no image retouching."""
import argparse
import html
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined


def verify_images(folder,review_required=False):
    folder=Path(folder); manifest=load(folder/'render_manifest.json')
    if (manifest['schema']!='bright-native-stills-v1' or manifest['pilot_only'] is not False or
            manifest['geometry_modifiers'] or manifest['smooth_shading'] is not False or manifest['interpolation'] is not False or
            manifest['model_calls']!=0 or manifest['formal_ready'] is not False or manifest['agent_closed_loop_success'] is not False):
        raise ValueError('complete native engineering stills required')
    if manifest['collection_plan_sha256']!=file_digest(folder.parent/'collection_plan.json'): raise ValueError('collection identity changed')
    plan=load(folder.parent/'collection_plan.json')
    entry=next(e for e in plan['entries'] if e['candidate_id']==manifest['candidate_id'])
    if manifest['profile']!=plan['profile']: raise ValueError('presentation profile differs from frozen collection')
    if len(manifest['images'])!=5 or len({i['path'] for i in manifest['images']})!=5 or manifest['images'][0]['path']!='hero.png':
        raise ValueError('one hero plus four distinct process images required')
    for image in manifest['images']:
        if file_digest(confined(folder,image['path']))!=image['sha256']: raise ValueError('rendered image changed')
    source=manifest['provenance']
    if (source['study_root']!=entry['study'] or source['plan_sha256']!=entry['native_plan_sha256'] or
            file_digest(Path(entry['study'])/'plan.json')!=entry['native_plan_sha256'] or
            source['spec']['candidate_id']!=manifest['candidate_id']):
        raise ValueError('native plan or scene identity changed')
    duration=source['spec']['duration']; last=source['spec']['steps']; dt=duration/last
    if manifest['images'][0]['step']!=last: raise ValueError('hero must retain declared final native sample')
    for image in manifest['images']:
        if type(image['step']) is not int or not 0<=image['step']<=last or abs(image['time_s']-image['step']*dt)>1e-12:
            raise ValueError('image sample time differs from native timeline')
    if file_digest(source['source'])!=source['source_sha256'] or file_digest(source['result_path'])!=source['result_sha256']:
        raise ValueError('source evidence changed')
    if source.get('retained_asset_license'):
        license=source['retained_asset_license']
        if file_digest(confined(folder,license['path']))!=license['sha256']: raise ValueError('garment license changed')
    if review_required:
        review=load(folder/'visual_review.json')
        if (review['verdict']!='ACCEPTED_SAMPLED_VISUAL_REVIEW' or review['manifest_sha256']!=file_digest(folder/'render_manifest.json')
                or review['image_sha256']!={i['path']:i['sha256'] for i in manifest['images']}):
            raise ValueError('actual image review missing or unbound')
    return manifest


def contact_sheet(folders,destination,columns=4,tile=400,hero=True):
    from PIL import Image,ImageDraw
    paths=[]
    for folder in folders:
        manifest=load(Path(folder)/'render_manifest.json')
        for item in (manifest['images'][:1] if hero else manifest['images']):
            paths.append((Path(folder)/item['path'],manifest['candidate_id']+' '+Path(folder).name+' / '+item['path']))
    rows=(len(paths)+columns-1)//columns
    canvas=Image.new('RGB',(columns*tile,rows*(tile+26)),(249,250,252)); draw=ImageDraw.Draw(canvas)
    for index,(path,label) in enumerate(paths):
        image=Image.open(str(path)).convert('RGB'); image.thumbnail((tile,tile),Image.LANCZOS)
        x=(index%columns)*tile; y=(index//columns)*(tile+26)
        canvas.paste(image,(x,y)); draw.text((x+8,y+tile+5),label,fill=(25,55,75))
    canvas.save(str(destination))


def review(folder,reason):
    folder=Path(folder).absolute(); manifest=verify_images(folder)
    if not reason.strip(): raise ValueError('actual image findings required')
    immutable_json(folder/'visual_review.json',{'verdict':'ACCEPTED_SAMPLED_VISUAL_REVIEW',
        'manifest_sha256':file_digest(folder/'render_manifest.json'),'image_sha256':{i['path']:i['sha256'] for i in manifest['images']},
        'reason':reason,'reviewer':'engineering assistant after viewing native stills/contact sheet',
        'scope':'Presentation and sampled visual review only, not continuous physical certification.'})


def publish(root):
    root=Path(root).absolute(); root.relative_to(ROOT); plan=load(root/'collection_plan.json'); folders=[]; entries=[]; panels=[]
    if (root/'delivery.json').exists(): raise ValueError('completed collection is immutable')
    if [e['candidate_id'] for e in plan['entries']]!=['S%02d'%i for i in range(1,25)]:
        raise ValueError('complete ordered S01-S24 collection required')
    for entry in plan['entries']:
        cid=entry['candidate_id']; folder=root/cid; manifest=verify_images(folder,True); folders.append(folder)
        if manifest['candidate_id']!=cid: raise ValueError('scene identity differs')
        companion=verify_images(root/'S02_static',True) if cid=='S02' else None
        if companion and (companion['candidate_id']!='S02' or companion['variant']!='static_companion'):
            raise ValueError('S02 stationary companion identity differs')
        sequence=''.join('<figure><a href="{0}"><img src="{0}"></a><figcaption>t = {1:.2f} s</figcaption></figure>'.format(html.escape(i['path']),i['time_s']) for i in manifest['images'][1:])
        old=entry.get('previous_video')
        notes=('<p>双角各一个原生固定点。主图是此前支撑收拢变体：0–0.5 s 每侧向内 7.5 cm，之后保持；不是原位悬挂的替代标签。</p>'
            '<p><a href="../S02_static/hero.png">原位两点悬挂细网格对照</a>（同样保留四张过程图）。</p>' if cid=='S02' else '')
        if cid=='S03': notes+='<p>中央实际固定范围约 10×10 cm，80×80 求解网格，81 个固定点；外围自由。</p>'
        if cid=='S04': notes+='<p>0.30 s 记录后释放右边，左边保留；0.30 s 过程图是释放前状态。</p>'
        if companion:
            notes+='<details><summary>展开原位两点悬挂的细网格过程图</summary><main>'+''.join(
                '<figure><a href="../S02_static/{0}"><img src="../S02_static/{0}"></a><figcaption>原位版 t = {1:.2f} s</figcaption></figure>'.format(
                    html.escape(i['path']),i['time_s']) for i in companion['images'][1:])+'</main></details>'
        license=manifest['provenance'].get('retained_asset_license')
        if license: notes+='<p>服装资产：ARCSim / © 2013 The Regents of the University of California；C-IPC 求解。<a href="LICENSE_ARCSim.txt">完整研究许可及引用要求</a>。</p>'
        page='<!doctype html><meta charset="utf-8"><title>'+cid+' '+html.escape(entry['name'])+'</title><style>body{font:17px sans-serif;background:#fafbfd;color:#173c51;max-width:1300px;margin:30px auto}img{width:100%}main{display:grid;grid-template-columns:repeat(2,1fr)}figure{margin:8px}p{line-height:1.7}.hero{max-width:850px}</style>'
        page+='<a href="../index.html">返回 24 场景总览</a><h1>'+cid+' '+html.escape(entry['name'])+'</h1>'+notes
        page+='<p>1600×1600 亮背景图；原生几何，无平滑、细分或插帧。主图仅按末帧重新取景，下面四张过程图保持固定相机。橙色线/点是实际约束标注，不是新增实体。</p><a href="hero.png"><img class="hero" src="hero.png"></a><main>'+sequence+'</main>'
        if old: page+='<p><a href="'+html.escape(old)+'">此前完整原生动画</a>（保留原灰背景，本次只更新高清静帧）。</p>'
        page+='<p>工程展示，不计为 Agent 自主构建或论文正式结果；不同场景物理时长不同，时间标注均来自原生状态。</p>'
        with (folder/'index.html').open('x',encoding='utf-8') as stream: stream.write(page)
        entries.append({'candidate_id':cid,'path':cid+'/index.html','manifest_sha256':file_digest(folder/'render_manifest.json'),
            'review_sha256':file_digest(folder/'visual_review.json'),'index_sha256':file_digest(folder/'index.html')})
        panels.append('<a href="{0}/index.html"><figure><img loading="lazy" src="{0}/hero.png"><figcaption>{0} {1}</figcaption></figure></a>'.format(cid,html.escape(entry['name'])))
    contact_sheet(folders,root/'S01-S24_overview.png',4,480)
    page='<!doctype html><meta charset="utf-8"><title>S01–S24 亮背景精细场景图册</title><style>body{font:17px sans-serif;background:#fafbfd;color:#173c51;max-width:1600px;margin:30px auto}main{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}figure{margin:0}img{width:100%}a{color:inherit;text-decoration:none}p{line-height:1.7}@media(max-width:800px){main{grid-template-columns:repeat(2,1fr)}}</style>'
    page+='<h1>S01–S24 · 亮背景精细场景图册</h1><p>保留蓝色布料和暖色接触体，单独提亮背景。点击场景查看 1600×1600 原图与四帧过程。S01/S02 新增真实 80×80 求解；S03–S24 复用已核验精细轨迹。</p>'
    page+='<p><a href="S01-S24_overview.png">下载 24 场景总览 PNG</a> · S02 另附原位两角固定对照。主图是各场景实际末帧，不表示已经达到平衡。</p><main>'+''.join(panels)+'</main><p>全部为真实原生几何；本批为工程图册，不作为新 Agent 自主或论文正式结果。</p>'
    with (root/'index.html').open('x',encoding='utf-8') as stream: stream.write(page)
    immutable_json(root/'delivery.json',{'status':'COMPLETE_VERIFIED_REVIEWED','scene_count':len(entries),'extra_static_companion':'S02_static',
        'images':125,'entries':entries,'collection_plan_sha256':file_digest(root/'collection_plan.json'),
        'static_companion_manifest_sha256':file_digest(root/'S02_static/render_manifest.json'),
        'static_companion_review_sha256':file_digest(root/'S02_static/visual_review.json'),
        'overview_sha256':file_digest(root/'S01-S24_overview.png'),'index_sha256':file_digest(root/'index.html'),
        'layout_scope':'Overview only arranges/resizes rendered images; no retouching or fabricated geometry.',
        'model_calls':0,'formal_ready':False,'agent_closed_loop_success':False})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='command')
    q=sub.add_parser('review'); q.add_argument('--folder',required=True); q.add_argument('--reason',required=True)
    q=sub.add_parser('sheet'); q.add_argument('--folders',nargs='+',required=True); q.add_argument('--output',required=True); q.add_argument('--all-images',action='store_true')
    q=sub.add_parser('publish'); q.add_argument('--root',required=True); a=p.parse_args()
    if a.command=='review': review(a.folder,a.reason)
    elif a.command=='sheet':
        output=Path(a.output).absolute(); output.relative_to(ROOT)
        if output.exists(): raise ValueError('new contact sheet required')
        contact_sheet(a.folders,output,5 if a.all_images else 4,320 if a.all_images else 480,not a.all_images)
    elif a.command=='publish': publish(a.root)
    else: p.error('explicit operation required')
