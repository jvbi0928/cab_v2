"""Consume a real text compiler proposal; never supply an owner scene/config.

The prospective annotation gate and model-compilation replay precede Blender.
The same finite campaign follows authoring, construction and repairs. Failed
frontends stop here; neither historical assets nor shorter native horizons are
substituted. This entry is an engineering experiment, not scientific sign-off.
"""
import argparse
import datetime
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json, instantiate_task
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.execution_budget import ExecutionBudget
from clothbenchagent.scene_production import SceneProduction, register_production
from clothbenchagent.scene_construction import SceneConstruction
from clothbenchagent.text_owner_review import review_facts, reviewed_proposal
from clothbenchagent.python_runtime import validate_driver
from clothbenchagent.capability_graph.operations import MODE_OPERATION
from clothbenchagent.asset_briefing import mesh_briefing
from tools.run_cipc_gallery_pilot import construction_policy, construction_docs
from tools.run_msc_from_zero import provider
from tools.run_text_e2e import verify

NATIVE = Path('/home/gts/benchmark/projects/Codim-IPC-main')
BUILD = ROOT/'output/cipc_state_port_20261104_r02/build'
PORT = 'cipc-ie-fresh-shell-state-v1'
DELEGATE = dict(entry_module='clothbenchagent.cipc_shell_driver', entry_function='main', module_roots=[str(ROOT)])


class ExactNativeConstruction(SceneConstruction):
    """Use the existing strict delegate validator with the hash-pinned launcher.

This is not the separate bubblewrap Python runtime profile: the native owner
bridge enforces its resource limits. Do not claim that sandbox here.
"""
    def context(self, candidate, feedback=None):
        context = super().context(candidate, feedback)
        context['registered_delegate'] = DELEGATE
        context['delegate_contract'] = ('Import entry_function from entry_module and call it once without arguments '
            'inside if __name__ == "__main__". No other behavior or direct native imports. '
            'The exact owner launcher supplies paths, arguments and the pinned JGSL module.')
        return context

    def _admit(self, proposal, candidate, recovering=False):
        validate_driver(proposal.get('files', {}).get('driver', ''), DELEGATE)
        return super()._admit(proposal, candidate, recovering)


def review(root):
    plan = verify(root, True)
    summary = load(root/'authoring_summary.json')
    if summary['status'] != 'DRAFT_REQUIRES_OWNER_REVIEW':
        raise ValueError('frontend has not produced an admissible model-compiled draft')
    request = load(root/'request.json')
    intent = load(root/'authoring/canonical_intent.json')
    labels = load(ROOT/plan['review_labels'])
    raw_review = review_facts(request, intent, labels)
    immutable_json(root/'independent_review.json', raw_review)
    if summary.get('retained_compilation'):
        origin=summary['retained_compilation']
        if (origin!=load(root/'authoring/retained_compilation.json') or origin['new_model_calls']!=0 or
                any(plan['history'].get(p)!=sha or file_digest(p)!=sha for p,sha in origin['hashes'].items()) or
                load(origin['canonical_path'])!=intent):
            raise ValueError('retained compilation provenance changed')
        raw=load(origin['response_path']);receipt=load(origin['receipt_path'])
        if (receipt.get('status')!='RETURNED' or not receipt['kind'].startswith('compile_registered_outlets') or
                receipt.get('response_digest')!=digest(raw)):
            raise ValueError('retained compilation was not a returned model response')
    else:
        candidates = [p.parent for p in (root/'authoring/calls').glob('*/receipt.json')
                      if load(p)['kind'].startswith('compile_registered_outlets') and load(p).get('status') == 'RETURNED'
                      and (not (p.parent/'validation.json').exists() or load(p.parent/'validation.json')['status']=='VALID')]
        if len(candidates) != 1:
            raise ValueError('one retained successful model compilation required')
        raw=load(candidates[0]/'response.json')
    proposal = load(root/'authoring/production_proposal.draft.json')
    approved, report = reviewed_proposal(request, intent, labels, raw, proposal)
    immutable_json(root/'reviewed_compilation.json', report)
    immutable_json(root/'owner_review.json', approved)
    return plan, request, intent, proposal, approved


def material_from_facts(intent):
    """Only project reviewed physical values, never pick default material numbers."""
    def value(field):
        found = [f['value'] for f in intent['facts'] if f['field'] == field]
        if not found or any(v != found[0] for v in found):
            raise ValueError('bridge requires one explicit common value for '+field)
        return found[0]
    return dict(cloth={k:value('material.'+k) for k in
        ('density','youngs_modulus','poisson_ratio','thickness','bending_multiplier','strain_limit')},
        gravity=value('physics.gravity'), dt=value('time.step'), mu=value('collision.friction'),
        ipc_thickness=value('native.ipc_thickness'), ipc_offset=value('native.ipc_offset'))


def native_policy(root, production, instance, total, material, profile_root):
    policy = construction_policy(root, production, instance, NATIVE, BUILD, total,
                                 root.parent.name, material, controlled_python=False)
    profile = load(profile_root/'profile.json')
    from clothbenchagent.contracts.repository_profile import register_repository_profile
    roots = dict(repository=str(NATIVE), framework=str(ROOT))
    receipt = register_repository_profile(profile, root/'repository_registry', roots)
    deps = policy['dependencies']; deps['jgsl']['category'] = 'library'
    def dep(key, path, category='source'):
        deps[key] = dict(path=str(path), sha256=file_digest(path), category=category)
    # Dynamic inspection is rooted in the actual native repository. Framework
    # sources are separate approved documentation and exact profile anchors.
    from clothbenchagent.cipc_materials import SOURCES
    for key, relative in SOURCES.items():
        dep(key, NATIVE/relative)
    for i, path in enumerate(sorted((ROOT/'clothbenchagent').rglob('*.py'))):
        dep('framework_'+str(i), path)
    launcher = ROOT/'tools/launch_cipc_native.py'
    dep('launcher', launcher)
    for key, name in [('manifest','build_manifest.json'),('build_result','build_result.json'),
                      ('ctcd','ctcd.json'),('exporter','exporter.json'),('link','link.json')]:
        dep(key, BUILD/name, 'build_receipt')
    policy['candidate_namespace'] = 'cba_text_e2e/'+root.parent.name+'/candidates'
    policy['required_operations'] = {role:[MODE_OPERATION] for role in instance['roles']}
    p = policy['plan']
    p['repair_policy']['allowed_json_fields'] = {'config':['/objects/{}/{}'.format(i,k)
        for i in range(len(instance['roles'])) for k in ('mode','constraint_boxes')]}
    p['native_observer'] = dict(adapter='cipc-shell-state-v1', center_definition='bbox_center', length_unit='m', effective_port=PORT)
    p['repository_profile'] = dict(registry_root=str(root/'repository_registry'), profile_id=profile['profile_id'],
        profile_version=profile['profile_version'], profile_digest=receipt['profile_digest'], roots=roots,
        observer_key='cipc_shell_state_v1', build_id='isolated_cpu_double')
    p['execution_contract'] = dict(schema_version='native-execution-contract-v1', requested_backend='cpu', precision='double',
        binary_file_id='jgsl', proof_id='cipc-shell-state-cpu-v1', build_reference=dict(kind='cipc-isolated-build-v1',
            manifest_file_id='manifest', result_file_id='build_result', command_file_ids=['ctcd','exporter','link']))
    p['execution_environment'].update(cohort='text_to_native_engineering', time_step=material['dt'],
        resolution='Model-compiled fresh assets; exact frozen instance geometry checked at load',
        stopping_criteria='loaded=0, probe=5, formal=60; original full 1.2 second window')
    argv = ['{input:python}', str(launcher), '--repository', str(NATIVE), '--binary', '{input:jgsl}',
            '--binary-sha256', deps['jgsl']['sha256'], '--driver', '{input:driver}', '--config', '{input:config}',
            '--driver-arg=--config', '--driver-arg={input:config}', '--driver-arg=--repository',
            '--driver-arg='+str(NATIVE), '--driver-arg=--build-directory', '--driver-arg='+str(BUILD),
            '--driver-arg=--formal-steps', '--driver-arg=60', '--driver-arg=--output-limit-mib', '--driver-arg=1024']
    for stage, item in p['stages'].items():
        item.update(argv=list(argv), timeout_seconds={'loaded':120,'probe':600,'formal':2400}[stage])
    policy['isolation_review'] = ('Model-only isolated provider; exact native-module owner launcher; strict delegate AST; '
        'source and binary inventory; native bridge resource limits. NOT the controlled-python bubblewrap profile.')
    access = dict(repository_root=str(NATIVE), file_ids=dict({k:'source' for k in SOURCES}, config='config', driver='source'),
                  max_file_bytes=128*1024, max_total_bytes=512*1024)
    return policy, access


def run(root, profile_root):
    plan, request, intent, proposal, approved = review(root)
    target = root/'downstream'
    if target.exists() or shutil.disk_usage(ROOT).free < 5*1024**3:
        raise ValueError('fresh downstream directory and disk reserve required')
    target.mkdir()
    total = plan['campaign']['execution_budget']
    material = material_from_facts(intent)
    for name, value in [('request.json',request),('material_contract.json',material)]:
        immutable_json(target/name, value)
    inputs = [Path(__file__).resolve(), ROOT/'clothbenchagent/text_owner_review.py',
              ROOT/'tools/launch_cipc_native.py', profile_root/'profile.json', root/'reviewed_compilation.json']
    frozen = {str(p):file_digest(p) for p in inputs}
    immutable_json(target/'stage_freeze.json',dict(source_files=frozen, campaign_digest=digest(plan['campaign']),
        authoring_proposal_digest=digest(proposal), candidate_takeover=False, scientific_signoff=False))
    try:
        production = target/'production'
        policy = dict(blender='/usr/local/bin/blender', blender_version='Blender 4.5.4 LTS', preview_fps=50,
            allowed_asset_ids=[], execution_budget=total, budgets=dict(max_tool_calls=6, max_wall_seconds=180,
                max_memory_bytes=8*1024**3, max_disk_bytes=128*1024**2, max_outputs=40,
                max_asset_repairs=0, max_retries=0, max_agent_calls=0, max_agent_tokens=0))
        result = SceneProduction(production, request, policy, {}, target).run(proposal, approved)
        if result['status'] != 'PRODUCED':
            raise RuntimeError('fresh model-authored production failed: '+result['status'])
        submitted = load(production/'scene_package.draft.json'); submitted['definition_status'] = 'confirmed'
        record = register_production(production, target/'registry', dict(author=approved['reviewer'],
            confirmed_at=datetime.datetime.now(datetime.timezone.utc).isoformat(), package_digest=digest(submitted)))
        instance = instantiate_task(record, {}, production)
        immutable_json(target/'frozen_instance.json', instance)
        immutable_json(target/'public_asset_briefing.json', [mesh_briefing(production/a['path'], a['sha256'],
            a['format_profile'], 'm', 'world') for a in instance['assets'] if a['visibility']=='construction'])
        build_policy, access = native_policy(target, production, instance, total, material, profile_root)
        immutable_json(target/'construction_policy.json', build_policy)
        docs = construction_docs(target) + [ROOT/'clothbenchagent/cipc_shell_driver.py',
            ROOT/'clothbenchagent/native_cipc.py', ROOT/'docs/text_native_execution_api.md']
        providers = {stage:provider(target, stage, instance['instance_digest'], plan['campaign'], access, docs)
                     for stage in ('construction','repair')}
        result = ExactNativeConstruction(target/'construction', instance, NATIVE, build_policy, 'off').run(
            providers['construction'], True, providers['repair'])
        if any(file_digest(p)!=sha for p,sha in frozen.items()):
            raise ValueError('frozen downstream implementation changed')
        summary = {k:result.get(k) for k in ('status','reason','agent_calls','agent_seconds','solver_executions',
            'solver_seconds','repair_attempts','scene_run_dir')}
        summary.update(model_compiled_scene=True, owner_prepared_scene=False, candidate_takeover=False,
            production_root=str(production), fresh_assets=len(instance['assets']), scientific_signoff=False,
            execution_budget=ExecutionBudget(total).summary(), proposal_budget=providers['construction'].summary())
        immutable_json(target/'result.json', summary)
        print(json.dumps({k:v for k,v in summary.items() if not k.endswith('budget')}, ensure_ascii=False), flush=True)
        return summary
    except Exception as exc:
        immutable_json(target/'pipeline_error.json', dict(status='ERROR', error=str(exc), type=type(exc).__name__,
            execution_budget=ExecutionBudget(total).summary(), candidate_takeover=False))
        raise


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',required=True); p.add_argument('--profile-root',required=True)
    p.add_argument('--execute',action='store_true')
    a = p.parse_args()
    if not a.execute: p.error('--execute required for production, model and native execution')
    result = run(Path(a.root).absolute(), Path(a.profile_root).absolute())
    sys.exit(0 if result['status']=='ACCEPTED' else 2)
