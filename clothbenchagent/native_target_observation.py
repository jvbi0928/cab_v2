"""Bounded streaming of actual native state; no model-authored observations.

The raw integration input and native snapshot are retained for every step.
Only small summaries go back to the model. A motion warning blocks promotion,
but is NOT itself proof of an incorrect solver or a prescribed bounce curve.
"""
import itertools
import json
from pathlib import Path

from .contracts.scene_package import digest, file_digest, immutable_json, number
from .contracts.strict_io import load, loads
from .repository_probe_fixtures import _permutation, _faces, _close

MAX_LINE = 64*1024**2


class StateWriter:
    def __init__(self, root, identity, checkpointed=False):
        self.root=Path(root); self.identity=identity; self.count=0
        self.states=(self.root/'states.jsonl').open('xb')
        self.raw=(self.root/'raw_states.jsonl').open('xb');self.poisoned=False
        from .native_state_journal import CheckpointIndex
        self.checkpoints=CheckpointIndex(root,identity) if checkpointed else None

    def append(self, state, raw):
        if self.poisoned:raise ValueError('failed state append cannot be resumed in place')
        if self.checkpoints:self.checkpoints.prepare(state,raw)
        encoded=[(json.dumps(value,separators=(',',':'),allow_nan=False)+'\n').encode('utf-8') for value in (state,raw)]
        if any(len(line)>MAX_LINE for line in encoded):raise ValueError('native state exceeds bounded row size')
        self.poisoned=True
        for stream,line in zip((self.states,self.raw),encoded):
            stream.write(line);stream.flush()
        if self.checkpoints:self.checkpoints.commit(state,raw,encoded,(self.states,self.raw))
        self.count+=1
        self.poisoned=False

    def finish(self, consumed):
        if self.poisoned:raise ValueError('cannot seal failed append as a complete stream')
        self.states.close();self.raw.close()
        names=['states.jsonl','raw_states.jsonl']
        if self.checkpoints:
            self.checkpoints.close();names+=['checkpoint_head.json','checkpoint_journal.jsonl']
        value=dict(schema_version='native-target-state-stream-v2' if self.checkpoints else 'native-target-state-stream-v1',identity=self.identity,
            observer_origin='owner_native_readback',state_count=self.count,
            first_input_consumed=consumed,
            files={name:dict(bytes=(self.root/name).stat().st_size,sha256=file_digest(self.root/name))
                   for name in names})
        immutable_json(self.root/'stream_manifest.json',value)
        return value


def lines(path):
    with Path(path).open('rb') as stream:
        while True:
            line=stream.readline(MAX_LINE+1)
            if not line:break
            if len(line)>MAX_LINE or not line.endswith(b'\n'):raise ValueError('oversized or truncated native row')
            yield loads(line.decode('utf-8'))


def verify_stream_files(root, identity):
    """Byte identity only. Reuse is valid only after a full verified traversal.

    This does not itself establish correspondence, row count or physical
    correctness. It lets a retained derived report avoid redoing reductions
    when every already-validated source byte is still identical.
    """
    root=Path(root);manifest=load(root/'stream_manifest.json')
    version=manifest['schema_version'];names={'states.jsonl','raw_states.jsonl'}
    if version=='native-target-state-stream-v2':names|={'checkpoint_head.json','checkpoint_journal.jsonl'}
    if (version not in ('native-target-state-stream-v1','native-target-state-stream-v2') or manifest['identity']!=identity or
            manifest['observer_origin']!='owner_native_readback' or manifest['first_input_consumed'] is not True or
            set(manifest['files'])!=names):
        raise ValueError('missing or wrong native stream provenance')
    for name,item in manifest['files'].items():
        path=root/name
        if path.is_symlink() or path.stat().st_size!=item['bytes'] or file_digest(path)!=item['sha256']:
            raise ValueError('native stream changed after completion')
    return manifest


def verified_stream(root, identity):
    root=Path(root);manifest=verify_stream_files(root,identity)
    version=manifest['schema_version']
    count=0
    if version=='native-target-state-stream-v2':
        from .native_state_journal import checkpoint,verified_prefix
        head,binding=checkpoint(root,identity)
        if any(binding['source_coverage']['uncommitted_tail_bytes'].values()) or head['state_count']!=manifest['state_count']:
            raise ValueError('complete stream has uncommitted data or wrong coverage')
        rows=verified_prefix(root,identity,head)
    else:rows=itertools.zip_longest(lines(root/'states.jsonl'),lines(root/'raw_states.jsonl'))
    for state,raw in rows:
        if state is None or raw is None:raise ValueError('state/raw evidence coverage mismatch')
        yield state,raw
        count+=1
    if count!=manifest['state_count']:raise ValueError('native stream manifest count mismatch')


class BindingInspector:
    """Shared real-state checks for initial admission and complete trajectories."""
    def __init__(self,case):
        self.fixture,self.expected=case['fixture'],case['expected']
        self.mapping=None;self.first=None;self.invariants=None;self.max_stationary=0.

    def inspect(self,state,raw,index):
        f,e=self.fixture,self.expected;n=len(e['vertices'])
        def require(ok,message):
            if not ok:raise ValueError(message)
        snap=raw['snapshot'];inp=raw['input']
        require(len(snap['nodes'])==n and snap['node_count']==n,'wrong native vertex inventory')
        require(state['positions']==[v['position'] for v in snap['nodes']] and
                state['velocities']==[v['velocity'] for v in snap['nodes']] and
                state['masses']==[v['mass'] for v in snap['nodes']] and
                state['forces']==[v['body_force'] for v in snap['nodes']], 'normalized state differs from raw native storage')
        require(state['triangles']==[r[1:] for r in snap['triangles']], 'normalized topology differs')
        require(state['constraints']==[dict(vertex=int(r[1]),target=r[2:],dofs=[0,1,2]) for r in snap['constraints']],
                'normalized constraints differ')
        require(state['sequence']==index and state['process_integrator_calls']==index and
                raw['trace']['process_integrator_calls']==index,'wrong actual native integration count')
        require(_close(state['time'],index*f['dt'],1e-10,1e-12) and
                _close(state['native_dt'],f['dt'],1e-12,1e-12),'wrong physical time or consumed dt')
        require(state['terminated'] is False and (index==0 or state['completed'] is True),'native step incomplete/terminated')
        for key in ('positions','velocities','forces'):
            require(len(state[key])==n and all(len(v)==3 for v in state[key]),'incomplete 3D native inventory')
            for row in state[key]:
                for value in row:number(value)
        if index==0:
            self.first=state
            self.mapping=_permutation(e['vertices'],state['positions'])
            require(_faces(state['triangles'],self.mapping)==_faces(e['triangles'],dict(enumerate(range(n)))),'loaded topology differs')
            require(all(all(v==0 for v in row) for row in state['velocities']),'initial velocity differs')
        require(self.mapping is not None,'no established geometry correspondence')
        actual=state['constraints'];ids=[r['vertex'] for r in actual]
        require(len(ids)==len(set(ids)) and all(type(v) is int and v in self.mapping for v in ids),'invalid native fixed IDs')
        actual_ref=sorted(self.mapping[v] for v in ids)
        if actual_ref!=e['fixed_ids']:
            missing=sorted(set(e['fixed_ids'])-set(actual_ref));extra=sorted(set(actual_ref)-set(e['fixed_ids']))
            raise ValueError('fixed set mismatch: '+json.dumps(dict(expected_count=len(e['fixed_ids']),actual_count=len(ids),
                missing_first_32=missing[:32],unexpected_first_32=extra[:32],expected_sha256=digest(e['fixed_ids']))))
        for row in actual:
            v=row['vertex'];require(row['dofs']==[0,1,2],'wrong constrained degrees of freedom')
            require(all(_close(a,b,1e-10,0) for a,b in zip(row['target'],self.first['positions'][v])),'stationary target changed')
            error=max(abs(a-b) for a,b in zip(state['positions'][v],self.first['positions'][v]))
            self.max_stationary=max(self.max_stationary,error)
            require(error<=f['stationary_tolerance_m'],'constrained position drift')
        require(len(state['masses'])==n and all(number(m)>0 for m in state['masses']),'invalid mass inventory')
        for m,force in zip(state['masses'],state['forces']):
            require(all(_close(v,m*g,1e-11) for v,g in zip(force,f['gravity'])),'effective gravity differs')
        for name,wanted in f['material'].items():
            stats=state['material'][name]
            require(stats['complete'] is True and stats['sample_count']>0 and
                    _close(stats['minimum'],wanted) and _close(stats['maximum'],wanted),'effective material differs: '+name)
        require(state['collision']==f['collision'] and inp['parameters']['collision']==f['collision'],'collision switch differs')
        for key,wanted in f['native_parameters'].items():
            actual_value=inp['parameters'][key]
            require(actual_value==wanted if isinstance(wanted,list) else _close(actual_value,wanted),'effective native parameter differs: '+key)
        current=digest({k:inp[k] for k in ('rest_metric','material','mass_matrix','force')})
        if self.invariants is None:self.invariants=current
        require(current==self.invariants,'rest metric/material/mass/forces changed during task')
        require(self.first['triangles']==state['triangles'],'topology changed during task')
        if 'components' in e:
            from .cipc_state_port import validate_fixed_volumes
            validate_fixed_volumes(snap)
            require(state['tetrahedra']==[r[1:] for r in snap['tetrahedra']]==e['tetrahedra'],'volume topology changed or differs from native storage')
            require(state['components']==e['components'],'object ownership/material changed during task')
            if index==0:e['volume_material']=snap['volume_material']
            require(snap['volume_material']==e['volume_material'],'fixed-volume material changed during task')


def evaluate(case, root, identity, report_root, prefix_head=None):
    # Reuse the existing dynamics screen rather than replacing it with a
    # B01-specific stop-frame heuristic. Its policy stays frozen and disclosed.
    from .cipc_diagnostic_adapter import CipcMotionScreen as MotionScreen
    from .motion_diagnostics import POLICY
    root=Path(root);report_root=Path(report_root);report_root.mkdir(parents=True,exist_ok=False)
    f,e=case['fixture'],case['expected'];n=len(e['vertices']);issues=[];count=0
    screen=MotionScreen();last=None;inspector=BindingInspector(case)
    def require(ok,message):
        if not ok:raise ValueError(message)
    with (report_root/'metrics.jsonl').open('x') as metrics:
        try:
            if prefix_head is not None:
                from .native_state_journal import verified_retained_prefix
                rows=verified_retained_prefix(root,identity,prefix_head)
            else:rows=verified_stream(root,identity)
            for index,(state,raw) in enumerate(rows):
                count+=1;last=state
                try:
                    require(index<=f['steps'],'unexpected extra state')
                    inspector.inspect(state,raw,index)
                except (ValueError,KeyError,TypeError,IndexError) as exc:
                    if len(issues)<20:issues.append(dict(step=index,error=type(exc).__name__+': '+str(exc)))
                # Screen independent of binding success; never silently swallow
                # its unavailable/nonfinite evidence into a successful result.
                row=dict(run_id=identity['run_id'],length_unit='m',coordinate_space='world',time=state['time'],
                    integration_trace=raw.get('trace',{}),native_terminated=raw.get('input',{}).get('parameters',{}).get('terminate'),
                    native_snapshot=raw['snapshot'],components=[dict(object_id=f['case_id'],vertex_count=n)])
                value,_=screen.consume(row)
                if 'components' in e and inspector.first is not None:
                    from .workspace_objects import sampled_metrics
                    value['object_observations']=sampled_metrics(state,inspector.first,f['object_requirements'])
                metrics.write(json.dumps(value,allow_nan=False)+'\n')
        except (ValueError,KeyError,TypeError,IndexError,OSError) as exc:
            issues.append(dict(error='STREAM_EVIDENCE_UNAVAILABLE: '+str(exc)))
    if count!=f['steps']+1:issues.append(dict(error='wrong state coverage',expected=f['steps']+1,actual=count))
    result=dict(status='BINDING_REJECTED' if issues else 'TARGET_BINDING_VERIFIED',issues=issues,
        states=count,expected_states=f['steps']+1,vertices=n,fixed_vertices=len(e['fixed_ids']),
        maximum_fixed_drift_m=inspector.max_stationary,final_time=last['time'] if last else None,
        diagnostic_status=screen.status,diagnostic_coverage=screen.coverage,
        solver_activity=screen.activity.summary(),
        flags=screen.flags,screen_policy=POLICY,scene_accepted=False,physics_certified=False,
        state_stream_sha256=file_digest(root/'states.jsonl') if prefix_head is None and (root/'states.jsonl').exists() else None,
        metrics_sha256=file_digest(report_root/'metrics.jsonl'))
    if prefix_head is not None:
        result.update(status='PREFIX_BINDING_VERIFIED' if not issues else 'PREFIX_BINDING_REJECTED',
            prefix_head=prefix_head,whole_task_verified=False,scope='Short admission prefix only; later trajectory remains unchecked')
    immutable_json(report_root/'result.json',result)
    return result
