# Public pure-shell C-IPC bridge contract

## Controlled Python runtime (new owner plans)

When `construction_policy.plan.python_runtime` is present, the owner supplies
the interpreter, registered search roots and exact imported source/binary
identities. The driver must be a small delegate: import the declared
`entry_function` from `entry_module`, then call it without arguments inside
`if __name__ == "__main__"`. Optional legacy `import sys` and a single
`sys.path.insert(0, registered_root)` are accepted but no longer necessary.
No other statements, argument overrides or initialization side effects belong
in this delegate. Physical parameters still belong in the model-authored config.

The owner checks this shape during construction; mistakes are returned as
construction feedback, not silently rewritten. A no-network runtime then checks
actual module origins/hashes and required native attributes before executing
the unchanged driver. Input files are read-only, the home directory is not
mounted, and only the execution output and private temporary storage are writable.
Readiness is not scene acceptance; loaded/probe/formal still require native evidence.
Runtime setup is owner work, never counted as a model-generated repair.

The generic runtime is opt-in through the execution plan. Newly prepared CIPC
shell/gallery policies enable this profile by default; retained historical plans
are unchanged. Other repositories require their own explicit runtime registration.

Development profile only. This is an execution API, not a completed candidate.
The model authors the permitted driver/config and capability mapping; the owner
supplies the exact stage commands, dependencies, checks and resource limits.

The driver can delegate to `clothbenchagent.cipc_shell_driver.main`; locate that
module's actual source and the capability-operation contract. Import resolution
must use the provided framework repository root. Do not import JGSL yourself or
fabricate observations. The owner passes `--config`, `--repository`, and
`--build-directory`, and selects loaded/probe/formal via `CBA_STAGE`.

The JSON config has exactly: `schema`, `objects`, `gravity`, `dt`, `mu`, `cloth`,
`ipc_thickness`, `ipc_offset`. Schemas: `cipc-world-shell-regions-v1` (single
region) or `cipc-world-shell-regions-v2` (one or more disjoint regions).
Material and gravity/integration values come from the public material contract;
do not include legacy `sphere_material` or `initial_velocity`. Native shell
initial velocity is zero. There is no volume requirement.

Each object has `object_id`, absolute generated `path`, `sha256`,
`representation:"cloth"`, `mode`, `constraint_box`. Object IDs must match actual
mapping roles. The path/hash must be the permitted produced world-space mesh,
not a reference or a hardcoded asset. There are no further loader transforms.

Supported modes: `static` fixes all nodes; `free_dynamics` fixes none; these take
`constraint_box:null`. `dynamic_constraint` uses a partial fixed selection:
`constraint_box` has `minimum`, `maximum` (3D vectors in [0,1]) and
`coordinate_space:"native_normalized_component_bounds"`. Native C-IPC maps the
normalized bounds to each component's initial world bounding box. Lower and
upper coordinate bounds can coincide to select an edge. Degenerate Y thickness
is allowed for a horizontal initial cloth. Read the actual consumer code and
derive the selection from the public task; effective membership is measured
after native loading. These are fixed position constraints, not prescribed
motion or an extra support object.

For v2, replace the object field `constraint_box` with `constraint_boxes`.
`dynamic_constraint` requires a list of 1–64 boxes with the same normalized
coordinates described above; static/free modes require an empty list. Never
provide both fields. Each box is passed separately to the native DBC API;
the bridge does NOT fix the bounding box spanning all regions. Regions must
select nonempty, disjoint mesh vertex sets (including along collapsed axes).
The preflight rejects empty/overlapping selections; acceptance still requires
measured native membership and stationary tracked points. v2 currently takes
canonical `obj-tri-v1` assets, at most 8 MiB per mesh. The original v1 API remains
available unchanged. Task dimensions and region locations belong in scene
packages/configs, not in the generic bridge.

This first profile does not support changing selections, prescribed velocities,
deforming obstacles, volume bodies or stitched garment initialization. Those
need separate source/observer integration, not renamed mode strings.

Capability declarations must describe the actual consumed config field,
supported mode and representation and include current source hash/symbol/line.
Use the supplied `object_motion_mode@1` operation schema in both mapping and
capability nodes. Do not claim PASS or alter owner checks.

## Static contact profiles and owner horizons

The registered v4 profile (`cipc-world-shell-regions-v4`) extends v2 with
`representation: "rigid_surface"`, `mode: "static"`, `constraint_boxes: []`.
These are fully fixed triangulated contact obstacles, not free elastic bodies.
The v5 profile adds at most `1e-12` normalized selector padding to avoid
one-ULP misses at a component's bounding-box endpoints. It otherwise retains
v4 semantics. Inspect the supplied bridge source for the exact consumers.

The owner may pass `--formal-steps N` (5 through 60, default 30) and
`--output-limit-mib` (256, 512 or 1024, default 256). Loaded always uses zero
steps, probe five steps. These are frozen execution-plan arguments; do not
override or swallow them in a candidate wrapper. The package's time windows
must agree with the owner's step count and prescribed `dt`. This does not
authorize changing physical time, timestep or geometry during repair.

## Geometric fixed regions (v7)

`cipc-world-shell-regions-v7` is a separate fixed/free **cloth-only** profile.
Object fields are `object_id,path,sha256,representation,mode,fixed_selector`.
Whole-object static/free modes require `fixed_selector: null`. Partial fixed
mode is `dynamic_constraint`, with a selector containing:

- `frame`: `center,basis_u,basis_v,size`. World meters, two orthonormal axes,
  two full lengths. For an unrotated horizontal rectangle, u follows +X and
  v follows +Z. The coordinates rotate with the initial material plane.
- `regions`: disjoint `{minimum:[u,v],maximum:[u,v]}` boxes in [0,1]. Equal
  bounds express points or edges; finite intervals express patches.
- `tolerance_m`: positive geometry/export allowance, not a clamp width.

The bridge selects actual fresh-mesh coordinates, then invokes the native
`set_DBC_with_range` / `FEM.Init_Dirichlet` for each selected loader vertex.
The native C++ consumer uses indices `[vIndRange[0],vIndRange[2])` and the
current native positions as targets. No vertex IDs are accepted in the config.
Empty/overlapping selections, incompatible planes, and selecting the entire
object as a partial constraint are errors. v1–v6 contracts stay unchanged.

`boundary.rectangular_fixed@1.0` separately derives expected grid identities
from frozen dimensions, cell counts and UV regions. It checks all native DOFs
(missing and extra), their fixed-position targets, and sampled pin drift from
time zero. It does not reuse the candidate selector output as ground truth.
Initial full geometry, mass/material, finite state and time coverage remain
separate mandatory checks. No wrinkle shape is prescribed.

Moving supports, release, sewing and mixed shell/volume local constraints are
not exposed by this profile; unsupported combinations stop explicitly.

## Nonplanar fixed regions and fixed obstacles (v8)

`cipc-world-shell-regions-v8` retains the v7 object fields. Cloth may use either
the v7 plane selector or `fixed_selector` containing exactly
`coordinate_space: "world_initial_meters"`, `boxes`, and `tolerance_m`.
Each box has closed `minimum` and `maximum` XYZ bounds in meters. Membership
is selected once from actual initial mesh positions; fixed position targets
do not move with the box. Boxes must be disjoint and select nonempty, partial
vertex sets. All three position components are fixed. No vertex IDs are inputs.
Static `rigid_surface` objects are allowed with `fixed_selector: null`.

`boundary.surface_fixed@1.0` derives expected membership from frozen compact
surface parameters and compares complete actual native DOFs, targets and drift.
`geometry.parametric_surface@1.0` checks actual loaded positions and topology.
These references share registered asset generators: they establish template
conformance/loading fidelity, not independent correctness of garment design.
Separate production topology/seam/opening checks and post-run audits remain.

The v3 natural-text contract admits parameterized skirt/T-shirt/hoodie and
fixed rounded boxes, with explicit garment dimensions and nominal paper mesh
spacing. Pitch rotates about +X first, then yaw about +Y. Garment placement
is the hem-center origin, not its bounding-box center. Other shapes retain
their documented center. Explicit `fixed_boxes` use initial-world meters;
rectangular cloth retains local normalized `fixed_regions`.

Garments are generated from engineering paper patterns, assembled before
native loading, and initialized by the native shell's **3D rest geometry**.
This is not dynamic sewing, UV-reference constitutive initialization, fitted
garment design, or dressing a human. Template availability alone does not
certify an autonomous run; each case needs full native loaded/probe/formal
evidence. This entry still excludes moving supports, releases and mixed
garment/volume-body constraints.
