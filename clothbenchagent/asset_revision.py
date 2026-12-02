"""Owner-controlled return from a frozen native failure to fresh asset production.

The frozen task is never edited. A proved asset-domain failure may consume one
revision authorization, create a new package/task version, and rebuild using
the original leaf execution ledger. Generic state/geometry policy lives here;
repository-specific construction and model access remain owner adapters.
"""
import copy
import math
import re
from pathlib import Path

from .asset_formats import read_mesh
from .contracts.scene_package import digest, file_digest, immutable_json, validate_instance, validate_scene_package
from .contracts.strict_io import exact_fields, load, confined
from .contracts.records import RecordStore
from .execution_budget import ExecutionBudget
from .production_planner import assemble_initial_recipe
from .production_workflow import recipe_invalidation
from .scene_production import SceneProduction, verified_production_binding
from .scene_construction import SceneConstruction
from .scene_verifier.skill_handoff import _changed_json_fields
from .scene_verifier.versioning import checker_code_digest
from .workflow_budget import WorkflowJournal, WorkflowBudgetExceeded
from .provider_service import ProviderServiceError,invoke_service_resilient


def tree_hashes(root):
    root=Path(root).absolute()
    if any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        raise ValueError('redirected predecessor/revision root')
    files={}
    for path in root.rglob('*'):
        if path.is_symlink(): raise ValueError('redirected predecessor artifact')
        if path.is_file(): files[str(path)]=file_digest(path)
    return files


def mesh_difference(mesh,reference,tolerance):
    """Same indexed-material-vertex contract as the frozen shape predicate."""
    def cells(key):
        return sorted(tuple(sorted(c)) for c in mesh[key])==sorted(tuple(sorted(c)) for c in reference[key])
    count=len(mesh['vertices'])==len(reference['vertices'])
    topology=cells('faces') and cells('tets')
    error=max(math.sqrt(sum((a-b)**2 for a,b in zip(v,w)))
              for v,w in zip(mesh['vertices'],reference['vertices'])) if count and mesh['vertices'] else None
    return {'matches':bool(count and topology and error is not None and error<=tolerance),
            'vertex_count_matches':count,'topology_matches':topology,
            'maximum_material_vertex_error':error,'tolerance':tolerance}


def geometry_review(production,instance,role_assets):
    """Inspect actual exported world-meter meshes, never candidate config text.

This v1 route supports existing complete indexed reference geometry only.
Unknown representations/frames are not silently treated as asset faults.
"""
    assets={a['asset_id']:a for a in instance['assets']}
    flattened=[aid for group in role_assets.values() for aid in group]
    if len(set(flattened))!=len(flattened) or set(flattened)!=set(assets):
        raise ValueError('ordered role-assets must cover every produced asset exactly once')
    for role,ids in role_assets.items():
        if role not in instance['roles'] or len(ids)!=instance['roles'][role]['count']:
            raise ValueError('role asset count differs from frozen task')
        if any(assets[aid]['role']!=role for aid in ids): raise ValueError('asset assigned to wrong role')
    checks={}
    for check in instance['checks']:
        if check['predicate_id']!='geometry.reference_shape' or check['stage']!='loaded' or not check['mandatory']:
            continue
        if check['parameters']['unit']!='m': raise ValueError('world-meter reference required for asset reroute')
        rows=[]
        for ref in check['parameters']['references']:
            aid=role_assets[ref['selector']['role']][ref['selector']['index']]
            entry=assets[aid]
            path=confined(production,entry['path'])
            if file_digest(path)!=entry['sha256']: raise ValueError('asset bytes changed after freeze; provenance recovery required')
            mesh=read_mesh(path,entry['format_profile'])
            if file_digest(path)!=entry['sha256']: raise ValueError('asset changed during inspection')
            rows.append(dict(mesh_difference(mesh,ref,check['parameters']['tolerance']),asset_id=aid,sha256=entry['sha256']))
        checks[check['check_id']]=rows
    return checks


def diagnose(scene,role_assets,component_manifest='loaded_components.json'):
    """Require real observed failure AND independently proved upstream mismatch.

Missing evidence, solver errors and a misplaced-but-correct source mesh never
authorize generation. Original raw evidence and upstream lineage are verified.
"""
    scene=Path(scene).absolute()
    card=load(scene/'run_card.json')
    instance=load(scene/'frozen_task_instance.json'); validate_instance(instance)
    plan=load(scene/'execution_plan.json')
    binding=plan.get('production_binding')
    if not binding: raise ValueError('registered upstream production lineage required')
    verified_production_binding(binding,instance)
    if card['status']!='FAIL' or card['stage']!='loaded':
        return {'eligible':False,'reason':'only a completed loaded-state physical failure can authorize v1 asset revision'}
    RecordStore(scene/'protocol_records').verify_graph(list(card['protocol_record_refs'].values()))
    reports=[load(p) for p in sorted((scene/'checks').glob('*/check_results.json'))]
    report=reports[-1]
    if (report['instance_digest']!=instance['instance_digest'] or report['candidate_digest']!=card['candidate_digest']
            or report['checker_code_digest']!=checker_code_digest() or report.get('execution_error')):
        raise ValueError('stale/foreign/error check report cannot authorize asset revision')
    events=[load(p) for p in (scene/'events').glob('*.json')]
    if not any(e['event']=='stage_checked' and e['details']['report_digest']==digest(report) for e in events):
        raise ValueError('check report not bound to original session event')
    executions=[load(p) for p in (scene/'execution_records').glob('*.json')]
    matching=[r for r in executions if r['stage']=='loaded' and r['candidate_digest']==card['candidate_digest']]
    if len(matching)!=1 or matching[0]['returncode']!=0 or not matching[0]['inputs_unchanged']:
        raise ValueError('unambiguous successful unchanged-input native load required')
    native=matching[0]
    for name,meta in native['artifacts'].items():
        if file_digest(confined(native['output_dir'],name))!=meta['sha256']:
            raise ValueError('raw predecessor evidence changed')
    if component_manifest not in native['artifacts']:
        raise ValueError('owner-selected component manifest not part of native evidence')
    components={c['object_id']:c for c in load(confined(native['output_dir'],component_manifest))}
    mapping=load(scene/'mapping_plan.json')['roles']
    assets={a['asset_id']:a for a in instance['assets']}
    for role,ids in role_assets.items():
        if len(mapping[role]['object_ids'])!=len(ids): raise ValueError('role/component identity disagreement')
        for aid,oid in zip(ids,mapping[role]['object_ids']):
            c=components[oid]
            if c['sha256']!=assets[aid]['sha256'] or c.get('loader_transform')!='identity_world_meters':
                raise ValueError('loaded-to-source identity/world-frame adapter missing')
    review=geometry_review(Path(binding['root']),instance,role_assets)
    failed={c['check_id'] for c in report['checks'] if c['mandatory'] and c['status']=='FAIL'}
    witnesses={cid:rows for cid,rows in review.items() if cid in failed and any(not r['matches'] for r in rows)}
    return {'eligible':bool(witnesses),'reason':'upstream_world_mesh_disagrees_with_frozen_reference' if witnesses else
        'no independently proved upstream asset defect; retain downstream diagnosis',
        'check_report_digest':digest(report),'instance_digest':instance['instance_digest'],
        'candidate_digest':card['candidate_digest'],'run_id':native['run_id'],'asset_checks':witnesses,
        'fault_asset_ids':sorted({r['asset_id'] for rows in witnesses.values() for r in rows if not r['matches']})}


def remaining_budgets(instance,card):
    keys={'max_agent_calls':'agent_calls','max_agent_seconds':'agent_seconds',
          'max_solver_executions':'solver_executions','max_solver_seconds':'solver_seconds',
          'max_repair_attempts':'repair_attempts'}
    result=copy.deepcopy(instance['budgets'])
    for limit,spent in keys.items():
        result[limit]=math.floor(result[limit]-card[spent])
        if result[limit]<=0: raise WorkflowBudgetExceeded('no remaining downstream allowance: '+limit)
    return result


def check_instance_revision(old,new,expected_version,remaining):
    validate_instance(old); validate_instance(new)
    if new['package_version']!=expected_version or new['instance_digest']==old['instance_digest']:
        raise ValueError('new package/task version required, not mutation of frozen task')
    if new['budgets']!=remaining: raise ValueError('downstream budget was reset or altered')
    omitted={'assets','instance_digest','package_digest','package_version','budgets'}
    if {k:v for k,v in old.items() if k not in omitted}!={k:v for k,v in new.items() if k not in omitted}:
        raise ValueError('revision changed frozen requirements/checks/units/roles/access')
    def descriptors(instance):
        return [{k:v for k,v in a.items() if k not in ('sha256','path')} for a in instance['assets']]
    if descriptors(old)!=descriptors(new): raise ValueError('asset identities/representations changed')


def revised_package(original,version,remaining):
    package=copy.deepcopy(original['scene_package'])
    package['package_version']=version; package['budgets']=remaining
    review=validate_scene_package(package)
    if not review['definition_valid']:
        raise ValueError('revised package is not registrable: '+str(review['issues']))
    return package


def check_rebuild_authority(old_plan,old_inputs,new_policy):
    # Source/executable bindings and native/checker commands cannot change just
    # because assets receive a new version. Candidate driver/config remain the
    # same explicitly model-authored slots as in the predecessor.
    omit={'production_binding','input_files','candidate_dir','schema_version'}
    candidates={str(Path(old_inputs[key]['path']).parent) for key in new_policy['files']}
    if len(candidates)!=1: raise ValueError('ambiguous original candidate directory')
    candidate=next(iter(candidates))
    def resolve_old(value):
        if isinstance(value,dict): return {k:resolve_old(v) for k,v in value.items()}
        if isinstance(value,list): return [resolve_old(v) for v in value]
        if isinstance(value,str):
            value=value.replace('{candidate_dir}',candidate)
            for key,entry in old_inputs.items(): value=value.replace('{input:'+key+'}',entry['path'])
        return value
    new_plan=resolve_old(new_policy['plan'])
    for key,value in new_plan.items():
        if key not in omit and old_plan.get(key)!=value:
            raise ValueError('rebuild changed execution authority: '+key)
    for key in ('stages','execution_environment','execution_budget','repair_policy'):
        if new_plan.get(key)!=old_plan.get(key): raise ValueError('rebuild changed '+key)
    new_deps=new_policy['dependencies']
    for key,entry in old_inputs.items():
        if key in new_policy['files'] or entry['category'] in ('asset','provenance'): continue
        if new_deps.get(key)!=entry: raise ValueError('rebuild changed protected dependency: '+key)
    for key,entry in new_deps.items():
        if entry['category'] not in ('asset','provenance') and old_inputs.get(key)!=entry:
            raise ValueError('rebuild introduced protected dependency: '+key)


class AssetRevisionWorkflow:
    """One bounded revision, with a shared leaf ledger and explicit owner adapters.

Adapters may establish source bindings; models never receive write authority.
Completed stages are reused only through durable receipts. Unknown interrupted
work blocks rather than silently regenerating, refunding, or resetting budgets.
"""
    def __init__(self,root,authority=None):
        self.root=Path(root).absolute()
        if any(p.is_symlink() for p in (self.root,)+tuple(self.root.parents)):
            raise ValueError('redirected recovery root')
        if authority is not None:
            exact_fields(authority,{'schema_version','scene_root','repository_root','role_assets','component_manifest',
                'new_package_version','allowed_recipe_fields','original_constraints','skill_mode','parent_campaign',
                'execution_budget','revision_budget_root','approval'})
            if authority['schema_version']!='asset-revision-v1' or not authority['approval']:
                raise ValueError('explicit owner revision approval required')
            if not isinstance(authority['new_package_version'],str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',authority['new_package_version']):
                raise ValueError('registered package requires a three-number semantic version')
            if (not authority['allowed_recipe_fields'] or any(not isinstance(p,str) or
                    not p.startswith('/recipe/') or '/parameters/' not in p for p in authority['allowed_recipe_fields'])):
                raise ValueError('only explicit recipe parameter leaves may be repaired')
            expected_revision_root=Path(authority['execution_budget']['root'])/'asset_revision_budget'
            if authority['revision_budget_root']!=str(expected_revision_root):
                raise ValueError('revision counter must live under the original shared execution authority')
            self.root.mkdir(parents=True,exist_ok=False)
            scene=Path(authority['scene_root']); card=load(scene/'run_card.json')
            instance=load(scene/'frozen_task_instance.json'); plan=load(scene/'execution_plan.json')
            if card['skill_mode']!=authority['skill_mode'] or plan.get('execution_budget')!=authority['execution_budget']:
                raise ValueError('revision must retain original Skill arm and total execution ledger')
            production=Path(plan['production_binding']['root'])
            if load(production/'owner_policy.json').get('execution_budget')!=authority['execution_budget']:
                raise ValueError('original generation costs absent from shared execution ledger')
            if authority['parent_campaign']['execution_budget']!=authority['execution_budget']:
                raise ValueError('proposal ledger not linked to original execution ledger')
            parent_path=Path(authority['parent_campaign']['root'])
            if load(parent_path/'campaign.json')!=authority['parent_campaign']:
                raise ValueError('parent campaign authority changed')
            # Reopen the actual parent journal with exactly its existing identity.
            # Enrollment of a new per-version campaign never resets this parent
            # or the authoritative cumulative leaf execution ledger.
            from .shared_proposal_budget import SharedProposalCommand
            parent_spec=authority['parent_campaign']
            parent=WorkflowJournal(parent_path,{'campaign':parent_spec,
                'implementation':SharedProposalCommand._implementation_digest()},
                {k:parent_spec['limits']['max_'+k] for k in ('calls','seconds','tokens')},
                ('tokens',) if parent_spec.get('token_mode')=='observe_only' else ())
            if any(r['status']=='RESERVED' for r in parent.rows()):
                raise RuntimeError('unreconciled parent model call; do not reset its budget')
            used=parent.totals(); campaign=copy.deepcopy(authority['parent_campaign'])
            campaign['root']=str(self.root/'proposal_budget'); campaign['campaign_id']+='-asset-revision'
            for name in ('calls','seconds','tokens'):
                if name=='tokens' and campaign.get('token_mode')=='observe_only': continue
                campaign['limits']['max_'+name]=math.floor(campaign['limits']['max_'+name]-used[name])
                if campaign['limits']['max_'+name]<=0: raise WorkflowBudgetExceeded('parent proposal budget exhausted')
            a=copy.deepcopy(authority)
            a.update(implementation_sha256=file_digest(__file__),production_root=str(production),
                old_instance=instance,remaining_budgets=remaining_budgets(instance,card),
                parent_proposal_totals=used,campaign=campaign,old_card=card,
                predecessor_files=dict(tree_hashes(production),**tree_hashes(scene)))
            revised_package(load(production/'proposal.json'),a['new_package_version'],a['remaining_budgets'])
            a['predecessor_tree_paths']=sorted(a['predecessor_files'])
            for entry in load(scene/'input_inventory.json').values():
                a['predecessor_files'][entry['path']]=file_digest(entry['path'])
            if a['new_package_version']==instance['package_version']:
                raise ValueError('distinct package version required')
            immutable_json(self.root/'authority.json',a)
        self.authority=load(self.root/'authority.json'); a=self.authority
        self.total=ExecutionBudget(a['execution_budget'])
        self.journal=WorkflowJournal(a['revision_budget_root'],{'execution_budget':a['execution_budget'],
            'implementation_sha256':file_digest(__file__),'max_asset_revisions':1},{'revisions':1})
        from .shared_proposal_budget import SharedProposalCommand
        parent=a['parent_campaign']
        self.parent=WorkflowJournal(parent['root'],{'campaign':parent,
            'implementation':SharedProposalCommand._implementation_digest()},
            {k:parent['limits']['max_'+k] for k in ('calls','seconds','tokens')},
            ('tokens',) if parent.get('token_mode')=='observe_only' else ())
        self._audit()

    def _audit(self):
        a=self.authority
        if load(self.root/'authority.json')!=a or file_digest(__file__)!=a['implementation_sha256']:
            raise ValueError('revision authority or implementation changed')
        if any(file_digest(p)!=sha for p,sha in a['predecessor_files'].items()):
            raise ValueError('predecessor evidence was modified')
        if sorted(dict(tree_hashes(a['production_root']),**tree_hashes(a['scene_root'])))!=a['predecessor_tree_paths']:
            raise ValueError('predecessor evidence file set changed')
        if self.parent.totals()!=a['parent_proposal_totals']:
            raise ValueError('parent proposal campaign progressed after revision allocation')

    def _finish(self,ident,status,reason,extra=None):
        self._audit()
        value={'schema_version':'asset-revision-result-v1','status':status,'reason':reason,
            'predecessor_scene':self.authority['scene_root'],'old_failure_preserved':True,
            'execution_budget':self.total.summary(),'artifact_reuse':False}
        value.update(extra or {})
        immutable_json(self.root/'result.json',value)
        self.journal.finish(ident,status,{'revisions':1},{'result_sha256':file_digest(self.root/'result.json')})
        return value

    def run(self,recipe_provider,binder,builder_provider):
        """binder(root,production,remaining) -> (instance, construction policy).

        Provider factories receive the frozen remaining campaign, never create
        a replacement execution ledger. This route performs no native patches;
        any subsequent non-asset failure remains a recorded failure.
        """
        with self.parent.writer(),self.journal.writer():
            self._audit(); a=self.authority
            key=a['old_instance']['instance_digest']
            ident,replay=self.journal.reserve(key,{'root':str(self.root),'authority':digest(a)},{'revisions':1})
            if (self.root/'result.json').exists():
                value=load(self.root/'result.json')
                self.journal.finish(ident,value['status'],{'revisions':1},{'result_sha256':file_digest(self.root/'result.json')})
                return value
            if any(r['status']=='RESERVED' for r in self.total.summary()['work']):
                raise RuntimeError('unknown leaf work must be reconciled before asset recovery')
            diagnosis=diagnose(a['scene_root'],a['role_assets'],a['component_manifest'])
            immutable_json(self.root/'diagnosis.json',diagnosis)
            if not diagnosis['eligible']:
                return self._finish(ident,'NOT_ELIGIBLE',diagnosis['reason'])
            original=load(Path(a['production_root'])/'proposal.json')
            request=load(Path(a['production_root'])/'request.json')
            intent=load(Path(a['production_root'])/'independent_intent.json')
            package=revised_package(original,a['new_package_version'],a['remaining_budgets'])
            from .skill_runtime import build_skill_context
            context={'task_type':'production_recipe_repair','request':request,'skill_mode':a['skill_mode'],
                'repository_root':a['repository_root'],'source_inventory':{},
                'skill':build_skill_context('initial_scene_mapping') if a['skill_mode']=='on' else None,
                'procedures':[],'previous_recipe':original['recipe'],'feedback':diagnosis,
                'original_constraints':a['original_constraints'],'allowed_recipe_fields':a['allowed_recipe_fields'],
                'agent_call_timeout_seconds':min(900,a['campaign']['limits']['max_seconds']),
                'proposal_contract':{'type':'production_recipe','required_fields':['type','request_digest','recipe'],
                    'request_digest':digest(request),'instructions':'Correct only allowlisted recipe parameter leaves. '
                    'Return the complete recipe. Owner alone retains requirements, checks, permissions and task versions. '
                    'No config patch, old mesh substitution, executable code or new acceptance rule is permitted.'}}
            immutable_json(self.root/'recipe_context.json',context)
            provider=recipe_provider(self.root,a['campaign'],digest(request))
            if provider.spec['campaign']!=a['campaign']: raise ValueError('recipe provider reset campaign budget')
            try:
                response=invoke_service_resilient(provider,context,'upstream_asset_revision')
            except ProviderServiceError as exc:
                # Explicitly exhausted/disabled retry is a known stop, not an
                # unknown interrupted revision and never a completed repair.
                return self._finish(ident,'PROVIDER_UNAVAILABLE',str(exc),{
                    'provider_failure':exc.diagnostic,'proposal_budget':provider.summary()})
            except WorkflowBudgetExceeded as exc:
                return self._finish(ident,'BUDGET_EXHAUSTED',str(exc),{'proposal_budget':provider.summary()})
            immutable_json(self.root/'recipe_response.json',response)
            try:
                proposal=assemble_initial_recipe(request,package,intent,response)
            except (ValueError,KeyError,TypeError) as exc:
                return self._finish(ident,'REJECTED','invalid recipe response: '+str(exc))
            expected=copy.deepcopy(original); expected['scene_package']=package
            changed=['/'+'/'.join(p) for p in _changed_json_fields(expected,proposal)]
            if not changed or not set(changed).issubset(a['allowed_recipe_fields']):
                return self._finish(ident,'REJECTED','recipe change is empty or outside approved leaves',{'changed_fields':changed})
            invalidation=recipe_invalidation(original,proposal)
            immutable_json(self.root/'invalidation.json',dict(invalidation,old_instance_digest=a['old_instance']['instance_digest'],
                old_candidate_digest=diagnosis['candidate_digest'],invalidated=['assets','regions','mapping','candidate','checks','native_permits']))
            policy=copy.deepcopy(load(Path(a['production_root'])/'owner_policy.json'))
            policy['execution_budget']=a['execution_budget']
            production=self.root/'production'
            if production.exists():
                raise RuntimeError('existing revision production requires receipt reconciliation; never rematerialize implicitly')
            produced=SceneProduction(production,request,policy,{},self.root).run(proposal,intent)
            if produced['status']!='PRODUCED':
                return self._finish(ident,'PRODUCTION_FAILED',produced.get('reason','independent production intent rejected'))
            instance,build_policy=binder(self.root,production,a['remaining_budgets'])
            check_instance_revision(a['old_instance'],instance,a['new_package_version'],a['remaining_budgets'])
            check_rebuild_authority(load(Path(a['scene_root'])/'execution_plan.json'),
                load(Path(a['scene_root'])/'input_inventory.json'),build_policy)
            verified_production_binding(build_policy['plan']['production_binding'],instance)
            if build_policy['plan'].get('execution_budget')!=a['execution_budget']:
                raise ValueError('rebuild would reset total execution budget')
            review=geometry_review(production,instance,a['role_assets'])
            immutable_json(self.root/'revised_asset_review.json',review)
            if not review or any(not row['matches'] for rows in review.values() for row in rows):
                return self._finish(ident,'ASSET_STILL_INVALID','new assets do not satisfy the unchanged frozen reference')
            command=builder_provider(self.root,a['campaign'],instance['instance_digest'])
            if command.spec['campaign']!=a['campaign']: raise ValueError('builder reset campaign budget')
            builder=SceneConstruction(self.root/'construction',instance,a['repository_root'],build_policy,a['skill_mode'])
            result=builder.run(command,True,None)
            status='ACCEPTED' if result['status']=='ACCEPTED' else 'REBUILD_FAILED'
            return self._finish(ident,status,result['reason'],{'new_instance_digest':instance['instance_digest'],
                'new_package_version':instance['package_version'],'production_root':str(production),
                'scene_run_dir':result.get('scene_run_dir'),'changed_fields':changed,
                'invalidation':invalidation,'construction_result':result,'proposal_budget':command.summary(),
                'parent_proposal_totals':a['parent_proposal_totals'],
                'cumulative_native_runs':a['old_card']['solver_executions']+result['solver_executions'],
                'cumulative_native_repairs':a['old_card']['repair_attempts']+result['repair_attempts']})
