"""Data-only asset operations for the isolated autonomous component broker.

This is not a scene orchestrator. It neither selects a target solver nor runs
the old garment runtime. Request validation is repeated inside the namespace.
"""
import json
import math
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent.workspace_components import validate_request


def execute(q):
    component=q['component'];p=q['parameters'];out=Path(q['output'])
    validate_request(component,dict(output=q['requested_output'],parameters=p))
    if out.exists() or out!=out.resolve() or out!=Path('/component/output/artifacts'):
        raise ValueError('fresh canonical component output required')
    out.parent.mkdir(parents=True,exist_ok=True)
    g=q['installation'].get('garment');summary={}
    def source(name):return Path(q['inputs'][name])
    if component=='asset.measure_features':
        from clothbenchagent.asset_features import measure
        summary=measure(p,source,out)
    elif component in ('asset.inspect','scene.inspect_initial','assembly.propose_alignment','artifact.apply_transform'):
        from clothbenchagent.artifact_geometry import execute as geometry_operation
        summary=geometry_operation(component,p,source,out)
    elif component=='mesh.surface_audit':
        from clothbenchagent.surface_geometry import audit_surfaces
        summary=audit_surfaces(source(p['surface']),[source(x) for x in p['obstacles']],
            source(p['seam_reference']) if p['seam_reference'] is not None else None,p['seam_tolerance_m'],
            surface_profile=p.get('surface_profile'),obstacle_profiles=p.get('obstacle_profiles'))
        out.mkdir();immutable_json(out/'geometry.json',summary)
    elif component=='mesh.primitive':
        from clothbenchagent.production_blender import cloth,body,write_obj,write_vtk
        from clothbenchagent.asset_formats import inspect_mesh
        shape=p['shape'];geometry=dict(p['geometry']);out.mkdir()
        if shape=='solid_sphere':
            from clothbenchagent.tet_sphere import generate_tet_sphere
            mesh=generate_tet_sphere(geometry['radius'],geometry['subdivisions'])
        else:
            if shape in ('rectangle','disk','annulus'):
                if shape=='disk':geometry=dict(radii=[0,geometry['radius']],segments=geometry['segments'])
                v,f=cloth(dict(geometry,shape=shape))
            else:v,f=body(dict(geometry,shape=shape))
            mesh=dict(vertices=v,faces=f,tets=[])
        # This is ordinary asset placement, not animation or solver state.
        ax,ay,az=[math.radians(v) for v in p['rotation_degrees']]
        def placed(point):
            x,y,z=point
            y,z=math.cos(ax)*y-math.sin(ax)*z,math.sin(ax)*y+math.cos(ax)*z
            x,z=math.cos(ay)*x+math.sin(ay)*z,-math.sin(ay)*x+math.cos(ay)*z
            x,y=math.cos(az)*x-math.sin(az)*y,math.sin(az)*x+math.cos(az)*y
            return [v+p['center'][k] for k,v in enumerate((x,y,z))]
        mesh['vertices']=[placed(point) for point in mesh['vertices']]
        kind='tet' if mesh['tets'] else 'shell' if shape in ('rectangle','disk','annulus') else 'rigid_surface'
        stats=inspect_mesh(mesh,kind)
        if len(mesh['vertices'])>20000 or len(mesh['faces'])>40000 or len(mesh['tets'])>40000:raise ValueError('mesh output resource grant exceeded')
        target=out/('mesh.vtk' if mesh['tets'] else 'mesh.obj')
        if mesh['tets']:write_vtk(target,mesh['vertices'],mesh['tets'])
        else:write_obj(target,mesh['vertices'],mesh['faces'])
        summary=dict(shape=shape,representation=kind,vertices=len(mesh['vertices']),triangles=len(mesh['faces']),
            tetrahedra=len(mesh['tets']),bounds=stats['bounds'],mesh_sha256=file_digest(target),
            generator='existing production_blender/tet_sphere functions',parameters=p)
        immutable_json(out/'generation.json',summary)
    elif component=='body.measure':
        from tools.sewn_garment_worker import measure
        out.mkdir();measure(Path(g['measurement_body']),Path(g['repository']),out,p['lower_body'])
        r=load(out/'body_profile_receipt.json')
        summary=dict(measurement_fields=len(r['measurements']),provenance=r['provenance'],
            coordinate_mapping=r['coordinate_mapping'],measurement_length_unit=r['measurement_length_unit'],
            scope='Registered landmarks/section proxies and explicitly estimated fields, not arbitrary anatomy inference')
    elif component=='garment.pattern':
        from tools.generate_garmentcode_patterns import generate
        r=generate(g['repository'],out,[p['style']],source(p['body_measurements']),p['design_overrides'])
        summary=dict(style=p['style'],structural_audit=r['results'][0]['structural_audit'],body_fit_verified=False)
    elif component=='garment.compose':
        from clothbenchagent.garment_outfit import compose_patterns
        pattern=compose_patterns(p['items'],{k:load(source(v)) for k,v in p['patterns'].items()})
        out.mkdir();immutable_json(out/'pattern.json',pattern);immutable_json(out/'composition.json',pattern['garment_composition'])
        summary=dict(garments=len(p['items']),panels=len(pattern['pattern']['panels']),
            seam_pairs=len(pattern['pattern']['stitches']),inter_garment_stitches=0)
    elif component=='garment.mesh':
        from tools.mesh_garmentcode_panels import mesh
        r=mesh(g['repository'],source(p['pattern']),out,p['spacing_m']*100,p['floor_y_m'],
            source(p['placement']) if 'placement' in p else None)
        summary={k:r[k] for k in ('vertices','triangles','panels','seam_pairs','constraints','target_spacing_m')}
        summary['coordinate_construction']=dict(material_unit='m',placement_unit='m',
            conversion_from_pattern_cm=.01,up_axis='+y',placement_y_offset_m=p['floor_y_m'],
            per_panel_translation_input=p.get('placement'),
            scope='Actual mesher conversion and explicit offsets, not proof of alignment to an exported body')
    elif component=='garment.place':
        from tools.prepare_garment_placement import prepare
        from clothbenchagent.garment_placement import REGISTERED_INITIAL_PLACEMENT_POLICIES
        from clothbenchagent.cipc_garment_assets import read_native_obj
        from clothbenchagent.workspace_objects import transformed_asset
        t=p['body_transform'];mesh=read_native_obj(source(p['body']))
        vec=lambda x:dict(vector='JGSL.Vector3d',values=x)
        c=dict(loader='add_mannequin',operands=[vec(t[k]) for k in ('translation','scale','rotation_center','rotation_axis')]+[t['angle_degrees']])
        points=transformed_asset(mesh,c)
        body=out.parent/'body_geometry.obj'
        with body.open('x') as stream:
            for v in points:stream.write('v '+' '.join('%.17g'%x for x in v)+'\n')
            for f in mesh['faces']:stream.write('f '+' '.join(str(i+1) for i in f)+'\n')
        request=immutable_json(out.parent/'geometry_request.json',dict(schema_version='geometric-placement-proposal-v1',
            stage=str(source(p['stage'])),body=str(source(p['body'])),inputs={},
            origin='explicit geometric transform, not native readback'))
        policy=next(q for q in REGISTERED_INITIAL_PLACEMENT_POLICIES if q['schema_version']==p['search_policy'])
        r=prepare(source(p['panel_mesh']),None,request,out,p['clearance_m'],policy,body_geometry=body)
        summary=dict(rest_topology_seams_unchanged=r['rest_topology_seams_unchanged'],
            final_geometry=r['final_geometry'],seam_path_status=r['seam_paths']['status'],
            placement_basis=r['placement_basis'],body_transform=t)
    elif component=='body.export':
        from clothbenchagent.body_asset_package import load_package
        from clothbenchagent.body_asset_coordinates import export
        summary=export(load_package(g['body_package']),p,out)
    else:raise ValueError('unimplemented component')
    result=dict(schema_version='workspace-component-result-v1',component=component,summary=summary,
        simulated=False,scene_accepted=False,physics_certified=False,
        scope='Professional asset operation only; no task, fit or dynamics acceptance')
    immutable_json(out/'component_result.json',result)
    print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':
    args=sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else sys.argv[1:]
    if len(args)!=1:raise ValueError('one owner-created data request required')
    execute(load(args[0]))
