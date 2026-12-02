"""Blender CPU renders of manifest-verified native OBJ exports, not AI imagery.

Run with Blender --background --factory-startup --disable-autoexec --offline-mode
--threads 2 --python-exit-code 19 --python THIS -- --execution JSON --output NEWDIR.
No geometry smoothing/subdivision/thickness is applied. The optional HTML player
labels playback speed explicitly and preserves each native physical timestamp.
"""
import argparse
import hashlib
import html
import json
from pathlib import Path
import sys
import time


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''): h.update(block)
    return h.hexdigest()


def read_obj(path):
    vertices,faces=[],[]
    for line in path.read_text().splitlines():
        parts=line.split()
        if parts and parts[0]=='v': vertices.append([float(x) for x in parts[1:4]])
        elif parts and parts[0]=='f': faces.append([int(x.split('/')[0])-1 for x in parts[1:]])
    if not vertices or not faces or any(len(f)!=3 or min(f)<0 or max(f)>=len(vertices) for f in faces):
        raise ValueError('native triangular OBJ required')
    return vertices,faces


def bind_component_types(loaded, observed):
    """Use native representation/range evidence, never object-name prefixes."""
    by_id = {row['object_id']: row for row in observed}
    if len(by_id) != len(observed) or len({row['object_id'] for row in loaded}) != len(loaded) or set(by_id) != {row['object_id'] for row in loaded}:
        raise ValueError('ambiguous native component identity')
    result = []
    for row in loaded:
        native = by_id[row['object_id']]
        if row['range'] != native['range'] or row['sha256'] != native['asset_sha256']:
            raise ValueError('loaded/native component binding differs')
        if native['representation'] not in ('cloth', 'deformable','rigid_surface'):
            raise ValueError('unsupported native component representation')
        result.append(dict(row, representation=native['representation']))
    if not any(row['representation']=='cloth' for row in result) or sum(row['representation']=='deformable' for row in result) > 1:
        raise ValueError('this preview requires cloth components and zero or one volume')
    return result


def split_native_geometry(components, vertices, faces, volume_vertices, volume_faces):
    groups, assigned = [], set()
    for component in components:
        if component['representation'] not in ('cloth','rigid_surface'):
            continue
        start, _, end, _ = component['range']
        if not 0 <= start < end <= len(vertices):
            raise ValueError('shell component vertex range is invalid')
        indices = {i for i, face in enumerate(faces) if all(start <= v < end for v in face)}
        if not indices or assigned.intersection(indices):
            raise ValueError('ambiguous shell face ownership')
        assigned.update(indices)
        groups.append((component['object_id'], vertices[start:end],
                       [[v-start for v in faces[i]] for i in sorted(indices)]))
    volumes = [component for component in components if component['representation']=='deformable']
    if not groups or len(volumes) > 1 or assigned != set(range(len(faces))):
        raise ValueError('ambiguous component export mapping')
    if volumes:
        if not volume_vertices or not volume_faces: raise ValueError('declared volume geometry missing')
        groups.append((volumes[0]['object_id'], volume_vertices, volume_faces))
    elif volume_vertices or volume_faces: raise ValueError('undeclared volume geometry')
    return groups


def display_component_order(components, snapshot):
    """Color by measured initial height, never by model-assigned IDs/load order.

    Reorders display entries only; native coordinates/connectivity stay intact.
    This is presentation metadata, not a new simulation/check decision.
    """
    nodes={row['id']:row['position'] for row in snapshot['nodes']}
    def key(component):
        start,_,end,_=component['range']
        ys=[nodes[i][1] for i in range(start,end)]
        if not ys: raise ValueError('empty native display component')
        return (component['representation']=='deformable',(min(ys)+max(ys))/2,component['object_id'])
    return sorted(components,key=key)


def preview_html(rendered, pure_shell=False):
    """Display only exported frames, never synthesized/interpolated geometry."""
    heading = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>MSC native geometry</title>'
        '<style>body{font:16px sans-serif;background:#eef2f6;margin:24px;color:#172333}'
        'main{display:grid;grid-template-columns:repeat(2,minmax(240px,640px));gap:16px}'
        'figure{margin:0;background:white;padding:8px}img{width:100%}'
        '#player{max-width:768px;background:white;padding:12px;margin-bottom:24px}'
        '#seek{width:95%}button,select{font:inherit;margin:8px;padding:5px}</style>'
        '<h1>布料与弹性体 — 实际仿真输出</h1><p>灰色：初始最下层布；彩色：其余布层；橙色：弹性体。固定状态以数值检查为准。'
        '固定相机，原始世界空间网格，无形变修饰、无补帧。可视化不代替数值检查。</p>')
    if pure_shell:
        heading=heading.replace('MSC native geometry','Native cloth geometry').replace('布料与弹性体 — 实际仿真输出','布料 — 实际仿真输出').replace(
            '灰色：初始最下层布；彩色：其余布层；橙色：弹性体。','颜色仅区分布料；没有添加球体或支架。')
    if len(rendered) <= 4:
        panels=''.join('<figure><img src="{}"><figcaption>Frame {} — t = {:.2f} s</figcaption></figure>'.format(
            html.escape(r['path']),r['frame'],r['time_seconds']) for r in rendered)
        return heading+'<main>'+panels+'</main></html>'
    frames = [{k:r[k] for k in ('frame','time_seconds','path')} for r in rendered]
    data = json.dumps(frames).replace('<','\\u003c')
    player = ('<section id="player"><img id="frame" src="'+html.escape(frames[0]['path'])+'" alt="Native simulation frame">'
        '<div><button id="play">播放</button><label>播放速度 <select id="speed"><option value="0.25">0.25× 慢放</option>'
        '<option value="0.5">0.5× 慢放</option><option value="1">1× 实时</option></select></label>'
        '<span id="stamp"></span></div><input id="seek" type="range" min="0" max="'+str(len(frames)-1)+'" value="0" step="1">'
        '<p>仅播放已计算的帧；下方显示真实物理时间。完整序列 '+str(len(frames))+' 帧。</p></section>')
    script = '''<script>
const frames=FRAMES, picture=document.getElementById('frame'), seek=document.getElementById('seek');
const play=document.getElementById('play'), speed=document.getElementById('speed'), stamp=document.getElementById('stamp');
let running=false, current=0, physical=frames[0].time_seconds, last=performance.now();
const duration=frames[frames.length-1].time_seconds+(frames[1].time_seconds-frames[0].time_seconds);
const cache=frames.map(f=>{const im=new Image();im.src=f.path;return im;});
function show(i){current=i;picture.src=frames[i].path;seek.value=i;
stamp.textContent='第 '+frames[i].frame+' 帧 / t = '+frames[i].time_seconds.toFixed(2)+' s';}
play.onclick=()=>{running=!running;last=performance.now();play.textContent=running?'暂停':'播放';};
seek.oninput=()=>{running=false;play.textContent='播放';show(Number(seek.value));physical=frames[current].time_seconds;};
function tick(now){if(running){physical+=(now-last)/1000*Number(speed.value);if(physical>=duration)physical%=duration;
let i=0;while(i+1<frames.length&&frames[i+1].time_seconds<=physical)i++;if(i!==current)show(i);}
last=now;requestAnimationFrame(tick);}show(0);requestAnimationFrame(tick);
</script>'''.replace('FRAMES',data)
    selected = [rendered[i] for i in sorted({0,len(rendered)//3,2*len(rendered)//3,len(rendered)-1})]
    panels = ''.join('<figure><img loading="lazy" src="{}"><figcaption>Frame {} — t = {:.2f} s</figcaption></figure>'.format(
        html.escape(r['path']),r['frame'],r['time_seconds']) for r in selected)
    return heading+player+'<main>'+panels+'</main>'+script+'</html>'


def main():
    import bpy
    from mathutils import Vector,Matrix
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execution',required=True); parser.add_argument('--output',required=True)
    parser.add_argument('--bright-background',action='store_true',
                        help='Bright camera background only; preserve illumination and native geometry')
    parser.add_argument('--framing',choices=('full','contact','auto'),default='full',
                        help='Full falling scene, or fixed close-up of the cloth stack after contact')
    selection=parser.add_mutually_exclusive_group()
    selection.add_argument('--frames',type=int,nargs='+')
    selection.add_argument('--all-frames',action='store_true')
    args=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    record=json.loads(Path(args.execution).read_text()); native=Path(record['output_dir'])
    if record['returncode']!=0 or not record['inputs_unchanged'] or record['timed_out']:
        raise ValueError('this preview requires a completed unchanged-input execution')
    def verified(relative):
        path=native/relative
        if path.is_symlink() or sha(path)!=record['artifacts'][relative]['sha256']: raise ValueError('raw geometry identity mismatch')
        return path
    components=json.loads(verified('loaded_components.json').read_text())
    clocks=[]; observed_components=None; initial_snapshot=None
    lower=[float('inf')]*3;upper=[-float('inf')]*3
    for line in verified('observations/observations.jsonl').open():
        row=json.loads(line)
        if row['run_id']!=record['run_id']: raise ValueError('clock/execution mismatch')
        if observed_components is None:
            observed_components=row['components']
            initial_snapshot=row['native_snapshot']
        elif row['components'] != observed_components:
            raise ValueError('native component identities changed across frames')
        clocks.append(row['time'])
        if args.framing=='auto':
            for node in row['native_snapshot']['nodes']:
                for k,v in enumerate(node['position']):lower[k]=min(lower[k],v);upper[k]=max(upper[k],v)
    components=bind_component_types(components,observed_components or [])
    components=display_component_order(components,initial_snapshot)
    frames=list(range(len(clocks))) if args.all_frames else (args.frames or [0,20,40,60])
    if not frames or sorted(set(frames))!=frames or any(f<0 or f>=len(clocks) for f in frames):
        raise ValueError('unique increasing recorded native frame indices required')
    if any(b<=a for a,b in zip(clocks,clocks[1:])):
        raise ValueError('strictly increasing physical frame times required')
    output=Path(args.output); output.mkdir(parents=True,exist_ok=False)
    (output/'renderer_source.py').write_bytes(Path(__file__).read_bytes())
    started=time.monotonic()
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene; scene.render.engine='CYCLES'; scene.cycles.device='CPU'; scene.cycles.samples=32
    scene.cycles.use_denoising=False
    scene.render.resolution_x=768; scene.render.resolution_y=768; scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG'; scene.render.film_transparent=False
    scene.world.use_nodes=True
    scene.world.node_tree.nodes['Background'].inputs['Color'].default_value=(.85,.88,.93,1)
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=.7
    if args.bright_background:
        # Keep object illumination unchanged. Only camera rays see this brighter
        # world; there is no added floor, geometry edit or altered simulation.
        nodes,links=scene.world.node_tree.nodes,scene.world.node_tree.links
        original=nodes['Background']
        camera_background=nodes.new('ShaderNodeBackground')
        camera_background.inputs['Color'].default_value=(.95,.97,1,1)
        camera_background.inputs['Strength'].default_value=3
        light_path=nodes.new('ShaderNodeLightPath')
        mix=nodes.new('ShaderNodeMixShader')
        links.new(light_path.outputs['Is Camera Ray'],mix.inputs[0])
        links.new(original.outputs['Background'],mix.inputs[1])
        links.new(camera_background.outputs['Background'],mix.inputs[2])
        links.new(mix.outputs[0],nodes['World Output'].inputs['Surface'])
    scene.view_settings.view_transform='AgX'
    camera=bpy.data.objects.new('fixed_camera',bpy.data.cameras.new('fixed_camera')); scene.collection.objects.link(camera)
    camera_position=(2.7,1.05,3.4) if args.framing=='contact' else (2.7,1.9,3.4)
    camera_target=(0,-.05,0) if args.framing=='contact' else (0,.8,0)
    if args.framing=='auto':
        camera_target=tuple((a+b)/2 for a,b in zip(lower,upper))
        camera_position=tuple(c+d for c,d in zip(camera_target,(2.7,1.9,3.4)))
    camera.location=camera_position; target=Vector(camera_target); forward=(target-camera.location).normalized()
    right=forward.cross(Vector((0,1,0))).normalized(); up=right.cross(forward).normalized()
    camera.matrix_world=Matrix((right,up,-forward)).transposed().to_4x4(); camera.location=camera_position
    camera.data.type='ORTHO'; camera.data.ortho_scale=1.75 if args.framing=='contact' else 2.65; scene.camera=camera
    if args.framing=='auto':camera.data.ortho_scale=1.15*sum((b-a)**2 for a,b in zip(lower,upper))**.5
    for name,position,energy in (('key',(2,4,3),150),('fill',(-3,2,-2),100)):
        data=bpy.data.lights.new(name,'AREA'); data.energy=energy; data.shape='DISK'; data.size=5
        lamp=bpy.data.objects.new(name,data); scene.collection.objects.link(lamp); lamp.location=position
        lamp.rotation_euler=(Vector((0,.5,0))-lamp.location).to_track_quat('-Z','Y').to_euler()
    colors=[(.27,.29,.32,1),(.06,.24,.42,1),(.05,.40,.58,1),(.06,.57,.65,1),(.21,.69,.60,1),(.54,.77,.41,1),(.92,.30,.07,1)]
    materials=[]
    for i,color in enumerate(colors):
        material=bpy.data.materials.new('component_'+str(i)); material.diffuse_color=color; material.use_nodes=True
        shader=next(n for n in material.node_tree.nodes if n.type=='BSDF_PRINCIPLED'); shader.inputs['Base Color'].default_value=color; shader.inputs['Roughness'].default_value=.7
        materials.append(material)
    rendered=[]
    for frame in frames:
        for obj in list(bpy.data.objects):
            if obj.type=='MESH': bpy.data.objects.remove(obj,do_unlink=True)
        shell=verified('native/shell'+str(frame)+'.obj')
        has_volume=any(c['representation']=='deformable' for c in components)
        volume=verified('native/vol'+str(frame)+'.obj') if has_volume else None
        vertices,faces=read_obj(shell)
        points,triangles=read_obj(volume) if volume else ([],[])
        groups=split_native_geometry(components,vertices,faces,points,triangles)
        for i,(name,points,triangles) in enumerate(groups):
            mesh=bpy.data.meshes.new(name); mesh.from_pydata(points,[],triangles); mesh.update()
            is_rigid=next(c['representation'] for c in components if c['object_id']==name)=='rigid_surface'
            color_index=0 if is_rigid else 6 if has_volume and i==len(groups)-1 else (0 if has_volume and i==0 else 1+i%5)
            obj=bpy.data.objects.new(name,mesh); scene.collection.objects.link(obj); obj.data.materials.append(materials[color_index])
        name='frame_{:04d}.png'.format(frame); scene.render.filepath=str(output/name)
        bpy.ops.render.render(write_still=True)
        rendered.append({'frame':frame,'time_seconds':clocks[frame],'path':name,'sha256':sha(output/name),
            'source_sha256':dict(shell=sha(shell),**({'volume':sha(volume)} if volume else {}))})
    manifest={'scope':'auxiliary deterministic native-geometry view; no physical verdict','run_id':record['run_id'],
        'execution_record_sha256':sha(args.execution),'renderer':'Blender '+bpy.app.version_string+' Cycles CPU',
        'script_sha256':sha(__file__),'frames':rendered,'geometry_modifiers':[], 'scene_transform':'identity world meters, Y up',
        'display_order':[c['object_id'] for c in components],
        'display_order_basis':'initial native bbox-center height, not object names or loader order',
        'background':{'bright_camera_only':args.bright_background,
            'illumination_color':[.85,.88,.93,1],'illumination_strength':.7,
            'camera_color':[.95,.97,1,1] if args.bright_background else [.85,.88,.93,1],
            'camera_strength':3 if args.bright_background else .7},
        'camera':{'framing':args.framing,'target':list(camera_target),'location':list(camera.location),
            'matrix_world':[list(row) for row in camera.matrix_world],'ortho_scale':camera.data.ortho_scale},
        'wall_seconds':time.monotonic()-started}
    (output/'render_manifest.json').write_text(json.dumps(manifest,indent=2))
    page=preview_html(rendered,pure_shell=not has_volume)
    if any(c['representation']=='rigid_surface' for c in components):
        page=page.replace('颜色仅区分布料；没有添加球体或支架。','彩色为布料，灰色为实际模拟的固定障碍物。')
    (output/'index.html').write_text(page,encoding='utf-8')
    print(json.dumps({'rendered_frames':len(rendered),'output':str(output),'seconds':manifest['wall_seconds']}))


if __name__=='__main__': main()
