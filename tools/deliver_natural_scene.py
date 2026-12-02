"""Stream hash-bound native geometry into local bright HTML playback.

No web dependencies, geometry smoothing, frame interpolation or outcome edits.
"""
import argparse
import html
import itertools
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json,digest
from clothbenchagent.contracts.strict_io import load,loads
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.render_cipc_gallery import surface_groups


def source(root):
    result=load(root/'result.json');plan=load(root/'normalized_plan.json')
    card=load(root/'construction/scene_run/run_card.json')
    if result['status']!='ACCEPTED' or card['status']!='ACCEPTED' or card['remaining_check_ids']:
        raise ValueError('complete accepted trial required for accepted playback')
    records=list((root/'construction/scene_run/execution_records').glob('formal-*.json'))
    if not records:raise ValueError('no formal execution')
    receipt=max(records,key=lambda p:int(p.stem.split('-')[1]));execution=load(receipt)
    if execution['returncode']!=0 or execution['timed_out'] or not execution['inputs_unchanged']:
        raise ValueError('latest formal execution not completed')
    if execution['candidate_digest']!=card['candidate_digest'] or execution['instance_digest']!=card['instance_digest']:
        raise ValueError('latest formal execution is not the accepted candidate')
    candidate=root/'construction/scene_run/candidates'/(execution['candidate_digest']+'.json')
    mapping=load(candidate)['mapping']
    if digest(mapping)!=execution['mapping_digest'] or mapping['candidate_digest']!=card['candidate_digest']:
        raise ValueError('native role mapping differs from accepted execution')
    raw=Path(execution['output_dir'])/'observations/observations.jsonl'
    expected=execution['artifacts']['observations/observations.jsonl']
    if raw.is_symlink() or raw.stat().st_size!=expected['bytes'] or file_digest(raw)!=expected['sha256']:
        raise ValueError('native source differs from execution receipt')
    dt=load(root/'engineering_policy.json')['dt'];steps=round(plan['duration']/dt)
    child=Path(execution['output_dir'])/'child_result.json'
    if file_digest(child)!=execution['artifacts']['child_result.json']['sha256']:
        raise ValueError('child receipt changed')
    child_data=load(child)
    if child_data['completed_steps']!=steps or abs(child_data['actual_time']-plan['duration'])>1e-8:
        raise ValueError('native child did not cover the requested duration')
    return dict(raw_path=str(raw),raw_sha256=expected['sha256'],run_id=execution['run_id'],dt=dt,steps=steps,
        duration=plan['duration'],mapping=mapping,bindings={str(p):file_digest(p) for p in (
            root/'result.json',root/'request.json',root/'normalized_plan.json',
            root/'engineering_policy.json',root/'construction/scene_run/run_card.json',receipt,child,candidate)})


def display_specs(plan,mapping):
    """Native names are opaque; resolve style through the accepted role map."""
    groups={g['role']:g for g in plan['groups']}
    if set(mapping['roles'])!=set(groups):raise ValueError('display role inventory differs')
    result={}
    for role,binding in mapping['roles'].items():
        group=groups[role];ids=binding['object_ids']
        if len(ids)!=group['count']:raise ValueError('display role count differs')
        for oid in ids:
            if oid in result:raise ValueError('ambiguous native display identity')
            result[oid]=dict(shape=group['shape'],mode=group['mode'])
    return result


def delivery_path(root,name):
    if not re.fullmatch(r'delivery(?:_[a-zA-Z0-9_-]+)?',name):raise ValueError('local delivery directory name required')
    return Path(root)/name


def verify_delivery(root,name='delivery'):
    """A zero Blender exit code is not evidence of an existing delivery."""
    result=verify_playback(delivery_path(root,name))
    if result['source'].get('diagnostic_only'):raise ValueError('diagnostic prefix is not full scene delivery')
    return result


def verify_playback(out):
    """The same verifier for an unpublished owner attempt or final playback."""
    out=Path(out)
    if out.is_symlink():raise ValueError('redirected delivery')
    manifest=load(out/'manifest.json');info=manifest['source']
    if file_digest(info['raw_path'])!=info['raw_sha256'] or any(file_digest(p)!=sha for p,sha in info['bindings'].items()):
        raise ValueError('delivery native source binding changed')
    images=manifest['images']
    from clothbenchagent.playback_timing import times,schedule
    clocks=times(info)
    if len(images)!=info['steps']+1 or manifest['native_frames']!=len(images):raise ValueError('incomplete image count')
    for i,row in enumerate(images):
        expected='frame_%04d.png'%i;p=out/expected
        if row['path']!=expected or row['step']!=i or abs(row['time_s']-clocks[i])>1e-8:
            raise ValueError('missing or retimed delivered frame')
        if p.is_symlink() or file_digest(p)!=row['sha256']:raise ValueError('delivered image changed')
    if {p.name for p in out.glob('frame_*.png')}!={r['path'] for r in images}:raise ValueError('extra delivery frames')
    for name,field in [('index.html','html_sha256'),('original.mp4','video_sha256')]:
        p=out/name
        if p.is_symlink() or not p.stat().st_size or file_digest(p)!=manifest[field]:raise ValueError('missing or changed playback')
    if 'playback_timing' in manifest and manifest['playback_timing']!=schedule(info):raise ValueError('encoded playback schedule differs from native sample timing')
    if info.get('diagnostic_only') or manifest.get('diagnostic_only') or info.get('status')=='FAILED_RUN_DIAGNOSTIC_PREFIX':
        from clothbenchagent.workspace_failure_playback import validate_info,annotations,banner_text,notice
        report=validate_info(info)
        if (manifest.get('diagnostic_only') is not True or manifest.get('whole_task_verified') is not False or
                manifest.get('display_annotations')!=annotations(info) or manifest.get('acceptance_notice')!=notice(info) or
                manifest.get('physical_duration_s')!=info['duration'] or
                any(row.get('diagnostic_banner')!=banner_text(info,i) for i,row in enumerate(images))):
            raise ValueError('diagnostic playback disclosure missing or changed')
        path=out/'failure_scope.json'
        if path.is_symlink() or file_digest(path)!=manifest['failure_scope_sha256'] or load(path)!=report:
            raise ValueError('diagnostic scope report changed')
    return manifest


def native_frames(info):
    previous=None;sequence=0;identity=None;count=0
    with Path(info['raw_path']).open(encoding='utf-8') as stream:
        for index,line in enumerate(stream):
            row=loads(line)
            if row['run_id']!=info['run_id'] or row['length_unit']!='m' or row['coordinate_space']!='world':
                raise ValueError('native identity or coordinates changed')
            sequence=validate_snapshot_clock(row['native_snapshot']['step'],row['time'],previous,sequence)
            previous=row['time'];key=digest(row['components'])
            if identity is not None and key!=identity:raise ValueError('component identities changed')
            identity=key
            if abs(previous-index*info['dt'])>1e-8:raise ValueError('missing or retimed frame')
            if index>info['steps']:raise ValueError('extra frame beyond requested window')
            yield index,previous,surface_groups(row)
            count+=1
    if count!=info['steps']+1:raise ValueError('incomplete native frame sequence')


def page(title,images,dt,notice=None,diagnostic_info=None):
    frames=json.dumps(images,ensure_ascii=False).replace('<','\\u003c')
    document='''<!doctype html><html lang="zh"><meta charset="utf-8"><title>TITLE</title>
<style>body{font:17px sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;background:#fafcff;color:#20323c}img{width:min(100%,768px)}button,select{font:inherit;margin:4px}input{width:95%}pre{white-space:pre-wrap}</style>
<h1>TITLE</h1><p>真实原生完成帧；无插帧、补缝或几何平滑。工程检查通过，不等于物理真值认证。背景仅为显示，不是额外物理地面。</p>
<button id="prev">上一帧</button><button id="play">播放</button><button id="next">下一帧</button>
<select id="speed"><option value="0.2">5 倍慢放</option><option value="1">原速</option><option value="0.5">2 倍慢放</option></select>
<p id="caption"></p><img id="image" alt="实际原生网格"><p><input id="slider" type="range" min="0" value="0" step="1"></p>
<p><a href="original.mp4">原速视频</a> · <a href="manifest.json">帧与证据清单</a> · <a href="../request.json">原始自然语言</a> · <a href="../result.json">完整结果</a></p>
<script>const frames=FRAMES,dt=DT,looping=LOOPING;let i=0,playing=false,last=0;
const img=document.getElementById('image'),slider=document.getElementById('slider'),caption=document.getElementById('caption'),btn=document.getElementById('play'),speed=document.getElementById('speed');slider.max=frames.length-1;
function show(n){i=Math.max(0,Math.min(frames.length-1,n));img.src=frames[i].path;slider.value=i;caption.textContent=`原生步 ${frames[i].step} / ${frames.length-1}；仿真时刻 ${frames[i].time_s.toFixed(2)} s`;for(let j=i+1;j<Math.min(frames.length,i+4);j++){const preload=new Image();preload.src=frames[j].path;}}
function pause(){playing=false;btn.textContent='播放';}btn.onclick=()=>{if(!playing&&!looping&&i===frames.length-1)show(0);playing=!playing;btn.textContent=playing?'暂停':'播放';last=performance.now();};
slider.oninput=()=>{pause();show(Number(slider.value));};document.getElementById('prev').onclick=()=>{pause();show(i-1);};document.getElementById('next').onclick=()=>{pause();show(i+1);};speed.onchange=()=>{last=performance.now();};
function tick(now){const hold=i+1<frames.length?frames[i+1].time_s-frames[i].time_s:dt;if(playing&&img.complete&&now-last>=hold*1000/Number(speed.value)){if(!looping&&i===frames.length-1){pause();caption.textContent+='；已到最后封存状态，后续不可用。';}else{show((i+1)%frames.length);}last=now;}requestAnimationFrame(tick);}show(0);requestAnimationFrame(tick);
</script></html>'''.replace('TITLE',html.escape(title)).replace('FRAMES',frames).replace('DT',repr(dt)).replace(
    '工程检查通过，不等于物理真值认证。',html.escape(notice) if notice is not None else
    '此页面展示计算结果，不代表检查通过或物理真值认证；具体结论以检查报告为准。').replace('LOOPING','false' if diagnostic_info else 'true')
    if diagnostic_info:
        from clothbenchagent.workspace_failure_playback import validate_info
        report=validate_info(diagnostic_info)
        disclosure=('<section style="padding:14px;background:#631b17;color:#fff">'
            '<strong>INCOMPLETE / DIAGNOSTIC ONLY · 未完成仿真</strong>'
            '<p>仅展示完整封存的步骤。播放到最后状态即停止；不会循环伪装为持续运行。'
            '视频最后一帧的显示停留不算额外仿真时间，精确故障时刻未知。</p></section>'
            '<details open><summary>已保存范围 与 请求范围</summary><pre>'+html.escape(json.dumps(report,ensure_ascii=False,indent=2))+'</pre></details>')
        document=document.replace('<button id="prev">',disclosure+'<button id="prev">',1)
        document=document.replace('真实原生完成帧','失败作业的原生已封存状态').replace('.toFixed(2)','.toFixed(6)')
        document=document.replace(' · <a href="../request.json">原始自然语言</a> · <a href="../result.json">完整结果</a>',
            ' · <a href="failure_scope.json">失败范围与阶段时长</a>')
    return document


def diagnostic_banner(scene,camera,scale):
    """Camera-space display annotation, never a modification to native meshes."""
    import bpy
    def material(name,color):
        result=bpy.data.materials.new(name);result.use_nodes=True;result.node_tree.nodes.clear()
        emission=result.node_tree.nodes.new('ShaderNodeEmission');emission.inputs['Color'].default_value=color
        out=result.node_tree.nodes.new('ShaderNodeOutputMaterial')
        result.node_tree.links.new(emission.outputs['Emission'],out.inputs['Surface']);return result
    mesh=bpy.data.meshes.new('diagnostic_display_panel')
    mesh.from_pydata([(-.49*scale,.355*scale,-1.02),(.49*scale,.355*scale,-1.02),
        (.49*scale,.49*scale,-1.02),(-.49*scale,.49*scale,-1.02)],[],[(0,1,2,3)])
    panel=bpy.data.objects.new('diagnostic_display_panel',mesh);scene.collection.objects.link(panel);panel.parent=camera
    mesh.materials.append(material('diagnostic_background',(.085,.006,.006,1)))
    font=bpy.data.curves.new('diagnostic_display_label','FONT');font.size=.022*scale;font.space_line=1.25
    label=bpy.data.objects.new('diagnostic_display_label',font);scene.collection.objects.link(label)
    label.parent=camera;label.location=(-.465*scale,.458*scale,-1.)
    font.materials.append(material('diagnostic_text',(1,.95,.86,1)))
    for obj in (panel,label):
        for key in ('visible_shadow','visible_diffuse','visible_glossy','visible_transmission','visible_volume_scatter'):
            if hasattr(obj,key):setattr(obj,key,False)
    return font


def render(root,output_name='delivery'):
    root=Path(root).resolve();info=source(root);out=delivery_path(root,output_name)
    specs=display_specs(load(root/'normalized_plan.json'),info['mapping'])
    render_frames(info,out,specs,native_frames,root.name)
    verify_delivery(root,output_name)
    print(json.dumps(dict(status='DELIVERED',html=str(out/'index.html'),frames=info['steps']+1)),flush=True)


def render_frames(info,out,specs,iterator,title,notice=None):
    """Shared display engine. Caller must establish source provenance/status.

    This function never grants solver acceptance. Failure/review playback must
    carry an explicit notice and cannot use source()'s accepted-trial wrapper.
    """
    import bpy
    from mathutils import Vector,Matrix
    from tools.render_gallery_bright import background_nodes
    from tools.render_shell_expansion import principled_shader
    from tools.render_cipc_shell_trial import camera_fit
    diagnostic=info.get('diagnostic_only') is True
    if diagnostic:
        from clothbenchagent.workspace_failure_playback import validate_info,annotations,banner_text,notice as failure_notice
        validate_info(info)
        if notice!=failure_notice(info):raise ValueError('mandatory diagnostic playback notice differs')
    out=Path(out)
    if out.exists():raise ValueError('fresh delivery directory required')
    lo=[float('inf')]*3;hi=[float('-inf')]*3
    for _,_,groups in iterator(info):
        for _,points,_ in groups:
            for point in points:
                lo=[min(a,b) for a,b in zip(lo,point)];hi=[max(a,b) for a,b in zip(hi,point)]
    corners=list(itertools.product(*zip(lo,hi)));view=camera_fit([(0,0,[('bounds',corners,[])])])
    if diagnostic:view=dict(view,ortho_scale=view['ortho_scale']*1.18)
    out.mkdir();bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=16
    scene.cycles.use_denoising=False;scene.render.resolution_x=scene.render.resolution_y=768
    scene.render.resolution_percentage=100;scene.render.image_settings.file_format='PNG'
    background_nodes(scene.world,dict(lighting_world_rgba=(.88,.91,.97,1),lighting_world_strength=.65,
        camera_background_rgba=(.96,.975,1,1),camera_background_strength=5.))
    target=Vector(view['target']);forward=(target-Vector(view['location'])).normalized()
    right=forward.cross(Vector((0,1,0))).normalized();up=right.cross(forward).normalized()
    camera=bpy.data.objects.new('camera',bpy.data.cameras.new('camera'));scene.collection.objects.link(camera)
    camera.matrix_world=Matrix((right,up,-forward)).transposed().to_4x4();camera.location=view['location']
    camera.data.type='ORTHO';camera.data.ortho_scale=view['ortho_scale'];scene.camera=camera
    banner=diagnostic_banner(scene,camera,view['ortho_scale']) if diagnostic else None
    for name,pos,energy in [('key',(2,4,3),260),('fill',(-3,2,-2),120)]:
        light=bpy.data.lights.new(name,'AREA');light.energy=energy;light.size=3
        obj=bpy.data.objects.new(name,light);scene.collection.objects.link(obj);obj.location=pos
        obj.rotation_euler=(target-obj.location).to_track_quat('-Z','Y').to_euler()
    objects={};topologies={};images=[]
    for step,clock,groups in iterator(info):
        if {oid for oid,_,_ in groups}!=set(specs):raise ValueError('native display objects differ from accepted mapping')
        for oid,points,faces in groups:
            if oid not in objects:
                mesh=bpy.data.meshes.new(oid);mesh.from_pydata(points,[],faces);mesh.update()
                obj=bpy.data.objects.new(oid,mesh);scene.collection.objects.link(obj)
                mat=bpy.data.materials.new(oid);mat.use_nodes=True;shader=principled_shader(mat)
                spec=specs[oid]
                shader.inputs['Base Color'].default_value=((.55,.12,.09,1) if spec['shape']=='solid_sphere'
                    else (.72,.45,.22,1) if spec['mode']=='static' or spec['shape']=='body' else (.045,.35,.48,1))
                shader.inputs['Roughness'].default_value=.72;mesh.materials.append(mat)
                objects[oid]=obj;topologies[oid]=digest(faces)
            else:
                mesh=objects[oid].data
                if len(mesh.vertices)!=len(points) or digest(faces)!=topologies[oid]:raise ValueError('topology changed')
                mesh.vertices.foreach_set('co',[v for point in points for v in point]);mesh.update()
        if banner is not None:banner.body=banner_text(info,step)
        name='frame_%04d.png'%step;scene.render.filepath=str(out/name);bpy.ops.render.render(write_still=True)
        image=dict(path=name,step=step,time_s=clock,sha256=file_digest(out/name))
        if diagnostic:image['diagnostic_banner']=banner_text(info,step)
        images.append(image)
    if file_digest(info['raw_path'])!=info['raw_sha256'] or any(file_digest(p)!=sha for p,sha in info['bindings'].items()):
        raise ValueError('source changed while rendering')
    # Encode exactly the rendered sequence. The last sample adds one display
    # interval to the video duration, not to the simulated time window.
    from clothbenchagent.playback_timing import schedule
    timing=schedule(info)
    scene.render.use_sequencer=True;editor=scene.sequence_editor_create();strips=editor.strips
    for row,start,hold in zip(images,timing['starts'],timing['holds']):
        strip=strips.new_image('Native step '+str(row['step']),str(out/row['path']),channel=1,frame_start=start)
        strip.frame_final_duration=hold
    scene.frame_start=1;scene.frame_end=timing['encoded_frames']
    scene.render.fps=timing['fps'];scene.render.fps_base=timing['fps_base']
    scene.view_settings.view_transform='Standard';scene.render.image_settings.file_format='FFMPEG'
    scene.render.ffmpeg.format='MPEG4';scene.render.ffmpeg.codec='H264';scene.render.ffmpeg.constant_rate_factor='HIGH'
    scene.render.filepath=str(out/'original.mp4');bpy.ops.render.render(animation=True)
    clip=bpy.data.movieclips.load(str(out/'original.mp4'))
    if clip.frame_duration!=timing['encoded_frames'] or abs(clip.fps-timing['fps']/timing['fps_base'])>1e-6:raise ValueError('encoded video metadata differs')
    (out/'index.html').write_text(page(title,images,info['dt'],notice,info if diagnostic else None),encoding='utf-8')
    extra={}
    if diagnostic:
        immutable_json(out/'failure_scope.json',info['diagnostic_report'])
        extra=dict(diagnostic_only=True,whole_task_verified=False,display_annotations=annotations(info),
            failure_scope_sha256=file_digest(out/'failure_scope.json'))
    immutable_json(out/'manifest.json',dict(schema_version='natural-scene-playback-v1',source=info,images=images,camera=view,
        physical_duration_s=info['duration'],native_frames=len(images),video_duration_s=timing['video_duration_s'],playback_timing=timing,
        video_sha256=file_digest(out/'original.mp4'),html_sha256=file_digest(out/'index.html'),
        renderer_sha256=file_digest(__file__),interpolation=False,geometry_modifiers=[],smooth_shading=False,
        acceptance_notice=notice,**extra))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True,type=Path)
    p.add_argument('--output-name',default='delivery')
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None);render(args.root,args.output_name)
