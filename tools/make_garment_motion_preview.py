"""Local, no-interpolation playback of hash-bound rendered native frames."""
import argparse
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from tools.render_cipc_sewing import workflow_evidence


def verified_scope(data):
    sources=data['source']
    if not sources or any(file_digest(p)!=sha for p,sha in sources.items()):
        raise ValueError('render source changed')
    requests=[Path(p) for p in sources if Path(p).name=='request.json']
    if len(requests)!=1:raise ValueError('one native request source required')
    evidence=workflow_evidence(requests[0].parent)
    if evidence and any(sources.get(p)!=sha for p,sha in evidence.items()):
        raise ValueError('acceptance was not bound by renderer')
    expected=('Registered autonomous-NL workflow engineering preview; not formal scientific acceptance'
              if evidence else 'Engineering sewing preview, NOT accepted garment or NL autonomy')
    if data.get('scope')!=expected:raise ValueError('render scope disagrees with retained evidence')
    return bool(evidence)


def make(root,name='motion'):
    if not name or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789_' for c in name):raise ValueError('simple local output name required')
    root=Path(root).resolve();manifest=root/'manifest.json'
    data=json.loads(manifest.read_text());items=data['images']
    accepted=verified_scope(data)
    if len(items)<2:raise ValueError('multiple completed motion frames required')
    dt=items[1]['time_s']-items[0]['time_s']
    if dt<=0:raise ValueError('invalid frame interval')
    for i,item in enumerate(items):
        path=root/item['path']
        if path.parent!=root or path.suffix!='.png' or file_digest(path)!=item['sha256']:raise ValueError('rendered frame changed')
        if item['phase']!='body_motion' or not item['motion_frame']:raise ValueError('native motion frame required')
        if i and (item['step']!=items[i-1]['step']+1 or abs(item['time_s']-items[i-1]['time_s']-dt)>1e-9 or
                item['motion_frame']['source_frame']!=items[i-1]['motion_frame']['source_frame']+1):
            raise ValueError('missing/nonuniform motion frame; no interpolation allowed')
    frames=[dict(path=x['path'],step=x['step'],time=x['time_s'],source=x['motion_frame']['source_frame'],gap=x['seam_max_m']*1000) for x in items]
    encoded=json.dumps(frames).replace('</','<\\/')
    page='''<!doctype html><meta charset="utf-8"><title>真实原生服装动作</title>
<style>body{font:18px sans-serif;max-width:980px;margin:20px auto;background:white;color:#20323c}img{width:min(100%,760px)}button,select{font:inherit}input{width:95%}</style>
<h1>真实原生服装动作</h1><p>同一次连续仿真的完成帧；没有插帧、平滑修形或几何替换。默认慢放 5 倍。SCOPE_TEXT</p>
<button id="toggle">播放</button> <select id="speed"><option value="0.2">5 倍慢放</option><option value="1">原速（浏览器卡顿可能延时）</option></select>
<p id="caption"></p><img id="frame"><p><input id="slider" type="range" min="0" step="1" value="0"></p>
<p><a href="index.html">全部帧图册</a></p>
<script>
const frames=FRAMES, dt=DT; let playing=false, index=0, previous=0;
const image=document.getElementById('frame'), slider=document.getElementById('slider'), caption=document.getElementById('caption'), button=document.getElementById('toggle'), speed=document.getElementById('speed');
slider.max=frames.length-1;frames.forEach(f=>{const preload=new Image();preload.src=f.path;});
function show(i){index=i;const f=frames[i];image.src=f.path;slider.value=i;caption.textContent=`原生步 ${f.step}；源动作帧 ${f.source}；仿真时刻 ${f.time.toFixed(2)} s；最大缝口 ${f.gap.toFixed(3)} mm`;}
button.onclick=()=>{playing=!playing;previous=performance.now();button.textContent=playing?'暂停':'播放';};
slider.oninput=()=>{playing=false;button.textContent='播放';show(Number(slider.value));};
speed.onchange=()=>{previous=performance.now();};
function tick(now){const interval=dt*1000/Number(speed.value);if(playing && now-previous>=interval){show((index+1)%frames.length);previous+=interval;if(now-previous>interval)previous=now;}requestAnimationFrame(tick);}
show(0);requestAnimationFrame(tick);
</script>'''.replace('FRAMES',encoded).replace('DT',repr(dt)).replace('SCOPE_TEXT',
        '本次自然语言自主流程已通过注册的工程检查；不代表任意服装能力或正式论文认证。' if accepted else
        '工程验证，不是已验收的自然语言自主试验。')
    target=root/(name+'.html')
    with target.open('x',encoding='utf-8') as stream:stream.write(page)
    immutable_json(root/(name+'_manifest.json'),dict(renderer_manifest_sha256=file_digest(manifest),
        preview_sha256=file_digest(target),generator_sha256=file_digest(__file__),frames=len(items),
        actual_step_seconds=dt,interpolation=False,default_playback_speed=.2,scope=data['scope']))
    print(str(target))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);p.add_argument('--name',default='motion')
    a=p.parse_args();make(a.root,a.name)
