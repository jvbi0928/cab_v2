"""Summarize retained garment fitting evidence without upgrading partial runs."""
import argparse
import json
from pathlib import Path
import sys
import zipfile
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import immutable_json,file_digest


def report(root):
    root=Path(root).resolve();runs=[]
    for name in ('sewing_v1','sewing_v2','sewing_low_force_v3'):
        d=root/name;execution=json.loads((d/'execution.json').read_text())
        samples=sorted(d.glob('sample_*.json'));last=json.loads(samples[-1].read_text()) if samples else None
        audits=sorted(d.glob('sewing_audit*.json'));audit=json.loads(audits[-1].read_text()) if audits else None
        runs.append(dict(name=name,status=execution['status'],wall_seconds=execution['wall_seconds'],
            completed_steps=execution['completed_steps'],requested_steps=execution['requested_steps'],
            inputs_unchanged=execution['inputs_unchanged'],last=last,
            audit_path=str(audits[-1]) if audits else None,checks=audit['checks'] if audit else None))
    meshes=[]
    for name in ('mesh_final_v4','library_mesh_skirt_v1','library_mesh_dress_v1','library_mesh_hooded_shirt_v2'):
        d=root/name;r=json.loads((d/'receipt.json').read_text())
        meshes.append(dict(name=name,status=r['status'],vertices=r['vertices'],triangles=r['triangles'],
            panels=r['panels'],seam_pairs=r['seam_pairs'],constraints=r['constraints'],receipt_sha256=file_digest(d/'receipt.json')))
    files=[ROOT/'clothbenchagent'/f for f in ('garment_geometry.py','garment_sewing_checks.py','garment_library.py','cipc_garment_assets.py')]
    files += [ROOT/'tools'/f for f in ('inspect_garment_body.py','prepare_cipc_tshirt_fixture.py','mesh_garmentcode_panels.py',
        'generate_garmentcode_patterns.py','cipc_sewing_child.py','probe_cipc_sewing.py','audit_cipc_sewing.py','render_cipc_sewing.py',
        'build_cipc_seam_reader.py','test_garment_native_ports.py','report_garment_fitting.py','requirements-garmentcode-worker.txt')]
    files += [ROOT/'native_patches/cipc_seam_reader.cpp',ROOT/'docs/implementation/garment_fitting_20261108.md']
    files += [ROOT/'tests'/f for f in ('test_garment_geometry.py','test_garment_sewing_checks.py','test_garment_library.py')]
    with zipfile.ZipFile(str(root/'implementation_sources.zip'),'x',zipfile.ZIP_DEFLATED) as archive:
        for p in files:archive.write(str(p),str(p.relative_to(ROOT)))
    result=dict(schema='garment-fitting-engineering-summary-v1',runs=runs,meshes=meshes,
        physics_accepted=False,autonomous_nl=False,body_motion_started=False,
        generated_clothing=True,reused_native_clothing=False,reused_native_body=True,
        preview=str(root/'preview_sewing_v2/index.html'),
        source_archive=dict(path='implementation_sources.zip',sha256=file_digest(root/'implementation_sources.zip')),
        sources={str(p.relative_to(ROOT)):file_digest(p) for p in files},
        remaining=['stable sewing/settling','unresolved seam intersections','gravity draping','native body motion on new garment',
                   'automatic body/placement adapter','complete seam integration-entry observer','NL autonomous integration'])
    immutable_json(root/'summary.json',result)
    print(json.dumps(dict(summary=str(root/'summary.json'),runs=[(r['name'],r['status'],r['completed_steps']) for r in runs])))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True);report(p.parse_args().root)
