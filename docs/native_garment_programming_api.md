# Sewn-shell programming capability

This is the same persistent programming workspace, not the old garment runtime.
You author the entire program. No complete target driver is supplied. Read the
actual native loader, material initialization and timestep sources, including
`source/native_overlay` (the headers actually compiled for this port).

The shared native API's per-step committed evidence applies to this port too.
After a settled failed job, use `diagnose(job, diagnostic_prefix=True)` or a
selected `observe(..., diagnostic_prefix=True)` export. Prefix metrics cover
only the recorded initialization/static/motion steps; they do not establish
the required stability window, complete motion or full garment acceptance.

New task contracts also declare input admission and a concise mapping review
in the shared README. Paper/body/pose provenance is checked before launch;
actual paper/rest/seam and material binding is checked before the first step.
These initial checks do not require initialization seams to be already closed,
do not forbid permitted initialization ramps, and do not freeze the accepted
configuration. Freezing follows the passing short run, including its required
initialization, static qualification and initial motion prefix.

The installed build includes a weighted-seam collision policy and native damping.
It is not untouched upstream and is not an observation-only numerical change.
Source/binary identity and this distinction remain in the run authority.

## Asset operations

Use `components()` and `source/components/README.md`. Generate fresh paper and
mesh; body/pose reuse is permitted only as declared. The current template semantic
checker requires the declared `items` and numeric template overrides. This is
template-based drafting, not arbitrary tailoring or guaranteed anatomical lengths.
It does not preselect native material/contact parameters or write your driver.

Compose multiple clothing items at paper level before meshing. Native
`Add_Garment` appends local seam IDs without offsetting a second garment asset.
One composed garment asset must therefore be loaded first. Independent clothing
items must have no new cross-item stitches. Optional rigid paper placement is a
geometric proposal; it never substitutes for native initialization verification.

## Native calls

Use `Client`, `vector` and `asset` as in the common API. `describe()` gives the
actual methods, limits and frozen inputs.

The shared pre-execution `native_api` and live `describe()` expose
`status_response`: exact required and conditional status fields for this port.
In particular, sewn-shell status has `placement_restored` and the tracked loader
`vertices`, but no `inventory_available` or `fixed_vertices` flag. Do not copy a
status assertion from another port. `metrics` is present only after an observed
state; a status query must not silently complete material/paper initialization.

Native methods include:

- `add_garment_3D(asset, translation, scale, rotation_center, rotation_axis, angle)`.
  Reads physical vertices, material UV and explicit weighted seams. Returns the
  observed vertex/element range. Do not load paper with an ordinary shell loader.
- `add_mannequin(asset, translation, scale, rotation_center, rotation_axis, angle)`.
  Prescribes the body's native vertices and returns its observed range.
- `initialize_garment()` restores the placed garment **after** material
  initialization from its paper metric. Initialize contact using placed geometry.
- `k_stitch`: positive seam stiffness up to the reviewed safety ceiling 1000.
  It is not a seam-gap tolerance or a recommended value.
- `set_effective_gravity(Vector3d)`: initialization-only; updates actual
  mass-weighted forces. Setting the `gravity` field after material initialization
  is rejected because that alone would leave old forces in native memory.
- `reset_initialization_velocity()`: explicit initialization-only native actuator
  after an observed step. Pre-reset velocities remain in evidence. It cannot
  modify positions, masses, topology or reset simulation time.
- `begin_phase('static')`, then `begin_phase('motion')`: one-way phase labels.
  They do not accept readiness. Independent checks enforce the actual continuous
  stability window, gravity, seams, intersections and body following. During
  physical phases, material/contact/clock controls are frozen; no velocity resets.
- `load_body_targets(body_asset_key, asset(pose_key), translation)`: each motion
  integration step explicitly consumes one frozen pose. Submit pose paths through
  `native_exec(..., auxiliary_assets=[...])`, distinct from loaded geometry
  `assets=[...]`. All source poses must be used in order with one unchanged offset;
  source frame zero must match the original body transform. No interpolation,
  skipped frames, target pose substitution or native state reload.
  The first argument is the literal loaded body path string (for example the
  key you originally passed to `client.asset`), NOT that asset's proxy/handle.
  The second argument is a `client.asset(pose_key)` value, and the third is a
  `JGSL.Vector3d`. These distinct types are intentional: the body already exists
  in the native scene, whereas the pose is a frozen auxiliary input.

`advance_one_time_step(h)` returns bounded actual metrics (seam maximum/RMS,
cloth speed, body coordinate error, native convergence). It does not export full
geometry into model context. `diagnose` and optional `observe` expose completed
jobs' verified observations for your scripts. Geometric checks are independent,
not inferred from convergence or a plausible picture. A small native API probe
will not pass the original full task's duration/asset checks.

The step return is a status mapping: `steps`, `time`, `phase`, `phase_steps` and
`metrics`. Numeric garment observations are nested under `metrics`, with native
stopping information in `metrics.native_step`; they are not top-level fields.
Before an actual step, `metrics` is absent, not zero. When `describe().geometry_query.available`
is true, `client.geometry(seam_tolerance_m=..., seconds=...)` measures the actual
currently loaded native surface using the registered CGAL worker. It accepts no
candidate coordinates or paths, does not advance or reset the solver, and records
the input identity, step, time and process receipt. `seconds` is an integer from
1 to 120; choose the adjacency tolerance from the declared checking policy.
Unavailable or failed measurement returns `UNAVAILABLE`, never zero intersections.
This is a single-snapshot surface check, not a containment or trajectory proof.
See the frozen
`requirements.checking_policy` for all acceptance thresholds and the additional
static qualification window. Use `mesh.surface_audit` on exported short-step
states when geometry is uncertain; live numeric metrics do not prove that the
initialization is intersection-free.

Each state retains actual C++ entry/completion operands, seam storage, material
reference, commanded targets and control events. Checks distinguish native
stopping metrics from physical truth; no universal residual or energy threshold
is invented. A parameter comparison protocol for this sewn port is not yet
registered; do not use the ordinary-shell probe contract for garment studies.

## Failure and repair

Read source, current process evidence and actual geometry. A failure of bounded
rigid panel placement is not proof that a garment is impossible. Do not loosen
task tolerances or relabel an incomplete sequence as complete. Preserve failed
attempts. The same internal agent repairs assets/programs; the outside operator
must not supply target geometry, hidden schedules or repaired target drivers.
