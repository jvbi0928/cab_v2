"""Internal-agent source investigation only; does not build/run/accept scenes."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.scene_package import digest, file_digest, immutable_json
from clothbenchagent.model_provider_factory import provider
from clothbenchagent.repository_investigation import catalogue_repository, investigate, investigation_context
from clothbenchagent.codex_monitor import BoundedReader, initial_briefing
from clothbenchagent.model_context import compact_context
from clothbenchagent.proposal_access import materialize_source_view


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repository',type=Path,required=True)
    parser.add_argument('--scope',action='append',required=True,help='Owner-approved relative file or directory; repeatable')
    parser.add_argument('--exclude',action='append',default=[],help='Owner-excluded relative file/directory; repeatable')
    parser.add_argument('--text',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--tokens',type=int,default=200000)
    parser.add_argument('--seconds',type=int,default=900)
    parser.add_argument('--catalogue-only',action='store_true',help='No model call; scope and model delivery preflight only')
    args=parser.parse_args(argv)
    if not 0<args.tokens or not 30<=args.seconds<=900: parser.error('positive tokens and 30..900 seconds required')
    root=args.output.absolute()
    if root!=root.resolve() or any(p.is_symlink() for p in (root,)+tuple(root.parents)):
        parser.error('canonical nonredirected output path required')
    repository=args.repository.absolute()
    if repository==root or repository in root.parents: parser.error('output must be outside the investigated repository')
    text=args.text.read_text(encoding='utf-8')
    if not text.strip() or len(text.encode('utf-8'))>32768: parser.error('nonempty bounded natural-language input required')
    catalogue=catalogue_repository(repository,args.scope,args.exclude)
    root.mkdir(parents=True,exist_ok=False)
    request=dict(original_text=text)
    campaign=dict(root=str(root/'proposal_budget'),campaign_id=root.name,skill_mode='off',
        limits=dict(max_calls=1,max_seconds=args.seconds,max_tokens=args.tokens))
    implementation={str(p.relative_to(ROOT)):file_digest(p) for p in sorted((ROOT/'clothbenchagent').rglob('*.py'))}
    implementation['tools/run_repository_investigation.py']=file_digest(__file__)
    immutable_json(root/'authority.json',dict(schema_version='repository-investigation-authority-v1',
        request=request,source_scope=catalogue['scope'],campaign=campaign,implementation=implementation,
        scope='source_investigation_only',native_execution_authorized=False,profile_promotion_authorized=False))
    context=investigation_context(request,catalogue)
    # Preflight the EXACT delivery projection before paying for a model call.
    delivered,manifest=materialize_source_view(root/'preflight_sources',context,catalogue['access'])
    delivered=compact_context(delivered)
    reader=BoundedReader(delivered,dict(documentation_paths=[]))
    reader._file_payload=lambda path: (root/'preflight_sources'/Path(path).name).read_bytes()
    briefing=initial_briefing(reader)
    immutable_json(root/'delivery_preflight.json',dict(status='READY_FOR_SOURCE_INVESTIGATION',
        catalogue=catalogue['enumeration'],briefing_bytes=len(briefing.encode()),
        source_view_digest=digest(manifest),model_called=False,native_runs=0))
    if args.catalogue_only:
        print(json.dumps(dict(status='CATALOGUE_ONLY_NO_MODEL_CALL',**catalogue['enumeration']),ensure_ascii=False))
        return 0
    model=provider(root,'repository_investigation',digest(request),campaign,catalogue['access'],[],args.tokens)
    try:
        result=investigate(model,request,catalogue,root/'investigation')
        if any(file_digest(ROOT/name)!=sha for name,sha in implementation.items()):
            raise ValueError('framework implementation changed during investigation')
        print(json.dumps(dict(result['validation'],budget=model.summary()),ensure_ascii=False))
    finally:
        immutable_json(root/'budget_summary.json',model.summary())
    return 0


if __name__=='__main__': sys.exit(main())
