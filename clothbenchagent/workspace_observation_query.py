"""Bounded queries over verified native states; never a task acceptance test.

Object metrics are solver-independent SI reductions. Native numerical metrics
retain their adapter's scope and definition and are never assigned to an object.
"""
import json
import math
from pathlib import Path
import tempfile

import numpy as np

from .contracts.scene_package import digest, file_digest, immutable_json
from .contracts.strict_io import load
from .diagnostic_adapters import adapter_for

PROJECTION_VERSION='verified-observation-projection-v2'


METRICS = dict(
    vertex_count=dict(unit='1', definition='Number of vertices in the selected native range.'),
    position_bounds=dict(unit='m', definition='World-coordinate minimum and maximum, not surface clearance.'),
    max_speed=dict(unit='m/s', definition='Maximum Euclidean native velocity; never estimated from positions.'),
    free_kinetic_energy=dict(unit='J', definition='Sum 0.5*m*v^2 over unconstrained DOFs. Not total energy.'),
    max_constraint_error=dict(unit='m', definition='Maximum absolute coordinate error over constrained DOFs; zero when known unconstrained.'),
    max_step_displacement=dict(unit='m', definition='Maximum Euclidean displacement from the immediately preceding native state, not the preceding queried frame.'))


def selection(metrics=None, object_ids=None, frames=None, time_range=None, offset=0, limit=8):
    metrics = ['position_bounds', 'max_speed'] if metrics is None else metrics
    for name, values, maximum in (('metrics', metrics, 8), ('object_ids', object_ids, 8), ('frames', frames, 16)):
        if values is not None and (not isinstance(values, list) or not 1 <= len(values) <= maximum or
                any(type(v) is not (int if name == 'frames' else str) for v in values) or len(set(values)) != len(values)):
            raise ValueError('bounded distinct '+name+' required')
    if any(not m or len(m) > 128 for m in metrics):raise ValueError('bounded metric names required')
    if object_ids and any(not s or len(s) > 512 for s in object_ids):raise ValueError('bounded object IDs required')
    if frames is not None and (frames != sorted(frames) or frames[0] < 0):raise ValueError('ordered nonnegative frames required')
    if time_range is not None:
        if (frames is not None or not isinstance(time_range, list) or len(time_range) != 2 or
                any(type(t) not in (int, float) or not math.isfinite(t) or t < 0 for t in time_range) or time_range[0] > time_range[1]):
            raise ValueError('closed nonnegative time range [start_s,end_s], exclusive with frames, required')
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 16:
        raise ValueError('nonnegative offset and limit 1..16 required')
    return dict(metrics=metrics, object_ids=object_ids, frames=frames, time_range=time_range)


def _array(frame, name, shape):
    value = frame.get(name)
    if value is None:return None
    raw = np.asarray(value)
    if raw.dtype.kind not in 'iuf' or raw.shape != shape or not np.isfinite(raw).all():
        raise ValueError('invalid native '+name)
    return raw.astype(float)


def reductions(frame, ranges, names, previous):
    n = len(frame['positions']);p = _array(frame, 'positions', (n, 3))
    if not n:raise ValueError('empty native positions')
    v = _array(frame, 'velocities', (n, 3));m = _array(frame, 'masses', (n,))
    if m is not None and (m < 0).any():raise ValueError('negative native mass')
    free = errors = None
    if frame.get('constraints') is not None:
        free = np.ones((n, 3), dtype=bool);errors = np.zeros((n, 3));seen = set()
        ids = {i:k for k, i in enumerate(frame['vertex_ids'])}
        for c in frame['constraints']:
            if c['vertex'] not in ids or not c['dofs']:raise ValueError('invalid native constrained vertex')
            index = ids[c['vertex']]
            for d in c['dofs']:
                if type(d) is not int or d not in (0, 1, 2) or (index, d) in seen:raise ValueError('invalid native constrained DOF')
                seen.add((index, d));free[index, d] = False
                target = c['target'][d]
                if type(target) not in (int, float) or not math.isfinite(target):raise ValueError('invalid native target')
                errors[index, d] = abs(p[index, d]-target)
    objects = []
    for object_id, lo, hi in ranges:
        values = {}
        for name in names:
            value = None;reason = None
            if name == 'vertex_count':value = hi-lo
            elif name == 'position_bounds':value = [p[lo:hi].min(axis=0).tolist(), p[lo:hi].max(axis=0).tolist()]
            elif name == 'max_speed':
                if v is not None:value = float(np.linalg.norm(v[lo:hi], axis=1).max())
                else:reason = 'No native velocities; position differences are not substituted.'
            elif name == 'free_kinetic_energy':
                if v is not None and m is not None and free is not None:value = float((.5*m[lo:hi,None]*v[lo:hi]**2*free[lo:hi]).sum())
                else:reason = 'Native velocities, masses and known constrained DOFs are required.'
            elif name == 'max_constraint_error':
                if errors is not None:value = float(errors[lo:hi].max())
                else:reason = 'Native constraint inventory is unavailable.'
            elif name == 'max_step_displacement':
                if previous is not None:value = float(np.linalg.norm(p[lo:hi]-previous[lo:hi], axis=1).max())
                else:reason = 'Initial state has no preceding state.'
            values[name] = dict(status='measured' if value is not None else 'unavailable', value=value)
            if reason:values[name]['reason'] = reason
        objects.append(dict(object_id=object_id, scope='whole_native_inventory' if object_id is None else 'native_object_range', metrics=values))
    return objects, p


def project(rows, adapter, job, query):
    """Exhaustion is mandatory: verified streams may reject their final hashes."""
    general = [m for m in query['metrics'] if m in METRICS]
    native = [m[7:] for m in query['metrics'] if m.startswith('native:') and m[7:] in adapter.catalog]
    if len(general)+len(native) != len(query['metrics']):raise ValueError('unknown metric; use general catalog or native:<adapter metric>')
    previous = identity = None;seen_frames = set();count = 0
    for state, raw in rows:
        frame = adapter.adapt(state, raw, job)
        current = digest([frame['vertex_ids'], frame['topology_identity'],
            [(c.get('object_id'), c.get('range')) for c in state.get('components', [])]])
        if identity is not None and identity != current:raise ValueError('native correspondence or object ownership changed')
        identity = current
        ranges = [(None, 0, len(frame['positions']))]
        if query['object_ids']:
            available = {}
            for c in state.get('components', []):
                name = c['object_id'];r = c['range']
                if name in available or len(r) != 4 or any(type(v) is not int for v in r) or not 0 <= r[0] < r[2] <= len(frame['positions']):
                    raise ValueError('invalid or duplicate native object range')
                available[name] = (name, r[0], r[2])
            if not set(query['object_ids']).issubset(available):
                raise ValueError('requested object is absent from actual native inventory; available IDs='+
                    str(sorted(available)[:16])[:1500]+'. Omit object_ids for whole-native-inventory metrics; '
                    'a task object name is not automatically a native ownership range. No simulation was changed or restarted.')
            ranges = [available[name] for name in query['object_ids']]
        objects, positions = reductions(frame, ranges, general, previous)
        previous = positions;count += 1
        i, t = frame['sequence'], frame['time'];seen_frames.add(i)
        if query['frames'] is not None and i not in query['frames']:continue
        if query['time_range'] is not None and not query['time_range'][0] <= t <= query['time_range'][1]:continue
        numerical = {name:frame['numerical'].get(name, dict(status='unavailable', value=None,
            reason=adapter.catalog[name].get('reason', 'No native readback for this metric.'))) for name in native}
        yield dict(sequence=i, time_s=t, phase=raw.get('phase'), objects=objects if general else [],
            native_metrics=numerical, native_scope='Adapter-defined solver scope, not object-specific')
    if not count:raise ValueError('no native states available')
    if query['frames'] is not None and not set(query['frames']).issubset(seen_frames):
        raise ValueError('requested frame is absent from the verified source range')


def query(workspace, job, metrics=None, object_ids=None, frames=None, time_range=None, offset=0, limit=8, diagnostic_prefix=False):
    from .repository_execution import observation_source,diagnostics
    from .agent_workspace import inventory, safe_path
    select = selection(metrics, object_ids, frames, time_range, offset, limit)
    if type(diagnostic_prefix) is not bool:raise ValueError('explicit diagnostic_prefix boolean required')
    workspace.verify()
    rows, binding = observation_source(workspace, job, diagnostic_prefix)
    adapter = diagnostics(workspace)
    identity = dict(job=job, source=binding, selection=select, capabilities=adapter.capabilities(),
        projection_version=PROJECTION_VERSION,implementation_digest=digest(workspace.authority['implementation']))
    dest = workspace.root/'evidence'/('query_'+digest(identity))
    receipt=workspace.owner/'observation_query_cache'/(digest(identity)+'.json')
    if receipt.exists():
        saved=load(receipt,max_bytes=128*1024)
        manifest=load(safe_path(dest,'manifest.json'),max_bytes=128*1024)
        if (saved.get('identity')!=identity or saved.get('manifest_sha256')!=file_digest(dest/'manifest.json') or
                manifest.get('identity')!=identity or file_digest(safe_path(dest,'rows.jsonl'))!=manifest.get('rows_sha256')):
            raise ValueError('query evidence changed')
        if binding.get('source_manifest_kind') in ('native-target-state-stream-v1','native-target-state-stream-v2'):
            from .native_target_observation import verify_stream_files
            root=safe_path(workspace.owner/'jobs',job)/'native'
            source_manifest=verify_stream_files(root,binding['source_identity'])
            if file_digest(root/'stream_manifest.json')!=binding['source_manifest_sha256']:
                raise ValueError('query native manifest changed')
            source_check='all previously verified sealed source bytes rehashed; no repeated projection'
        else:
            # A committed failure prefix may have a torn tail. Retain its
            # stricter journal validation until a byte-only prefix verifier
            # exists; never treat a prefix as a sealed successful stream.
            for _ in rows:pass
            source_check='complete committed source reverified; no repeated projection'
        if hasattr(rows,'close'):rows.close()
        page,count=_page(dest/'rows.jsonl',offset,limit)
        if count!=manifest['rows']:raise ValueError('query cached row coverage changed')
        return _result(job,select,binding,dest,manifest,page,count,offset,adapter,True,source_check)
    existing = inventory(workspace.root/'evidence', workspace.limits)
    remaining = workspace.limits['max_work_bytes']-sum(v['bytes'] for v in existing.values())
    with tempfile.TemporaryDirectory(prefix='query_', dir=str(workspace.owner)) as temporary:
        temp = Path(temporary)/'payload';temp.mkdir();report = temp/'rows.jsonl';count = size = 0;page = [];page_bytes = 0
        with report.open('xb') as out:
            for row in project(rows, adapter, job, select):
                data = (json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(',', ':'))+'\n').encode()
                out.write(data);size += len(data)
                if size > min(workspace.limits['max_file_bytes'], workspace.limits['max_work_bytes']):raise ValueError('query report exceeds evidence grant; narrow the time/frame selection')
                if count >= offset and len(page) < limit and page_bytes+len(data) <= 12000:
                    page.append(row);page_bytes += len(data)
                # Do not skip a large row and later return a noncontiguous page.
                elif count >= offset and len(page) < limit:limit = len(page)
                count += 1
        manifest = dict(identity=identity, rows=count, rows_sha256=file_digest(report))
        immutable_json(temp/'manifest.json', manifest)
        if dest.exists():
            if load(safe_path(dest, 'manifest.json'), max_bytes=128*1024) != manifest or file_digest(safe_path(dest, 'rows.jsonl')) != manifest['rows_sha256']:
                raise ValueError('query evidence changed')
        else:
            if size+(temp/'manifest.json').stat().st_size > remaining or len(existing)+2 > workspace.limits['max_work_files']:
                raise ValueError('query export exceeds shared evidence allowance')
            temp.rename(dest)
        if count > offset and not page:raise ValueError('one query row exceeds context grant; select fewer objects/metrics')
    receipt.parent.mkdir(exist_ok=True)
    immutable_json(receipt,dict(identity=identity,manifest_sha256=file_digest(dest/'manifest.json'),
        validation='full source exhaustion and complete projection before publication'))
    return _result(job,select,binding,dest,manifest,page,count,offset,adapter,False,'full verified source traversal and projection')


def _page(path,offset,limit):
    from .contracts.strict_io import loads
    page=[];size=0;count=0;blocked=False
    with path.open('rb') as stream:
        for line in stream:
            if count>=offset and len(page)<limit and not blocked:
                if size+len(line)<=12000:page.append(loads(line.decode('utf-8')));size+=len(line)
                else:blocked=True
            count+=1
    if count>offset and not page:raise ValueError('one query row exceeds context grant; select fewer objects/metrics')
    return page,count


def _result(job,select,binding,dest,manifest,page,count,offset,adapter,cache_hit,source_check):
    return dict(schema_version='native-observation-query-v1', job=job, selection=select, source=binding,
        rows=page, total_matching_rows=count, next_offset=offset+len(page) if offset+len(page)<count else None,
        general_metrics={m:METRICS[m] for m in select['metrics'] if m in METRICS},
        native_metrics={m[7:]:adapter.catalog[m[7:]] for m in select['metrics'] if m.startswith('native:')},
        report='evidence/'+dest.name+'/rows.jsonl', report_sha256=manifest['rows_sha256'],
        cache_hit=cache_hit,source_verification=source_check,
        scene_accepted=False, physics_certified=False,
        scope='Selected verified observations only. Missing fields/tail and unqueried intervals are not passes. Cached reductions require unchanged complete source identity; failed prefixes retain journal verification.')
