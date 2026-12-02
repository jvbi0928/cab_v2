"""Encode the hash-bound diagnostic GIF frames as MP4 using installed Blender."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import load


def blender_encode(frames,output):
    import bpy
    images=sorted(Path(frames).glob('*.png'))
    if len(images)!=21: raise ValueError('21 exact native preview samples required')
    scene=bpy.context.scene
    scene.render.resolution_x=1200; scene.render.resolution_y=800; scene.render.resolution_percentage=100
    scene.render.fps=5; scene.frame_start=1; scene.frame_end=len(images)
    editor=scene.sequence_editor_create()
    strips=getattr(editor,'strips',None)
    if strips is None: strips=editor.sequences
    strip=strips.new_image('native comparison',str(images[0]),channel=1,frame_start=1)
    for path in images[1:]: strip.elements.append(path.name)
    strip.frame_final_duration=len(images)
    scene.view_settings.view_transform='Standard'
    scene.render.image_settings.file_format='FFMPEG'
    scene.render.ffmpeg.format='MPEG4'; scene.render.ffmpeg.codec='H264'
    scene.render.ffmpeg.constant_rate_factor='HIGH'; scene.render.filepath=str(output)
    bpy.ops.render.render(animation=True)


def encode(preview,output,blender):
    from PIL import Image, ImageSequence
    preview=Path(preview).absolute(); output=Path(output).absolute()
    if output.exists() or any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError('new nonredirected video directory required')
    manifest=load(preview/'render_manifest.json'); output.mkdir(parents=True)
    rows=[]
    for row in manifest['rendered']:
        gif=preview/row['animation']
        if file_digest(gif)!=row['sha256']: raise ValueError('native preview GIF changed')
        frames=output/(row['scene']+'_frames'); frames.mkdir()
        with Image.open(gif) as image:
            for i,frame in enumerate(ImageSequence.Iterator(image)):
                frame.convert('RGB').save(frames/('{:03d}.png'.format(i)))
        video=output/(row['scene']+'_comparison.mp4')
        argv=[blender,'--background','--factory-startup','-t','1','--python',str(Path(__file__).resolve()),'--',
              '--child','--frames',str(frames),'--output',str(video)]
        with (output/(row['scene']+'_encoder.log')).open('xb') as stream:
            process=subprocess.run(argv,stdout=stream,stderr=subprocess.STDOUT,timeout=120)
        if process.returncode or not video.is_file() or video.stat().st_size<1000:
            raise ValueError('video encoder failed; original diagnostic GIF retained')
        rows.append({'scene':row['scene'],'path':str(video),'sha256':file_digest(video),'input_gif_sha256':row['sha256']})
    immutable_json(output/'video_manifest.json',{'source_manifest_sha256':file_digest(preview/'render_manifest.json'),
        'videos':rows,'fps':5,'frame_count':21,'geometry_interpolation':False,'playback':'half physical speed',
        'encoder_source_sha256':file_digest(__file__)})
    print(json.dumps(rows),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preview'); parser.add_argument('--output',required=True)
    parser.add_argument('--blender',default='/usr/local/bin/blender'); parser.add_argument('--frames'); parser.add_argument('--child',action='store_true')
    args=parser.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else None)
    if args.child: blender_encode(args.frames,args.output)
    else: encode(args.preview,args.output,args.blender)
