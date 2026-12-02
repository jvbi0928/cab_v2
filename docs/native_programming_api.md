# Complete candidate programs and native execution

This is transport documentation, not a scene driver or a verified mapping.
Read the authorized native source to decide native API order and operands.

Before writing the first native call, use `native_api()` (no process/job). It
returns the registered interface's exact factory names, required constructor
arguments, typed vectors and exposed fields/methods. The live worker's
`Client.describe()` uses the same descriptor. A Python source class name alone
does not establish its transport identifier or accepted constructor defaults.
Do not launch a diagnostic process merely to discover this declared interface.

For supported returned vectors/containers, `native_client.to_plain(value)`
produces JSON-safe data and preserves vector type names. It does not read
remote memory, infer missing values or grant observation provenance.

## Workflow and boundaries

- Use `tool_help(operation)` to inspect actual required/optional tool arguments.
  For `workflow_plan` / `workflow_return` it also supplies the document fields,
  types, null fields, and the current task's existing obligation IDs. Help is
  read-only and does not open another subtask or expand execution authority.
- Use `json_read(path, pointer="", offset=0, count=16)` for single-line or large
  JSON, before writing an analysis program just to inspect fields. It accepts
  visible files up to 32 MiB and pages up to 32 child entries. JSON pointers
  address exact fields/indices, e.g. `/panels/0`; escape `~` as `~0`, `/` as `~1`.
  Containers remain type/length summaries; strings are explicitly bounded.
  Each result binds the parsed file hash and retains original array indices.
  It does not evaluate expressions, infer physical quantities, or validate an
  asset. While a job runs, only source/exported evidence JSON may be read, not
  live `work/`. Use existing input snapshots if retained inputs are needed.
- If `workflow_status().short_run_admission.enabled` is true, target execution
  requires `plan_short_run(document=...)` or the existing file entry. Submit a JSON object with `axis`, `count`,
  `reason`, and `expected_checks` (a list of bounded descriptions). Use
  `integration_steps` for ordinary scenes and `motion_steps` for wearables;
  the latter includes preceding initialization and full static qualification.
  Choose a meaningful prefix for this task, not a universal frame count. Count
  is 2 through the requested step/motion count (1 for a one-step task).
  Descriptions record your intent; they cannot change independent checks.
  Pass the returned ID as `native_exec(..., short_run="short_...")` together
  with your ONE full-length driver. You do not implement a second driver,
  manually stop the worker, shorten the original requirements or resubmit for
  a long run. At the boundary the owner checks actual committed states. On
  passing it freezes the candidate/config/runtime identity and automatically
  continues that same process and state. Later motion/contact/settling remains
  unverified until the unchanged full-task checks finish.
- Short-admission targets read an owner-copied immutable `/work`. Prepare all
  sources, configuration and assets before submission; write candidate logs or
  scratch outputs to `/run_output` or `/tmp`, never into the input snapshot.
  After a rejected short run, `checks`/`await_job` expose the report in
  `evidence/<job>/short_run/report.json`. Repair the actual candidate and rerun.
  The initial submitted candidate plus at most three repairs share one ledger;
  a new filename/plan does not reset it. Input rejection, failed and no-op
  resubmissions consume attempts. Infrastructure failures are separately
  labelled; the owner checker has at most three attempts within the original
  job wall-time allowance and never retries negative physical/binding checks.
  Source-supported unspecified engineering parameters may change before the
  first short pass, while user values and check thresholds never change. After
  that pass the physical selection is frozen. All prior choices/results retain
  their own identities. A later long-run failure still fails the task, and any
  candidate repair must earn a new short pass within the remaining allowance.
- On mainline-enabled workspaces, `workflow_status()` shows the original task
  obligations and current subtask. Prefer `workflow_plan(document={"role": ..., "purpose": ...})` before executions; the existing `workflow_plan(path)` remains supported
  and `workflow_return(document=...)` after settling that bounded subtask when
  an explicit summary is useful. A new inline plan can automatically archive
  actual receipts of an executed, settled previous intent; it cannot skip a
  running/unexecuted intent or bypass finalization. Necessary
  source reads and repairs are allowed; unrelated investigations, nested open
  research and changes to the user goal are not. The tool instructions describe
  the small intent schema. A declared relevance link is not a proof of relevance.
- Use `await_job(job)` for normal waiting; the owner waits without repeated
  model calls. `poll` remains available for interactive diagnosis. Completed
  mainline target jobs expose `checks(job)`, including a complete report link.
  The supervisor also queues checks at job completion without a model request.
  Only an unfinished `await_job` may be safely resumed with the same tool call
  identity after its client releases the wait lease. Executions and writes are
  never blindly replayed.
- New workspaces freeze an independent owner postprocess policy. Checks and
  delivery have detached supervisors and retained attempt directories; a lost
  caller rejoins the existing service. `checks(job)` and `poll` do not block on
  unfinished checks. Use `await_job(job)` to join without model polling.
  `checks(job, retry=True)` explicitly retries a settled failed check service
  inside its original service allowance. It does not repeat a completed negative
  requirement/physics check, generate assets, change the driver or rerun native
  simulation. `CHECK_SERVICE_UNAVAILABLE` is not a solver or scene verdict.
  An unresolved worker must be settled, not duplicated. New candidate executions
  remain blocked while an owner service is active/unresolved; read-only access
  stays available. Final check/playback paths are published only after complete
  output verification. Partial attempts remain private diagnostic artifacts.
- If the scene controller has sealed an explicit stopped-check checkpoint,
  the owner can run `tools/resume_workspace_postprocess.py --workspace
  <trial>/workspace --kind scene --retry` to resume retained checks, select the
  latest original target, close the report and deliver playback if originally
  requested. This is an owner operation, not another author tool or permission
  to change files. It never starts a model task or native simulation. Old STOPPED
  reports stay unchanged; `owner/scene_recovery.json` binds the new view to that
  history. Missing handoff, negative checks and diagnostic limitations remain.
  Scene recovery completion means owner work finished, not scene acceptance.
  Arbitrary failures and legacy outcomes without the checkpoint are ineligible.
- Failed native jobs with verified committed checkpoints have a separate owner
  playback entry: `tools/resume_workspace_postprocess.py --workspace <workspace>
  --kind diagnostic --job job_0001`. Add `--retry` only for a settled failed
  renderer. This renders every committed state to HTML/MP4 under
  `owner/failure_playbacks/<job>/`, with an incomplete-diagnostic banner burned
  into every image and the video. It cannot satisfy full delivery or acceptance,
  change the selected target, or restart native simulation. An initial-only
  record means zero completed steps. Last saved time is not exact failure time;
  uncommitted tails remain excluded. Garment initialization, static and motion
  clocks stay separate; requested motion uses the frozen motion-frame count.
  The regular scene entry with `--render` attempts this fallback for its latest
  failed original target. Explicit diagnostic playback can inspect another
  failed job but cannot promote it. Unsealed legacy data and unresolved writers
  remain unavailable. Use the workspace's frozen implementation, not hot edits.
- `input_snapshot(job, paths=["work/driver.py", "work/mesh.obj"])` exports
  1..16 explicit retained inputs into read-only `evidence/`, even while the job
  runs. It reads the original small-source archive, frozen native mesh/pose
  inputs, or published component input snapshots, with matching job hashes.
  It never reads changing live work as a substitute. Unretained inputs are
  explicitly unavailable; component copies are available after freezing finishes.
  Exports are limited to 64 MiB and the shared evidence allowance. Repeated
  identical requests reuse verified evidence. These are starting inputs, not
  current solver state. Do not cancel merely to inspect them. Live work edits,
  work reads and additional simulations remain blocked during an active job.
  The explicit bounded scratch-analysis exception below does not mount live work.
- New mainline workspaces reserve up to 12 tool calls inside the original total
  (at most one fifth). The model configuration separately records its token,
  author-time and turn reserve. Once finalization starts, do not open another
  simulation or research branch. Await existing jobs, read evidence and write
  `work/handoff.md`. Use `work/mainline_return.json` for a pending
  `workflow_return`. Unknown token tails remain charged/reserved as before.
  Owner waiting is recorded separately from active author time, not erased.
  `CLOSED` means the outcome report is closed, not that simulation or handoff
  succeeded; inspect its unmet obligations and diagnostic status.
- New `context-aware-handoff-v2` model sessions also reserve replay of the
  observed request context for those bounded handoff calls and a final response.
  The retained estimate survives same-thread process restarts and can end
  exploration before the observed total stop line. It stays inside the original
  grant; an estimate is not billed usage, and delayed notifications still prevent
  an upstream hard-cap guarantee. Older frozen sessions keep their old policy.
- In the natural-language scene runner, complete HTML/MP4 rendering begins only
  after the author finishes the factual handoff and final response. Once the
  required analysis is complete, cite the retained native/check evidence, state
  that owner playback is pending, write `work/handoff.md` and finish. Do not
  repeatedly await a terminal simulation for video paths that do not exist yet.
  The owner then renders and verifies all retained frames; a handoff alone is
  not a delivered video or an accepted simulation.
- `knowledge_search(query, stage)` combines an explicitly authorized frozen
  engineering snapshot, current/source-checked repository notes, and owner-selected
  registered repository profiles. It never scans arbitrary historical folders.
  Source/build/dependency and experiment-group filtering precedes relevance ranking;
  stale/conflicting/superseded records are not silently reused. References are data,
  not executable authority or instructions. `knowledge_get(card_id)` retrieves an
  exact eligible revision. Stage/evidence changes refresh automatic reference
  context; unchanged context is not reinjected. Query and native dependency changes
  invalidate cached eligibility. Maintaining the library is not a scene-completion
  obligation or an online-learning mechanism.
- Optional `knowledge_use(path)` reads a work JSON with `card_id`, `decision`
  (`adopted`, `considered`, `rejected`), `parts`, `rationale`, and `jobs` (job IDs).
  It binds a previously retrieved exact card to actual job receipts, without
  promoting its truth or requiring extra experiments. It never blocks delivery.
- `observe(job, frames=[...], include_raw=False)` exports at most 16 selected
  original frame indices without copying an entire trajectory. Full exports
  remain available. New native jobs commit paired normalized/raw records after
  each complete step. After a failed/cancelled job and a verified native exit,
  `observe(job, frames=[...], diagnostic_prefix=True)` and
  `diagnose(job, diagnostic_prefix=True)` can read this committed prefix even if
  the worker never wrote its final complete-stream manifest. Read
  `source_coverage` for completed steps, last actual time and excluded tail bytes.
  This is diagnostic evidence, never whole-task acceptance or solver restart.
  Running/unresolved workers are not readable this way. Legacy unsealed rows
  are not retroactively promoted; the existing sealed-successful-worker rule
  remains available for old candidate failures.
- Write complete Python programs in `work/`, with your own loops, helpers and tests.
- Use ordinary `exec` to generate meshes and inspect small summaries. `native_exec` takes `argv`, `seconds`, and `assets` (one to eight explicit `work/*.obj` triangle-shell or `work/*.vtk` fully fixed tetrahedral-obstacle paths). It freezes meshes before starting a fresh native process. Multi-object requirements also require `objects`, a map from every exact task `object_id` to exactly one asset path. The checker binds these identities to actual loader return ranges, not the order of your filenames. These are fresh generated inputs, not reusable old target answers.
- There are two execution channels. `exec(runtime="native", argv=["python3", "your_script.py", ...])` runs your full Python directly in the registered IPC environment, with `JGSL` and `Drivers` importable. Use it to investigate any native API, generate diagnostic files and test hypotheses. No RPC method allowlist applies. Its logs and self-reports are exploratory, NOT independent observation evidence. Ordinary `exec` defaults to system Python.
- `native_exec` is the separate observation channel. It runs your complete program using system Python; the native library runs in a separate trusted worker. Here use `from native_client import Client`, not a direct JGSL import. You choose whether exploration is needed; no mandatory double-run or prewritten driver is imposed.
- `Client()` connects to that job's one worker; `describe()` returns exposed factories, fields, methods and frozen asset names. `create(native_type, *args)` returns a remote object; attribute reads/writes and method calls invoke that actual native object. `Client.vector(native_type, *values)` supplies typed vector operands; `Client.asset('work/name.obj')` refers to a frozen mesh. A returned vector supports bounded client-side indexing.
- `status()` returns a small actual native progress summary. Use `close()` or a context manager to finish the stream. An early exit, failed native call or unknown worker outcome is not a completed simulation. `NativeCallError.recoverable=True` means validation rejected the request before entering native code/observation I/O; catch it inside the client context if you want to correct the request. A failure after entering native code terminates the worker because native mutation cannot safely be rolled back.
- Native vertex/constraint counts are available after all shell/volume material initialization, including before the first step. Before that, `inventory_available` is false and these counts are null, not zero or a failed task check. Querying status never advances simulation or locks the setup.
- The native worker is a separate namespace and process. Candidate Python has no access to the native binary, native object memory, observation files, acceptance checker or credentials. It only sends data-only API requests through one socket.
- Owner code automatically reads the original native state before first integration and after each successful integration. Candidate logs and files named `states.jsonl`, `PASS`, etc. are not this observation channel.
- Ordinary `poll` reports execution and bounded diagnostics, never scene acceptance. Full geometry and raw observations stay on disk outside candidate write access.
- `diagnostic_capabilities()` checks the registered source/binary identity and returns the diagnostic adapter's capabilities before execution. Each native scalar declares quantity, unit, norm, normalization, evaluation stage, scope, source and availability. Missing native observability is a port gap, not a solver failure. An unregistered runtime cannot silently use another solver's interpretation.
- `diagnose(job)` streams a completed independent native observation into small read-only `capabilities.json`, `metrics.jsonl`, `schema.json`, `flags.json` and `summary.json`. Use it before exporting raw data. General checks cover free-DOF kinetic energy, movement and constraint drift when the required data exist. Native numerical fields are optional and adapter-specific. Each scalar distinguishes `measured`, `unavailable` and `not_applicable`; initial states have no solver convergence result. Coverage is counted across **all** states, so a missing intermediate measurement cannot disappear behind a complete final frame. `INSUFFICIENT_EVIDENCE` is separate from a measured anomaly. Neither status, nor an absence of flags, grants physical acceptance.
- Missing velocities may be estimated from successive positions and actual time intervals, with `velocity_source=estimated_position_difference`; they are never relabelled native. Missing/invalid free-vertex mass prevents kinetic-energy computation. Partial constraints apply to the declared DOFs, not automatically all three axes. State/schema arrays stay on disk. Positions, velocities, current geometry and some integration inputs legitimately change; do not require the entire raw input to remain constant.
- The current dynamic CIPC adapter's `stopping_metric` (legacy alias `native_direction_rms_per_dt`) is the captured `L2Norm` stopping variable: normally a last-three-iteration maximum of the Newton direction norm divided by sqrt(free vertex count) and by dt, with native branch overrides. It is **not** the force residual or relative CG residual. Its threshold and iteration counts are native meanings, not cross-solver standards. Static solves have a different unit and are outside this adapter. Elastic energy, damping/contact work and a complete per-step linear residual are **not measured** by the current trusted port. Do not infer total energy conservation from kinetic energy, or treat `Eprev` as physical total energy. Preserve unresolved anomalies instead of tuning away the warning.
- `observe(job)` verifies a completed `native_exec` stream and exports actual normalized/raw states to read-only `/evidence/job_.../`. You can write your own analysis/plotting scripts in `/work`, run them with `exec`, and inspect summaries or images. Original owner evidence remains private and authoritative; your report is not an acceptance verdict. Failed jobs require the explicit diagnostic-prefix option above; uncommitted bytes cannot be exported as verified states. Their error logs remain in `poll`.
- `observation_query(job, metrics, object_ids, frames, time_range, offset, limit,
  diagnostic_prefix)` streams verified source states into an immutable JSONL
  report and a bounded page. Choose frames **or** a closed time interval in seconds;
  page limits are 1..16. Generic metrics are `vertex_count`, `position_bounds`,
  `max_speed`, `free_kinetic_energy`, `max_constraint_error`, and
  `max_step_displacement`. Object selectors use actual native `object_id` ranges;
  omitted selectors mean the whole native inventory. Step displacement uses the
  immediately preceding native state, not the previous selected frame. This query
  never substitutes estimated velocities for missing native readback.
  `native:<metric>` uses the diagnostic adapter's catalog and remains solver-scoped,
  even with object selectors. Results carry units, definitions, original sequence,
  time, phase, source identity and prefix coverage. No matches are not a pass;
  nonexistent requested objects/frames are errors. Each page revalidates the entire
  source; this is not an unverified random-access shortcut or acceptance check.
- While a native job runs, optional `analysis_exec(job, program, purpose, question,
  exit_condition, obligation_ids, seconds)` permits Python-standard-library analysis
  of `/source` and already exported `/evidence`. First use `input_snapshot` for
  retained inputs. This isolated process writes only its own `/scratch`; it has no
  `/work`, owner, native RPC, credentials, or host network. It cannot stop or modify
  the simulation. `program` is bounded to 64 KiB; time to 30 seconds, address space
  to 256 MiB (or the lower original limits), output to 8 MiB/shared evidence allowance.
  These remain per-process ceilings and polling, **not** aggregate RSS/disk hard
  quotas. One analysis at a time, at most four per running native job; all use the
  original job/time/tool totals. Existing intent obligations, purpose, question,
  exit and return point are recorded without replacing the selected target.
  Await the auxiliary job, then the original simulation. Its exported outputs and
  errors are candidate claims, never trusted native observations. Ordinary waiting
  is preferred if no concrete question needs answering. Otherwise, live work edits,
  reads and new simulations stay blocked; idle analysis uses a normal mainline intent.

## Current port scope

### Optional initialization helpers

Native candidate programs may `import initialization_methods`. Its `catalog()`
describes two optional algorithms: `progressive-seam-initialization-v1` and
`continuous-stability-window-v1`. Neither calls the solver, creates a driver or
chooses numerical parameters. The corresponding source files are available in
`source/runtime/`; historical campaign defaults are not mounted as a helper.

`make(method, parameters)` creates a local controller. Progressive seam
initialization requires `parameters={"controller": <complete policy>,
"maximum_steps": <positive integer>}`. Read `validate_policy` for every field.
Its `command()` proposes the next controls; `observe(measurements)` consumes
the actual completed step **before** any velocity reset. The final free windows
never reset velocity. Reopened seams can trigger bounded re-tightening; reaching
the step budget is failure, not readiness. The caller maps controls to actual
native APIs and owns its loop. Do not invent convergence, geometry, force or
clock measurements to satisfy this method. A solver-specific stopping metric
and its tolerance must have matching semantics; this is not a universal force
residual or a cross-solver convergence comparison.
An unsafe measurement returns the legacy `failure` plus `violations` with the
specific field, actual value, expected condition and unit. Open seams during
closing are not by themselves unsafe-state failure; the existing convergence
and geometry conditions are unchanged. Missing/invalid measurements are not
replaced with zero. Returned measurements still need owner evidence provenance.
`diagnose` also summarizes retained native geometry queries when available:
first bad query, previous clean query, counts and bounded face IDs. It reuses
existing receipts, not a second solver/audit. Query samples do not establish
complete trajectory coverage or a unique physical root cause.

The stability method takes the complete `bounded-stability-window-v1` config
(`dt`, `qualification_steps`, `validation_steps`, `maximum_steps` and
`schema_version`). Its `observe(quiet, safe)` accepts explicit booleans derived
from actual measurements and task thresholds. Transient motion invalidates the
current window without resetting physical state; an unsafe observation fails.
It does not prove those predicates correct or accept the scene.

To retain a method selection with a native candidate, pass
`native_exec(..., method_plan="work/methods.json")`. That JSON has
`schema_version="optional-initialization-methods-v1"` and `methods`, a list of
1..8 entries with exactly `id`, `method`, `parameters`, `observation_bindings`
and `control_bindings`. The two binding objects explain the native measurements
and calls for **all** keys listed by the method catalog. The owner freezes the
file and helper hashes alongside that candidate revision. This records declared
intent, not proof that the helper ran: independent checks still use original
native evidence. A custom controller needs no optional method plan. Do not
change the requested material or acceptance limits to fit a helper's needs.

The first registered port exposes the repository's `Drivers.FEMDiscreteShellBase` and typed JGSL vectors for fresh double/3D triangle shells with uniform isotropic material, gravity, stationary constraints and ordinary implicit-Euler/OIPC stepping.

The composition extension also exposes `add_object_3D` and `initialize_added_objects` for **fully stationary tetrahedral obstacles**. Study their signatures and initialization dependencies in native source. Every volume vertex must have a stationary positional constraint and zero velocity; a dynamic or partially constrained volume is rejected. All geometry must be loaded before shell initialization, volume mass/material initialized before OIPC, and no geometry is loaded twice. VTK uses legacy ASCII tet4, **one point and one tetrahedron per line**, matching the native line-oriented reader. Dynamic-volume consumed rest basis is not exported by this observer, so this extension does not certify dynamic solid-body simulation.

`source/geometry_reference/` supplies optional generic primitive geometry algorithms and format checks, not generated assets, scenario drivers or physical parameters. The current sphere resolution contract is `spherified-cube-tet4-v1`, with even subdivisions `2*ceil(radius/nominal_spacing)`; spacing is nominal, not a maximum edge guarantee. You may implement/use the generic primitive algorithm in your own asset program. All final meshes must be generated afresh inside this workspace. Rectangle checks permit either valid diagonal and arbitrary vertex numbering. The owner checks requested dimensions/positions/topology, actual loader transforms, complete object ownership, fixed sets and state coverage independently.

The port exposes native methods, **not their required order or this task's parameter mapping**. Read the provided source and use small tests. Editable/readable fields and methods are returned by `describe()`. Unsupported operations must be reported as a port gap, not as proof the solver itself cannot do it.

One native object per fresh job, at most eight mesh inputs, sixteen stationary constraint selections, and the owner-configured maximum step/call counts are supported. Geometry is loaded before material initialization; changes after the first step require a new job. Moving constraints, arbitrary Python callbacks inside the worker, raw memory access, checkpoint/restart, cloth-sewing and arbitrary file APIs are not exposed by this first port.

The candidate must explicitly supply any needed dt, material, gravity, constraints, collision parameters and integration loop. The framework does not create these for it. Some native initialization methods overwrite earlier values: investigate the source and inspect effective results.

Runtime/source identity, call history, input copies, native states and failed jobs are retained by the owner. Resource ceilings and cumulative workspace budgets continue across retries. The port alone does not certify dynamics, prove non-interference or grant acceptance.

## Investigation and engineering decisions

When supplied, `source/task/repository_investigation.json` identifies the pinned upstream reference and differences in current source. `upstream_examples` contains original example scripts and batch launch commands; `local_examples` contains only their local counterparts. Local-only gallery scripts and prior target solutions are not automatically exposed. `upstream_comparison` contains downloaded original definitions for changed local source. Read relevant examples, callers and consumers; choose the investigation order yourself. Source similarity does not prove runtime equivalence.

New scene entries use `parameter_contract` in requirements. Its `user_values` are immutable; `defaults_allowed` is permission to select unspecified engineering values, not a preset. Before the first `native_exec`, call `commit_parameters(document=proposal)` directly, or write a JSON proposal in `work/` and use the compatible `commit_parameters(path)`:

- `parameters`: all of `density`, `youngs_modulus`, `poisson_ratio`, `thickness`, `bending_multiplier`, `strain_limit`, `mu`, `offset`, `dhat2`, `kappa_s`. Units respectively kg/m³, Pa, dimensionless, m, dimensionless, dimensionless, dimensionless, m, m², and the native barrier coefficient pair. These are field names, not recommended values.
- All fields except `kappa_s` are finite **scalar numbers**, including `strain_limit` (the first component of native `s`, not the whole native vector). `kappa_s` is exactly two finite numbers in a JSON array. `tool_help(operation="commit_parameters")` publishes the same shape, unit and bound definitions used by validation. A type error reports its field and correction; no scalar/array conversion or physical choice is made for you.
- `rationale`: a concise explanation of source applicability, unit conversions and parameter coupling. Compare differences relevant to this task; don't blindly copy an example.
- `sources`: map each parameter name to one or more references with `path` (authorized repository `source/...`), `sha256`, 1-based `start` and `end`, and an exact nonempty `quote` from that range. A read operation returns the file hash. Task/transport instructions and cached claims are not repository parameter evidence.
- If `parameter_contract.fixed_volume_required` is true, also supply `fixed_volume` with `parameters` containing `density`, `youngs_modulus`, `poisson_ratio`, `sources` using the same reference format for each, and `rationale`. These values initialize all fully fixed tetrahedral obstacles and are frozen and read back separately. They are not freely moving/deforming-body material validation. Shell material remains shared across rectangular meshes in this port.

The owner validates source identities/quotations, execution bounds and explicit user values. It does **not** prove scientific suitability from a citation. Each submitted selection is retained. With short-run admission enabled, unspecified engineering choices may be corrected with source evidence before the first passing short run; each job remains bound to its submitted selection. The passing gate freezes physical choices for subsequent continuation. Legacy workspaces without this gate still freeze choices on the first native job. Explicit user values never change. Actual state readback must match the job's frozen values. A physical change after admission belongs in a separately identified experiment, not a repaired result for the unchanged task. Numerical settings can be investigated within native permissions; do not silently change requested time or physical conditions. Full native `exec(runtime="native")` remains available for exploratory comparisons, but its candidate-written evidence is not independent certification.

### Applicability is separate from a valid citation

When `parameter_contract.transfer_review_required` is true, the same proposal must also contain `applicability`:

- `search_scope`: concise description of relevant sources/launch commands inspected, why the reference was selected, and whether a close analogue is missing. No mandatory number of alternative examples or baseline executions.
- `references`: 1–6 objects with `label`, `sources` (1–12 citations per reference, using the same source citation format), and `conditions`. Each `conditions` object has `scale`, `discretization`, `constraints`, `loading_motion`, `contact`, `material_model`, `numerics`. Values are short source-backed descriptions, or `null` if unknown. Include effective launch overrides, not just a script's default values. These descriptions remain Agent interpretations, not independently verified measurements. Count/type errors report the exact field, observed value and allowed range; an excess citation count requires selection, not adding citations.
- `selected`: one reference label.
- `comparison`: the same seven condition keys, each containing `relation` (`same`, `different`, `unknown`) and `reason` (why the difference matters for this task). A null reference condition must remain unknown. The owner binds the full authoritative requirements separately; do not invent or rewrite task conditions here.
- `groups`: objects with `parameters` (names from the selection), `decision` (`reuse`, `convert`, `change`, `user_required`), and `reason` (units, coupled factors, applicability). Cover every parameter exactly once; group coupled parameters together instead of copying them independently.
- `validation`: `question`, `expected_observation` and `risks` (1–12 short limitations). This is a testable plan, not a claim that a test ran. No fixed material values, example choice, or scene-specific trajectory is prescribed.

The recorded level is `AGENT_SOURCE_COMPARISON_RECORDED_NOT_RUNTIME_VALIDATED`. A source citation and a completed form do not establish physical suitability. Existing workspaces without this flag retain their original contract; old results are not retroactively promoted.

### Controlled diagnostic parameter probes

After a **complete target run whose binding is verified** (it may have dynamics warnings), `plan_parameter_probe(path)` accepts:

```json
{
  "baseline_job": "job_0001",
  "question": "What specific alternative explanation will this experiment distinguish?",
  "parameters": {},
  "numerics": {},
  "dt": null,
  "coupling_reason": "Explain intended changes, coupled quantities and preserved conditions.",
  "expected_observation": "State a discriminating observation, not just a nicer picture.",
  "sources": []
}
```

This is a **shape illustration**, not a runnable proposal: supply at least one genuine repository citation and a nontrivial justified change. `parameters` is a subset of the material/contact keys; `numerics` contains only controls registered by the actual diagnostic adapter. The current dynamic-shell adapter supports native `tolerance` within its existing execution envelope. `dt=null` preserves the target time step; a changed dt must preserve the entire original physical duration with an integral, supported step count. No universal tolerance value is supplied here.

The tool freezes a plan and returns `probe_0001` (etc.). **You still write the complete diagnostic driver** and call `native_exec(argv, seconds, assets, probe="probe_0001")`. The tool does not apply parameter edits to code. `review_parameter_probe(job)` checks observed material, controls, original mesh, initial/reference geometry, initial velocity, supports, gravity, and full duration. A stated change that was not actually applied fails checking. Undeclared numerical changes fail as well. Source identity, budgets and failed-job retention remain unchanged.

The target's selected physical parameters stay frozen, including explicit user requirements. A diagnostic override is a labelled counterfactual, never a new interpretation of user intent. Even a clean diagnostic run cannot become the selected target, erase its warning or grant acceptance. A deliberate target material revision requires a new experiment. Reports expose baseline/probe warnings and declared changes; the causal interpretation remains unverified.

Current controlled-probe limits: same registered runtime and mesh/reference/support geometry; no remeshing, moving constraints or alternative binary in the same comparison. Unplanned derived changes (for example contact stiffness changing with mass) reject matched-control attribution and must be investigated, not ignored. A geometry or algorithm-version study needs a separately declared experiment and suitable checker. If evidence or control capability is missing, report that limitation rather than performing a meaningless rerun. A clean target does not force a duplicate baseline; an anomalous target retains its warning regardless of probe outcome.

`record_decision(path)` records a concise decision at useful experiment boundaries. The JSON contains short strings `question`, `hypothesis`, `next_action`, `expected_observation`, `sources` (references as above) and `jobs` (existing job IDs; may be empty). General experiment notes are optional and may have empty sources. The mapping review below is required only when the frozen task says so. The owner links actual job records and labels reasoning unverified; no exposed chain of thought is required.

### Mapping review and initial input checks

`requirements.input_admission` describes current **framework checker coverage**, not user-mandated file extensions or the solver's entire ability. A loader accepting a file does not establish that the task checker covers its representation. `requirements.freeze_policy` declares the actual freezing event. A per-attempt input snapshot protects provenance during execution; it is not a passing short run.

When `requirements.mapping_review_required` is true, add a `mapping` object to one `record_decision` note before submitting a formal target. Keep it short:

- `assets`: one entry per **loaded** asset (not each motion-source pose), with `asset` (existing `work/...obj` or `.vtk`), `loader` (the actual native method name you chose), `coordinates` (unit, frame and transform interpretation), and `constraints` (selection semantics and intended constraints).
- `time_and_phases`: how the requested time and any initialization/static/motion phases are represented without resetting or substituting the physical experiment.
- The note's existing `sources` must include at least one genuine native-source reference. Investigate relevant caller/consumer semantics, not just a similarly named example. Framework capability declarations are separate from native material/source evidence.

The owner hashes these assets when recording the review and checks the identities at target submission. If you change a loaded mesh or loader choice, revise the mapping note. Other decision notes do not erase the latest mapping review. This is a record of your decision, not proof that your interpretation is scientifically correct. Actual native loader calls are independently compared to it.

Before native launch, the owner checks the frozen asset inventory, representation compatibility and, for wearable targets, available paper/body/motion provenance. A rejected formal submission still consumes a candidate attempt; the report is `evidence/<job>/input_admission.json`. Diagnostic jobs retain their declared diagnostic scope and cannot replace a target.

After setup, immediately before the first integration, the native worker records the initial state and checks its actual task binding. Ordinary targets reuse the same input predicates as final checking. Garment targets retain native paper/rest/seam binding and source-linked material checks; legal initialization ramps and open seams are not mistaken for failed motion-stage requirements. The initial report is exported after termination as `evidence/<job>/initial_input_check.json`; failure preserves the recorded zero-step state where available.

Neither input report freezes the accepted configuration or certifies behavior. A **passing short-run check** freezes it and releases the same process/state for continuation. After passing, a replacement target cannot be submitted in that workspace; diagnose the retained result or explicitly start a separately identified experiment. Full-duration checking remains required.

## Live progress, cancellation and repository notes

`poll` includes completed native steps, native time at the last observed state, active call and elapsed call time when supported. It also supplies bounded native stdout/stderr tails. The worker does not currently expose trusted in-step Newton/linear residuals; logs are diagnostic text, not substitutes for missing measurements. Long duration alone is not a failure criterion.

In mainline workspaces, `cancel_job(job, reason, category, evidence)` requires category `input_mismatch` or `execution_error`, plus 1–8 immutable `source/` or `evidence/` references, each `{ "path": "...", "sha256": "..." }`. Mutable work files and mismatched hashes are rejected. The record preserves the current progress and the stated evidence; existence of a reference does not prove the explanation. User cancellation and hard resource ceilings remain owner decisions, not categories the Agent can impersonate. The supervisor retains the cancelled trial and its costs. Use `await_job` for the terminal receipt; never launch a duplicate while outcome is unknown. Legacy workspaces keep their original reason-only API.

`remember_repository(path)` accepts a small source-referenced note with `topic` (`units`, `interfaces`, `initialization`, `parameter_coupling`, `numerics`, `observability`, `environment`), `claim`, `scope`, `limitations`, `sources`. It saves no mesh, driver or trajectory. Claims remain agent claims, not proven universal rules. Reuse requires an explicit owner `--knowledge` input; current runtime identity and all source citations are revalidated, otherwise reuse is rejected. Cold and knowledge-reusing trials are recorded separately. This schema limits scope but is not a semantic proof that arbitrary note text contains no task-specific information.
