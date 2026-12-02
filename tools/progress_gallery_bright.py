"""Live presentation progress, explicitly distinct from completed delivery."""
import argparse
import html
import os
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest
from clothbenchagent.contracts.strict_io import load


def refresh(root,retry=None):
    root=Path(root).absolute(); root.relative_to(ROOT); plan=load(root/'collection_plan.json'); panels=[]; rendered=reviewed=0
    for entry in plan['entries']:
        cid=entry['candidate_id']; folder=root/cid; manifest_path=folder/'render_manifest.json'; content='正在准备 / 尚未完成'
        if cid=='S02' and retry is not None and (Path(retry)/cid/'render_manifest.json').exists():
            folder=Path(retry).absolute()/cid; folder.relative_to(ROOT); manifest_path=folder/'render_manifest.json'
        link=os.path.relpath(str(folder),str(root))
        if manifest_path.exists():
            manifest=load(manifest_path); frames=manifest['images']
            if any(file_digest(folder/f['path'])!=f['sha256'] for f in frames): raise ValueError('published image changed')
            rendered+=1; accepted=False
            if (folder/'visual_review.json').exists():
                review=load(folder/'visual_review.json')
                accepted=review['verdict']=='ACCEPTED_SAMPLED_VISUAL_REVIEW' and review['manifest_sha256']==file_digest(manifest_path)
            reviewed+=int(accepted)
            content='<a href="{0}/hero.png"><img src="{0}/hero.png"></a><p>{1}</p>'.format(html.escape(link),'已核看高清图' if accepted else '已出图，待核看')
            content+=' · '.join('<a href="{0}/{1}">{2:.2f}s</a>'.format(html.escape(link),html.escape(f['path']),f['time_s']) for f in frames[1:])
        panels.append('<section><h2>'+cid+' '+html.escape(entry['name'])+'</h2>'+content+'</section>')
    page='<!doctype html><meta charset="utf-8"><title>亮背景图册制作进度</title><style>body{font:17px sans-serif;background:#fafbfd;color:#173c51;max-width:1500px;margin:28px auto}main{display:grid;grid-template-columns:repeat(4,1fr);gap:15px}img{width:100%}h2{font-size:18px}section{padding:10px;background:white}@media(max-width:800px){main{grid-template-columns:repeat(2,1fr)}}</style>'
    page+='<h1>亮背景精细图册 · 制作中</h1><p>更新时间 '+time.strftime('%Y-%m-%d %H:%M:%S %Z')+'；24 场景中已出图 '+str(rendered)+'，已核看 '+str(reviewed)+'。此页不是最终完成凭证。</p><main>'+''.join(panels)+'</main>'
    (root/'progress.html').write_text(page,encoding='utf-8'); print({'rendered':rendered,'reviewed':reviewed})


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--root',required=True); p.add_argument('--retry'); a=p.parse_args(); refresh(a.root,a.retry)
