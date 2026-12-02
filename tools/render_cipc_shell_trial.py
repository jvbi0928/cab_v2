"""Render an audited first-pass autonomous pure-shell trial, never invent frames.

The caller must provide a separately retained trial provenance audit. Rendering
does not establish formal physics accuracy, autonomous success or token cost.
"""
import argparse
import html
import json
import math
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import confined,load,loads
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.render_cipc_shell_integration import shell_groups


def camera_fit(frames):
    """One fixed view encloses all selected native points; no geometry edits."""
    points=[p for _,_,groups in frames for _,vertices,_ in groups for p in vertices]
    if not points: raise ValueError('cannot frame empty native geometry')
    target=[(min(p[k] for p in points)+max(p[k] for p in points))/2 for k in range(3)]
    radius=max(math.sqrt(sum((p[k]-target[k])**2 for k in range(3))) for p in points)
    if not math.isfinite(radius) or radius<=0: raise ValueError('invalid camera bounds')
    return {'target':target,'ortho_scale':2.4*radius,
        'location':[target[k]+max(1.,radius)*delta for k,delta in enumerate((2.7,1.25,3.4))]}


def trial_frames(root, audit_path, all_frames=False):
    root=Path(root).absolute(); audit_path=Path(audit_path).absolute()
    audit=load(audit_path)
    schema=audit.get('schema_version')
    legacy=schema=='s01-autonomous-development-audit-v1'
    cid=audit.get('candidate_id','S01' if legacy else None)
    if (schema not in ('s01-autonomous-development-audit-v1','shell-autonomous-development-audit-v2') or
            cid not in ('S01','S02','S03') or (legacy and cid!='S01') or
            audit.get('trial_root')!=str(root) or audit.get('status')!='ACCEPTED' or
            audit.get('agent_closed_loop_success') is not True or audit.get('formal_ready') is not False or
            audit.get('fresh_assets') is not True or audit.get('allowed_asset_ids')!=[] or
            audit.get('manual_fallback_executed') is not False or
            type(audit.get('repair_attempts')) is not int or audit['repair_attempts']!=0 or
            audit.get('agent_authored_files_verified') is not True or audit.get('production_recipe_matches_model') is not True):
        raise ValueError('accepted fresh, first-pass autonomous development provenance audit required')
    for relative,sha in audit['source_hashes'].items():
        if file_digest(confined(root,relative))!=sha: raise ValueError('audited trial source changed')
    for record in audit['generated_files'].values():
        path=confined(root,Path(record['path']).relative_to(root).as_posix())
        if file_digest(path)!=record['sha256'] or path.stat().st_size!=record['bytes']:
            raise ValueError('audited generated file changed')
    result=load(confined(root,'result.json')); card=load(confined(root,'construction/scene_run/run_card.json'))
    if not legacy:
        required={'authority.json','result.json','construction/scene_run/run_card.json'}
        if not required.issubset(audit['source_hashes']): raise ValueError('candidate identity sources missing')
        authority=load(confined(root,'authority.json'))
        if result.get('candidate_id')!=cid or authority.get('candidate_id')!=cid:
            raise ValueError('preview candidate identity differs from trial')
    if result['status']!='ACCEPTED' or card['status']!='ACCEPTED' or card['remaining_check_ids']:
        raise ValueError('trial did not finish its development checks')
    rows=[r for r in audit['execution_records'] if r['stage']=='formal' and r['candidate_digest']==card['candidate_digest']]
    if len(rows)!=1: raise ValueError('one unambiguous final execution required')
    selected=rows[0]; run_id=selected['run_id']
    record_path=confined(root,'construction/scene_run/execution_records/'+run_id+'.json')
    if file_digest(record_path)!=selected['execution_record_sha256']: raise ValueError('execution receipt changed')
    execution=load(record_path)
    if execution['returncode']!=0 or not execution['inputs_unchanged']:
        raise ValueError('native execution failed or mutated inputs')
    raw=confined(root,'construction/scene_run/executions/'+run_id+'/observations/observations.jsonl')
    receipt=execution['artifacts']['observations/observations.jsonl']
    if file_digest(raw)!=receipt['sha256'] or raw.stat().st_size!=receipt['bytes']:
        raise ValueError('native geometry source changed')
    frames=[]; previous=None; sequence=0; components=None; count=0
    with raw.open(encoding='utf-8') as stream:
        while True:
            line=stream.readline(4*1024**2+1)
            if not line: break
            if len(line.encode())>4*1024**2: raise ValueError('oversized native state row')
            row=loads(line)
            if row['run_id']!=run_id or row['coordinate_space']!='world' or row['length_unit']!='m':
                raise ValueError('raw identity/coordinates differ')
            if components is None: components=row['components']
            if row['components']!=components: raise ValueError('native component identity changed')
            sequence=validate_snapshot_clock(row['native_snapshot']['step'],row['time'],previous,sequence)
            previous=row['time']
            if abs(previous-count*.02)>1e-12: raise ValueError('missing or retimed development frame')
            groups=shell_groups(row)
            if all_frames or count in (0,10,20,30): frames.append((count,previous,groups))
            count+=1
    if count!=31 or len(frames)!=(31 if all_frames else 4): raise ValueError('complete 31-frame development window required')
    return frames,{'trial_root':str(root),'candidate_id':cid,'audit_path':str(audit_path),'audit_sha256':file_digest(audit_path),
        'source_path':str(raw),'source_sha256':receipt['sha256'],'run_id':run_id,'candidate_digest':card['candidate_digest'],
        'result_sha256':file_digest(root/'result.json'),'source_frames':count}


def main():
    import bpy
    from mathutils import Matrix,Vector
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('trial','audit','output'): parser.add_argument('--'+name,required=True)
    parser.add_argument('--animation',action='store_true',help='Render every native frame; MP4 at five-times slow motion')
    args=parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    frames,provenance=trial_frames(args.trial,args.audit,args.animation)
    output=Path(args.output).absolute()
    if output.exists() or any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError('new nonredirected render output required')
    output.mkdir(parents=True); started=time.monotonic()
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene; scene.render.engine='CYCLES'; scene.cycles.device='CPU'
    scene.cycles.samples=24; scene.cycles.use_denoising=False
    scene.render.resolution_x=scene.render.resolution_y=640; scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG'
    scene.world.use_nodes=True
    scene.world.node_tree.nodes['Background'].inputs['Color'].default_value=(.88,.91,.97,1)
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value=.65
    camera=bpy.data.objects.new('fixed_camera',bpy.data.cameras.new('fixed_camera')); scene.collection.objects.link(camera)
    view=camera_fit(frames)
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
    for step,clock,groups in frames:
        for obj in list(bpy.data.objects):
            if obj.type=='MESH': bpy.data.objects.remove(obj,do_unlink=True)
        for name,points,faces in groups:
            mesh=bpy.data.meshes.new(name); mesh.from_pydata(points,[],faces); mesh.update()
            obj=bpy.data.objects.new(name,mesh); scene.collection.objects.link(obj); mesh.materials.append(material)
        name='frame_{:04d}.png'.format(step); scene.render.filepath=str(output/name)
        bpy.ops.render.render(write_still=True)
        rendered.append({'step':step,'time_s':clock,'path':name,'sha256':file_digest(output/name)})
    if file_digest(provenance['source_path'])!=provenance['source_sha256']:
        raise ValueError('raw evidence changed during rendering')
    video = None
    if args.animation:
        editor=scene.sequence_editor_create()
        strips=getattr(editor,'strips',None)
        if strips is None: strips=editor.sequences
        strip=strips.new_image('native frames',str(output/rendered[0]['path']),channel=1,frame_start=1)
        for row in rendered[1:]: strip.elements.append(row['path'])
        strip.frame_final_duration=len(rendered)
        scene.render.fps=10; scene.frame_start=1; scene.frame_end=len(rendered)
        scene.view_settings.view_transform='Standard'
        scene.render.image_settings.file_format='FFMPEG'
        scene.render.ffmpeg.format='MPEG4'; scene.render.ffmpeg.codec='H264'
        scene.render.ffmpeg.constant_rate_factor='HIGH'
        movie=output/(provenance['candidate_id'].lower()+'_native.mp4')
        scene.render.filepath=str(movie)
        bpy.ops.render.render(animation=True)
        if not movie.is_file() or movie.stat().st_size<1000: raise ValueError('native frame encoding failed')
        video={'path':movie.name,'sha256':file_digest(movie),'fps':10,'frame_count':len(rendered),
               'physical_sample_dt_s':.02,'playback':'five-times slow motion; no interpolation'}
    immutable_json(output/'render_manifest.json',dict(provenance,evidence_level='autonomous_development_native_preview',
        agent_closed_loop_success=True,formal_ready=False,frames=rendered,geometry_modifiers=[],
        geometry_source='native_snapshot positions and triangles; no interpolation or added supports',
        scene_transform='identity world meters, Y up',renderer='Blender '+bpy.app.version_string+' Cycles CPU',
        renderer_source_sha256=file_digest(__file__),geometry_reader_sha256=file_digest(ROOT/'tools/render_cipc_shell_integration.py'),
        camera=dict(view,fit='one bounding sphere of selected native states, 20 percent margin'),
        video=video,wall_seconds=time.monotonic()-started))
    panels=''.join('<figure><img src="{}"><figcaption>原生第 {} 帧，t = {:.2f} s</figcaption></figure>'.format(
        html.escape(row['path']),row['step'],row['time_s']) for row in rendered if row['step'] in (0,10,20,30))
    cid=html.escape(provenance['candidate_id'])
    (output/'index.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>'+cid+' 自主闭环</title>'
        '<style>body{font:16px sans-serif;margin:24px;background:#edf1f6}main{display:grid;grid-template-columns:repeat(2,minmax(240px,640px));gap:16px}'
        'figure{margin:0;background:white;padding:10px}img{width:100%}</style><h1>'+cid+'：真实 Agent 自主构建的开发仿真</h1>'
        '<p>本次从空素材库生成，Agent 提交配置、驱动入口和绑定，原生加载、短试跑、完整开发仿真均通过；未触发修复。</p>'
        '<p>画面来自本次原始顶点与三角面，固定相机，无补帧、平滑、增厚或额外支撑。可视化不代替数值检查；不是正式论文样本。</p>'+
        ('<p>动画为原生 31 帧，物理时长 0.6 秒，5 倍慢放。</p><video controls loop width="640" src="'+html.escape(video['path'])+'"></video>' if video else '')+
        '<main>'+panels+'</main></html>',encoding='utf-8')
    print(json.dumps({'frames':len(rendered),'output':str(output),'formal_ready':False}))


if __name__=='__main__': main()
