"""Render S19's exact requested native times using the frozen bright atlas style.

Standalone supplementary images; never change the delivered atlas or trajectory.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json
from clothbenchagent.contracts.strict_io import loads
from clothbenchagent.native_cipc import validate_snapshot_clock
from tools.publish_gallery_bright import verify_images
from tools.render_gallery_bright import background_nodes, check_collection
from tools.render_cipc_gallery import surface_groups, clamp_geometry


def render(source_folder, output):
    import bpy
    from mathutils import Matrix, Vector

    source_folder = Path(source_folder).absolute()
    output = Path(output).absolute()
    output.relative_to(Path('/home/gts'))
    if output.exists() or any(p.is_symlink() for p in (output,) + tuple(output.parents)):
        raise ValueError('A new nonredirected output directory is required')
    check_collection(source_folder.parent)
    manifest = verify_images(source_folder, True)
    if manifest['candidate_id'] != 'S19':
        raise ValueError('This supplementary request is for S19 only')
    source = manifest['provenance']
    spec = source['spec']
    if abs(spec['dt'] - .02) > 1e-12 or spec['steps'] != 60:
        raise ValueError('Expected the accepted S19 native time grid')
    requested = {45: .90, 50: 1.00}
    frames = {}
    previous = None
    sequence = 0
    with Path(source['source']).open() as stream:
        for step, line in enumerate(stream):
            record = loads(line)
            if abs(record['time'] - step * spec['dt']) > 1e-12:
                raise ValueError('Native frame time mismatch')
            sequence = validate_snapshot_clock(record['native_snapshot']['step'], record['time'], previous, sequence)
            previous = record['time']
            if step in requested:
                if abs(record['time'] - requested[step]) > 1e-12:
                    raise ValueError('Requested time is not a native sample')
                if clamp_geometry(record):
                    raise ValueError('Unexpected cloth clamps in free-layer S19')
                frames[step] = (record['time'], surface_groups(record))
            if step == max(requested):
                break
    if set(frames) != set(requested):
        raise ValueError('Missing requested native states')
    output.mkdir(parents=True)
    profile = manifest['profile']
    view = source['previous_camera']
    bpy.ops.object.select_all(action='SELECT')
    bpy.ops.object.delete(use_global=False)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = profile['samples']
    scene.cycles.use_denoising = False
    scene.render.resolution_x = scene.render.resolution_y = profile['resolution_px']
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    background_nodes(scene.world, profile)
    camera = bpy.data.objects.new('camera', bpy.data.cameras.new('camera'))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.data.type = 'ORTHO'
    target = Vector(view['target'])
    direction = (target - Vector(view['location'])).normalized()
    right = direction.cross(Vector((0, 1, 0))).normalized()
    up = right.cross(direction).normalized()
    camera.matrix_world = Matrix((right, up, -direction)).transposed().to_4x4()
    camera.location = view['location']
    camera.data.ortho_scale = view['ortho_scale']
    for name, position, energy in (('key', (2, 4, 3), 260), ('fill', (-3, 2, -2), 120)):
        data = bpy.data.lights.new(name, 'AREA')
        data.energy = energy
        data.size = 3
        light = bpy.data.objects.new(name, data)
        scene.collection.objects.link(light)
        light.location = position
        light.rotation_euler = (target - light.location).to_track_quat('-Z', 'Y').to_euler()
    materials = {}
    for oid, color in manifest['object_display_colors'].items():
        material = bpy.data.materials.new(oid)
        material.use_nodes = True
        shader = next(n for n in material.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
        shader.inputs['Base Color'].default_value = color
        shader.inputs['Roughness'].default_value = .72
        materials[oid] = material
    ink = bpy.data.materials.new('annotation')
    ink.use_nodes = True
    tree = ink.node_tree
    tree.nodes.clear()
    emit = tree.nodes.new('ShaderNodeEmission')
    emit.inputs['Color'].default_value = (.018, .045, .08, 1)
    out = tree.nodes.new('ShaderNodeOutputMaterial')
    tree.links.new(emit.outputs[0], out.inputs['Surface'])
    scale = view['ortho_scale']

    def label(name, y, text):
        data = bpy.data.curves.new(name, 'FONT')
        data.body = text
        data.size = scale * .021
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        obj.parent = camera
        obj.location = (-scale * .46, scale * y, -1)
        data.materials.append(ink)

    images = []
    for step, (clock, groups) in sorted(frames.items()):
        for obj in list(bpy.data.objects):
            if obj.type == 'MESH':
                data = obj.data
                bpy.data.objects.remove(obj, do_unlink=True)
                bpy.data.meshes.remove(data)
            elif obj.type == 'FONT':
                data = obj.data
                bpy.data.objects.remove(obj, do_unlink=True)
                bpy.data.curves.remove(data)
        label('title', .455, 'S19 | Native C-IPC | Fine mesh')
        label('time', .418, 't = %.2f s | Step %d / 60' % (clock, step))
        label('scope', -.475, 'Native geometry | No smoothing or interpolation')
        for oid, points, faces in groups:
            mesh = bpy.data.meshes.new(oid)
            mesh.from_pydata(points, [], faces)
            mesh.update()
            for face in mesh.polygons:
                face.use_smooth = False
            obj = bpy.data.objects.new(oid, mesh)
            scene.collection.objects.link(obj)
            mesh.materials.append(materials[oid])
        path = output / ('S19_%.2fs.png' % clock)
        scene.render.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        images.append({'path': path.name, 'step': step, 'time_s': clock, 'sha256': file_digest(path)})
        print(json.dumps({'image_complete': str(path)}), flush=True)
    verify_images(source_folder, True)
    check_collection(source_folder.parent)
    immutable_json(output / 'render_manifest.json', {
        'schema': 's19-requested-native-stills-v1', 'candidate_id': 'S19',
        'source_manifest': str(source_folder / 'render_manifest.json'),
        'source_manifest_sha256': file_digest(source_folder / 'render_manifest.json'),
        'native_source': source['source'], 'native_source_sha256': source['source_sha256'],
        'images': images, 'profile': profile, 'camera': view,
        'object_display_colors': manifest['object_display_colors'],
        'interpolation': False, 'geometry_modifiers': [], 'smooth_shading': False,
        'renderer_source_sha256': file_digest(__file__), 'renderer': 'Blender ' + bpy.app.version_string,
        'model_calls': 0, 'formal_ready': False,
        'scope': 'Supplementary renders of exact accepted native samples; same fixed camera and bright-background profile.'})
    panels = ''.join('<figure><a href="{0}"><img src="{0}"></a><figcaption>{1:.2f} 秒</figcaption></figure>'.format(i['path'], i['time_s']) for i in images)
    page = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>S19 亮背景 0.90 / 1.00 秒</title><style>body{font:18px sans-serif;background:#fafbfd;color:#173c51;margin:24px}main{display:flex;flex-wrap:wrap}figure{flex:1;min-width:300px;margin:8px}img{width:100%}</style><h1>S19 · 0.90 秒与 1.00 秒 · 新版亮背景</h1><p>原生第 45、50 步；1600×1600，同一固定相机、原配色，无插帧，无几何修改。点击图片打开原图。</p><main>' + panels + '</main></html>'
    with (output / 'index.html').open('x', encoding='utf-8') as stream:
        stream.write(page)
    print(json.dumps({'status': 'RENDERED_AWAITING_REVIEW', 'output': str(output)}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-folder', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:])
    render(args.source_folder, args.output)
