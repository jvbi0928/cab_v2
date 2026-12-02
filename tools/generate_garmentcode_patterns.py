"""Generate actual curved/composable sewing patterns in an isolated environment.

No CIPC fitting or autonomous-NL claim is made by this engineering asset tool.
Use a trusted, clean checkout at the exact revision recorded by garment_library.
"""
import argparse
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.garment_library import CATALOG, REVISION, UPSTREAM, design_for, audit_pattern, canonical_pattern
from clothbenchagent.contracts.scene_package import immutable_json, file_digest


def generate(repository, output, styles, body_path=None, overrides=None):
    repository, output = Path(repository).resolve(), Path(output).absolute()
    if output.exists() or output != output.resolve():
        raise ValueError('fresh canonical output directory required')
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=str(repository), text=True).strip()
    dirty = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=all'], cwd=str(repository), text=True)
    if revision != REVISION or dirty:
        raise ValueError('pinned, unmodified, trusted GarmentCode checkout required')
    if not styles or len(set(styles)) != len(styles) or any(s not in CATALOG for s in styles):
        raise ValueError('distinct reviewed styles required')
    sys.path.insert(0, str(repository))
    import yaml
    from assets.garment_programs.meta_garment import MetaGarment
    from assets.bodies.body_params import BodyParameters
    import pygarment
    if Path(pygarment.__file__).resolve() != repository/'pygarment/__init__.py':
        raise ValueError('incorrect upstream import')
    template = repository/'assets/design_params/t-shirt.yaml'
    body_path = Path(body_path).resolve() if body_path else repository/'assets/bodies/mean_all.yaml'
    sources = [template, body_path, repository/'LICENSE', Path(__file__).resolve(),
               ROOT/'clothbenchagent/garment_library.py',repository/'assets/bodies/body_params.py']
    for name in ('pygarment', 'assets/garment_programs'):
        sources.extend(sorted((repository/name).rglob('*.py')))
    source_hashes = {str(p):file_digest(p) for p in sources}
    base = yaml.safe_load(template.read_text())['design']
    body_data = yaml.safe_load(body_path.read_text())['body']
    angle_keys = {'arm_pose_angle', 'shoulder_incl', 'hip_inclination'}
    if any(type(v) not in (int, float) or not math.isfinite(v)
           or not (0 <= v < 90 if k in angle_keys else 0 < v < 2000) for k, v in body_data.items()):
        raise ValueError('positive lengths and 0..90 degree body angles required')
    accessed = set()
    class TracedBody(BodyParameters):
        def __getitem__(self, key):
            accessed.add(key)
            return super().__getitem__(key)
    body = TracedBody(str(body_path))
    output.mkdir(parents=True)
    results = []
    for style in styles:
        design = design_for(base, style, overrides)
        garment = MetaGarment(style, body, design)
        garment.assert_non_empty(); garment.assert_total_length(); garment.assert_skirt_waistband()
        if garment.is_self_intersecting():
            raise ValueError('self-intersecting paper pattern: ' + style)
        assembled = garment.assembly()
        # Cross the data boundary first: upstream contains numpy scalar values.
        # Reject NaN/Infinity during serialization, then audit plain JSON types.
        canonical = canonical_pattern(assembled.spec)
        audit = audit_pattern(canonical)
        folder = Path(assembled.serialize(str(output), with_3d=True, with_text=False,
                                         view_ids=False, with_printable=True))
        immutable_json(folder/'resolved_design.json', design)
        immutable_json(folder/'pattern.json', canonical)
        results.append(dict(style=style, structural_audit=audit,
                            status='PATTERN_GENERATED_NOT_FITTED',
                            artifacts={str(p.relative_to(output)):file_digest(p)
                                       for p in sorted(folder.iterdir()) if p.is_file()}))
    if any(file_digest(p) != source_hashes[str(p)] for p in sources):
        raise ValueError('generation source changed during execution')
    archive_path = output/'generation_sources.zip'
    with zipfile.ZipFile(str(archive_path), 'x', zipfile.ZIP_DEFLATED) as archive:
        for path in sources:
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != source_hashes[str(path)]:
                raise ValueError('source changed while archiving')
            archive.writestr(str(path).lstrip('/'), raw)
    receipt = dict(schema='garmentcode-pattern-library-v1', upstream=UPSTREAM, revision=revision,
                   upstream_license='MIT; third-party bodies/dependencies have separate terms',
                   sources=source_hashes,
                   source_archive=dict(path=archive_path.name,sha256=file_digest(archive_path)),
                   packages={n:importlib.metadata.version(n) for n in
                             ('numpy','scipy','PyYAML','svgwrite','svgpathtools','matplotlib','CairoSVG','psutil')},
                   body_measurements=body_data, body_parameter_reads=sorted(accessed), paper_units='cm', position_units='cm',
                   placement_rotation='intrinsic XYZ degrees (upstream convention)',
                   body_fit_verified=False, simulated=False, autonomous_nl=False,
                   scope='New parameterized paper patterns, curves, explicit seam pairs and initial panel placements. '
                         'Not a triangulated, draped or native-accepted garment. Measurement values and actual accessed fields are recorded; explicit supplied measurements are not automatically anatomical ground truth.',
                   results=results)
    immutable_json(output/'receipt.json', receipt)
    print(json.dumps({'output':str(output), 'results':[(r['style'],r['structural_audit']) for r in results]}))
    return receipt


def generate_outfit(repository,output,items,body_path):
    from clothbenchagent.garment_outfit import validate_items,compose_patterns
    items=validate_items(items);output=Path(output).absolute()
    if output.exists() or output!=output.resolve():raise ValueError('fresh canonical outfit output required')
    output.mkdir(parents=True);patterns={};sources={};receipts={}
    for item in items:
        part=output/'items'/item['id']
        receipt=generate(repository,part,[item['style']],body_path,item['design_overrides'])
        patterns[item['id']]=json.loads((part/item['style']/'pattern.json').read_text())
        sources.update(receipt['sources']);receipts[item['id']]=file_digest(part/'receipt.json')
    sources[str(ROOT/'clothbenchagent/garment_outfit.py')]=file_digest(ROOT/'clothbenchagent/garment_outfit.py')
    combined=compose_patterns(items,patterns)
    immutable_json(output/'outfit/pattern.json',combined)
    receipt=dict(schema='independent-garment-outfit-patterns-v1',items=items,sources=sources,
        component_receipts=receipts,composition=combined['garment_composition'],
        pattern_sha256=file_digest(output/'outfit/pattern.json'),simulated=False,autonomous_nl=False,
        scope='Independent fresh garment patterns; no cross-garment stitches, fitted meshes or inter-item welds')
    immutable_json(output/'receipt.json',receipt)
    return receipt


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repository', required=True); p.add_argument('--output', required=True)
    p.add_argument('--style', choices=sorted(CATALOG), action='append')
    p.add_argument('--body-measurements')
    a = p.parse_args()
    generate(a.repository, a.output, a.style or list(CATALOG), a.body_measurements)
