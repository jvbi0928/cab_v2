# Executable adapter protocols v1/v2/v3

This is data exchange and process control, not a scene recipe. Repository
investigation, native calls and correct mappings belong to your generated
adapter. Host checks do not turn candidate exports into native truth.

## Bundle

Submit `repository-adapter-bundle-v2` using `tool_help("adapter_submit")`.
All v1 fields remain, plus:

```json
{"execution":{"protocol":"adapter-session-v1","entrypoint":"execute","input_schema":"work/config.schema.json"}}
```

`entrypoint` names a key in `entrypoints`, whose value is an inventoried Python
launcher. The schema file describes the **configuration object**, with JSON
Schema Draft 4 subset (no references, combinators or regex evaluation). Required fields, types,
numeric bounds, enums, arrays and nested objects work. `const` is not supported;
use a single-value `enum`. `exclusiveMinimum`/`exclusiveMaximum` are Draft 4
booleans accompanying `minimum`/`maximum`. This explicit dialect matches the
installed validator; unsupported keywords fail rather than being ignored. No remote resources
are loaded. The exact supported keyword list is returned by
`tool_help(operation="adapter_submit").configuration_schema`.
`uniqueItems`, `minProperties` and `maxProperties` are supported; configuration
arrays are bounded to 4096 items and total configuration nodes to 16384.
Bulk constraints/motions can instead be explicit asset files. Declare supported parameters; do not silently ignore unknown
inputs. This schema is not the user's physical requirements or an independent
correctness checker. v1 drafts remain readable but cannot use this executor.

The tool's `argument_schema` and `document` are executable structural contracts,
shared with dispatch/submission validation, not separately maintained example
forms. Use `document.properties.task` for the task structure in probe/target
help. Bundle intake allows 256 KiB of metadata; probe/target proposal documents
allow 64 KiB. Exact assets, source provenance, scope and native meaning are
checked separately after shape validation. A valid shape is not accepted physics.

Input mistakes return bounded field paths (including nested configuration),
expected types/bounds and `failure_scope=interface_input`. Correct the input
without regenerating assets, restarting a running solver or opening a physics
diagnostic branch. Configuration errors name the retained bundle/schema digest
and include the exact schema when at most 12 KiB. Larger schemas are explicitly
incomplete; a qualified target can use `native_api().configuration_contract`
and `json_read` on the frozen schema. A mutable investigation `work/` copy is
not authoritative if its digest changed. Failed calls remain charged, but input
rejection starts no native attempt and consumes no simulation repair.

## Raw readback sidecars (session protocol v2)

For native observation files, keep bundle-v2 and explicitly select
`execution.protocol="adapter-session-v2"`, with
`execution.observations={"stream_id":"versioned-format-id"}` (1..8 streams).
Every initialize/advance result then additionally requires
`observations={"stream_id":{"path":"relative/output/path.json","format":"versioned-format-id"}}`.
IDs and formats must match the frozen declaration. Close still returns `{}`.
The same optional transport helper works with both protocols.

All streams are copied and hashed before the next command; normal byte/file
grants apply to geometry AND readback. `observe(...,include_raw=True)` exports
both, including failed committed prefixes. No raw arrays belong in control
messages. v1 keeps its old shape; it cannot silently start returning sidecars.
Formats are repository-defined, not a fixed solver/scene dispatch list. Unknown
formats are retained without a semantic PASS. A known format still requires
independent checks and reference comparisons; writing native-looking JSON
alone never grants observation authority or trial admission.

## Bounded stages (session protocol v3)

V3 retains the v2 observation contract and may replace `step_sizes` with a
`schedule` object. Exactly one of these fields is allowed. Its schema is
`bounded-adapter-schedule-v1`, with an ordered `stages` array (1..16 entries).
Each entry has `id`, positive `dt`, integer `min_steps`, integer `max_steps`,
and `completion` (`count` or `verified_condition`). `count` requires equal
minimum and maximum. The sum of maxima cannot exceed 2000 intervals; all
ordinary file, byte, wall-time and process quotas still apply.

This is a transport/scheduling capability, **not a new garment solver**.
Stage identifiers and physical meaning must be checked by an independently
implemented observation provider against the actual task. An unknown provider
cannot admit a target. Diagnostic adapter probes support count stages only;
they cannot manufacture an independent readiness condition.

The owner sends `initialize {}`, then `advance` with
`{"dt":...,"stage":"<id>","stage_step":1}`, and finally `close {}`. The
stage-local index starts at 1; the global sequence and cumulative physical
clock never reset across stages. Initialize exports the freshly loaded state
at time zero: no concealed sewing/settling solves. Each advance performs one
requested interval and retains before/after native readback and output before
the next command. The same helper and child process handle every stage.

For conditional target stages the owner observation provider evaluates the
retained state. Candidate diagnostics or an Agent's statement cannot advance
the stage. Readiness before the minimum does not shorten it. Readiness at the
maximum is allowed; reaching that maximum without readiness retains a failed
prefix, not success. Non-quiet samples do not refund cumulative budget. A
continuous window of N intervals needs its preceding endpoint plus N returned
states; the initial sample is not an integration interval.

The owner retains the command in every v3 snapshot and seals a schedule
receipt. Full target verification replays stage decisions against the raw
evidence, not the receipt alone. A short prefix must cover the task's required
stages and interaction; it freezes the same configuration and continues the
same process. A receipt that finishes early or omits a stage cannot substitute
for the complete requested trajectory. Conditional trajectories have a state
count range until completion, never a guessed exact count.

## Separate task inputs

`adapter_probe(document, seconds)` accepts:

```json
{
  "bundle_digest":"<adapter_submit receipt>",
  "task":{
    "schema_version":"adapter-task-v1",
    "assets":{"sheet":{"path":"work/existing.obj","sha256":"<hash>","format":"obj-tri-v1"}},
    "objects":[{"id":"cloth","asset":"sheet","role":"deformable_shell"}],
    "configuration":{}
  },
  "step_sizes":[0.01,0.01]
}
```

The configuration here is an empty shape example, not usable physical defaults.
Define its actual native parameter and constraint fields from source. Object
roles are names declared by the adapter, not a host solver whitelist. Geometry
comes from external assets, already in task/world coordinates and metres.
An adapter may convert formats but must not regenerate a fixed rectangle,
silently replace topology, choose pins from a hardcoded scene, or reset state
between step requests. Export back in task coordinates, preserving vertex order
for the initial OBJ correspondence check. Other native index mappings need
explicit additional verification, not a false `PASS`.

The host hashes and copies assets read-only, rewrites their paths to
`/inputs/assets/...`, and writes `/inputs/task.json`. Bundle files are mounted
read-only under `/work`; the live mutable workspace is not mounted. Output is
only `/results` or ephemeral `/tmp`. Existing runtime grants still apply.
All code dependencies belong in the bundle or explicitly granted environment;
do not import a helper left only in the mutable work directory.

## One process, sequential commands

The host starts the launcher with `--control /channel/rpc.sock --input
/inputs/task.json --output /results`. A solver-free helper is available:

```python
import sys
sys.path.insert(0, '/source/adaptation')
from adapter_session_api import serve
# Your handler implements native calls and exports; no solver implementation
# or example scene is supplied by this helper.
serve(handler)
```

`handler(op, arguments, task_document, output_directory)` is called for:

1. `initialize`, `{}`: consume all task inputs; complete native initialization;
   export the **actual initial state**, not a copy claiming to be solver state.
2. `advance`, `{"dt": ...}`: advance the same native state by the requested
   physical interval, with declared substepping if necessary; export after
   completion. Do not reset velocity, reconstruct the solver or advance while
   waiting for the next request. Repository-specific control/motion parameters
   belong in configuration, with source-grounded time mapping.
3. `close`, `{}`: clean up; return `{}`. No adapter-supplied acceptance flags.

Initialize/advance return metadata of this form:

```json
{"time":0.0,"objects":{"cloth":{"path":"states/000.obj","format":"obj-tri-v1"}}}
```

Time is elapsed physical time from zero, not a frame index. Each bound object
must be present. Export paths are relative to `/results`. Complete/close files
before returning. Host copies each response's files into its own immutable
snapshot area before sending the next command. Never transmit geometry arrays
over the 64 KiB control channel. Optional `diagnostics` is data only and remains
unverified. Exceptions produce an explicit rejected response, not empty success.

You may implement the same wire protocol without the helper: newline JSON
request `{seq,op,arguments}`, reply `{seq,ok:true,result}` or
`{seq,ok:false,error}` over a private Unix socket. Sequences start at zero;
unsolicited/out-of-order replies are rejected. Logs stay on stdout/stderr.

## Actual scope and exits

The executor verifies frozen bytes, bounded files, protocol order, claimed
clock against requested intervals, object identities and initial input/export
correspondence for `obj-tri-v1`. The latter uses an explicit 1e-6 m coordinate
absolute tolerance plus 5e-6 relative to each input coordinate, to accommodate
six-significant-digit native text export, with unchanged indexed topology. This
is an I/O check, not a universal physical tolerance. Unsupported formats are
`UNKNOWN`, not accepted silently. Native logs/diagnostics are retained but not
made authoritative by copying them.

Use changed external geometry, layout, constraints and parameters to discover
hidden task assumptions. Use invalid configuration tests to verify rejection.
Agent-chosen tests remain tests, not independent certification. The host result
separates process/protocol completion from input-correspondence results.

After a probe finishes, use the existing `observe(job, frames=[0,1],
include_raw=True)` to export selected immutable snapshots under read-only
`/evidence`, then analyze them with normal tools/exec. The response links a
manifest rather than dumping geometry into context. Omitting frames selects
first and last; raw meshes require `include_raw=True`. For failed probes, pass
`diagnostic_prefix=True`; only committed states are exposed, with the failed
status and candidate provenance retained. These exports are NOT authoritative
native observations. Startup failures with no states do not become trajectories.

An owner-only archived-probe audit now exists in
`tools/validate_repository_adapter.py`. It compares complete retained exports
against separately executed native references, checks controlled differences,
and can replay exact candidate bytes for explicit invalid-input tests. The
C-IPC reference is externally authored validation infrastructure, never an
internally generated production adapter. The old workspace remains immutable;
validation replay records its distinct provenance. No model/repair budget is
reset. That audit is separate from target execution.

Reference equality does not certify the candidate's native velocity, consumed
parameters, integration activity or state continuity. Those obligations stay
UNKNOWN until independently observed and validated in the candidate path.
The owner onboarding controller can schedule the independent finite base suite
and publish capability-scoped BASE_VALIDATED/TRIAL_ADMITTED profiles. A profile
does not authorize a target whose independently extracted requirements exceed
that scope (for example, an untested self-collision requirement).

## Qualified target phase

The public NL entry accepts an explicit owner `--adapter-selection`. Only an
immutable target child whose complete required capability set is admitted can
use `adapter_exec(document, short_run, seconds)`. Its document has the same
`bundle_digest`, external `task` and `step_sizes` fields as a probe, but the
schedule must cover the full independent target requirements. The bundle is
reused byte-for-byte; target assets/configuration are newly authored internally.

Use `plan_short_run` and a target `workflow_plan`, then `adapter_exec` and
`await_job`. Owner checks run between session commands. A failing prefix retains
evidence and sends no later integration command; passing freezes that candidate
and continues the same session/process. At most three repairs follow the first
candidate, shared with post-freeze terminal failures. A new bundle requires new
repository validation, not a scene repair that bypasses qualification.

Checks, bounded diagnostics, rendering and postprocessing recovery share the
existing workflow. The retained format preserves qualified-candidate-reader
provenance; it is not relabeled as an unforgeable native observation channel.
The current independent provider covers fresh C-IPC shells only. This code path
is not itself evidence that an autonomous target or a second solver succeeded.
Batch-only/native CLI solvers without a verified safe boundary must report that
gap; do not fake a step API. Preserve failed probes and honest DRAFT capabilities.
# Sewn control mapping revision (2026-11-24)

The sewn observation provider additionally understands
`configuration_version="cipc-sewn-prescribed-v2"`. This does not rewrite or
requalify a v1 bundle. An Agent must author and submit a new adapter/schema,
and its capability evidence is separately evaluated before target use.

Shared material, contact, solver, object, pose and stage fields retain their
existing meanings. Only these control fields change:

```json
{
  "sewing": {
    "loaded_state_stiffness_n_per_m": "explicit positive number",
    "stiffness_bounds_n_per_m": ["positive lower bound", "upper bound"]
  },
  "initialization": {
    "min_steps": "positive integer",
    "max_steps": "integer >= min_steps",
    "velocity_reset_steps": "explicit integer, 0 through max_steps"
  }
}
```

Strings above describe types; they are not executable configuration values.
The executable validation is delivered in
`source/adaptation/sewn_control_contract.py`. The initial stiffness must lie
within the declared bounds. The provider verifies actual bounded stiffness,
uniform mass-times-gravity scaling between zero and full physical gravity,
the explicit reset allowance, and all other state continuity requirements.
It does not require a frame-count ramp. Formal stages require full gravity;
the initialization-exit stiffness is preserved through static and motion
stages, with no hidden resets. Existing geometric/material/body/seam gates and
the short-freeze/same-state continuation policy remain unchanged. The checker
does not infer convergence from this loading contract.

The optional `observed-seam-loading-v1` helper may guide the Agent-authored
controller. `initialization_methods.catalog()` exposes its exact required
parameter/observation keys. Helper advice is neither native evidence nor
permission to bypass independently checked bounds. v1 continues to verify its
original declared ramps; v2 is a new explicit semantic version, not a relaxed
recheck of a failed v1 trajectory.
# Initialization relaxation (new target authorities)

For new sewn targets, `native_api().initialization_policy` states whether an
`initialization_plan` is mandatory. The full executable metadata schema is
returned by `tool_help(adapter_exec)` and `native_api().initialization_plan_contract`.
It is a sibling of `task` and `schedule`, **not** an invented native configuration
field. Configuration must still match the selected Agent-authored adapter schema.

Declare the source-supported dissipation strategy, native binding, rationale,
withdrawal bound and evidence order. Natural decay is a valid explicit strategy;
it must be justified rather than chosen by omission. An intervention needs an
observation provider that actually covers its effect and restoration. Currently
the passive sewn mapping covers natural decay and native velocity reset, not
arbitrary native damping. This is a coverage limitation, not a claim that other
solvers lack damping.

The owner retains completed states **before** the next intervention and verifies
native continuity. Reset-assisted states cannot qualify as released endpoints.
For `initialization-relaxation-plan-v1`, the endpoint must occur after the fixed
withdrawal bound. Version 2 uses the same fields but treats `withdraw_after_step`
as an **upper intervention allowance**, not mandatory waiting. An actually
unassisted full-load, closed, safe, quiet endpoint can qualify earlier. Native
readback and the owner checks, not the candidate's release flag, establish it.
Enter the existing requested static window. That one continuous
window verifies relaxation; no second qualification window is added. Target
physical damping remains unchanged. Static/motion resets, hidden reloads,
unobserved controls and discarded failure prefixes remain forbidden.

`assisted-seam-loading-v1` is an optional residual-free advice helper. Its explicit
`reset_until_step` is the last permitted assistance interval; `READY_FOR_STATIC`
is not owner acceptance. The Agent still maps controls and actual observations
and may author another justified controller. No clothing type, body, material
preset or target driver is supplied by this mechanism.

`coordinated-seam-loading-v2` is the load-before-final-release alternative. It
requires all parameters explicitly: safe assembly motion bounds and load cadence
are separate from final quiet tolerances; native values are never defaulted.
Restore load while assistance remains available, settle under target load, then
withdraw based on the observed response. Rebound can trigger a bounded number of
re-assistance trials only before the original allowance expires. Neither the
step budget nor failure history is reset. An assisted interval can never be its
`READY_FOR_STATIC` endpoint. Missing safety evidence and measured violations are
distinct; prolonged unquietness alone is pending until the declared bound.
Exhaustion reports open seams, missing target load or closed-but-unquiet state.
This method requires plan v2 to benefit from early release. The Agent must revise
its adapter if the frozen adapter still implements a different policy; changing
only target parameters or claiming helper availability is not adoption.

Candidate readiness must not terminate a still-legal owner initialization
command. Minimum stage counts or other independent conditions can require more
intervals. The coordinated helper therefore keeps the same controller, full
target load and no velocity resets after its first ready endpoint. It rechecks
each newly completed endpoint and revokes readiness on renewed motion/open seams;
verified violations and unavailable required evidence retain their categories.
The original step bound still applies, including when waiting for the owner.
Only the owner changes stage. No extra qualification window is introduced.

Old immutable authorities retain their old contracts; merely replaying their
records does not impose this new planning requirement or rewrite old verdicts.

## Explicit owner stop

`tools/stop_workspace.py --workspace <workspace> --reason <user-request>` records
an owner-only permanent stop marker. Model concerns/timeouts do not publish it.
Active job/service supervisors terminate their own children and retain receipts;
the model transport stops and keeps usage/unknown tails. New jobs, retries and
automatic postprocessing are not admitted. A request receipt is not proof that
every process already exited. Check terminal receipts; no PID-name matching or
deleting stop markers to resume. Existing completed results stay unchanged.
