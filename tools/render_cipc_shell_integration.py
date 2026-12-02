"""Render actual native shell snapshots of an OWNER-AUTHORED integration test.

Not an Agent success figure. Never alter geometry, add supports, interpolate
frames, or reuse the MSC six-cloths/one-volume visual assumptions.
"""
import argparse
import html
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import file_digest, immutable_json, number
from clothbenchagent.contracts.strict_io import confined, load, loads
from clothbenchagent.native_cipc import validate_snapshot_clock


def shell_groups(record):
    raw = record['native_snapshot']
    nodes = raw['nodes']
    if raw['tetrahedra'] or [n['id'] for n in nodes] != list(range(len(nodes))):
        raise ValueError('complete pure-shell node sequence required')
    points = [n['position'] for n in nodes]
    if any(len(p) != 3 for p in points): raise ValueError('XYZ required')
    for point in points:
        for value in point: number(value)
    groups, covered_nodes, covered_faces, names = [], set(), set(), set()
    for component in record['components']:
        a,b,c,d = component['range']
        if (component['representation'] != 'cloth' or component['object_id'] in names or
                not 0 <= a < c <= len(nodes) or not 0 <= b < d or covered_nodes.intersection(range(a,c))):
            raise ValueError('ambiguous shell ownership')
        names.add(component['object_id'])
        faces = [r for r in raw['triangles'] if b <= r[0] < d]
        if ([f[0] for f in faces] != list(range(b,d)) or covered_faces.intersection(range(b,d)) or
                any(len(f) != 4 or any(not a <= v < c for v in f[1:]) for f in faces)):
            raise ValueError('ambiguous shell topology')
        covered_nodes.update(range(a,c)); covered_faces.update(range(b,d))
        groups.append((component['object_id'], points[a:c], [[v-a for v in f[1:]] for f in faces]))
    if covered_nodes != set(range(len(nodes))) or covered_faces != {f[0] for f in raw['triangles']}:
        raise ValueError('unregistered native geometry')
    return groups


def integration_frames(root):
    """Read historical S01 or fresh S02/S03 engineering evidence strictly."""
    root = Path(root).absolute()
    result = load(root/'result.json')
    if (result['agent_closed_loop_success'] is not False or result['formal_ready'] is not False or
            result['status'] != 'PASS'):
        raise ValueError('passing engineering-only evidence required')
    def verified(relative):
        path = confined(root, relative)
        if file_digest(path) != result['artifacts'][relative]:
            raise ValueError('integration artifact changed')
        return path
    authority = load(verified('authority.json'))
    if authority['evidence_level'] != 'owner_authored_native_integration_test':
        raise ValueError('wrong origin')
    cid = authority.get('candidate_id', 'S01')
    if cid not in ('S01','S02','S03'): raise ValueError('unsupported engineering preview')
    fresh = cid in ('S02','S03')
    prefix = 'normal/' if fresh else ''
    if fresh:
        normal = load(verified('normal/result.json'))
        if (authority.get('model_calls') != 0 or authority.get('fresh_assets') is not True or
                authority.get('allowed_asset_ids') != [] or normal.get('control_passed') is not True):
            raise ValueError('fresh owner-fixture evidence required')
    process = load(verified(prefix+'process.json'))
    if process['exit_code'] != 0 or process['timeout']: raise ValueError('incomplete native execution')
    raw_path = verified(prefix+'execution/observations/observations.jsonl')
    run_id = root.name+('_normal' if fresh else '')
    frames, previous, sequence, components, count = [], None, 0, None, 0
    with raw_path.open() as stream:
        for i,line in enumerate(stream):
            row = loads(line)
            if (row['run_id'] != run_id or row['coordinate_space'] != 'world' or
                    row['length_unit'] != 'm' or row['schema_version'] != 'cipc-native-v1'):
                raise ValueError('raw identity/coordinates differ')
            if components is None: components = row['components']
            if row['components'] != components: raise ValueError('component mapping changed')
            sequence = validate_snapshot_clock(row['native_snapshot']['step'], row['time'], previous, sequence)
            previous = row['time']; count += 1
            if abs(previous-i*.02)>1e-12: raise ValueError('missing or retimed native frame')
            groups = shell_groups(row)
            if i in (0,10,20,30): frames.append((i,row['time'],groups))
    if count != 31 or len(frames) != 4: raise ValueError('complete native development window required')
    return frames,raw_path,cid


def main():
    import bpy
    from mathutils import Vector, Matrix
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--integration', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    root, output = Path(args.integration).absolute(), Path(args.output).absolute()
    frames, raw_path, cid = integration_frames(root)
    raw_sha = file_digest(raw_path)
    if output.exists() or any(p.is_symlink() for p in (output,)+tuple(output.parents)):
        raise ValueError('new nonredirected render directory required')
    output.mkdir(parents=True)
    started = time.monotonic()
    bpy.ops.object.select_all(action='SELECT'); bpy.ops.object.delete(use_global=False)
    scene = bpy.context.scene; scene.render.engine = 'CYCLES'; scene.cycles.device = 'CPU'
    scene.cycles.samples = 24; scene.cycles.use_denoising = False
    scene.render.resolution_x = 640; scene.render.resolution_y = 640; scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'PNG'
    scene.world.use_nodes = True
    scene.world.node_tree.nodes['Background'].inputs['Color'].default_value = (.88,.91,.97,1)
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value = .65
    camera = bpy.data.objects.new('fixed_camera',bpy.data.cameras.new('fixed_camera')); scene.collection.objects.link(camera)
    from tools.render_cipc_shell_trial import camera_fit
    view = camera_fit(frames)
    location = view['location']; target = Vector(view['target']); forward = (target-Vector(location)).normalized()
    right = forward.cross(Vector((0,1,0))).normalized(); up = right.cross(forward).normalized()
    camera.matrix_world = Matrix((right,up,-forward)).transposed().to_4x4(); camera.location = location
    camera.data.type = 'ORTHO'; camera.data.ortho_scale = view['ortho_scale']; scene.camera = camera
    for name,position,energy in (('key',(2,4,3),180),('fill',(-3,2,-2),100)):
        data = bpy.data.lights.new(name,'AREA'); data.energy = energy; data.size = 4
        lamp = bpy.data.objects.new(name,data); scene.collection.objects.link(lamp); lamp.location = position
        lamp.rotation_euler = (target-lamp.location).to_track_quat('-Z','Y').to_euler()
    material = bpy.data.materials.new('cloth'); material.use_nodes = True
    shader = material.node_tree.nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value = (.045,.35,.48,1); shader.inputs['Roughness'].default_value = .75
    rendered = []
    for step,clock,groups in frames:
        for obj in list(bpy.data.objects):
            if obj.type == 'MESH': bpy.data.objects.remove(obj,do_unlink=True)
        for name,points,faces in groups:
            mesh = bpy.data.meshes.new(name); mesh.from_pydata(points,[],faces); mesh.update()
            obj = bpy.data.objects.new(name,mesh); scene.collection.objects.link(obj); mesh.materials.append(material)
        name = 'frame_{:04d}.png'.format(step); scene.render.filepath = str(output/name)
        bpy.ops.render.render(write_still=True)
        rendered.append({'step':step,'time_s':clock,'path':name,'sha256':file_digest(output/name)})
    if file_digest(raw_path) != raw_sha: raise ValueError('native source changed during rendering')
    immutable_json(output/'render_manifest.json', {'evidence_level':'owner_authored_native_integration_test','candidate_id':cid,
        'agent_closed_loop_success':False,'formal_ready':False,'geometry_source':'native_snapshot positions/triangles',
        'source_path':str(raw_path),'source_sha256':raw_sha,'result_sha256':file_digest(root/'result.json'),
        'renderer_source_sha256':file_digest(__file__),'renderer':'Blender '+bpy.app.version_string+' Cycles CPU',
        'geometry_modifiers':[],'scene_transform':'identity world meters, Y up','frames':rendered,
        'camera':{'location':list(camera.location),'ortho_scale':camera.data.ortho_scale},'wall_seconds':time.monotonic()-started})
    panels = ''.join('<figure><img src="{}"><figcaption>原生第 {} 帧，t = {:.2f} s</figcaption></figure>'.format(
        html.escape(r['path']),r['step'],r['time_s']) for r in rendered)
    description = ('新素材由工程配方经 Blender 生成，驱动配置由工程端编写；固定上方两角 8 个顶点，中间边缘自由。' if cid=='S02' else
        '新素材由工程配方经 Blender 生成，驱动配置由工程端编写；固定中央 3×3 个顶点，外围 432 点自由。' if cid=='S03' else
        '使用此前 Agent 生成的布料素材，驱动配置由工程端编写；固定 X = −0.5 m 整边。')
    (output/'index.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>'+cid+' 原生驱动工程验证</title>'
        '<style>body{font:16px sans-serif;margin:24px;background:#edf1f6}main{display:grid;grid-template-columns:repeat(2,minmax(240px,640px));gap:16px}'
        'figure{margin:0;background:white;padding:10px}img{width:100%}</style><h1>'+cid+'：原生驱动工程验证</h1>'
        '<p>'+description+'本次没有调用模型，不是 Agent 自主构建成功，不计入论文成功率。</p>'
        '<p>固定相机、原始顶点和三角面；无补帧、平滑、增厚或额外支撑。可视化不代替数值检查。</p>'
        '<main>'+panels+'</main></html>',encoding='utf-8')
    print(json.dumps({'frames':len(rendered),'output':str(output),'agent_closed_loop_success':False}))


if __name__ == '__main__': main()
