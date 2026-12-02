# Repository adaptation working methods

These methods are curated from prior engineering successes and failures. They
are not a target driver, a solver-specific recipe, an execution grant or an
online-learning mechanism. The original task remains the main line.

## Start without a prewritten adapter

First inspect `native_api()` or the startup briefing. If it reports
`QUALIFIED_ADAPTER_TARGET_INTERFACE`, repository adaptation is already complete
for this target's declared scope. Read `source/qualified_adapter/manifest.json`
and `configuration.schema.json`; generate fresh assets, select source-based
parameters, record mapping, then use `adapter_exec` with a short-run plan and
the **full** schedule. Do not start another onboarding branch. Missing required
capabilities go back to owner admission; never substitute a legacy native port.
The instructions below apply to the separate repository-onboarding phase.

Read `repository_environment()` and the supplied source inventory. A grant to
experiment in a repository is different from an adapter being verified. Use
`exec(runtime="environment", argv=["python3", "probe.py"], seconds=...)` for
your own native experiments. Source/config editing, compilers and ordinary
system tools remain available. Read-only sources are under `/source`; writable
files are under `/work` and the working directory is `/work`. The host does not
import your code. Tests and their outputs are candidate evidence, not approval.

## Investigate a question, then move forward

1. Extract required physical roles, units, constraints, interactions and clocks
   from the original task. Mark unspecified engineering choices separately.
2. Reuse valid repository facts. For gaps follow example invocation, definitions,
   callers, initialization and actual consumers. Check command-line defaults as
   well as assignments. A source citation alone does not prove behavior.
3. Run the smallest relevant native reference. Keep its effective configuration
   and outputs. Do not assume it is equivalent to the new target.
4. Write only the necessary exchange/launch/readback code. Native APIs, CLI
   configuration, conversion and compiled bridges are all legitimate methods.
   Do not modify the numerical core or replace requested physics with animation.
   Keep the adapter boundary distinct from the current task: externally
   generated assets, object bindings, supports, parameters and clocks are
   explicit inputs. A generator or task driver may accompany a probe, but must
   not be the only entry that silently regenerates a particular mesh, fixes a
   particular pair of corners, or chooses a particular material for every task.
   Native-format conversion is legitimate; undisclosed replacement of supplied
   geometry or physics is not. Declare the entry protocol and continuation
   limitations; a source filename alone does not define a usable execution API.
   Test under the actual final execution layout, not only an editable probe
   directory. Imports/constructors may read process argv, cwd, environment,
   pre-existing parent directories or create logs before later field setters.
   Trace these consumers and isolate coordination arguments from native options;
   explicitly prepare allowed scratch/output paths. A successful standalone
   probe does not prove the frozen read-only bundle has the same startup state.
5. Propose tests with independently knowable outcomes: geometry scale and axes,
   object/index correspondence, effective parameters after initialization,
   degrees of freedom, clock advancement, contact pairing, seam correspondence.
   Use a negative case that should be distinguishable, not just a successful
   import or matching writer/reader using the same assumption.
6. Submit immutable source/config files with `adapter_submit(document=...)`.
   `tool_help(operation="adapter_submit")` gives the exact intake fields.
   Submission yields DRAFT, not execution qualification. Preserve limitations.
   Use `adapter_probe` with external inputs; after it finishes, use `observe`
   for read-only exports and ordinary analysis. Do not rerun a healthy simulation
   just because its output is in owner storage; do not describe candidate
   diagnostic fields as independent native readback.
   Once independent admission exists, use the public full-flow task entry;
   a probe cannot substitute for target asset generation and simulation.

## Common failure directions

| Observation | First distinctions to test |
| --- | --- |
| Wrong placement or seam correspondence | Units, local/world/material frames, transforms applied twice, loader renumbering, pairing orientation |
| Assigned parameters have no effect | Setter order, initialization overwrite, the actual consumer, compiled source versus edited source |
| Motion or output stops | Requested control versus native integration, physical clock versus output index, end-of-sequence behavior |
| Tool rejects an operation | Malformed call, absent grant, adapter not yet validated, missing tool versus absent solver capability |
| Immediate numerical failure | Actual loaded geometry/constraints, initial intersection, contact clearance, units and native reference configuration |
| Readback disagrees with direct output | Reader semantics, sampling phase, object scope, units, precision and independent witnesses |

For garments, preserve paper/material coordinates, actual seam pairs and body
coordinate transforms. Inspect initial clearance and fit for simulation, not
fashion quality. A gap can come from pairing, initial overlap, tightness, motion
or insufficient convergence; do not always enlarge the garment or relax checks.

## Sewing adaptation: separate semantics, loading, and acceptance

This is a reusable investigation method, not a garment-specific native driver.
The Agent still reads the selected repository and authors the adapter bindings.

1. Inspect the seam energy/constraint, gradient, topology, collision exclusions
   and their consumers together. For a point attached to a weighted edge, test
   both exact endpoints and an interior weight. Zero contribution to energy does
   not automatically mean zero influence on collision filtering. Do not weld,
   duplicate endpoints or rewrite indices without validating native support and
   physical equivalence (including topology and collision, not just energy).
2. A no-contact probe validates only the exercised API/state mapping. Test an
   active collision near a seam, an unrelated collision, and a distinguishable
   negative case before claiming seam-contact coverage. Record actually observed
   contacts and geometry; an enabled flag or a finite trajectory is insufficient.
   Endpoint and interior behavior, rest-metric preservation, body targets, force
   updates, full-load initialization and same-state motion are separate claims.
3. Diagnose the first bad transition. A tiny final seam gap cannot erase earlier
   penetration. Distinguish raw seam-adjacent counts from true nonadjacent
   intersection using actual topology. An intersection segment length is NOT
   penetration depth. Treat extra collision exclusions as a hypothesis to test,
   not a proven unique cause or a reason to reject every scene on this solver.
4. For initial assembly consider state-feedback controls: zero-load closure,
   no-reset quiet observation, incremental physical loading, and a new quiet
   window after each change. Hold controls while motion is progressing; tighten
   quiet stalled open seams within declared bounds. Do not increase gravity and
   seam stiffness every frame regardless of state. Preserve material coordinates
   and physical state; loading cannot teleport panels or restart from a good
   screenshot. Other justified controllers remain allowed.
5. After initialization, independently check the requested static window and
   short motion prefix, freeze, then continue the same state. Initialization
   advice is not permission to reset velocity in the static/motion phases.
   Optional residuals can remain unavailable: do not synthesize zero residuals,
   equate a speed threshold with native convergence, or stop a healthy solve
   solely for missing optional telemetry.

Optional pure helpers are delivered under `source/adaptation/` (runtime path
`/source/adaptation`). They are available without a pre-existing native port:

- `initialization_methods.catalog()` publishes precise method prerequisites.
  `observed-seam-loading-v1` takes explicit numeric bounds and actual completed
  interval observations. It advises stiffness/gravity only, never calls the
  solver or resets velocity, and does not claim native convergence. Missing
  required safety evidence is distinct from a measured violation. The older
  `progressive-seam-initialization-v1` explicitly requires native residuals;
  do not pretend it is applicable when these are unavailable.
- `seam_semantics.audit(stitches, ratios, excluded_pairs, node_count)` compares
  declared weighted connectivity with source/native-derived exclusions. Supply
  actual rules, not invented readback. Its bounded risk summary is diagnostic
  only. It does not modify an official solver or approve a representation.

To use a helper, import its read-only module (or include exact reviewed bytes in
the submitted immutable bundle) and write the repository-specific bindings.
If the qualified target adapter cannot express needed feedback, report that
adaptation gap and return to a separately authorized adapter revision; do not
bypass the target contract or mutate a frozen candidate. Preserve cumulative
attempts/costs. The target scheduler is not a replacement garment controller.

Historical knowledge has three levels: general reasoning methods, source/build
bound native facts, and condition-bound cases. A successful modified build is
not evidence for the pristine build. Reuse methods, compare exact semantics,
and validate only unresolved relevant capabilities. Knowledge remains explicitly
curated; experiments do not automatically promote their own conclusions.

## Stay on the main line

Each experiment should answer a concrete unresolved task question and have an
exit condition. Use the existing workflow plan/return tools for bounded phases,
not a new form for every file read. Once a useful job is running, await it. Keep
its failed prefix; do not cancel because of speculation or ordinary slowness.
Do not repeatedly write analysis programs when an existing tool already returns
the needed data. Keep meshes/trajectories on disk, with summaries and local reads.

Separate repository integration work from target repair, but retain the common
activity's attempts and costs. Changing an adapter version is not permission to
reset target repair limits. After a target short run passes, freeze and continue
the same state using the admitted mechanism. Do not silently restart from zero.

## Reuse and reporting

During investigation, retain useful repository facts with
`remember_repository(document=...)`; `tool_help` and validation share the same
contract. Record a bounded claim, applicability, limitations and actual source
ranges for units, interface meaning, initialization order, parameter coupling,
numerics, observations or environment. Do not copy a successful target driver
or scene-specific parameter answer into a purported general rule. A source
citation is support for a claim, not independent behavioral validation.

The integration-to-target handoff freezes the already selected notes/profile
facts and rechecks them against the child's runtime and source. It does not
scan past experiments. Valid facts are supplied in the startup/resume briefing;
stale or unavailable ones are explicit gaps. The qualified adapter's exact input
schema is also supplied when small, or linked for bounded reads when large.
Interface readiness and knowledge completeness are different: an empty semantic
profile is not proof that repository investigation is complete. Fill only gaps
needed for this task; missing optional notes do not justify stopping a normal
solve or opening another probe. Notes are not mandatory paperwork per tool call.
Adding past experiments to the maintained knowledge library remains an explicit
maintenance decision, not an automatic experiment-learning mechanism.

Repository notes describe version-bound facts and their evidence, not cached
target drivers. Generic methods retain the reasoning procedure, not a solver's
magic parameters. Independently checked full-flow and changed-task runs are
needed before claiming reusable coverage. A new capability or combination needs
its own evidence. Report execution, conformance, evidence, delivery, autonomy
and adapter coverage separately. Unknown required evidence is not a pass.

Method provenance: framework engineering records and reviews dated 2026-11-17
through 2026-11-20 (coordinates, garments, parameter transfer, upstream policy and
autonomous workspace coordination). Historical runs may guide investigation;
their outputs and manually authored adapters are not answers for a cold trial.
