"""Render all verified S04 native frames, with explicit release timing labels."""
import argparse
import json
from pathlib import Path
import sys
import subprocess

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import confined,load,loads
from tools.render_cipc_shell_integration import shell_groups
from tools.render_cipc_shell_trial import camera_fit


def native_frames(root):
    root=Path(root).absolute(); summary=load(root/'summary.json'); plan=load(root/'plan.json')
    if (plan['schema_version']!='s04-native-release-study-v1' or plan['candidate_id']!='S04' or
            plan['segments'] not in (20,80) or summary['status']!='PASS' or
            summary['plan_sha256']!=file_digest(root/'plan.json') or
            any(x.get('model_calls')!=0 or x.get('agent_closed_loop_success') is not False or
                x.get('formal_ready') is not False for x in (summary,plan))):
        raise ValueError('passing S04 engineering-only provenance required')
    case=next(c for c in plan['cases'] if c['id']=='normal')
    if (case['steps'],case['duration'],case['dt'],case['release_after_step'],case['segments'])!=(50,1.,.02,15,plan['segments']):
        raise ValueError('S04 frozen timing/mesh label differs')
    result=load(root/'normal/result.json'); entry=next(r for r in summary['results'] if r['id']=='normal')
    if entry['result_sha256']!=file_digest(root/'normal/result.json') or result['status']!='PASS' or not result['control_passed']:
        raise ValueError('S04 normal result changed or failed')
    for name in ('config.json','metrics.json','execution/child_result.json','execution/constraint_release.json','execution/observations/observations.jsonl'):
        if file_digest(confined(root/'normal',name))!=result['artifacts'][name]:
            raise ValueError('S04 native artifact changed')
    # Recompute from native snapshots, never trust the producer's PASS label.
    audit=subprocess.run(['/home/gts/anaconda3/bin/python3','-B',str(ROOT/'tools/study_s04_release.py'),
        '--root',str(root),'--audit'],cwd=str(ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        universal_newlines=True,timeout=120)
    if audit.returncode!=0 or loads(audit.stdout)['status']!='PASS':
        raise ValueError('S04 native remeasurement failed: '+audit.stderr[-2000:])
    raw=root/'normal/execution/observations/observations.jsonl'; frames=[]
    with raw.open() as stream:
        for i,line in enumerate(stream):
            row=loads(line); frames.append((i,row['time'],shell_groups(row)))
    return frames,{'root':str(root),'segments':plan['segments'],'source':str(raw),'source_sha256':file_digest(raw),
        'plan_sha256':file_digest(root/'plan.json'),'result_sha256':file_digest(root/'normal/result.json'),
        'release_event_sha256':file_digest(root/'normal/execution/constraint_release.json')}


def preview_page(n):
    panels=''.join('<figure><img src="frame_{:04d}.png"><figcaption>{:.2f} s：{}</figcaption></figure>'.format(i,i*.02,s)
        for i,s in ((0,'初始两边固定'),(15,'释放前，随后在此时刻松开右边'),(30,'右边已释放'),(50,'仅左边保持固定')))
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>S04 单侧释放</title>'
        '<style>body{font:17px sans-serif;max-width:1300px;margin:24px auto;background:#eef2f6;color:#173c51}p{line-height:1.7}'
        'main{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}figure{margin:0;background:white;padding:8px}img{width:100%}'
        'video{width:700px;max-width:100%}</style><h1>S04：两侧固定 → 定时释放右侧</h1>'
        + '<p>{0}×{0} 网格，{1:,} 顶点，{2:,} 三角面。1 米见方，重力与材质沿用已接受的 S03 版本。</p>'.format(n,(n+1)**2,2*n*n)
        + '<p>0.3 秒时真正删除右侧约束，左侧继续固定，模拟至 1 秒。51 个原生状态，5 倍慢放；无补帧、网格平滑或渲染细分。</p>'
        '<video controls loop src="s04_release_native.mp4"></video><main>'+panels+'</main>'
        '<p>素材由框架 SceneProduction 经 Blender 新生成；本次是工程配方与原生接口验证，没有新增框架模型调用，不计作 Agent 自主成功或论文正式结果。</p></html>')


def finish_preview(output):
    """Recover only the HTML export of an already completed, hashed render."""
    output=Path(output).absolute(); manifest=load(output/'render_manifest.json')
    if (manifest['candidate_id']!='S04' or len(manifest['frames'])!=51 or
            manifest['agent_closed_loop_success'] is not False or manifest['model_calls']!=0 or
            manifest['video']['frames']!=51 or manifest['video']['interpolation'] is not False):
        raise ValueError('complete S04 native render required')
    for entry in manifest['frames']+[manifest['video']]:
        if file_digest(confined(output,entry['path']))!=entry['sha256']:
            raise ValueError('rendered artifact changed')
    source=manifest['provenance']
    if (file_digest(source['source'])!=source['source_sha256'] or
            file_digest(output/'renderer_source.py')!=manifest['renderer_source_sha256']):
        raise ValueError('native/render source differs')
    with (output/'index.html').open('x',encoding='utf-8') as stream:
        stream.write(preview_page(source['segments']))
    immutable_json(output/'gallery_completion.json',{'status':'COMPLETE','operation':'HTML-only recovery; no rerender or simulation rewrite',
        'render_manifest_sha256':file_digest(output/'render_manifest.json'),'index_sha256':file_digest(output/'index.html'),
        'finalizer_sha256':file_digest(__file__)})


def main():
    import bpy
    from mathutils import Matrix,Vector
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study',required=True); parser.add_argument('--output',required=True)
    args=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    frames,source=native_frames(args.study); n=source['segments']
    output=Path(args.output).absolute()
    if output.exists() or any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError('new nonredirected S04 preview directory required')
    output.mkdir(parents=True); view=camera_fit(frames)
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene; scene.render.engine='CYCLES'; scene.cycles.device='CPU'; scene.cycles.samples=24
    scene.cycles.use_denoising=False; scene.render.resolution_x=scene.render.resolution_y=800
    scene.render.resolution_percentage=100; scene.render.image_settings.file_format='PNG'
    scene.world.use_nodes=True
    scene.world.node_tree.nodes['Background'].inputs['Color'].default_value=(.88,.91,.97,1)
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=.65
    target=Vector(view['target']); camera=bpy.data.objects.new('fixed_camera',bpy.data.cameras.new('fixed_camera'))
    scene.collection.objects.link(camera); forward=(target-Vector(view['location'])).normalized()
    right=forward.cross(Vector((0,1,0))).normalized(); up=right.cross(forward).normalized()
    camera.matrix_world=Matrix((right,up,-forward)).transposed().to_4x4(); camera.location=view['location']
    camera.data.type='ORTHO'; camera.data.ortho_scale=view['ortho_scale']; scene.camera=camera
    for name,position,energy in (('key',(2,4,3),180),('fill',(-3,2,-2),100)):
        data=bpy.data.lights.new(name,'AREA'); data.energy=energy; data.size=4
        lamp=bpy.data.objects.new(name,data); scene.collection.objects.link(lamp); lamp.location=position
        lamp.rotation_euler=(target-lamp.location).to_track_quat('-Z','Y').to_euler()
    material=bpy.data.materials.new('cloth'); material.use_nodes=True
    shader=next(node for node in material.node_tree.nodes if node.type=='BSDF_PRINCIPLED')
    shader.inputs['Base Color'].default_value=(.045,.35,.48,1)
    shader.inputs['Roughness'].default_value=.75
    ink=bpy.data.materials.new('annotation_only'); ink.use_nodes=True
    tree=ink.node_tree; tree.nodes.clear(); emission=tree.nodes.new('ShaderNodeEmission')
    emission.inputs['Color'].default_value=(.018,.045,.08,1)
    out=tree.nodes.new('ShaderNodeOutputMaterial'); tree.links.new(emission.outputs[0],out.inputs['Surface'])
    def label(name,y,text):
        data=bpy.data.curves.new(name,'FONT'); data.body=text; data.size=view['ortho_scale']*.024
        obj=bpy.data.objects.new(name,data); scene.collection.objects.link(obj); obj.parent=camera
        obj.location=(-view['ortho_scale']*.46,view['ortho_scale']*y,-1)
        data.materials.append(ink); return data
    label('title',.45,'S04 | {} x {} cells | {:,} triangles'.format(n,n,2*n*n))
    timestamp=label('native time',.41,''); status=label('constraint status',-.43,'')
    label('scope',-.47,'Native CIPC | Engineering trial | 5x slow motion')
    rendered=[]
    for step,clock,groups in frames:
        for obj in list(bpy.data.objects):
            if obj.type=='MESH':
                mesh=obj.data; bpy.data.objects.remove(obj,do_unlink=True); bpy.data.meshes.remove(mesh)
        for name,points,faces in groups:
            mesh=bpy.data.meshes.new(name); mesh.from_pydata(points,[],faces); mesh.update()
            for f in mesh.polygons: f.use_smooth=False
            obj=bpy.data.objects.new(name,mesh); scene.collection.objects.link(obj); mesh.materials.append(material)
        timestamp.body='Native t = {:.2f} s | Step {:02d} / 50'.format(clock,step)
        status.body=('Both edges fixed | Release immediately after this frame' if step==15 else
            'Both edges fixed | Release at 0.30 s' if step<15 else 'Right edge RELEASED | Left edge remains fixed')
        name='frame_{:04d}.png'.format(step); scene.render.filepath=str(output/name); bpy.ops.render.render(write_still=True)
        rendered.append({'path':name,'step':step,'time_s':clock,'sha256':file_digest(output/name)})
    editor=scene.sequence_editor_create(); strips=getattr(editor,'strips',None)
    if strips is None: strips=editor.sequences
    strip=strips.new_image('native frames',str(output/rendered[0]['path']),channel=1,frame_start=1)
    for entry in rendered[1:]: strip.elements.append(entry['path'])
    strip.frame_final_duration=len(rendered); scene.frame_start=1; scene.frame_end=len(rendered); scene.render.fps=10
    scene.view_settings.view_transform='Standard'; scene.render.image_settings.file_format='FFMPEG'
    scene.render.ffmpeg.format='MPEG4'; scene.render.ffmpeg.codec='H264'; scene.render.ffmpeg.constant_rate_factor='HIGH'
    movie=output/'s04_release_native.mp4'; scene.render.filepath=str(movie); bpy.ops.render.render(animation=True)
    if not movie.is_file() or movie.stat().st_size<1000: raise ValueError('S04 native video encoding failed')
    if file_digest(source['source'])!=source['source_sha256']: raise ValueError('raw evidence changed during rendering')
    immutable_json(output/'render_manifest.json',{'candidate_id':'S04','provenance':source,
        'model_calls':0,'agent_closed_loop_success':False,'formal_ready':False,'frames':rendered,
        'renderer_source_sha256':file_digest(__file__),'renderer':'Blender '+bpy.app.version_string+' Cycles CPU',
        'camera':view,'geometry_modifiers':[],'smooth_shading':False,'scene_transform':'identity world metres, Y up',
        'annotations':'camera-space text only, not simulated objects or clamps',
        'video':{'path':movie.name,'sha256':file_digest(movie),'frames':len(rendered),'fps':10,'physical_duration_s':1.,
            'playback':'5x slow motion plus final sample display','interpolation':False}})
    (output/'index.html').write_text(preview_page(n),encoding='utf-8')
    print(json.dumps({'frames':len(rendered),'output':str(output),'model_calls':0}),flush=True)


if __name__=='__main__': main()
