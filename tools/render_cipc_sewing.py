"""Render actual completed sewing exports without smoothing or hidden repairs."""
import argparse
import html
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.cipc_garment_assets import read_native_obj
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from tools.render_gallery_bright import background_nodes


def workflow_evidence(root):
    """Only retained, mutually bound acceptance records may claim NL success."""
    root=Path(root).resolve()
    acceptance=root.parent/'workflow_acceptance.json';result=root.parent/'result.json'
    if not acceptance.exists():return {}
    record=json.loads(acceptance.read_text());terminal=json.loads(result.read_text())
    audit_path=root/'dynamics_audit.json';audit=json.loads(audit_path.read_text())
    if (terminal.get('scene_run_dir')!=str(root) or terminal.get('status')!='ACCEPTED' or
            record.get('native_audit_sha256')!=file_digest(audit_path) or
            not record.get('checks') or not all(v is True for v in record['checks'].values()) or
            audit.get('dynamics_gate_passed') is not True or audit.get('errors')!=[]):
        raise ValueError('invalid parent workflow acceptance evidence')
    return {str(p):file_digest(p) for p in (acceptance,result,audit_path)}


def outfit_display(stage,metadata):
    """Presentation only; require exact binding to the simulated material mesh."""
    from clothbenchagent.garment_outfit import mesh_garment_owners
    if (metadata['placed']!=stage['vertices'] or metadata['rest']!=stage['uv'] or
            metadata['faces']!=stage['faces'] or
            metadata['constraints']!=[[*ids,t] for ids,t in stage['stitches']]):
        raise ValueError('outfit display metadata differs from native stage')
    owners=mesh_garment_owners(metadata)
    if owners is None:raise ValueError('explicit outfit ownership required')
    ids=[c['id'] for c in metadata['garment_composition']['components']]
    colors=[(.035,.35,.43,1),(.055,.085,.16,1),(.48,.22,.10,1),(.36,.16,.30,1),
            (.28,.35,.10,1),(.34,.28,.20,1),(.24,.20,.45,1),(.45,.31,.08,1)]
    if len(ids)!=len(set(ids)) or not 2<=len(ids)<=len(colors):
        raise ValueError('distinct display components required')
    return dict(garments=ids,colors=colors[:len(ids)],
        face_material_indices=[ids.index(i) for i in owners['face_owners']])


def render(root,output,steps,full_body=False,panel_mesh=None):
    import bpy
    from mathutils import Vector,Matrix
    root,output=Path(root).resolve(),Path(output).absolute()
    if output.exists() or output!=output.resolve():raise ValueError('fresh preview required')
    req=json.loads((root/'request.json').read_text());stage=read_native_obj(req['stage'],True)
    body=read_native_obj(req['body']);n=len(stage['vertices']);nf=len(stage['faces'])
    expected=stage['faces']+[[v+n for v in f] for f in body['faces']]
    source={str(root/'request.json'):file_digest(root/'request.json')}
    display=None
    if panel_mesh is not None:
        panel_mesh=Path(panel_mesh).resolve()
        display=outfit_display(stage,json.loads(panel_mesh.read_text()))
        source[str(panel_mesh)]=file_digest(panel_mesh)
    evidence=workflow_evidence(root);accepted_workflow=bool(evidence)
    source.update(evidence)
    frames=[]
    for step in steps:
        path=root/'native'/('shell%d.obj'%step);sample=root/('sample_%04d.json'%step)
        if not sample.exists():sample=root/'dynamics'/('sample_%04d.json'%step)
        row=json.loads(sample.read_text());mesh=read_native_obj(path)
        if row['step']!=step or mesh['faces']!=expected:raise ValueError('completed native identity required')
        source[str(path)]=file_digest(path);source[str(sample)]=file_digest(sample)
        frames.append((step,row,mesh))
    output.mkdir(parents=True)
    bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=24
    scene.cycles.use_denoising=False;scene.render.resolution_x=scene.render.resolution_y=900
    scene.render.resolution_percentage=100;scene.render.image_settings.file_format='PNG'
    background_nodes(scene.world,dict(lighting_world_rgba=(.88,.91,.97,1),lighting_world_strength=.65,
        camera_background_rgba=(.96,.975,1,1),camera_background_strength=5.))
    target=Vector((0,.10 if full_body else .36,0));loc=Vector((1.2,.85,2.7));forward=(target-loc).normalized()
    right=forward.cross(Vector((0,1,0))).normalized();up=right.cross(forward).normalized()
    camera=bpy.data.objects.new('fixed_camera',bpy.data.cameras.new('fixed_camera'));scene.collection.objects.link(camera)
    camera.matrix_world=Matrix((right,up,-forward)).transposed().to_4x4();camera.location=loc
    camera.data.type='ORTHO';camera.data.ortho_scale=2.3 if full_body else 1.25;scene.camera=camera
    for name,pos,energy in [('key',(2,4,3),260),('fill',(-3,2,-2),120)]:
        data=bpy.data.lights.new(name,'AREA');data.energy=energy;data.size=3
        ob=bpy.data.objects.new(name,data);scene.collection.objects.link(ob);ob.location=pos
        ob.rotation_euler=(target-ob.location).to_track_quat('-Z','Y').to_euler()
    mats={}
    cloth_materials=['garment_'+i for i in display['garments']] if display else ['cloth']
    material_specs=(list(zip(cloth_materials,display['colors'])) if display else [('cloth',(.035,.35,.43,1))])
    for name,color in material_specs+[('body',(.65,.56,.45,1))]:
        mat=bpy.data.materials.new(name);mat.use_nodes=True
        shader=next(n for n in mat.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
        shader.inputs['Base Color'].default_value=color;shader.inputs['Roughness'].default_value=.72;mats[name]=mat
    images=[]
    for step,row,mesh in frames:
        for ob in list(bpy.data.objects):
            if ob.type=='MESH':
                data=ob.data;bpy.data.objects.remove(ob,do_unlink=True);bpy.data.meshes.remove(data)
        for name,vs,fs in [('cloth',mesh['vertices'][:n],mesh['faces'][:nf]),('body',mesh['vertices'][n:],body['faces'])]:
            data=bpy.data.meshes.new(name);data.from_pydata(vs,[],fs);data.update()
            ob=bpy.data.objects.new(name,data);scene.collection.objects.link(ob)
            for material in (cloth_materials if name=='cloth' else ['body']):data.materials.append(mats[material])
            if name=='cloth' and display:
                for polygon,index in zip(data.polygons,display['face_material_indices']):polygon.material_index=index
        name='step_%04d.png'%step;scene.render.filepath=str(output/name);bpy.ops.render.render(write_still=True)
        images.append(dict(path=name,step=step,time_s=row['time_s'],sha256=file_digest(output/name),seam_max_m=row['seam_max_m'],
            phase=row.get('phase','initialization'),motion_frame=row.get('motion_frame')))
    if any(file_digest(p)!=sha for p,sha in source.items()):raise ValueError('render source changed')
    scope='Registered autonomous-NL workflow engineering preview; not formal scientific acceptance' if accepted_workflow else 'Engineering sewing preview, NOT accepted garment or NL autonomy'
    immutable_json(output/'manifest.json',dict(source=source,images=images,scope=scope,
        renderer='Blender '+bpy.app.version_string,renderer_sha256=file_digest(__file__),geometry_modifiers=[],smooth_shading=False,
        garment_colors=(dict(zip(display['garments'],display['colors'])) if display else None),
        camera=dict(target=list(target),location=list(loc),ortho_scale=camera.data.ortho_scale)))
    page='<meta charset="utf-8"><title>新纸样原生缝合测试</title><body style="background:white;font:18px sans-serif;max-width:1500px;margin:20px auto">'
    scope_text='本次自然语言自主流程已通过注册的工程检查；不代表任意服装能力或正式论文认证。' if accepted_workflow else '工程初始化测试，不是已验收的穿衣结果，也不是大模型自主试验。'
    page+='<h1>新生成服装：原生缝合测试</h1><p>真实导出网格，无细分、平滑、修形或补帧。'+scope_text+'</p><div style="display:grid;grid-template-columns:1fr 1fr">'
    for item in images:page+='<figure><img style="width:100%" src="'+html.escape(item['path'])+'"><figcaption>步数 %d；t=%.2f s；最大接缝间距 %.1f mm；%s</figcaption></figure>'%(item['step'],item['time_s'],item['seam_max_m']*1000,html.escape(item['phase']))
    (output/'index.html').write_text(page+'</div></body>',encoding='utf-8')
    print(json.dumps(dict(preview=str(output/'index.html'),images=len(images))))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);p.add_argument('--output',required=True)
    p.add_argument('--step',type=int,action='append',required=True)
    p.add_argument('--full-body',action='store_true')
    p.add_argument('--panel-mesh',help='Exact placed mesh metadata for independent garment colors; no geometry changes')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:]);render(a.root,a.output,a.step,a.full_body,a.panel_mesh)
