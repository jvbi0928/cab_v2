"""Engineering-only fresh paper/load/rigid-placement probe; NO motion or NL claim.

This diagnostic never supplies its assets to a later autonomous trial.
"""
import argparse
import json
from pathlib import Path
import sys
import zipfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from clothbenchagent import sewn_garment_plan as spec
from clothbenchagent import sewn_garment_runtime as runtime


def probe(output,config,repository,build,style):
    output=Path(output).absolute()
    if output.exists() or output!=output.resolve():raise ValueError('fresh canonical probe output required')
    repository=Path(repository).resolve();build=Path(build).resolve()
    cfg,source_files=runtime.configure(config,repository,build)
    plan=dict(style=style,shirt_width_factor=1.2,shirt_length_factor=1.4,sleeve_length_factor=.9,
        hood_length_factor=1.15,hood_depth_factor=1.3,nominal_spacing=.01,body_profile=spec.BODY,
        static_seconds=5.,motion_sequence='Rumba_Dancing',motion_frames=80,dt=.04,gravity=[0.,-9.81,0.])
    params=runtime.binding_parameters(plan);output.mkdir(parents=True)
    immutable_json(output/'probe_authority.json',dict(kind='engineering_geometry_probe',
        autonomous_nl=False,integrated_steps=0,parameters=params,source_files=source_files,
        probe_sha256=file_digest(__file__),scope='fresh draft and initial placement only; cannot certify sewing or body motion'))
    with zipfile.ZipFile(str(output/'probe_sources.zip'),'x',zipfile.ZIP_DEFLATED) as archive:
        for path,sha in sorted(source_files.items()):
            if file_digest(path)!=sha:raise ValueError('probe source changed')
            archive.write(path,path.lstrip('/'))
    immutable_json(output/'probe_sources.json',dict(source_files=source_files,
        archive_sha256=file_digest(output/'probe_sources.zip'),authority_sha256=file_digest(output/'probe_authority.json')))
    body=repository/spec.BODY_PROFILE['native_relative_path'];production=output/'production'
    req=immutable_json(output/'production_request.json',dict(output=str(production),runtime=cfg,
        binding=dict(parameters=params),body=str(body)))
    worker=str(ROOT/'tools/sewn_garment_worker.py')
    try:
        runtime.command([cfg['geometry_python'],'-B',worker,'produce',str(req)],ROOT,output/'produce.log',300)
        runtime.verify_production(production,req,dict(parameters=params))
        stage=production/'mesh/stage.obj';binary=next(build.glob('JGSL*.so'))
        reference=dict(repository=str(repository),build=str(build),stage=str(stage),body=str(body),seam_reader=cfg['seam_reader'],
            inputs={str(p):file_digest(p) for p in (stage,body,binary)},
            production_request_sha256=file_digest(req),production_receipt_sha256=file_digest(production/'production_receipt.json'),
            production_receipt=str(production/'production_receipt.json'),production_request=str(req))
        ref=immutable_json(output/'reference.json',reference)
        load=immutable_json(output/'load_request.json',dict(reference,output=str(output/'native_load')))
        runtime.command([cfg['native_python'],'-B',worker,'load',str(load)],ROOT,output/'load.log',120)
        placement=immutable_json(output/'placement_request.json',dict(panel_mesh=str(production/'mesh/panel_mesh.json'),
            initial_native=str(output/'native_load/snapshot.json'),reference_request=str(ref),
            output=str(output/'placement'),clearance=spec.BODY_PROFILE['support_clearance_m'],
            initialization_policy=spec.INITIAL_PLACEMENT_POLICY))
        runtime.command([cfg['geometry_python'],'-B',worker,'place',str(placement)],ROOT,output/'place.log',300)
        result=dict(status='INITIAL_GEOMETRY_PASSED',integrated_steps=0,autonomous_nl=False,physics_accepted=False)
    except Exception as exc:
        result=dict(status='STOPPED',error=str(exc),integrated_steps=0,autonomous_nl=False,physics_accepted=False)
    immutable_json(output/'result.json',result);print(json.dumps(result));return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True)
    p.add_argument('--runtime',default=str(ROOT/'docs/development_texts/sewn_garment_runtime_20261108.json'))
    p.add_argument('--repository',default='/home/gts/benchmark/projects/Codim-IPC-main')
    p.add_argument('--build',default=str(ROOT/'output/garment_dynamics_20261108/native_port_v1/build'))
    p.add_argument('--style',choices=sorted(spec.STYLE_FIELDS),default='hooded_shirt');a=p.parse_args()
    result=probe(a.output,a.runtime,a.repository,a.build,a.style)
    sys.exit(0 if result['status']=='INITIAL_GEOMETRY_PASSED' else 1)
