"""Render high-resolution native stills with camera-only bright backgrounds."""
import argparse
import html
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest,immutable_json
from clothbenchagent.contracts.strict_io import load
from tools.gallery_bright_sources import load_native,sample_steps,verify_entry
from tools.render_cipc_gallery import gallery_camera


def check_collection(root):
    plan=load(Path(root)/'collection_plan.json')
    if plan['schema']!='gallery-bright-stills-collection-v1': raise ValueError('registered bright collection required')
    for path,sha in plan['source_hashes'].items():
        if file_digest(path)!=sha: raise ValueError('presentation implementation changed after freeze')
    return plan


def background_nodes(world,profile):
    """Keep illumination identical; only camera rays see the brighter shader."""
    world.use_nodes=True; tree=world.node_tree; tree.nodes.clear()
    lighting=tree.nodes.new('ShaderNodeBackground'); lighting.name='unchanged_environment_lighting'
    lighting.inputs['Color'].default_value=profile['lighting_world_rgba']
    lighting.inputs['Strength'].default_value=profile['lighting_world_strength']
    visible=tree.nodes.new('ShaderNodeBackground'); visible.name='bright_camera_background'
    visible.inputs['Color'].default_value=profile['camera_background_rgba']
    visible.inputs['Strength'].default_value=profile['camera_background_strength']
    path=tree.nodes.new('ShaderNodeLightPath'); mix=tree.nodes.new('ShaderNodeMixShader'); out=tree.nodes.new('ShaderNodeOutputWorld')
    tree.links.new(path.outputs['Is Camera Ray'],mix.inputs[0])
    tree.links.new(lighting.outputs[0],mix.inputs[1]); tree.links.new(visible.outputs[0],mix.inputs[2])
    tree.links.new(mix.outputs[0],out.inputs['Surface'])


def render(collection,cid,pilot=False,static=False):
    import bpy
    from mathutils import Matrix,Vector
    collection=Path(collection).absolute(); collection.relative_to(ROOT); plan=check_collection(collection)
    entry=next(e for e in plan['entries'] if e['candidate_id']==cid); profile=plan['profile']
    if static and cid!='S02': raise ValueError('only S02 has a registered static companion')
    output=collection/(('pilot_' if pilot else '')+cid+('_static' if static else ''))
    if output.exists(): raise ValueError('new scene image directory required')
    print(json.dumps({'stage':'native_source_check','candidate_id':cid,'static':static}),flush=True)
    frames,source=load_native(entry,static); spec=source['spec']; output.mkdir()
    if spec.get('garment_assets'):
        old=Path(entry['previous_preview'])/'LICENSE_ARCSim.txt'
        prior=load(Path(entry['previous_preview'])/'render_manifest.json')['provenance']['retained_asset_license']
        if file_digest(old)!=prior['sha256']: raise ValueError('retained garment license changed')
        with (output/'LICENSE_ARCSim.txt').open('xb') as stream: stream.write(old.read_bytes())
        source['retained_asset_license']={'path':'LICENSE_ARCSim.txt','sha256':file_digest(output/'LICENSE_ARCSim.txt')}
    sequence_view=source.get('previous_camera') or gallery_camera(frames,cid)
    hero_view=gallery_camera([frames[-1]],cid)
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
    scene=bpy.context.scene; scene.render.engine='CYCLES'; scene.cycles.device='CPU'
    scene.cycles.samples=profile['samples']; scene.cycles.use_denoising=False
    scene.render.resolution_x=scene.render.resolution_y=profile['resolution_px']; scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG'; background_nodes(scene.world,profile)
    camera=bpy.data.objects.new('camera',bpy.data.cameras.new('camera')); scene.collection.objects.link(camera); scene.camera=camera
    camera.data.type='ORTHO'
    def place_camera(view):
        target=Vector(view['target']); direction=(target-Vector(view['location'])).normalized()
        right=direction.cross(Vector((0,1,0))).normalized(); up=right.cross(direction).normalized()
        camera.matrix_world=Matrix((right,up,-direction)).transposed().to_4x4(); camera.location=view['location']; camera.data.ortho_scale=view['ortho_scale']
    target=Vector(sequence_view['target'])
    for name,position,energy in (('key',(2,4,3),260),('fill',(-3,2,-2),120)):
        data=bpy.data.lights.new(name,'AREA'); data.energy=energy; data.size=3
        obj=bpy.data.objects.new(name,data); scene.collection.objects.link(obj); obj.location=position
        obj.rotation_euler=(target-obj.location).to_track_quat('-Z','Y').to_euler()
    materials={}
    for oid,color in source['object_display_colors'].items():
        material=bpy.data.materials.new(oid); material.use_nodes=True
        shader=next(n for n in material.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
        shader.inputs['Base Color'].default_value=color; shader.inputs['Roughness'].default_value=.72; materials[oid]=material
    ink=bpy.data.materials.new('annotation'); ink.use_nodes=True; tree=ink.node_tree; tree.nodes.clear()
    emit=tree.nodes.new('ShaderNodeEmission'); emit.inputs['Color'].default_value=(.018,.045,.08,1)
    out=tree.nodes.new('ShaderNodeOutputMaterial'); tree.links.new(emit.outputs[0],out.inputs['Surface'])
    clamp=bpy.data.materials.new('actual_constraint_overlay'); clamp.use_nodes=True
    node=next(n for n in clamp.node_tree.nodes if n.type=='BSDF_PRINCIPLED'); node.inputs['Base Color'].default_value=(1.,.22,.015,1)
    labels=[]
    def label(name,y,text,scale):
        data=bpy.data.curves.new(name,'FONT'); data.body=text; data.size=scale*.021
        obj=bpy.data.objects.new(name,data); scene.collection.objects.link(obj); obj.parent=camera
        obj.location=(-scale*.46,scale*y,-1); data.materials.append(ink); labels.append(obj)
    selected=sample_steps(cid,len(frames)-1); shots=[('hero',len(frames)-1,hero_view)]
    if not pilot: shots.extend(('frame_%04d'%step,step,sequence_view) for step in selected)
    images=[]
    for name,step,view in shots:
        place_camera(view)
        for obj in list(bpy.data.objects):
            if obj.type=='MESH':
                data=obj.data; bpy.data.objects.remove(obj,do_unlink=True); bpy.data.meshes.remove(data)
            elif obj.type in ('CURVE','FONT'):
                data=obj.data; bpy.data.objects.remove(obj,do_unlink=True); bpy.data.curves.remove(data)
        scale=view['ortho_scale']; clock=frames[step][1]
        label('title',.455,cid+' | Native C-IPC | '+('Static pins' if static else 'Fine mesh'),scale)
        label('time',.418,'t = %.2f s | Step %d / %d'%(clock,step,len(frames)-1),scale)
        label('scope',-.475,'Native geometry | No smoothing or interpolation',scale)
        if cid=='S20': label('identity',.38,'Middle: navy | Lower: violet | Upper: teal',scale)
        if cid=='S02': label('support',-.435,'Two corner pins | '+('Stationary' if static else 'Inward motion 0-0.5 s, then hold'),scale)
        if cid=='S04': label('release',-.435,'Both edges fixed' if step<=15 else 'Right edge released | Left edge fixed',scale)
        if spec.get('garment_assets'): label('license',-.435,'Garment: ARCSim / UC Regents (2013) | C-IPC solver',scale)
        for oid,points,faces in frames[step][2]:
            mesh=bpy.data.meshes.new(oid); mesh.from_pydata(points,[],faces); mesh.update()
            for face in mesh.polygons: face.use_smooth=False
            obj=bpy.data.objects.new(oid,mesh); scene.collection.objects.link(obj); mesh.materials.append(materials[oid])
        for overlay in source['native_clamp_overlays'][step]:
            if overlay['edges']:
                curve=bpy.data.curves.new('native_constraint_overlay','CURVE'); curve.dimensions='3D'; curve.bevel_depth=scale*.0015; curve.bevel_resolution=0
                for a,b in overlay['edges']:
                    segment=curve.splines.new('POLY'); segment.points.add(1)
                    for point,index in zip(segment.points,(a,b)): point.co=tuple(overlay['positions'][index])+(1.,)
                obj=bpy.data.objects.new(curve.name,curve); scene.collection.objects.link(obj); curve.materials.append(clamp)
            else:
                for position in overlay['positions']:
                    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1,radius=scale*.003,location=position)
                    bpy.context.object.name='native_pin_annotation'; bpy.context.object.data.materials.append(clamp)
        path=output/(name+'.png'); scene.render.filepath=str(path); bpy.ops.render.render(write_still=True)
        images.append({'path':path.name,'step':step,'time_s':clock,'sha256':file_digest(path),'camera':view})
        print(json.dumps({'stage':'image_complete','candidate_id':cid,'image':name}),flush=True)
    verify_entry(entry); check_collection(collection)
    if file_digest(source['source'])!=source['source_sha256']: raise ValueError('native source changed during rendering')
    # Do not duplicate large per-frame clamp inventories into each presentation.
    source.pop('native_clamp_overlays',None)
    immutable_json(output/'render_manifest.json',{'schema':'bright-native-stills-v1','candidate_id':cid,
        'variant':'static_companion' if static else 'main','pilot_only':pilot,'collection_plan_sha256':file_digest(collection/'collection_plan.json'),
        'provenance':source,'images':images,'profile':profile,'object_display_colors':source['object_display_colors'],
        'renderer_source_sha256':file_digest(__file__),'renderer':'Blender '+bpy.app.version_string+' Cycles CPU',
        'geometry_modifiers':[],'smooth_shading':False,'interpolation':False,'model_calls':0,'formal_ready':False,'agent_closed_loop_success':False,
        'annotation_scope':'Orange curves/markers display actual constrained cloth nodes; never solver geometry.',
        'source_motion_reused':True})
    print(json.dumps({'status':'RENDERED_AWAITING_REVIEW','output':str(output)}),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--collection',required=True); p.add_argument('--candidate',required=True)
    p.add_argument('--pilot',action='store_true'); p.add_argument('--static',action='store_true')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:]); render(a.collection,a.candidate,a.pilot,a.static)
