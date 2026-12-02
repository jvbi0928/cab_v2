"""Assemble reviewed bright images from retained editions into one portable atlas.

Copies image bytes unchanged; retains original render manifests and review
receipts. Independent native retry editions stay separate in the evidence tree.
"""
import argparse
import html
import json
import os
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,confined
from tools.publish_gallery_bright import verify_images


def copy_bound(source,target,sha):
    source=Path(source); target=Path(target)
    if file_digest(source)!=sha: raise ValueError('source changed before copy')
    with source.open('rb') as original,target.open('xb') as destination:
        while True:
            block=original.read(1024*1024)
            if not block: break
            destination.write(block)
    if file_digest(target)!=sha or file_digest(source)!=sha: raise ValueError('copy verification failed')


def scene_page(cid,name,images,video=None,static_images=None,licensed=False):
    panels=''.join('<figure><a href="{0}"><img src="{0}"></a><figcaption>t = {1:.2f} s · 原生第 {2} 步</figcaption></figure>'.format(
        html.escape(i['path']),i['time_s'],i['step']) for i in images[1:])
    notes={
        'S01':'80×80 实际求解网格；完整固定一条边，其他节点自由。材料与重力未改。',
        'S02':'80×80，左右上角各一个钉点。主图采用此前的支撑收拢变体：0–0.5 s 每侧向内 7.5 cm，然后保持；另附原位两点版，二者不混作同一任务。这一细网格结果的褶皱主要集中于角点附近，中部较平整；未额外调参制造褶皱，不宣称已达到网格收敛或与粗版形态相同。',
        'S03':'80×80，中央实际固定范围约 10×10 cm，81 个固定点；外围自由。',
        'S04':'80×80，初始左右两条边固定；0.30 s 记录后释放右侧，左侧保留。0.30 s 图片明确是释放前状态。释放后的末态与 S01 单边悬垂外观相近，区别在于这里先固定两边、再释放一边的过程，不是重复使用 S01。',
        'S13':'当前原生摩擦设置下滑动较小；保留真实状态，不宣称已标定摩擦精度。',
        'S17':'固定底层 + 五层自由布 + 自由下落四面体弹性球；主图按末帧取景，过程图覆盖初始、冲击和回弹。',
        'S18':'预设轨迹压头，不是自由下落弹性球；当前薄层组合的压陷较小。',
        'S19':'两个自由错位布层中有一层后期滑落；不是稳定双层叠放。',
        'S20':'中层深蓝、下层紫色、上层青绿。颜色只区分物体身份，实际轨迹不变。',
        'S22':'服装披覆于程序化上半身代理，不是人体扫描。',
        'S23':'衣袖自由变形，手臂是局部弯曲的预设非刚性表面；不是整只手臂刚体平移。',
        'S24':'球、圆角盒、圆柱是程序化日常形状代理，不是商品扫描素材。'}
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>'+cid+' '+html.escape(name)+'</title>'
    page+='<style>body{font:17px sans-serif;background:#fafbfd;color:#173c51;max-width:1300px;margin:30px auto}p{line-height:1.7}main{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}figure{margin:0}img{width:100%}.hero{max-width:900px}a{color:#245f80}@media(max-width:650px){main{grid-template-columns:1fr}}</style>'
    page+='<a href="../index.html">← 返回 24 场景总览</a><h1>'+cid+' '+html.escape(name)+'</h1><p>'+html.escape(notes.get(cid,''))+'</p>'
    page+='<p>1600×1600 原图。主体配色保留，背景提亮；主图仅按真实末帧调整相机，过程图使用固定相机。无几何平滑、细分、增厚或插帧；橙色线/点只标注实际受约束节点。</p>'
    page+='<a href="hero.png"><img class="hero" src="hero.png"></a><h2>原生过程图</h2><main>'+panels+'</main>'
    if static_images:
        page+='<h2>原位两点悬挂对照</h2><p>两角保持原位，dt=0.02 s；与主图收拢版 dt=0.01 s 分开标记。</p><main>'+''.join(
            '<figure><a href="static/{0}"><img src="static/{0}"></a><figcaption>原位版 t = {1:.2f} s</figcaption></figure>'.format(html.escape(i['path']),i['time_s']) for i in static_images)+'</main>'
    if video: page+='<p><a href="'+html.escape(video)+'">此前完整原生动画</a>（旧背景保留，本次更新高清静帧；链接依赖本机原实验目录）。</p>'
    if licensed:
        page+='<p>服装资产：ARCSim，© 2013 The Regents of the University of California。研究许可：<a href="LICENSE_ARCSim.txt">全文</a>。引用：Narain, Samii &amp; O’Brien (2012), Adaptive Anisotropic Remeshing for Cloth Simulation；Narain, Pfaff &amp; O’Brien (2013), Folding and Crumpling Adaptive Sheets。仿真由 C-IPC 执行。</p>'
    page+='<p><a href="source.json">来源与文件校验记录</a>。本轮为工程展示，不计作新 Agent 自主构建或论文正式结果；末帧不代表平衡，画面不能认证连续无穿透或实物材料精度。</p></html>'
    return page


def assemble(base,retry,output):
    base=Path(base).absolute(); retry=Path(retry).absolute(); output=Path(output).absolute(); output.relative_to(ROOT)
    if output.exists() or any(p.is_symlink() for p in (output,)+tuple(output.parents)): raise ValueError('new nonredirected final atlas required')
    plan=load(base/'collection_plan.json'); entries=plan['entries']
    if [e['candidate_id'] for e in entries]!=['S%02d'%i for i in range(1,25)]: raise ValueError('all 24 ordered scenes required')
    ready=[]
    # Validate every scene and companion BEFORE creating a purported delivery.
    for entry in entries:
        cid=entry['candidate_id']; source=(retry if cid=='S02' else base)/cid
        manifest=verify_images(source,True)
        if manifest['candidate_id']!=cid or manifest['variant']!='main': raise ValueError('wrong main scene identity')
        ready.append((entry,source,manifest))
    companion=verify_images(base/'S02_static',True)
    if companion['candidate_id']!='S02' or companion['variant']!='static_companion': raise ValueError('wrong S02 companion')
    needed=sum((source/i['path']).stat().st_size for _,source,m in ready for i in m['images'])
    needed+=sum((base/'S02_static'/i['path']).stat().st_size for i in companion['images'])
    free=os.statvfs(str(ROOT))
    if free.f_bavail*free.f_frsize<needed+512*1024**2: raise ValueError('insufficient disk reserve for verified image assembly')
    output.mkdir(parents=True); published=[]; copied=0
    def export(source,manifest,destination):
        nonlocal copied
        destination.mkdir(parents=True)
        for item in manifest['images']:
            copy_bound(confined(source,item['path']),destination/item['path'],item['sha256']); copied+=1
        for name,target in (('render_manifest.json','source_render_manifest.json'),('visual_review.json','source_visual_review.json')):
            copy_bound(source/name,destination/target,file_digest(source/name))
        license=manifest['provenance'].get('retained_asset_license')
        if license: copy_bound(confined(source,license['path']),destination/license['path'],license['sha256'])
        immutable_json(destination/'source.json',{'original_render_directory':str(source),
            'original_render_manifest_sha256':file_digest(source/'render_manifest.json'),
            'original_visual_review_sha256':file_digest(source/'visual_review.json'),
            'native_source':manifest['provenance'],'images':manifest['images'],
            'operation':'Byte-for-byte verified copies; no pixel edits or rerendering during assembly.'})
    for entry,source,manifest in ready:
        cid=entry['candidate_id']; destination=output/cid; export(source,manifest,destination)
        if cid=='S02': export(base/'S02_static',companion,destination/'static')
        video=entry.get('previous_video')
        if cid=='S03': video=str(ROOT/'output/s03_resolution_preview_20261009_001/s03_mesh80_native.mp4')
        if cid=='S04': video=str(ROOT/'output/s04_release_preview_20261009_002/s04_release_native.mp4')
        page=scene_page(cid,entry['name'],manifest['images'],video,companion['images'] if cid=='S02' else None,bool(manifest['provenance'].get('retained_asset_license')))
        with (destination/'index.html').open('x',encoding='utf-8') as stream: stream.write(page)
        published.append({'candidate_id':cid,'name':entry['name'],'source_directory':str(source),
            'source_manifest_sha256':file_digest(source/'render_manifest.json'),'review_sha256':file_digest(source/'visual_review.json'),
            'source_record_sha256':file_digest(destination/'source.json'),'index_sha256':file_digest(destination/'index.html')})
    from PIL import Image,ImageDraw,ImageFont
    tile=600; caption=54; canvas=Image.new('RGB',(tile*4,(tile+caption)*6),(250,251,253)); draw=ImageDraw.Draw(canvas)
    font=ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',23)
    for i,entry in enumerate(entries):
        image=Image.open(str(output/entry['candidate_id']/'hero.png')).convert('RGB'); image.thumbnail((tile,tile),Image.LANCZOS)
        x=(i%4)*tile; y=(i//4)*(tile+caption); canvas.paste(image,(x,y))
        draw.text((x+15,y+tile+10),entry['candidate_id']+'  '+entry['name'],font=font,fill=(25,55,75))
    canvas.save(str(output/'S01-S24_overview.png'))
    cards=''.join('<a href="{0}/index.html"><figure><img loading="lazy" src="{0}/hero.png"><figcaption>{0} {1}</figcaption></figure></a>'.format(e['candidate_id'],html.escape(e['name'])) for e in entries)
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>S01–S24 亮背景精细场景图册</title><style>body{font:17px sans-serif;background:#fafbfd;color:#173c51;max-width:1600px;margin:30px auto}main{display:grid;grid-template-columns:repeat(4,1fr);gap:18px}figure{margin:0}img{width:100%}a{color:inherit;text-decoration:none}p{line-height:1.7}@media(max-width:800px){main{grid-template-columns:repeat(2,1fr)}}</style>'
    page+='<h1>S01–S24 · 亮背景精细场景图册</h1><p>24 个场景，125 张 1600×1600 原图：每场景一张主图、四张过程图，S02 另附原位两点版。点击场景查看过程和来源。</p>'
    page+='<p><a href="S01-S24_overview.png">打开 / 保存 24 场景总览 PNG（2400×3924）</a> · <a href="delivery.json">交付清单</a></p>'
    page+='<p>S01/S02 新做 80×80 原生求解；S03/S04 保留已接受的 80×80 轨迹并提升出图质量。主体配色保留，背景单独提亮，几何没有平滑、细分或插帧。</p><main>'+cards+'</main>'
    page+='<p>原灰背景图片和完整动画保留。此图册是工程展示，不计为新 Agent 自主构建或论文正式结果；各图的原生时刻已标注，末帧不等于静态平衡。</p></html>'
    with (output/'index.html').open('x',encoding='utf-8') as stream: stream.write(page)
    inventory={p.relative_to(output).as_posix():file_digest(p) for p in sorted(output.rglob('*')) if p.is_file()}
    immutable_json(output/'delivery.json',{'status':'COMPLETE_VERIFIED_REVIEWED','scene_count':24,'native_still_image_count':copied,
        'entries':published,'files':inventory,'assembler_source_sha256':file_digest(__file__),
        'companion_source_directory':str(base/'S02_static'),
        'companion_manifest_sha256':file_digest(base/'S02_static/render_manifest.json'),
        'companion_review_sha256':file_digest(base/'S02_static/visual_review.json'),
        'model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,
        'scope':'All image bytes verified and visually reviewed; assembly only copies/layouts. No new physical certification.'})
    return audit(output)


def audit(output):
    output=Path(output).absolute(); delivery=load(output/'delivery.json')
    if delivery['scene_count']!=24 or delivery['native_still_image_count']!=125: raise ValueError('incomplete atlas')
    for name,sha in delivery['files'].items():
        if file_digest(confined(output,name))!=sha: raise ValueError('delivered file changed: '+name)
    for entry in delivery['entries']:
        source=Path(entry['source_directory']); verify_images(source,True)
        if file_digest(source/'render_manifest.json')!=entry['source_manifest_sha256'] or file_digest(source/'visual_review.json')!=entry['review_sha256']:
            raise ValueError('original render/review chain changed')
    companion=Path(delivery['companion_source_directory']); verify_images(companion,True)
    if file_digest(companion/'render_manifest.json')!=delivery['companion_manifest_sha256'] or file_digest(companion/'visual_review.json')!=delivery['companion_review_sha256']:
        raise ValueError('original stationary companion evidence changed')
    return {'status':'COMPLETE_VERIFIED_REVIEWED','scenes':24,'native_stills':125,'root':str(output)}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--base'); p.add_argument('--retry'); p.add_argument('--output',required=True); p.add_argument('--audit',action='store_true'); a=p.parse_args()
    result=audit(a.output) if a.audit else assemble(a.base,a.retry,a.output)
    print(json.dumps(result),flush=True)
