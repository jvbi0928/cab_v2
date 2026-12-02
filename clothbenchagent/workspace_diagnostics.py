"""Read-only, bounded diagnostics of verified native streams, not acceptance.

The model gets scalar metrics and actual field shapes, not geometry in context.
No task name, reference trajectory, suggested parameter value or repair lives here.
"""
import json
from pathlib import Path
import re
import shutil
import tempfile

from .contracts.scene_package import digest,file_digest, immutable_json
from .contracts.strict_io import load
from .diagnostic_adapters import adapter_for
from .motion_diagnostics import MotionDiagnostics, POLICY


def shape(value, depth=0):
    """Describe a sample, never confuse scalar fields with array counts.

    Arrays describe the first item only; this is navigation, NOT a validator of
    every item. Depth/key limits keep the description independent of mesh size.
    """
    kind = type(value).__name__
    if isinstance(value, dict):
        keys = sorted(value)
        return dict(type='object', fields={k: shape(value[k], depth+1) for k in keys[:64]}
                    if depth < 7 else {}, omitted_fields=max(0, len(keys)-64) if depth < 7 else len(keys))
    if isinstance(value, list):
        return dict(type='array', sample_length=len(value),
                    first_item=shape(value[0], depth+1) if value and depth < 7 else None,
                    scope='first item only; length may change at later steps')
    return dict(type=kind)


SEMANTICS = dict(
    normalized='Adapter translates actual native states to dynamic frames with explicit time, vertex correspondence and topology identity.',
    positions='General frames: N x 3 world meters. Optional velocities N x 3 m/s, masses N kg, forces N x 3 N. Absent fields stay unavailable.',
    constraints='General frames: list of {vertex, target, dofs}; null means unknown, empty list means known unconstrained.',
    raw='Raw state layout is adapter-specific. Navigation below samples the actual raw input, not a universal solver schema.',
    dynamic_fields='Positions, velocities, current geometry, step metadata and integration inputs can legitimately change. Do not assert the whole raw input is constant.',
    numerical_metrics='capabilities.json defines each native metric, its unit, norm, normalization, stage, source and availability. Names or units alone do not make metrics comparable across solvers.',
    screening='Flags request investigation. No flag does not establish correct physics. Do not change the physical task or relax checks to remove a flag.',
    custom_analysis='Use exec and optional observe(job) for raw read-only exports if these scalar metrics are insufficient. Candidate analysis is not authoritative evidence.')


def summarize(rows, folder, job, adapter, source_coverage=None):
    """Exhaust a verified iterator; O(one state) geometry memory."""
    folder=Path(folder);screen=MotionDiagnostics(adapter.catalog);first=last=None;count=0;parameters=None;changes=[]
    capabilities=adapter.capabilities()
    immutable_json(folder/'capabilities.json',capabilities)
    with (folder/'metrics.jsonl').open('x') as out:
        for state,raw in rows:
            if count == 0:
                immutable_json(folder/'schema.json',dict(
                    schema_version='native-observation-navigation-v1',semantics=SEMANTICS,
                    normalized_sample=shape(state),raw_sample=shape(raw),
                    scope='First-state shapes only; not a complete native schema or correctness verdict'))
            current=adapter.parameters(state,raw)
            if len(json.dumps(current,allow_nan=False).encode())>16384:
                raise ValueError('native parameter summary exceeds bounded diagnostic size')
            if parameters is not None and current != parameters:
                changes.append(dict(step=state['sequence'],changed_keys=sorted(
                    k for k in set(parameters)|set(current) if parameters.get(k)!=current.get(k))))
            parameters=current
            previous=screen.previous['metrics'] if screen.previous else None
            row,flags=screen.consume(adapter.adapt(state,raw,job))
            adapter.decorate(row,flags,previous)
            row['native_parameters']=current
            out.write(json.dumps(row,allow_nan=False,separators=(',',':'))+'\n')
            if first is None:first=row
            last=row;count+=1
    if not count:raise ValueError('no actual native states')
    # Full flags remain in the file; only a bounded preview enters context.
    immutable_json(folder/'flags.json',dict(flags=screen.flags,parameter_changes=changes))
    result=dict(schema_version='workspace-native-diagnostics-v2',job=job,
        origin=capabilities.get('observation_origin','owner_verified_native_stream' if capabilities.get('binding_status')=='OWNER_VERIFIED_RUNTIME' else 'unverified_caller_stream'),
        states=count,first=first,last=last,
        status=screen.status,coverage=screen.coverage,adapter=capabilities['adapter'],
        solver_activity=screen.activity.summary(),
        unavailable_capabilities={k:v.get('reason') for k,v in adapter.catalog.items() if v['availability']!='supported'},
        flags=screen.flags[:12],flag_count=len(screen.flags),parameter_change_count=len(changes),
        policy=POLICY,scene_accepted=False,physics_certified=False)
    if source_coverage is not None:
        result.update(source_coverage=source_coverage,diagnostic_only=True,
            coverage_scope='Metrics cover only the disclosed source range, not missing future steps or the entire task')
    immutable_json(folder/'summary.json',result)
    return result


def diagnose(workspace, job, diagnostic_prefix=False):
    from .repository_execution import observations,observation_source,stream_root,diagnostics
    if not isinstance(job,str) or not re.fullmatch(r'job_[0-9]{4,}',job):raise ValueError('known job required')
    if type(diagnostic_prefix) is not bool:raise ValueError('explicit diagnostic_prefix boolean required')
    # observations checks completion, source archive, native identity and data
    # hashes. Exhaust it before publishing; fake work/ reports never enter here.
    binding=None
    if diagnostic_prefix:rows,binding=observation_source(workspace,job,True)
    else:rows=observations(workspace,job)
    source_digest=binding['source_manifest_sha256'] if binding else file_digest(stream_root(workspace,job)/'stream_manifest.json')
    key=job+('_prefix_'+digest(binding)[:16] if binding else '')
    adapter=diagnostics(workspace)
    parent=workspace.owner/'diagnostics';parent.mkdir(exist_ok=True)
    dest=workspace.root/'evidence'/('diagnostics_'+key)
    private=parent/key
    if private.exists():
        for _ in rows:pass
        manifest=load(private/'manifest.json')
        if load(private/'capabilities.json')!=adapter.capabilities():raise ValueError('diagnostic adapter binding changed')
        for name,row in manifest['files'].items():
            if file_digest(private/name)!=row['sha256']:raise ValueError('private diagnostic changed')
    else:
        with tempfile.TemporaryDirectory(prefix=key+'_',dir=str(parent)) as temporary:
            temp=Path(temporary)/'payload';temp.mkdir()
            summarize(rows,temp,job,adapter,binding['source_coverage'] if binding else None)
            immutable_json(temp/'manifest.json',dict(native_manifest_sha256=source_digest,native_source=binding,
                files={p.name:dict(bytes=p.stat().st_size,sha256=file_digest(p)) for p in sorted(temp.iterdir())}))
            temp.rename(private)
        manifest=load(private/'manifest.json')
    if manifest['native_manifest_sha256']!=source_digest or manifest.get('native_source')!=binding:
        raise ValueError('diagnostic refers to a different native stream')
    names=sorted(manifest['files'])+['manifest.json']
    if not dest.exists():
        existing=sum(p.stat().st_size for p in (workspace.root/'evidence').rglob('*') if p.is_file())
        if existing+sum((private/n).stat().st_size for n in names)>workspace.limits['max_work_bytes']:
            raise ValueError('diagnostic export grant exceeded; private evidence retained')
        with tempfile.TemporaryDirectory(prefix='diagnostics_export_',dir=str(workspace.owner)) as temporary:
            temp=Path(temporary)/'payload';temp.mkdir()
            for name in names:shutil.copyfile(str(private/name),str(temp/name))
            temp.rename(dest)
    for name in names:
        if (dest/name).is_symlink() or file_digest(dest/name)!=file_digest(private/name):
            raise ValueError('read-only diagnostic export changed')
    result=load(private/'summary.json')
    from .workspace_geometry_feedback import retained
    # Reuse the native worker's retained measurements. Never launch a second
    # audit or copy geometry into the model context just to explain a failure.
    geometry=retained(workspace,job)
    result['retained_geometry']=geometry
    spec_path=workspace.owner/'jobs'/job/'spec.json'
    spec=load(spec_path) if spec_path.exists() else {}
    probe=spec.get('parameter_probe')
    result['experiment_role']='DIAGNOSTIC_ONLY_NEVER_TARGET' if probe else 'ORIGINAL_TASK_ATTEMPT' if spec else 'UNCLASSIFIED'
    result['baseline_job']=probe['baseline_job'] if probe else None
    result['files']={n:'evidence/'+dest.name+'/'+n for n in names}
    result['instruction']='Read capabilities.json for supported metrics and exact meanings, schema.json for sample field types, and metrics.jsonl for every step. Missing data are not zero or success. Raw export via observe is optional. This is screening, not task acceptance.'
    if binding:result['instruction']+=' This diagnostic range cannot replace complete-task checking; read source_coverage for completed steps and excluded tail bytes.'
    return result
