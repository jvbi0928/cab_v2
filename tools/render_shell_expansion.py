"""Bright CPU preview of audited real native shell frames; no geometry edits."""
import argparse
import html
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from tools.render_cipc_gallery import surface_groups,gallery_camera
from tools.render_gallery_bright import background_nodes


def principled_shader(material):
    # Display names are localized (e.g. Chinese Blender uses 原理化 BSDF).
    nodes=[n for n in material.node_tree.nodes if n.type=='BSDF_PRINCIPLED']
    if len(nodes)!=1: raise ValueError('exactly one Principled shader required')
    return nodes[0]


def frames_from_audit(batch,case):
    audit=load(batch/'expansion_audit.json')
    if audit['batch_plan_sha256']!=file_digest(batch/'batch_plan.json'): raise ValueError('audited plan changed')
    entry=next(c for c in audit['cases'] if c['case_id']==case)
    if not entry['success']: raise ValueError('successful fully audited native case required')
    run=entry['formal_execution']; path=Path(run['raw_path'])
    if file_digest(path)!=run['raw_sha256']: raise ValueError('native frames changed since audit')
    frames=[]
    with path.open() as stream:
        for i,line in enumerate(stream):
            row=json.loads(line)
            if row['run_id']!=run['run_id'] or abs(row['time']-i*.02)>1e-10: raise ValueError('wrong native identity/time')
            if i in (0,20,40,60): frames.append((i,row['time'],surface_groups(row)))
    if i!=60 or len(frames)!=4: raise ValueError('complete 61-frame source required')
    return frames,run


def main():
    import bpy
    from mathutils import Matrix,Vector
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--batch',required=True); p.add_argument('--case',required=True)
    p.add_argument('--output',help='New presentation folder within this batch; old previews are never overwritten')
    args=p.parse_args(sys.argv[sys.argv.index('--')+1:]); batch=Path(args.batch).absolute()
    frames,source=frames_from_audit(batch,args.case)
    output=Path(args.output).absolute() if args.output else batch/'previews'/args.case
    output.relative_to(batch)
    if output.exists(): raise ValueError('new preview output required')
    output.mkdir(parents=True)
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene; scene.render.engine='CYCLES'; scene.cycles.device='CPU'; scene.cycles.samples=24
    scene.cycles.use_denoising=False; scene.render.resolution_x=scene.render.resolution_y=768
    scene.render.resolution_percentage=100; scene.render.image_settings.file_format='PNG'
    background={'lighting_world_rgba':(.88,.91,.97,1),'lighting_world_strength':.65,
        'camera_background_rgba':(.96,.975,1.,1),'camera_background_strength':5.}
    background_nodes(scene.world,background)
    view=gallery_camera(frames,'S13' if args.case=='incline_slide' else '')
    target=Vector(view['target']); forward=(target-Vector(view['location'])).normalized()
    right=forward.cross(Vector((0,1,0))).normalized(); up=right.cross(forward).normalized()
    camera=bpy.data.objects.new('fixed_camera',bpy.data.cameras.new('fixed_camera')); scene.collection.objects.link(camera)
    camera.matrix_world=Matrix((right,up,-forward)).transposed().to_4x4(); camera.location=view['location']
    camera.data.type='ORTHO'; camera.data.ortho_scale=view['ortho_scale']; scene.camera=camera
    for name,pos,energy in (('key',(2,4,3),260),('fill',(-3,2,-2),120)):
        data=bpy.data.lights.new(name,'AREA'); data.energy=energy; data.size=3
        obj=bpy.data.objects.new(name,data); scene.collection.objects.link(obj); obj.location=pos
        obj.rotation_euler=(target-obj.location).to_track_quat('-Z','Y').to_euler()
    materials={}
    for oid,_,_ in frames[0][2]:
        mat=bpy.data.materials.new(oid); mat.use_nodes=True
        shader=principled_shader(mat)
        shader.inputs['Base Color'].default_value=(.045,.35,.48,1) if oid=='cloth' else (.72,.45,.22,1)
        shader.inputs['Roughness'].default_value=.72; materials[oid]=mat
    rendered=[]
    for step,clock,groups in frames:
        for obj in list(bpy.data.objects):
            if obj.type=='MESH':
                mesh=obj.data; bpy.data.objects.remove(obj,do_unlink=True); bpy.data.meshes.remove(mesh)
        for oid,points,faces in groups:
            mesh=bpy.data.meshes.new(oid); mesh.from_pydata(points,[],faces); mesh.update()
            obj=bpy.data.objects.new(oid,mesh); scene.collection.objects.link(obj); mesh.materials.append(materials[oid])
        name='frame_%04d.png'%step; scene.render.filepath=str(output/name); bpy.ops.render.render(write_still=True)
        rendered.append({'path':name,'step':step,'time_s':clock,'sha256':file_digest(output/name)})
    if file_digest(source['raw_path'])!=source['raw_sha256']: raise ValueError('native source changed while rendering')
    immutable_json(output/'render_manifest.json',{'schema_version':'shell-expansion-preview-v1','case_id':args.case,
        'audit_sha256':file_digest(batch/'expansion_audit.json'),'native_source':source,'images':rendered,
        'renderer':'Blender '+bpy.app.version_string+' Cycles CPU','camera':view,
        'background_profile':background,'renderer_source_sha256':file_digest(__file__),
        'modifiers':[],'smooth_shading':False,'interpolation':False,'purpose':'Visualization only; does not establish accuracy.'})
    page='<meta charset="utf-8"><title>'+html.escape(args.case)+'</title><body style="background:white;font-family:sans-serif">'
    page+='<h1>'+html.escape(args.case)+'</h1><p>真实原生网格；固定相机；无细分、无补帧；亮色背景。开发验收不等于物理精度认证。</p>'
    page+='<div style="display:grid;grid-template-columns:repeat(2,minmax(240px,768px))">'
    for r in rendered: page+='<figure><img style="width:100%" src="'+r['path']+'"><figcaption>t = %.2f s</figcaption></figure>'%r['time_s']
    (output/'index.html').write_text(page+'</div>',encoding='utf-8')
    print(json.dumps({'case':args.case,'preview':str(output/'index.html')}),flush=True)


if __name__=='__main__': main()
