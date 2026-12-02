"""Frozen auxiliary views of measured geometry, never visual acceptance.

The owner supplies a plan before the candidate runs. Frame selection is exact
and independent of the rendered appearance; unsupported geometry stays missing.
Rendering is a bounded subprocess, and every image retains its raw mesh refs.
"""
import argparse
import copy
from pathlib import Path
import subprocess
import sys
import time

from ..contracts.scene_package import approved_file, convert, digest, file_digest, immutable_json, number
from ..contracts.strict_io import exact_fields, load
from .visual import render_geometry_views, validate_visual_observation


def validate_plan(plan, instance):
    if plan is None:
        return
    exact_fields(plan, {'schema_version', 'max_render_seconds', 'rules'})
    if plan['schema_version'] != 'auxiliary-visual-plan-v1' or not 0 < number(plan['max_render_seconds']) <= 600:
        raise ValueError('bounded registered auxiliary visual plan required')
    if not isinstance(plan['rules'], list) or not 1 <= len(plan['rules']) <= 16:
        raise ValueError('one to sixteen frozen visual rules required')
    checks = {c['check_id']: c for c in instance['checks']}
    seen = set()
    for rule in plan['rules']:
        exact_fields(rule, {'rule_id', 'check_ids', 'trigger', 'stage', 'times_seconds', 'roles', 'cameras'})
        if not isinstance(rule['rule_id'], str) or not rule['rule_id'] or rule['rule_id'] in seen:
            raise ValueError('distinct visual rule identities required')
        seen.add(rule['rule_id'])
        if rule['trigger'] not in ('scheduled', 'evidence_gap', 'binding_conflict'):
            raise ValueError('unregistered visual trigger')
        if rule['stage'] not in ('loaded', 'probe', 'formal'):
            raise ValueError('unknown visual stage')
        for field in ('check_ids', 'roles'):
            if (not isinstance(rule[field], list) or not rule[field] or
                    not all(isinstance(v, str) for v in rule[field]) or len(set(rule[field])) != len(rule[field])):
                raise ValueError('explicit distinct visual checks and roles required')
        if (any(c not in checks or checks[c]['stage'] != rule['stage'] for c in rule['check_ids']) or
                any(r not in instance['roles'] for r in rule['roles']) or
                not set(rule['roles']).issubset({r for c in rule['check_ids'] for r in checks[c]['subjects']})):
            raise ValueError('visual subjects/stage must belong to the frozen checks')
        times = rule['times_seconds']
        if not isinstance(times, list) or not 1 <= len(times) <= 16 or len(set(times)) != len(times):
            raise ValueError('bounded explicit distinct visual frame times required')
        for t in times:
            if number(t) < 0:
                raise ValueError('negative visual time')
            for cid in rule['check_ids']:
                phase = instance['phases'][checks[cid]['phase_ref']]
                if isinstance(phase['start'], dict) or isinstance(phase['end'], dict):
                    raise ValueError('event-relative visual selection needs a registered selector, not guessed frames')
                if not phase['start'] <= t <= phase['end']:
                    raise ValueError('visual time outside frozen check phase')
        if not isinstance(rule['cameras'], list) or not 1 <= len(rule['cameras']) <= 8:
            raise ValueError('bounded frozen cameras required')
        for camera in rule['cameras']:
            exact_fields(camera, {'elevation_degrees', 'azimuth_degrees', 'dpi'})
            if (not -90 <= number(camera['elevation_degrees']) <= 90 or
                    not -360 <= number(camera['azimuth_degrees']) <= 360 or
                    type(camera['dpi']) is not int or not 30 <= camera['dpi'] <= 200):
                raise ValueError('camera outside bounded render domain')


def triggered(rule, report):
    if rule['stage'] != report['summary']['stage']:
        return False
    rows = [r for r in report['checks'] if r['check_id'] in rule['check_ids']]
    if rule['trigger'] == 'scheduled':
        return True
    if rule['trigger'] == 'evidence_gap':
        return any(r['status'] in ('UNAVAILABLE', 'ERROR') for r in rows)
    return any('binding' in r['reason'] or 'identity' in r['reason'] or 'provenance' in r['reason'] for r in rows)


def _verified_refs(row, execution):
    refs = row.get('raw_refs')
    if not isinstance(refs, list) or not refs:
        raise ValueError('visual geometry lacks raw evidence')
    for ref in refs:
        path = approved_file(execution['output_dir'], ref['path'])
        if (ref.get('run_id') != execution['run_id'] or
                execution['artifacts'].get(ref['path'], {}).get('sha256') != ref.get('sha256') or
                file_digest(path) != ref.get('sha256')):
            raise ValueError('visual geometry raw identity changed')
    return refs


def prepare(rule, instance, mapping, bundle, execution, output):
    """Materialize only complete, co-timed shell geometry from the current run.

    Tetrahedral surface extraction is deliberately not invented here. A port
    must supply an audited surface; a missing surface is not an empty image.
    """
    if (bundle['run_id'] != execution['run_id'] or bundle['candidate_digest'] != execution['candidate_digest'] or
            bundle['candidate_digest'] != mapping['candidate_digest'] or
            bundle['instance_digest'] != instance['instance_digest'] or bundle['mapping_digest'] != digest(mapping)):
        raise ValueError('visual request identity mismatch')
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    frame_records, provenance, artifacts = [], [], {}
    objects = [oid for role in rule['roles'] for oid in mapping['roles'][role]['object_ids']]
    if len(objects) != len(set(objects)):
        raise ValueError('ambiguous visual object binding')
    rows = bundle['observations']
    for frame_index, t in enumerate(rule['times_seconds']):
        items = []
        for object_index, oid in enumerate(objects):
            selected = {}
            for kind in ('vertex_positions', 'mesh_topology'):
                matches = [r for r in rows if r['kind'] == kind and r['subjects'] == [oid]
                           and r['time'] == t and r.get('source_stage') == rule['stage']]
                if len(matches) != 1:
                    raise ValueError('unique exact-time complete visual geometry unavailable')
                selected[kind] = matches[0]
            coords, topology = selected['vertex_positions'], selected['mesh_topology']
            points, cells = coords['value'], topology['value']
            refs = _verified_refs(coords, execution) + _verified_refs(topology, execution)
            if (coords.get('component_complete') is not True or cells.get('complete') is not True or
                    not points or cells.get('tets') or not cells.get('faces')):
                raise ValueError('complete audited shell surface required for auxiliary view')
            vertex_ids = sorted(points, key=lambda key: int(key))
            if vertex_ids != [str(i) for i in range(len(points))]:
                raise ValueError('surface connectivity requires component-local contiguous indices')
            vertices = []
            for key in vertex_ids:
                p = points[key]
                if len(p) != 3:
                    raise ValueError('world-space vector3 required')
                vertices.append([convert(number(v), coords['unit'], 'm') for v in p])
            faces = cells['faces']
            if any(len(f) != 3 or len(set(f)) != 3 or any(type(i) is not int or not 0 <= i < len(points) for i in f) for f in faces):
                raise ValueError('audited triangular surface required')
            relative = 'mesh_{}_{}.obj'.format(frame_index, object_index)
            text = ''.join('v {:.17g} {:.17g} {:.17g}\n'.format(*p) for p in vertices)
            text += ''.join('f {} {} {}\n'.format(*(i+1 for i in f)) for f in faces)
            with (output/relative).open('x') as stream:
                stream.write(text)
            artifacts[relative] = {'sha256': file_digest(output/relative)}
            binding = {'object_id': oid, 'time_seconds': t, 'raw_refs': refs,
                       'coordinate_space': 'world', 'unit': 'm', 'derivation': 'unit conversion only; no placement or deformation'}
            provenance.append(dict(binding, path=relative, sha256=artifacts[relative]['sha256']))
            items.append({'path': relative, 'object_id': oid, 'coordinate_space': 'world', 'runtime_binding_ref': digest(binding)})
        frame_records.append({'time_seconds': t, 'objects': items})
    render_execution = {'run_id': execution['run_id'], 'candidate_digest': execution['candidate_digest'],
                        'output_dir': str(output), 'artifacts': artifacts}
    request = {'schema_version': 'auxiliary-visual-request-v1', 'instance_digest': instance['instance_digest'],
               'execution_digest': digest(execution), 'rule': rule, 'render_execution': render_execution,
               'frames': frame_records, 'raw_provenance': provenance,
               'checks': [copy.deepcopy(c) for c in instance['checks'] if c['check_id'] in rule['check_ids']],
               'roles': {r: instance['roles'][r] for r in rule['roles']},
               'mapping_digest': digest(mapping), 'authority': 'auxiliary_only_no_PASS'}
    immutable_json(output/'request.json', request)
    return request


def render(request_path, seconds):
    """A real renderer with a hard wall timeout; no arbitrary candidate command."""
    request_path = Path(request_path).resolve()
    start = time.monotonic()
    with (request_path.parent/'render_stdout.txt').open('xb') as out, (request_path.parent/'render_stderr.txt').open('xb') as err:
        try:
            completed = subprocess.run([sys.executable, '-m', 'clothbenchagent.scene_verifier.visual_workflow',
                                        '--render', str(request_path)], stdout=out, stderr=err, timeout=seconds,
                                       cwd=str(Path(__file__).resolve().parents[2]))
            status = 'RENDERED' if completed.returncode == 0 else 'ERROR'
        except subprocess.TimeoutExpired:
            status = 'TIMEOUT'
    receipt = {'status': status, 'render_seconds': time.monotonic()-start, 'timeout_seconds': seconds}
    immutable_json(request_path.parent/'render_receipt.json', receipt)
    return receipt


def validate_findings(findings, request, image_root, instance):
    if not isinstance(findings, list) or len(findings) > 128:
        raise ValueError('bounded structured visual findings required')
    manifest = load(Path(image_root)/'render_manifest.json')
    if manifest['execution_digest'] != digest(request['render_execution']):
        raise ValueError('render provenance mismatch')
    result, seen = [], set()
    for finding in findings:
        if finding.get('check_id') not in request['rule']['check_ids']:
            raise ValueError('finding outside frozen visual rule')
        if (not isinstance(finding.get('objects'), list) or not finding['objects'] or
                not isinstance(finding.get('visible_observation'), str) or not finding['visible_observation'].strip() or
                not isinstance(finding.get('invisible_parts'), list) or
                finding.get('conflict') not in (None, 'identity', 'provenance', 'geometry')):
            raise ValueError('invalid or non-specific visual finding')
        value = validate_visual_observation(finding, manifest['frames'], image_root, instance,
                                            request['render_execution']['candidate_digest'])
        key = (value['check_id'], value['frame_path'])
        if key in seen:
            raise ValueError('duplicate visual votes cannot grant a conclusion')
        seen.add(key)
        value['request_digest'] = digest(request)
        # Occlusion alone does not contradict independently sufficient evidence.
        if value['invisible_parts'] and not finding.get('visible_observation', '').strip():
            value['conflict'] = None
        result.append(value)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render', required=True)
    args = parser.parse_args()
    path = Path(args.render).resolve()
    request = load(path)
    render_geometry_views(request['render_execution'], request['frames'], request['rule']['cameras'], path.parent/'images')


if __name__ == '__main__':
    main()
