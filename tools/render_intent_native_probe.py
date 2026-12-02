"""Preview retained native diagnostic frames, including incomplete acceptance.

This renderer never supplies acceptance evidence or alters native geometry.
"""
import argparse
import html
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load,loads
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.render_cipc_gallery import surface_groups,gallery_camera
from tools.render_gallery_bright import background_nodes
from tools.render_shell_expansion import principled_shader


def read_frames(root):
    plan=load(root/'probe_plan.json');result=load(root/'probe_result.json');execution=load(root/'formal/execution.json')
    raw=root/'formal/observations/observations.jsonl'
    sha=execution['artifacts']['observations/observations.jsonl']['sha256']
    if execution['returncode'] or file_digest(raw)!=sha:raise ValueError('completed, unchanged native execution required')
    steps=plan['steps']['formal'];selected={0,steps//4,steps//2,3*steps//4,steps};frames=[];previous=None;sequence=0
    with raw.open() as stream:
        for index,line in enumerate(stream):
            row=loads(line)
            if row['run_id']!=execution['run_id']:raise ValueError('native identity mismatch')
            sequence=validate_snapshot_clock(row['native_snapshot']['step'],row['time'],previous,sequence);previous=row['time']
            if index in selected:frames.append((index,row['time'],surface_groups(row)))
    if index!=steps or len(frames)!=len(selected):raise ValueError('incomplete native trajectory')
    return frames,result,dict(path=str(raw),sha256=sha,execution_sha256=file_digest(root/'formal/execution.json'),
        plan_sha256=file_digest(root/'probe_plan.json'),result_sha256=file_digest(root/'probe_result.json'))


def main():
    import bpy
    from mathutils import Matrix,Vector
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True)
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);root=Path(a.root).absolute()
    frames,result,source=read_frames(root);output=root/'preview'
    if output.exists():raise ValueError('existing preview is immutable')
    output.mkdir()
    bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=24
    scene.cycles.use_denoising=False;scene.render.resolution_x=scene.render.resolution_y=768
    scene.render.resolution_percentage=100;scene.render.image_settings.file_format='PNG'
    background=dict(lighting_world_rgba=(.88,.91,.97,1),lighting_world_strength=.65,
        camera_background_rgba=(.96,.975,1,1),camera_background_strength=5.)
    background_nodes(scene.world,background)
    view=gallery_camera(frames,'');target=Vector(view['target']);forward=(target-Vector(view['location'])).normalized()
    right=forward.cross(Vector((0,1,0))).normalized();up=right.cross(forward).normalized()
    camera=bpy.data.objects.new('fixed_camera',bpy.data.cameras.new('fixed_camera'));scene.collection.objects.link(camera)
    camera.matrix_world=Matrix((right,up,-forward)).transposed().to_4x4();camera.location=view['location']
    camera.data.type='ORTHO';camera.data.ortho_scale=view['ortho_scale'];scene.camera=camera
    for name,pos,energy in [('key',(2,4,3),260),('fill',(-3,2,-2),120)]:
        data=bpy.data.lights.new(name,'AREA');data.energy=energy;data.size=3
        obj=bpy.data.objects.new(name,data);scene.collection.objects.link(obj);obj.location=pos
        obj.rotation_euler=(target-obj.location).to_track_quat('-Z','Y').to_euler()
    colors={'left':(.08,.24,.44,1),'right':(.4,.14,.47,1),'upper':(.03,.45,.43,1),
        'obstacle':(.72,.45,.22,1),'floor':(.82,.85,.88,1)};materials={}
    for oid,_,_ in frames[0][2]:
        mat=bpy.data.materials.new(oid);mat.use_nodes=True;shader=principled_shader(mat)
        shader.inputs['Base Color'].default_value=colors.get(oid,(.045,.35,.48,1))
        shader.inputs['Roughness'].default_value=.72;materials[oid]=mat
    rendered=[]
    for step,clock,groups in frames:
        for obj in list(bpy.data.objects):
            if obj.type=='MESH':
                mesh=obj.data;bpy.data.objects.remove(obj,do_unlink=True);bpy.data.meshes.remove(mesh)
        for oid,points,faces in groups:
            mesh=bpy.data.meshes.new(oid);mesh.from_pydata(points,[],faces);mesh.update()
            obj=bpy.data.objects.new(oid,mesh);scene.collection.objects.link(obj);mesh.materials.append(materials[oid])
        name='frame_%04d.png'%step;scene.render.filepath=str(output/name);bpy.ops.render.render(write_still=True)
        rendered.append(dict(path=name,step=step,time_s=clock,sha256=file_digest(output/name)))
    if file_digest(source['path'])!=source['sha256']:raise ValueError('native source changed while rendering')
    immutable_json(output/'render_manifest.json',dict(source=source,frames=rendered,model_calls=0,
        complete_scene_acceptance=result['complete_scene_acceptance'],renderer='Blender '+bpy.app.version_string+' Cycles CPU',
        renderer_sha256=file_digest(__file__),camera=view,background=background,geometry_modifiers=[],smooth_shading=False,interpolation=False))
    page='<meta charset="utf-8"><title>多层布料原生测试</title><body style="background:white;font:17px sans-serif;max-width:1400px;margin:24px auto">'
    status='本次工程协议全部检查通过。' if result['complete_scene_acceptance'] else '本次工程协议尚未全部通过，详见逐项报告。'
    page+='<h1>多层布料原生工程测试</h1><p>三层布料、圆角障碍物和地面。原生网格直接渲染；无细分、平滑或补帧。不是大模型自主构建结果。'+status+'</p>'
    page+='<div style="display:grid;grid-template-columns:repeat(2,1fr)">'
    for row in rendered:page+='<figure><img style="width:100%" src="'+html.escape(row['path'])+'"><figcaption>t = %.2f s</figcaption></figure>'%row['time_s']
    (output/'index.html').write_text(page+'</div></body>',encoding='utf-8')
    print(json.dumps(dict(preview=str(output/'index.html'),frames=len(rendered))),flush=True)


if __name__=='__main__':main()
