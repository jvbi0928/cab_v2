"""Render hash-verified native mesh-density controls, never smooth the mesh."""
import argparse
import copy
import html
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json, digest
from clothbenchagent.contracts.strict_io import confined, load, loads
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.render_cipc_shell_integration import shell_groups
from tools.render_cipc_shell_trial import camera_fit


def native_frames(root, case_id):
    root=Path(root).absolute(); plan=load(root/'plan.json'); summary=load(root/'summary.json')
    if (plan.get('study_family')!='s03_resolution' or summary.get('agent_closed_loop_success') is not False or
            summary.get('model_calls')!=0 or summary['plan_sha256']!=file_digest(root/'plan.json')):
        raise ValueError('verified engineering-only resolution study required')
    case=next(c for c in plan['cases'] if c['id']==case_id)
    n=case['segments']
    if (n not in (20,40,80) or case['vertex_count']!=(n+1)**2 or case['triangle_count']!=2*n*n or
            case['steps']!=30 or case['dt']!=.02 or case['duration']!=.6):
        raise ValueError('resolution or time-window label differs from native profile')
    entry=next(r for r in summary['results'] if r['id']==case_id)
    folder=confined(root,case_id+'/result.json').parent
    if entry['result_sha256']!=file_digest(folder/'result.json') or entry['status']!='PASS':
        raise ValueError('changed or failed resolution result')
    result=load(folder/'result.json'); config=load(folder/'config.json')
    if (result['status']!='PASS' or digest(config)!=case['config_sha256'] or
            file_digest(folder/'config.json')!=result['config_sha256']):
        raise ValueError('changed config or non-passing evidence')
    for relative in ('execution/observations/observations.jsonl','metrics.json','execution/child_result.json'):
        if file_digest(confined(folder,relative))!=result['artifacts'][relative]:
            raise ValueError('native resolution evidence changed')
    mesh=config['objects'][0]
    if file_digest(mesh['path'])!=mesh['sha256']:
        raise ValueError('native rest asset changed')
    raw=folder/'execution/observations/observations.jsonl'; frames=[]; previous=None; seq=0
    fixed={v for group in case['fixed_regions'] for v in group}
    with raw.open() as stream:
        for i,line in enumerate(stream):
            row=loads(line); snapshot=row['native_snapshot']
            if (row['run_id']!=case_id or row['coordinate_space']!='world' or row['length_unit']!='m' or
                    abs(row['time']-i*case['dt'])>1e-12 or
                    len(snapshot['nodes'])!=case['vertex_count'] or len(snapshot['triangles'])!=case['triangle_count'] or
                    len(row['components'])!=1 or row['components'][0]['asset_sha256']!=mesh['sha256'] or
                    sorted(int(r[1]) for r in snapshot['constraints'])!=sorted(fixed)):
                raise ValueError('native identity, topology, support or clock differs')
            seq=validate_snapshot_clock(snapshot['step'],row['time'],previous,seq); previous=row['time']
            frames.append((i,row['time'],shell_groups(row)))
    if len(frames)!=case['steps']+1 or abs(previous-case['duration'])>1e-12:
        raise ValueError('incomplete resolution trajectory')
    physics=copy.deepcopy(config)
    for key in ('path','sha256','constraint_box'): physics['objects'][0].pop(key,None)
    return frames,{'case':case,'source':str(raw),'source_sha256':file_digest(raw),
        'result_sha256':file_digest(folder/'result.json'),'plan_sha256':file_digest(root/'plan.json'),
        'comparison_physics':physics}


def verify_comparison(groups):
    if ([p['case']['segments'] for _,p in groups]!=[20,40,80] or
            any(p['comparison_physics']!=groups[0][1]['comparison_physics'] for _,p in groups) or
            any(p['case']['support_bounds_m']!=groups[0][1]['case']['support_bounds_m'] for _,p in groups)):
        raise ValueError('comparison changed more than mesh discretization')


def main():
    import bpy
    from mathutils import Matrix,Vector
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--study',required=True); p.add_argument('--output',required=True)
    p.add_argument('--fine-study',help='Separate retained 80x80 retry; preserve original timeout record')
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    output=Path(args.output).absolute()
    if output.exists() or any(x.is_symlink() for x in (output,)+tuple(output.parents)):
        raise ValueError('new nonredirected render directory required')
    groups=[native_frames(args.fine_study if n==80 and args.fine_study else args.study,'s03_mesh_'+str(n)) for n in (20,40,80)]
    verify_comparison(groups)
    view=camera_fit([frame for frames,_ in groups for frame in frames])
    output.mkdir(parents=True)
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene; scene.render.engine='CYCLES'; scene.cycles.device='CPU'
    scene.cycles.samples=24; scene.cycles.use_denoising=False
    scene.render.resolution_x=scene.render.resolution_y=800; scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG'
    scene.world.use_nodes=True
    scene.world.node_tree.nodes['Background'].inputs['Color'].default_value=(.88,.91,.97,1)
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=.65
    camera=bpy.data.objects.new('fixed_camera',bpy.data.cameras.new('fixed_camera')); scene.collection.objects.link(camera)
    location=view['location']; target=Vector(view['target']); forward=(target-Vector(location)).normalized()
    right=forward.cross(Vector((0,1,0))).normalized(); up=right.cross(forward).normalized()
    camera.matrix_world=Matrix((right,up,-forward)).transposed().to_4x4(); camera.location=location
    camera.data.type='ORTHO'; camera.data.ortho_scale=view['ortho_scale']; scene.camera=camera
    for name,position,energy in (('key',(2,4,3),180),('fill',(-3,2,-2),100)):
        data=bpy.data.lights.new(name,'AREA'); data.energy=energy; data.size=4
        lamp=bpy.data.objects.new(name,data); scene.collection.objects.link(lamp); lamp.location=position
        lamp.rotation_euler=(target-lamp.location).to_track_quat('-Z','Y').to_euler()
    material=bpy.data.materials.new('cloth'); material.use_nodes=True
    shader=material.node_tree.nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value=(.045,.35,.48,1); shader.inputs['Roughness'].default_value=.75
    rendered=[]
    for frames,provenance in groups:
        n=provenance['case']['segments']; sequence=[]
        for step,clock,geometry in frames:
            if n!=80 and step not in (0,10,20,30): continue
            for obj in list(bpy.data.objects):
                if obj.type=='MESH':
                    mesh=obj.data; bpy.data.objects.remove(obj,do_unlink=True); bpy.data.meshes.remove(mesh)
            for name,points,faces in geometry:
                mesh=bpy.data.meshes.new(name); mesh.from_pydata(points,[],faces); mesh.update()
                for face in mesh.polygons: face.use_smooth=False
                obj=bpy.data.objects.new(name,mesh); scene.collection.objects.link(obj); mesh.materials.append(material)
            filename='mesh_{:02d}_frame_{:04d}.png'.format(n,step); scene.render.filepath=str(output/filename)
            bpy.ops.render.render(write_still=True)
            sequence.append({'path':filename,'step':step,'time_s':clock,'sha256':file_digest(output/filename)})
        rendered.append({'resolution':n,'provenance':provenance,'frames':sequence})
    # Encode the 31 exact native 80x80 states: no invented in-between geometry.
    images=rendered[-1]['frames']; editor=scene.sequence_editor_create()
    strips=getattr(editor,'strips',None)
    if strips is None: strips=editor.sequences
    strip=strips.new_image('native high-resolution frames',str(output/images[0]['path']),channel=1,frame_start=1)
    for item in images[1:]: strip.elements.append(item['path'])
    strip.frame_final_duration=len(images)
    scene.render.fps=10; scene.frame_start=1; scene.frame_end=len(images)
    scene.view_settings.view_transform='Standard'
    scene.render.image_settings.file_format='FFMPEG'; scene.render.ffmpeg.format='MPEG4'; scene.render.ffmpeg.codec='H264'
    scene.render.ffmpeg.constant_rate_factor='HIGH'; movie=output/'s03_mesh80_native.mp4'; scene.render.filepath=str(movie)
    bpy.ops.render.render(animation=True)
    if not movie.is_file() or movie.stat().st_size<1000: raise ValueError('native video encoding failed')
    for _,source in groups:
        if file_digest(source['source'])!=source['source_sha256']: raise ValueError('raw evidence changed during rendering')
    immutable_json(output/'render_manifest.json',{'evidence_level':'owner_authored_native_resolution_controls',
        'agent_closed_loop_success':False,'model_calls':0,'formal_ready':False,'rendered':rendered,
        'renderer_source_sha256':file_digest(__file__),'renderer':'Blender '+bpy.app.version_string+' Cycles CPU',
        'camera':view,'geometry_modifiers':[],'smooth_shading':False,'scene_transform':'identity world metres, Y up',
        'video':{'path':movie.name,'sha256':file_digest(movie),'frames':31,'fps':10,
            'physical_duration_s':.6,'playback':'5x slow motion','interpolation':False}})
    panels=''.join('<figure><img src="mesh_{0:02d}_frame_0030.png"><figcaption>{0}×{0}：{1:,} 顶点，{2:,} 三角面</figcaption></figure>'.format(
        n,(n+1)**2,2*n*n) for n in (20,40,80))
    (output/'index.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>S03 网格加密</title>'
        '<style>body{font:17px sans-serif;max-width:1500px;margin:24px auto;background:#eef2f6;color:#173c51}p{line-height:1.7}'
        'main{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}figure{margin:0;background:white;padding:8px}img{width:100%}'
        'video{max-width:800px;width:100%}</style><h1>S03：20×20 → 40×40 → 80×80</h1>'
        '<p>下面三张均为 t=0.6 s 的实际原生结果，同一相机、尺度和材质。加密的是仿真网格，不是渲染后细分或平滑。</p><main>'+panels+'</main>'
        '<h2>80×80 动画</h2><video controls loop src="'+html.escape(movie.name)+'"></video>'
        '<p>物理时长 0.6 秒，原生 31 帧，5 倍慢放，无补帧。网格、材料、重力、步长的处理记录均保留。</p>'
        '<p>固定点为 9 / 25 / 81 个，但实际支撑范围都约 10×10 厘米，外围自由。细网格会改变离散计算结果，不能把形状差异全部当作画质差异。</p>'
        '<p>80×80 首轮曾到达 180 秒工程限时；若使用独立续跑，其来源会逐项记录，原超时不会改成成功。</p>'
        '<p>这是工程加密对照，不是新 Agent 自主闭环成功或收敛证明；旧场景与模型预算未改变。</p></html>',encoding='utf-8')
    print(json.dumps({'output':str(output),'frames_rendered':sum(len(r['frames']) for r in rendered),'model_calls':0}),flush=True)


if __name__=='__main__': main()
