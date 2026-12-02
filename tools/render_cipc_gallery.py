"""Render only checked native gallery trajectories, never synthesize motion."""
import argparse
import html
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json,number
from clothbenchagent.contracts.strict_io import load,loads,confined
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.render_cipc_shell_trial import camera_fit

NATIVE_REMEASUREMENT_TIMEOUT_SECONDS=900


def surface_groups(record):
    snap=record['native_snapshot']; nodes=snap['nodes']; groups=[]; used_nodes=set(); used_faces=set(); used_tets=set()
    if [n['id'] for n in nodes]!=list(range(len(nodes))):
        raise ValueError('contiguous native material node identities required')
    for comp in record['components']:
        if comp['representation'] not in ('cloth','rigid_surface','kinematic_surface','deformable'): raise ValueError('unsupported representation')
        volume=comp['representation']=='deformable'; cells=snap['tetrahedra' if volume else 'triangles']
        covered=used_tets if volume else used_faces
        a,b,c,d=comp['range']; faces=cells[b:d]
        if (not 0<=a<c<=len(nodes) or not 0<=b<d<=len(cells) or used_nodes.intersection(range(a,c)) or
                covered.intersection(range(b,d)) or [f[0] for f in faces]!=list(range(b,d)) or
                any(len(f)!=(5 if volume else 4) or any(not a<=v<c for v in f[1:]) for f in faces)):
            raise ValueError('ambiguous component topology')
        points=[n['position'] for n in nodes[a:c]]
        for point in points:
            if len(point)!=3: raise ValueError('XYZ required')
            for value in point: number(value)
        local=[[v-a for v in f[1:]] for f in faces]
        if volume: local=tet_boundary(local)
        groups.append((comp['object_id'],points,local))
        used_nodes.update(range(a,c)); covered.update(range(b,d))
    if len(used_nodes)!=len(nodes) or len(used_faces)!=len(snap['triangles']) or len(used_tets)!=len(snap['tetrahedra']):
        raise ValueError('incomplete component coverage')
    return groups


def tet_boundary(tets):
    """Extract oriented boundary of positively oriented native Tet4 cells only."""
    faces={}
    for a,b,c,d in tets:
        if len({a,b,c,d})!=4: raise ValueError('degenerate tetrahedron indices')
        for face in ((b,c,d),(a,d,c),(a,b,d),(a,c,b)):
            key=tuple(sorted(face)); faces.setdefault(key,[]).append(face)
    boundary=[]
    for entries in faces.values():
        if len(entries)==1: boundary.append(list(entries[0]))
        elif len(entries)==2:
            a,b,c=entries[0]
            if entries[1] not in ((a,c,b),(c,b,a),(b,a,c)):
                raise ValueError('inconsistent tetrahedral face orientation')
        else: raise ValueError('nonmanifold tetrahedral face')
    if not boundary: raise ValueError('empty tetrahedral boundary')
    return boundary


def gallery_camera(frames,candidate):
    view=camera_fit(frames)
    if candidate=='S13':
        radius=view['ortho_scale']/2.4
        view['location']=[view['target'][k]+max(1.,radius)*v for k,v in enumerate((-2.7,3.,3.4))]
        view['view_reason']='Elevated downslope view: default view is nearly tangent to the 25 degree incline.'
    return view


def clamp_geometry(record):
    """Display the actually constrained CLOTH edges, never desired targets."""
    snapshot=record['native_snapshot']; selected={int(r[1]) for r in snapshot['constraints']}; result=[]
    for component in record['components']:
        a,b,c,d=component['range']; vertices=sorted(selected.intersection(range(a,c)))
        if component['representation']!='cloth' or not 0<len(vertices)<c-a: continue
        mapping={v:i for i,v in enumerate(vertices)}; edges=set()
        for face in snapshot['triangles'][b:d]:
            values=face[1:]
            for u,v in zip(values,values[1:]+values[:1]):
                if u in mapping and v in mapping: edges.add(tuple(sorted((mapping[u],mapping[v]))))
        result.append({'object_id':component['object_id'],'material_vertex_ids':[v-a for v in vertices],
            'positions':[snapshot['nodes'][v]['position'] for v in vertices],'edges':sorted(edges)})
    return result


def native_frames(root):
    root=Path(root).absolute(); result=load(root/'result.json'); plan=load(root/'plan.json')
    if (plan['schema_version']!='cipc-engineering-gallery-v1' or result['status']!='PASS' or
            result['plan_sha256']!=file_digest(root/'plan.json') or
            any(p['model_calls']!=0 or p['agent_closed_loop_success'] is not False or p['formal_ready'] is not False for p in (result,plan))):
        raise ValueError('verified engineering gallery result required')
    for name in ('config.json','metrics.json','execution/observations/observations.jsonl','execution/child_result.json','owner_package.json'):
        if file_digest(confined(root,name))!=result['artifacts'][name]: raise ValueError('changed native evidence: '+name)
    audit_started=time.monotonic()
    audit=subprocess.run(['/home/gts/anaconda3/bin/python3','-B',str(ROOT/'tools/study_cipc_gallery.py'),
        '--root',str(root),'--audit'],cwd=str(ROOT),stdout=subprocess.PIPE,stderr=subprocess.PIPE,universal_newlines=True,
        timeout=NATIVE_REMEASUREMENT_TIMEOUT_SECONDS)
    audit_wall_seconds=time.monotonic()-audit_started
    if audit.returncode!=0 or loads(audit.stdout)['status']!='PASS':
        raise ValueError('native gallery remeasurement failed: '+audit.stderr[-2000:])
    raw=root/'execution/observations/observations.jsonl'; frames=[]; previous=None; seq=0; clamps=[]
    with raw.open() as stream:
        for i,line in enumerate(stream):
            record=loads(line)
            if record['run_id']!=plan['run_id'] or abs(record['time']-i*plan['spec']['dt'])>1e-12:
                raise ValueError('render clock or identity differs')
            seq=validate_snapshot_clock(record['native_snapshot']['step'],record['time'],previous,seq); previous=record['time']
            frames.append((i,record['time'],surface_groups(record)))
            clamps.append(clamp_geometry(record))
    if len(frames)!=plan['spec']['steps']+1: raise ValueError('incomplete native frames')
    return frames,{'source':str(raw),'source_sha256':file_digest(raw),'plan_sha256':file_digest(root/'plan.json'),
        'result_sha256':file_digest(root/'result.json'),'study_root':str(root),'spec':plan['spec'],'native_clamp_overlays':clamps,
        'independent_remeasurement':{'status':'PASS','wall_seconds':audit_wall_seconds,
            'wall_limit_seconds':NATIVE_REMEASUREMENT_TIMEOUT_SECONDS,
            'measurement_entry_sha256':file_digest(ROOT/'tools/study_cipc_gallery.py'),
            'scope':'Extra read-only check budget for large native streams; no numerical acceptance criterion changed.'}}


def page(spec,rendered,movie):
    cid=html.escape(spec['candidate_id']); n=spec['segments']; selected=[0,len(rendered)//3,2*len(rendered)//3,len(rendered)-1]
    cloths=[o for o in spec.get('objects',[]) if o['kind']=='cloth']
    if cloths and cloths[0]['shape']=='garment':
        mesh_text='许可明确的服装网格，实际进行 '+str(cloths[0]['refinement_levels'])+' 级共享边细分，保留物理接缝和 UV'
    elif cloths and cloths[0]['shape']=='open_tube':
        mesh_text='开放衣袖网格，轴向 '+str(cloths[0]['axial_segments'])+' 段、周向 '+str(cloths[0]['circumferential_segments'])+' 段'
    else: mesh_text='布料 '+str(n)+'×'+str(n)+' 网格'
    panels=''.join('<figure><img src="{}"><figcaption>t = {:.2f} s</figcaption></figure>'.format(
        html.escape(rendered[i]['path']),rendered[i]['time_s']) for i in selected)
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>'+cid+' '+html.escape(spec['name'])+'</title>'
        '<style>body{font:17px sans-serif;max-width:1350px;margin:24px auto;background:#eef2f6;color:#173c51}'
        'p{line-height:1.7}main{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}'
        'figure{margin:0;background:white;padding:8px}img{width:100%}video{width:800px;max-width:100%}</style>'
        '<h1>'+cid+'：'+html.escape(spec['name'])+'</h1>'
        '<p>'+mesh_text+'；实际原生求解，物体身份独立。'+
        ('中层为深蓝、下层为紫色、上层为青绿；颜色只区分身份，不修改物理材料。暖色为接触体。' if spec['candidate_id']=='S20' else '蓝色为布料，暖色为接触体。')+'</p>'
        '<p>固定相机；不做网格细分、平滑或动画插帧。视频为约 5 倍慢放，字幕显示真实物理时间。</p>'
        '<p>若出现橙色细线，它标出原生受约束布料节点的实际位置，只是可视化叠加，不是另加的实体支撑。</p>'
        '<video controls loop src="'+html.escape(movie)+'"></video><main>'+panels+'</main>'
        '<p>本轮为工程端配方，经框架生成素材'+('并实例化已登记许可的服装资产' if spec.get('garment_assets') else '')+'后运行 CIPC；没有新增框架 Agent 调用，不计入 Agent 自主成功率或盲测结果。</p>'
        '<p>'+html.escape(spec.get('physical_scope',''))+'</p>'
        ''.join('<p>'+html.escape(note)+'</p>' for note in spec.get('notes',[]))+
        ('<p>Garment asset acknowledgment: ARCSim, © 2013 The Regents of the University of California. '
            'Narain, Samii &amp; O’Brien (2012), Adaptive Anisotropic Remeshing for Cloth Simulation; '
            'Narain, Pfaff &amp; O’Brien (2013), Folding and Crumpling Adaptive Sheets. '
            '<a href="LICENSE_ARCSim.txt">Full retained research license</a>. CIPC, not ARCSim, performs this simulation.</p>' if spec.get('garment_assets') else '')+
        '<p>检查包含原生状态、约束和目标对象对接触。可视化和 sampled contact 不等于连续无穿透、静止终态或材料精度认证。</p></html>')


def display_colors(spec):
    """Visual identity only; never changes native geometry or material inputs."""
    bodies=[(.70,.29,.055,1),(.46,.16,.05,1),(.52,.45,.22,1)]
    cloths=[(.025,.25,.40,1),(.04,.36,.53,1),(.07,.44,.59,1),(.025,.29,.50,1),(.07,.39,.48,1),(.10,.50,.63,1)]
    body_index=0; cloth_index=0; colors={}
    explicit={'cloth':(.018,.04,.18,1),'lower_cloth':(.30,.04,.28,1),'upper_cloth':(.03,.43,.40,1)}
    for obj in spec['objects']:
        if obj['kind']=='cloth':
            colors[obj['object_id']]=explicit[obj['object_id']] if spec['candidate_id']=='S20' else cloths[cloth_index%len(cloths)]
            cloth_index+=1
        else:
            colors[obj['object_id']]=bodies[body_index%len(bodies)]; body_index+=1
    return colors


def render(study,output):
    import bpy
    from mathutils import Matrix,Vector
    frames,source=native_frames(study); spec=source['spec']; output=Path(output).absolute()
    if output.exists() or any(p.is_symlink() for p in (output,)+tuple(output.parents)): raise ValueError('new preview directory required')
    output.mkdir(parents=True); view=gallery_camera(frames,spec['candidate_id'])
    if spec.get('garment_assets'):
        license_path=Path('/home/gts/benchmark/projects/arcsim-0.3.1/LICENSE')
        expected=next(iter(spec['garment_assets'].values()))['license']['source_sha256']
        if file_digest(license_path)!=expected: raise ValueError('registered garment license changed')
        license_text=license_path.read_text(encoding='utf-8'); print(license_text,flush=True)
        (output/'LICENSE_ARCSim.txt').write_text(license_text,encoding='utf-8')
        source['retained_asset_license']={'path':'LICENSE_ARCSim.txt','sha256':file_digest(output/'LICENSE_ARCSim.txt')}
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene; scene.render.engine='CYCLES'; scene.cycles.device='CPU'; scene.cycles.samples=32
    scene.cycles.use_denoising=False; scene.render.resolution_x=scene.render.resolution_y=900
    scene.render.resolution_percentage=100; scene.render.image_settings.file_format='PNG'
    scene.world.use_nodes=True; background=next(n for n in scene.world.node_tree.nodes if n.type=='BACKGROUND')
    background.inputs['Color'].default_value=(.88,.91,.97,1); background.inputs['Strength'].default_value=.65
    target=Vector(view['target']); camera=bpy.data.objects.new('fixed_camera',bpy.data.cameras.new('fixed_camera')); scene.collection.objects.link(camera)
    forward=(target-Vector(view['location'])).normalized(); right=forward.cross(Vector((0,1,0))).normalized(); up=right.cross(forward).normalized()
    camera.matrix_world=Matrix((right,up,-forward)).transposed().to_4x4(); camera.location=view['location']
    camera.data.type='ORTHO'; camera.data.ortho_scale=view['ortho_scale']; scene.camera=camera
    for name,position,energy in (('key',(2,4,3),260),('fill',(-3,2,-2),120)):
        data=bpy.data.lights.new(name,'AREA'); data.energy=energy; data.size=3
        light=bpy.data.objects.new(name,data); scene.collection.objects.link(light); light.location=position
        light.rotation_euler=(target-light.location).to_track_quat('-Z','Y').to_euler()
    materials={}; colors=display_colors(spec)
    for obj in spec['objects']:
        material=bpy.data.materials.new(obj['object_id']); material.use_nodes=True
        shader=next(n for n in material.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
        shader.inputs['Base Color'].default_value=colors[obj['object_id']]; shader.inputs['Roughness'].default_value=.72
        materials[obj['object_id']]=material
    ink=bpy.data.materials.new('annotation_ink'); ink.use_nodes=True; tree=ink.node_tree; tree.nodes.clear()
    emission=tree.nodes.new('ShaderNodeEmission'); emission.inputs['Color'].default_value=(.018,.045,.08,1)
    out=tree.nodes.new('ShaderNodeOutputMaterial'); tree.links.new(emission.outputs[0],out.inputs['Surface'])
    clamp_ink=bpy.data.materials.new('native_clamp_overlay'); clamp_ink.diffuse_color=(1.,.22,.015,1)
    clamp_ink.use_nodes=True; node=next(n for n in clamp_ink.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    node.inputs['Base Color'].default_value=(1.,.22,.015,1)
    def label(name,y,text):
        curve=bpy.data.curves.new(name,'FONT'); curve.body=text; curve.size=view['ortho_scale']*.023
        obj=bpy.data.objects.new(name,curve); scene.collection.objects.link(obj); obj.parent=camera
        obj.location=(-view['ortho_scale']*.46,view['ortho_scale']*y,-1); curve.materials.append(ink); return curve
    cloth_nodes=sum(len(points) for oid,points,faces in frames[0][2] if next(o for o in spec['objects'] if o['object_id']==oid)['kind']=='cloth')
    label('title',.45,'{} | {} actual cloth vertices | native contact'.format(spec['candidate_id'],cloth_nodes))
    timestamp=label('time',.41,''); has_clamps=any(source['native_clamp_overlays'])
    if spec['candidate_id']=='S20':
        label('layer_identity',.37,'Middle: navy | Lower: violet | Upper: teal')
    label('scope',-.47,'Orange: native clamp overlay | 5x slow motion' if has_clamps else 'Engineering trial | Native body geometry | 5x slow motion')
    if spec.get('garment_assets'):
        label('asset_credit',-.43,'Garment: ARCSim / UC Regents (2013) | Solver: C-IPC')
    rendered=[]
    for step,clock,groups in frames:
        for obj in list(bpy.data.objects):
            if obj.type=='MESH':
                mesh=obj.data; bpy.data.objects.remove(obj,do_unlink=True); bpy.data.meshes.remove(mesh)
            elif obj.type=='CURVE' and obj.name.startswith('native_clamp_'):
                curve=obj.data; bpy.data.objects.remove(obj,do_unlink=True); bpy.data.curves.remove(curve)
        for oid,points,faces in groups:
            mesh=bpy.data.meshes.new(oid); mesh.from_pydata(points,[],faces); mesh.update()
            for face in mesh.polygons: face.use_smooth=False
            obj=bpy.data.objects.new(oid,mesh); scene.collection.objects.link(obj); mesh.materials.append(materials[oid])
        for overlay in source['native_clamp_overlays'][step]:
            curve=bpy.data.curves.new('native_clamp_'+overlay['object_id'],'CURVE'); curve.dimensions='3D'
            curve.bevel_depth=view['ortho_scale']*.0015; curve.bevel_resolution=0
            for a,b in overlay['edges']:
                segment=curve.splines.new('POLY'); segment.points.add(1)
                for target,vertex in zip(segment.points,(a,b)): target.co=tuple(overlay['positions'][vertex])+(1.,)
            obj=bpy.data.objects.new(curve.name,curve); scene.collection.objects.link(obj); curve.materials.append(clamp_ink)
        timestamp.body='Native t = {:.2f} s | Step {} / {}'.format(clock,step,spec['steps'])
        name='frame_{:04d}.png'.format(step); scene.render.filepath=str(output/name); bpy.ops.render.render(write_still=True)
        rendered.append({'path':name,'step':step,'time_s':clock,'sha256':file_digest(output/name)})
    editor=scene.sequence_editor_create(); strips=getattr(editor,'strips',None)
    if strips is None: strips=editor.sequences
    strip=strips.new_image('native_frames',str(output/rendered[0]['path']),channel=1,frame_start=1)
    for entry in rendered[1:]: strip.elements.append(entry['path'])
    strip.frame_final_duration=len(rendered); scene.frame_start=1; scene.frame_end=len(rendered); scene.render.fps=10
    scene.view_settings.view_transform='Standard'; scene.render.image_settings.file_format='FFMPEG'
    scene.render.ffmpeg.format='MPEG4'; scene.render.ffmpeg.codec='H264'; scene.render.ffmpeg.constant_rate_factor='HIGH'
    movie=spec['candidate_id'].lower()+'_native.mp4'; scene.render.filepath=str(output/movie); bpy.ops.render.render(animation=True)
    if (output/movie).stat().st_size<1000 or file_digest(source['source'])!=source['source_sha256']: raise ValueError('movie missing or native evidence changed')
    (output/'index.html').write_text(page(spec,rendered,movie),encoding='utf-8')
    immutable_json(output/'render_manifest.json',{'candidate_id':spec['candidate_id'],'provenance':source,'model_calls':0,
        'agent_closed_loop_success':False,'formal_ready':False,'frames':rendered,'geometry_modifiers':[],'smooth_shading':False,
        'renderer_source_sha256':file_digest(__file__),'renderer':'Blender '+bpy.app.version_string+' Cycles CPU','camera':view,
        'object_display_colors':colors,'display_color_scope':'Object identity styling only; no native geometry or physical material changes.',
        'index_sha256':file_digest(output/'index.html'),'video':{'path':movie,'sha256':file_digest(output/movie),
            'frames':len(rendered),'fps':10,'physical_duration_s':spec['duration'],'interpolation':False}})
    print(json.dumps({'candidate_id':spec['candidate_id'],'native_frames':len(rendered),'output':str(output)}),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--study',required=True); p.add_argument('--output',required=True)
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:]); render(args.study,args.output)


if __name__=='__main__': main()
