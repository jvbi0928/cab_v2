"""Audited native motion -> PNG frames -> real MP4; no geometry modification."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load


def sequence(rows):
    if not 2<=len(rows)<=121:raise ValueError('2..121 actual motion samples required')
    for i,row in enumerate(rows):
        if row['phase']!='body_motion' or row['motion_frame']['source_frame']!=i:
            raise ValueError('missing/duplicate actual motion frame')
        if i and (row['step']!=rows[i-1]['step']+1 or abs(row['time_s']-rows[i-1]['time_s']-.04)>1e-9):
            raise ValueError('noncontiguous native time')
    return [r['step'] for r in rows]


def checked_frames(root):
    native=root/'simulation';audit=load(native/'dynamics_audit.json');execution=load(native/'execution.json')
    if audit['errors'] or audit['execution_sha256']!=file_digest(native/'execution.json'):
        raise ValueError('native replay errors or changed execution')
    rows=[]
    for path in sorted((native/'dynamics').glob('sample_*.json')):
        if execution['artifacts'].get(path.relative_to(native).as_posix())!=file_digest(path):
            raise ValueError('audited sample changed')
        row=load(path)
        if row['phase']!='body_motion':continue
        mesh=native/'native'/('shell%d.obj'%row['step']);sha=file_digest(mesh)
        if execution['artifacts'].get(mesh.relative_to(native).as_posix())!=sha or row['export_sha256']!=sha:
            raise ValueError('audited native geometry changed')
        rows.append(row)
    if len(rows)!=audit['motion_steps']:raise ValueError('audit motion count differs')
    return rows


def encode(frames,output,fps,label):
    import bpy
    from tools.make_garment_motion_preview import verified_scope
    data=load(frames/'manifest.json');verified_scope(data);items=data['images'];sequence(items)
    for row in items:
        p=frames/row['path']
        if p.parent!=frames or file_digest(p)!=row['sha256']:raise ValueError('rendered frame changed')
    if output.exists() or fps not in (5,25):raise ValueError('fresh MP4 and declared rate required')
    scene=bpy.context.scene;scene.render.resolution_x=scene.render.resolution_y=900
    scene.render.resolution_percentage=100;scene.render.fps=fps;scene.render.fps_base=1
    scene.frame_start=1;scene.frame_end=len(items);scene.render.use_sequencer=True
    editor=scene.sequence_editor_create();strips=getattr(editor,'strips',None)
    if strips is None:strips=editor.sequences
    strip=strips.new_image('Actual native frames',str(frames/items[0]['path']),channel=1,frame_start=1)
    for row in items[1:]:strip.elements.append(row['path'])
    strip.frame_final_duration=len(items)
    caption=strips.new_effect('Scope and speed',type='TEXT',channel=2,frame_start=1,frame_end=len(items)+1)
    caption.text='%s | %s | %d native frames'%(label,'original' if fps==25 else '5x slow',len(items))
    caption.font_size=18;caption.location=(.5,.96);caption.color=(.06,.08,.12,1.)
    scene.view_settings.view_transform='Standard';scene.render.image_settings.file_format='FFMPEG'
    scene.render.ffmpeg.format='MPEG4';scene.render.ffmpeg.codec='H264';scene.render.ffmpeg.constant_rate_factor='HIGH'
    scene.render.filepath=str(output);bpy.ops.render.render(animation=True)
    if not output.is_file() or output.stat().st_size<1000:raise ValueError('video missing or empty')
    clip=bpy.data.movieclips.load(str(output));metadata=dict(frame_count=clip.frame_duration,fps=clip.fps,size=list(clip.size))
    if metadata['frame_count']!=len(items) or abs(metadata['fps']-fps)>1e-6 or metadata['size']!=[900,900]:
        raise ValueError('encoded metadata differs')
    verified_scope(data)
    if any(file_digest(frames/r['path'])!=r['sha256'] for r in items):raise ValueError('frames changed during encoding')
    immutable_json(output.with_suffix('.json'),dict(metadata,video_sha256=file_digest(output),
        physical_step_seconds=.04,physical_duration_s=len(items)*.04,sample_span_s=items[-1]['time_s']-items[0]['time_s'],
        playback_duration_s=len(items)/fps,playback_speed=fps/25.,interpolation=False,frame_dropping=False,
        geometry_modifiers=[],renderer_manifest_sha256=file_digest(frames/'manifest.json'),
        encoder_source_sha256=file_digest(__file__),label=label,scope=data['scope']))


def deliver(root):
    terminal=load(root/'result.json');native=root/'simulation';out=root/'delivery'
    if out.exists():raise ValueError('fresh delivery directory required')
    rows=checked_frames(root)
    if len(rows)<2:return dict(status='NO_MOTION_VIDEO',actual_frames=len(rows))
    steps=sequence(rows);out.mkdir()
    def invoke(argv,name,timeout):
        with (out/name).open('x') as stream:
            result=subprocess.run(argv,cwd=str(ROOT),stdout=stream,stderr=subprocess.STDOUT,timeout=timeout)
        if result.returncode:raise ValueError('video operation failed: '+name)
    argv=['/usr/local/bin/blender','-b','-t','2','--python',str(ROOT/'tools/render_cipc_sewing.py'),
        '--','--root',str(native),'--output',str(out/'frames'),'--full-body']
    plan=load(root/'normalized_plan.json')
    if plan['style']=='outfit':argv+=['--panel-mesh',str(root/'workflow/placement/panel_mesh.json')]
    for step in steps:argv+=['--step',str(step)]
    invoke(argv,'render.log',3600)
    for fps,name in [(25,'original'),(5,'slow5x')]:
        invoke(['/usr/local/bin/blender','-b','-t','2','--python',str(Path(__file__).resolve()),'--',
            '--encode',str(out/'frames'),'--output',str(out/(name+'.mp4')),'--fps',str(fps),
            '--label',root.name+' '+terminal['status']],name+'.log',600)
    from tools.make_garment_motion_preview import make
    make(out/'frames')
    result=dict(status='DELIVERED',actual_frames=len(rows),terminal_status=terminal['status'],
        native_result_sha256=file_digest(root/'result.json'),
        videos={name:file_digest(out/(name+'.mp4')) for name in ('original','slow5x')})
    immutable_json(out/'receipt.json',result)
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path)
    p.add_argument('--encode',type=Path);p.add_argument('--output',type=Path);p.add_argument('--fps',type=int);p.add_argument('--label')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None)
    if a.encode:encode(a.encode,a.output,a.fps,a.label)
    else:print(json.dumps(deliver(a.root.resolve())))
