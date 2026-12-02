"""CLI additions for the primary package-based workflow; legacy CLI stays readable."""
import json
from pathlib import Path

from .contracts.scene_package import (digest, immutable_json, instantiate_task, register_scene_package,
                                      validate_scene_package)
from .contracts.scene_package import load_contract
from .scene_verifier.predicates import PREDICATES
from .utils import write_json


def _emit(value, output=None):
    if output:
        write_json(Path(output), value)
    print(json.dumps(value, ensure_ascii=False, indent=2))


def command(args):
    try:
        action = args.scene_package_command
        if action == "validate":
            result = validate_scene_package(args.package)
            _emit(result, args.output)
            return 0 if result["execution_ready"] else 2
        elif action == "review":
            from .contracts.package_review import review_scene_package, review_markdown
            from .utils import write_text
            result = review_scene_package(args.package)
            if args.markdown:
                write_text(Path(args.markdown), review_markdown(result))
            _emit(result, args.output)
            return 0  # report generated, not package acceptance; validation remains explicit
        if action == "register":
            path = register_scene_package(args.package, args.registry, load_contract(args.confirmation))
            _emit({"registered_record": str(path)})
        elif action == "instantiate":
            instance = instantiate_task(args.record, load_contract(args.parameters) if args.parameters else {}, args.asset_root)
            immutable_json(args.output, instance)
            _emit({"frozen_instance": args.output, "instance_digest": instance["instance_digest"]})
        elif action == "cards":
            _emit(PREDICATES, args.output)
        elif action == "skill-info":
            from .skill_runtime import load_skill_bundle, skill_identity
            bundle = load_skill_bundle()
            _emit(dict(skill_identity(bundle), procedures=bundle["procedures"]), args.output)
        elif action == "skill-export":
            from .skill_runtime import export_skill
            _emit(export_skill(args.output))
        elif action == "run":
            from .run_case import run_scene_package
            result = run_scene_package(args.record, args.parameters, args.asset_root, args.input_inventory,
                                       args.mapping, args.capabilities, args.plan, args.repository_root,
                                       args.output, execute=args.execute, proposal_command=args.proposal_command, skill_mode=args.skill)
            _emit(result)
            return 0 if result["status"] in ("PREPARED", "ACCEPTED") else 2
        elif action == "build":
            from .scene_construction import SceneConstruction
            from .agent_run import SceneProposalCommand
            if args.run_after_build and not args.execute:
                raise ValueError("--run-after-build requires explicit --execute")
            if args.execute and not args.proposal_command:
                raise ValueError("--execute requires an authorized proposal command")
            instance = instantiate_task(args.record, load_contract(args.parameters) if args.parameters else {}, args.asset_root)
            owner = SceneConstruction(args.output, instance, args.repository_root, load_contract(args.policy), args.skill)
            if not args.execute:
                context = owner.context(owner.namespace / "call_1")
                immutable_json(Path(args.output) / "initial_context.json", context)
                result = {"status": "PREPARED", "agent_calls": 0, "solver_executions": 0, "skill_mode": args.skill,
                          "note": "construction context prepared; execute in a fresh output directory after isolation review"}
                immutable_json(Path(args.output) / "build_summary.json", result)
            else:
                provider = SceneProposalCommand(args.proposal_command, Path(args.output) / "agent_calls", args.repository_root,
                                                instance["budgets"]["max_agent_seconds"])
                repair = (SceneProposalCommand(args.repair_proposal_command, Path(args.output)/'repair_agent_calls', args.repository_root,
                          instance['budgets']['max_agent_seconds']) if args.repair_proposal_command and args.run_after_build else provider)
                result = owner.run(provider, args.run_after_build, repair if args.run_after_build else None)
            _emit(result)
            return 0 if result["status"] in ("PREPARED", "BUILT", "ACCEPTED") else 2
        elif action == 'resume-build':
            from .scene_construction import SceneConstruction
            from .agent_run import SceneProposalCommand
            if (args.reconcile_call is not None or args.run_after_build) and not args.execute:
                raise ValueError('reconciliation/runtime handoff requires explicit --execute')
            owner = SceneConstruction.resume(args.output)
            if not args.execute:
                result = owner._summary('PREPARED', 'existing construction inspected; no new proposal or solver execution')
            else:
                provider = (SceneProposalCommand(args.proposal_command, owner.root/'agent_calls', owner.repository,
                            max(0.001, owner.instance['budgets']['max_agent_seconds']-owner.seconds)) if args.proposal_command else None)
                if args.reconcile_call is not None:
                    owner.reconcile_call(args.reconcile_call, provider)
                    if args.proposal_command:
                        provider = SceneProposalCommand(args.proposal_command, owner.root/'agent_calls', owner.repository,
                            max(0.001, owner.instance['budgets']['max_agent_seconds']-owner.seconds))
                repair = (SceneProposalCommand(args.repair_proposal_command, owner.root/'repair_agent_calls', owner.repository,
                          max(0.001, owner.instance['budgets']['max_agent_seconds']-owner.seconds)) if args.repair_proposal_command and args.run_after_build else provider)
                result = owner.run(provider, args.run_after_build, repair)
            _emit(result)
            return 0 if result['status'] in ('PREPARED', 'BUILT', 'ACCEPTED') else 2
        elif action == "produce":
            from .scene_production import SceneProduction, validate_proposal
            request, proposal = load_contract(args.request), load_contract(args.proposal)
            if not args.execute:
                _emit(validate_proposal(request, proposal), args.output)
                return 0
            owner = SceneProduction(args.output, request, load_contract(args.policy),
                                    load_contract(args.asset_registry) if args.asset_registry else {}, args.asset_root)
            result = owner.run(proposal, load_contract(args.intent_audit) if args.intent_audit else None)
            _emit(result)
            return 0 if result["status"] == "PRODUCED" else 2
        elif action == 'author-text':
            from .intent_authoring import author_from_text, extraction_contract
            from .contracts.strict_io import load
            text = Path(args.text_file).read_text(encoding='utf-8')
            sources = load(args.cited_sources) if args.cited_sources else {}
            if not args.execute:
                request = {'schema_version':'production-request-v1', 'request_id':args.request_id,
                    'original_text':text, 'units':'m-s-kg', 'up_axis':'y', 'handedness':'right',
                    'source_refs':['original_text']+sorted(sources)}
                immutable_json(Path(args.output)/'authoring_context.json', extraction_contract(request))
                _emit({'status':'PREPARED', 'agent_calls':0, 'execution_ready':False,
                       'note':'No model, assets or solver invoked. Execute in a fresh output directory.'})
                return 0
            from .agent_run import SceneProposalCommand
            commands = [args.extract_command, args.compile_command, args.review_command]
            if not all(commands):
                raise ValueError('text authoring execution needs three explicitly authorized isolated provider specs')
            specs = [load(path) for path in commands]
            if any(not isinstance(spec, dict) or not str(spec.get('schema_version','')).startswith('isolated-proposal-command-v') for spec in specs):
                raise ValueError('new text entry requires isolated providers, not legacy unconfined argv')
            ledgers = [Path(spec['ledger_root']).resolve() for spec in specs]
            output = Path(args.output).resolve()
            if len(set(ledgers)) != 3 or any(a in b.parents or b in a.parents for i,a in enumerate(ledgers) for b in ledgers[i+1:]):
                raise ValueError('blind reading must have a separate provider lineage')
            if any(output == root or output in root.parents or root in output.parents for root in ledgers):
                raise ValueError('authoring output and provider ledgers must be separate nonnested directories')
            for spec in specs:
                for entry in spec['read_files']:
                    path = Path(entry['path']).resolve()
                    if any(path == root or root in path.parents for root in ledgers+[output]):
                        raise ValueError('text providers may not read other answers or owner output')
            providers = [SceneProposalCommand(path, output/'agent_calls'/str(i), Path.cwd(), args.max_seconds)
                         for i,path in enumerate(commands)]
            result = author_from_text(text, args.request_id, providers[0], providers[1], providers[2],
                                      args.output, args.max_calls, args.max_seconds, sources)
            _emit(result)
            return 0 if result['status'] == 'DRAFT_REQUIRES_OWNER_REVIEW' else 2
        elif action == "produce-managed":
            from .production_workflow import ProductionWorkflow
            from .agent_run import SceneProposalCommand
            owner = ProductionWorkflow(args.output, load_contract(args.authority) if args.authority else None)
            if args.reconcile_attempt is not None:
                if not args.execute:
                    raise ValueError('reconciliation requires --execute')
                owner.reconcile(args.reconcile_attempt)
            provider = (SceneProposalCommand(args.proposal_command, owner.root/'agent_calls', Path.cwd(),
                        owner.authority['policy']['budgets']['max_wall_seconds']) if args.proposal_command and args.execute else None)
            if args.reconcile_agent_call is not None:
                if not args.execute:
                    raise ValueError('reconciliation requires --execute')
                owner.reconcile_agent(args.reconcile_agent_call, provider)
            result = owner.run(provider) if args.execute else owner.summary()
            _emit(result)
            return 0 if result['status'] in ('PREPARED', 'PRODUCED') else 2
        elif action == "register-production":
            from .scene_production import register_production
            _emit({"registered_record": str(register_production(args.production, args.registry, load_contract(args.confirmation)))})
        elif action == 'proposal-budget':
            from .shared_proposal_budget import SharedProposalCommand
            owner = SharedProposalCommand(args.proposal_command, args.output_root, args.repository_root, args.caller_seconds)
            if args.reconcile_call is not None:
                if not args.execute:
                    raise ValueError('budget reconciliation requires --execute')
                owner.reconcile(args.reconcile_call)
            _emit(owner.summary())
        elif action == 'execution-budget':
            from .execution_budget import ExecutionBudget
            owner = ExecutionBudget(load_contract(args.authority))
            if args.reconcile_work is not None:
                if not args.execute:
                    raise ValueError('execution reconciliation requires --execute')
                owner.reconcile(args.reconcile_work)
            _emit(owner.summary())
        elif action == 'resource-envelope':
            from .resource_envelope import inspect_envelope
            result = inspect_envelope(load_contract(args.authority))
            if args.output:
                immutable_json(args.output, result)
            _emit(result)
            return 0 if result['status'] == 'VERIFIED' else 2
        elif action == "replay":
            from .scene_verifier.session import reparse_execution
            mapping = load_contract(args.mapping)
            result = reparse_execution(load_contract(args.instance), mapping.get("mapping", mapping), load_contract(args.execution),
                                       json.loads(Path(args.sources).read_text(encoding="utf-8")), args.output)
            _emit(result["summary"])
            return 0 if result["summary"]["stage_pass"] else 2
        elif action == "resume":
            from .scene_verifier.session import SceneSession
            from .agent_run import SceneProposalCommand
            if not args.execute:
                raise ValueError("resume requires --execute; it may launch remaining solver stages")
            owner = SceneSession.resume(args.run_dir, reconcile_executions=args.reconcile_executions)
            provider = (SceneProposalCommand(args.proposal_command, owner.root / "resumed_agent_calls", owner.repository_root,
                                            owner.budgets["max_agent_seconds"] - owner.agent_seconds)
                        if args.proposal_command else None)
            result = owner.run(provider)
            _emit(result)
            return 0 if result["status"] == "ACCEPTED" else 2
        elif action == "archive":
            from .run_cards.failure_archive import archive_finalization
            _emit(archive_finalization(args.run_dir, args.exit_code))
        elif action == "render":
            from .scene_verifier.visual import render_geometry_views
            result = render_geometry_views(load_contract(args.execution), json.loads(Path(args.frames).read_text(encoding="utf-8")),
                                           json.loads(Path(args.cameras).read_text(encoding="utf-8")), args.output)
            _emit({"rendered_views": len(result), "acceptance_status": "not_inferred_from_rendering"})
        elif action == "index":
            from .evaluation.scene_packages import package_index
            _emit(package_index(args.registry), args.output)
        elif action == "summarize":
            from .evaluation.scene_packages import summarize_scene_runs
            _emit(summarize_scene_runs(args.run_dirs), args.output)
        elif action == "campaign-summary":
            from .evaluation.campaign_v1 import summarize_campaign
            _emit(summarize_campaign(load_contract(args.manifest), load_contract(args.results), load_contract(args.labels)), args.output)
        elif action == 'diagnosis-summary':
            from .evaluation.diagnostic_benchmark import score_diagnostic_trials
            _emit(score_diagnostic_trials(load_contract(args.manifest), load_contract(args.results)), args.output)
        elif action == 'benchmark-export':
            from .evaluation.benchmark_catalog import export_benchmark_catalog
            packages = [load_contract(path) for path in args.packages]
            _emit(export_benchmark_catalog(packages,load_contract(args.profiles),args.run_dirs),args.output)
        return 0
    except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
        _emit({"status": "ERROR", "reason": "{}: {}".format(type(exc).__name__, exc)})
        return 2


def add_scene_package_parser(subparsers):
    parser = subparsers.add_parser("scene-package", help="versioned scene packages and evidence-owned execution (primary new workflow)")
    actions = parser.add_subparsers(dest="scene_package_command")
    validate = actions.add_parser("validate", help="audit draft/confirmed definition and execution gaps")
    validate.add_argument("package")
    validate.add_argument("--output")
    review = actions.add_parser("review", help="author-only gap/confirmation inventory, including structurally incomplete drafts")
    review.add_argument("package")
    review.add_argument("--output")
    review.add_argument("--markdown")
    register = actions.add_parser("register", help="author operation: immutable definition registration")
    register.add_argument("package")
    register.add_argument("--registry", required=True)
    register.add_argument("--confirmation", required=True)
    instantiate = actions.add_parser("instantiate", help="freeze allowed parameters; never infer acceptance from candidate")
    instantiate.add_argument("record")
    instantiate.add_argument("--parameters")
    instantiate.add_argument("--asset-root")
    instantiate.add_argument("--output", required=True)
    cards = actions.add_parser("cards", help="export executable predicate cards")
    cards.add_argument("--output")
    skill_info = actions.add_parser("skill-info", help="inspect the actual packaged Scene Mapping Skill and program registry")
    skill_info.add_argument("--output")
    skill_export = actions.add_parser("skill-export", help="export the complete Skill; never overwrite a different existing version")
    skill_export.add_argument("--output", required=True)
    run = actions.add_parser("run", help="prepare or explicitly execute one registered task; no full-pool execution")
    run.add_argument("record")
    run.add_argument("--parameters")
    run.add_argument("--asset-root")
    run.add_argument("--input-inventory", required=True)
    run.add_argument("--mapping", required=True)
    run.add_argument("--capabilities", required=True)
    run.add_argument("--plan", required=True)
    run.add_argument("--repository-root", required=True)
    run.add_argument("--output", required=True)
    run.add_argument("--execute", action="store_true")
    run.add_argument("--skill", choices=("on", "off"), default="on", help="freeze Scene Mapping Skill treatment for this run (default: on)")
    run.add_argument("--proposal-command", help="JSON argv file for an authorized, externally sandboxed proposal-only agent")
    build = actions.add_parser("build", help="bounded initial construction from a frozen task and owner-approved file/command policy")
    build.add_argument("record")
    build.add_argument("--parameters")
    build.add_argument("--asset-root")
    for option in ("policy", "repository-root", "output"):
        build.add_argument("--" + option, required=True)
    build.add_argument("--skill", choices=("on", "off"), default="on")
    build.add_argument("--execute", action="store_true", help="invoke authorized construction provider; does not by itself run the solver")
    build.add_argument("--run-after-build", action="store_true", help="also execute the owner-approved scene plan and shared-budget repair loop")
    build.add_argument("--proposal-command", help="JSON argv file for an externally isolated construction/repair provider")
    build.add_argument('--repair-proposal-command', help='optional separate repair member of the shared proposal budget')
    resume_build = actions.add_parser('resume-build', help='continue durable initial construction without resetting budget')
    resume_build.add_argument('--output', required=True)
    resume_build.add_argument('--proposal-command')
    resume_build.add_argument('--repair-proposal-command')
    resume_build.add_argument('--execute', action='store_true')
    resume_build.add_argument('--run-after-build', action='store_true')
    resume_build.add_argument('--reconcile-call', type=int)
    produce = actions.add_parser("produce", help="execute a typed, requirement-linked Blender recipe and reread actual exports")
    for option in ("request", "proposal", "policy", "output"):
        produce.add_argument("--"+option, required=True)
    produce.add_argument("--asset-registry")
    produce.add_argument("--asset-root")
    produce.add_argument("--intent-audit", help="separately supplied owner-confirmed interpretation, never a generator self-review")
    produce.add_argument("--execute", action="store_true")
    author = actions.add_parser('author-text', help='original text to source-linked requirements and an unapproved scene/recipe draft; no solver required')
    for option in ('text-file', 'request-id', 'output'):
        author.add_argument('--'+option, required=True)
    for option in ('extract-command', 'compile-command', 'review-command', 'cited-sources'):
        author.add_argument('--'+option)
    author.add_argument('--max-calls', type=int, default=4)
    author.add_argument('--max-seconds', type=float, default=120)
    author.add_argument('--execute', action='store_true')
    publish_production = actions.add_parser("register-production", help="owner-confirm an independently audited real production and bind its actual asset hashes")
    for option in ("production", "registry", "confirmation"):
        publish_production.add_argument("--"+option, required=True)
    managed = actions.add_parser('produce-managed', help='durable owner-bounded production correction, retry and reconciliation')
    managed.add_argument('--output', required=True)
    managed.add_argument('--authority', help='owner-frozen managed-production-v1 document; omit to reopen an existing lineage')
    managed.add_argument('--proposal-command')
    managed.add_argument('--reconcile-attempt', type=int)
    managed.add_argument('--reconcile-agent-call', type=int)
    managed.add_argument('--execute', action='store_true')
    budget = actions.add_parser('proposal-budget', help='open/enroll a shared proposal budget and report retained costs; never invokes a model')
    budget.add_argument('--proposal-command', required=True)
    budget.add_argument('--repository-root', required=True)
    budget.add_argument('--output-root', required=True)
    budget.add_argument('--caller-seconds', required=True, type=float)
    budget.add_argument('--reconcile-call', type=int)
    budget.add_argument('--execute', action='store_true')
    total_budget = actions.add_parser('execution-budget', help='open frozen cumulative execution budget; no new model or solver launch')
    total_budget.add_argument('--authority', required=True)
    total_budget.add_argument('--reconcile-work', type=int)
    total_budget.add_argument('--execute', action='store_true')
    envelope = actions.add_parser('resource-envelope', help='read-only inspection of inherited cgroup limits; no provisioning or solver launch')
    envelope.add_argument('--authority', required=True)
    envelope.add_argument('--output', help='optional immutable diagnostic record')
    replay = actions.add_parser("replay", help="re-extract immutable raw outputs under a separately versioned audit")
    for option in ("instance", "mapping", "execution", "sources", "output"):
        replay.add_argument("--" + option, required=True)
    resume = actions.add_parser("resume", help="continue an interrupted harness lineage without resetting budgets")
    resume.add_argument("--run-dir", required=True)
    resume.add_argument("--execute", action="store_true")
    resume.add_argument("--proposal-command")
    resume.add_argument('--reconcile-executions', action='store_true', help='verify completed process receipts and recover parsing without another native launch')
    archive = actions.add_parser("archive", help="write failure-safe artifact inventory without granting scene PASS")
    archive.add_argument("--run-dir", required=True)
    archive.add_argument("--exit-code", type=int, required=True)
    render = actions.add_parser("render", help="render actual world-space execution meshes with camera/time provenance")
    for option in ("execution", "frames", "cameras", "output"):
        render.add_argument("--" + option, required=True)
    index = actions.add_parser("index", help="export registered package definitions and gaps, not simulation coverage claims")
    index.add_argument("--registry", required=True)
    index.add_argument("--output")
    summarize = actions.add_parser("summarize", help="report actual package/instance/combo/run denominators")
    summarize.add_argument("run_dirs", nargs="+")
    summarize.add_argument("--output")
    campaign = actions.add_parser("campaign-summary", help="retain all preregistered trials and score separately supplied independent labels")
    for option in ("manifest", "results", "labels"):
        campaign.add_argument("--"+option, required=True)
    campaign.add_argument("--output")
    diagnosis = actions.add_parser('diagnosis-summary', help='score predeclared diagnostic cases and independently supplied final reviews, keeping splits and costs separate')
    diagnosis.add_argument('--manifest', required=True)
    diagnosis.add_argument('--results', required=True)
    diagnosis.add_argument('--output')
    catalog = actions.add_parser('benchmark-export', help='join package domains, registered profiles and task-scoped raw coverage; never infer success-rate denominators')
    catalog.add_argument('--packages', nargs='+', required=True)
    catalog.add_argument('--profiles', required=True, help='JSON list of registry_root/profile_id/profile_version/roots records')
    catalog.add_argument('--run-dirs', nargs='*', default=[])
    catalog.add_argument('--output')
    for action in (validate, review, register, instantiate, cards, skill_info, skill_export, run, build, resume_build, produce, author, managed, budget, total_budget, envelope, publish_production, replay, resume, archive, render, index, summarize, campaign, diagnosis, catalog):
        action.set_defaults(func=command)
