# Registered initial asset-recipe API

This is a tool contract, not a scene recipe or an accepted example. The owner
supplies the request, dimensions, roles, discretization, units and requirements.
Do not invent missing physical requirements. Blender and the solver are run by
the owner, not by the proposal agent.

Return exactly `type`, `request_digest`, `recipe`; type is `production_recipe`.
The recipe is a list of operations. Every operation has exactly:

- `operation_id`: unique nonempty alphanumeric/underscore/hyphen string.
- `tool_id` and `tool_version`: one of the supported signatures below.
- `requirement_refs`: nonempty list of owner requirement IDs consumed by this operation.
- `depends_on`: earlier operation IDs; the graph must be acyclic.
- `parameters`: only the fields in that tool's signature.

Every mandatory requirement needs at least one consuming operation. The owner
links each requirement to those actual operations and to its frozen verification
checks. Do not return or change the checks, budgets, asset registry or semantic
requirements. References on an export need not duplicate all upstream references.

## Common object fields

Every producer's parameters contain `object_id`, `task_role`, `representation`,
`mechanical_role`, `motion_mode`, `regions`, plus its shape-specific fields.
Object IDs are unique safe strings. `task_role` must match an owner role and its
count/mode/representation. `mechanical_role` is an explicit nonempty string.
`motion_mode` is `static`, `free_dynamics`, `prescribed`, or `dynamic_constraint`.
Do not substitute prescribed animation for dynamics.

`regions` is a dictionary of safe region IDs to either `{"kind":"all"}` or
`{"kind":"vertex_ids","indices":[...]}`. Define whole-object regions when the
task requires whole-object constraints; do not guess unspecified vertex indices.

## create_cloth_patch 1.0

Representation is `shell` (compatible with the task's `cloth` representation).
Parameters add `shape`, `segments` and either `size` or `radii`:

- `rectangle`: `size` is two positive lengths; `segments` is two positive subdivision counts.
- `disk`/`annulus`: `radii` is `[inner, outer]`, `0 <= inner < outer`;
  disk requires inner zero, annulus requires positive inner. Two subdivision
  counts, angular count at least three.

Rectangle patches are centered at the origin in local XZ, Y=0, before composition.
Lengths are in meters. The tool actually exports the generated mesh; there is no
mesh-input field for this operation.

## create_contact_body 1.2 — generated tetrahedral sphere

Representation must be `tet` (compatible with task representation `deformable`).
Parameters add exactly `shape:"sphere"`, `radius` from 1e-6 through 1e3 meters,
even integer `subdivisions` from 2 through 24,
and `mesh_profile:"spherified-cube-tet4-v1"`. Subdivisions are per cube axis; use
the owner's specified profile/resolution. This generates a solid tet4 mesh from
parameters, not a surface placeholder or an imported asset.

Other registered contact variants exist, but are not needed when the owner
requires a newly generated tetrahedral sphere. In particular, v1.1 uses an
approved input asset with explicit rest scale, and cannot be used when the input
asset registry is empty.

## create_garment 1.0 — generated paper-panel garment

This tool generates geometry without importing ARCSim or another mesh.
Representation is `shell`. In addition to the common object fields, provide
exactly `garment_type`, `dimensions`, `resolution`, and
`mesh_profile:"parametric-sewn-garment-v1"`. No `shape` or `asset_ref` is accepted.

- `skirt`: dimensions are `waist_radius`, `hem_radius`, `length`.
- `tshirt`: dimensions are `body_width`, `body_length`, `body_depth`,
  `sleeve_length`, `sleeve_width`, `neck_width`, `neck_drop`.
- `hoodie`: the T-shirt fields plus `hood_width`, `hood_height`, `hood_depth`.

All lengths are meters, 0.001–5. `resolution` is a target panel edge spacing
in meters, 0.005–0.2, not an exact final vertex count. A separate bounded work
limit may reject extremely fine dimensions. The skirt hem cannot be narrower
than the waist; neck width must fit body width and
`neck_drop < sleeve_width < body_length`. Missing dimensions are authoring gaps,
not permission to copy another scenario's values.

The generated skirt is a flared/cylindrical panel assembly; shirts and hoodies
are box-cut engineering patterns, not anatomically fitted garments. Artifacts
retain flat material panels, explicit seam correspondence, face UV identities,
and intended open boundaries. Export independently rereads geometry and paper
records. Simulation geometry keeps authored double-precision coordinates;
Blender float32 previews are not the dimensional reference. This proves neither
sewing dynamics nor that a target solver consumes UVs as its constitutive rest
metric. Those claims require separate native evidence.

## create_contact_body 1.3 — generated rounded box

Representation is `rigid_surface`. Shape-specific fields are exactly
`shape:"rounded_box"`, `size:[x,y,z]` (positive full dimensions in meters),
`rounding_radius`, `rounding_segments` (integer 2..16), and
`mesh_profile:"rounded-box-surface-v1"`. The radius must be positive and smaller
than every half-size. Geometry is centered at the origin in local XYZ. The
generator emits a closed, outward-oriented triangulated collision mesh, not a
preview bevel. Moving/static mechanics are separate from geometric generation.

## instantiate_garment 1.0 / 1.1

Representation is `shell`; add `asset_ref` naming an owner-approved, licensed
initialized shell mesh and `initialized:true`. V1.0 preserves source geometry,
physical seam connectivity and material coordinates. V1.1 additionally requires
`refinement_levels` (integer 0..3), splitting each triangle into four per level.
It retains original physical vertices as an ID prefix, shares midpoint vertices
only across already shared physical edges, and handles UV seams separately.
It never welds coincident but mechanically separate panels. Export rereading
checks against the declared refined source topology and material coordinates.
This geometric API does not promise that a target solver consumes UVs as its
mechanical rest metric or implements the source simulator's constitutive model.

## Generated contact and sleeve extensions

`create_contact_body 1.4`: `shape:"analytic_union"`, `representation:"rigid_surface"`,
`primitives` (1..32 ellipsoids or capsules), `grid_bounds:[minXYZ,maxXYZ]`,
`grid_spacing` (0.002..0.05 m), `mesh_profile:"analytic-union-tet-surface-v1"`.
An ellipsoid has exactly `kind,center,radii`; a capsule `kind,start,end,radius`.
A maximum of two million grid nodes is permitted. Shared-edge marching tetrahedra
extracts one union boundary, using an explicit 10 micrometre outward iso offset
to avoid exact-zero grid coincidences collapsing during float32 mesh export.
The result must independently pass closed-surface validity; no weakened mesh
check or hidden scanned-person claim is permitted. Sampling bounds may not clip
the body. These are analytic research proxies, not calibrated anatomy.

`create_cloth_patch 1.1` supports `shape:"open_tube"`, representation `shell`.
`create_contact_body 1.5` supports `shape:"closed_tube"`, representation
`rigid_surface` or prescribed `kinematic_surface`. Both require `length,radius`,
`axial_segments` (2..160), `circumferential_segments` (8..160), and
`mesh_profile:"analytic-tube-surface-v1"`. The tube axis is local X, starting
at X=0. The sleeve has two open cuffs; the contact body has triangulated caps.

`create_deforming_motion 1.0` requires `object_id,time,angle,joint_x,blend_width`,
`interpolation:"linear_time_angle"`, `frame:"local_rest_to_world"`. It only
targets a prescribed `kinematic_surface`; one motion owner is allowed. Times
start at zero and strictly increase (2..401 samples); the first angle is zero,
angles are bounded by ±pi/2. A spatially varying elbow rotation generates the
actual fixed-topology NPZ (`time,positions,vertex_ids,faces`). Coordinates are
transformed into world space after deformation. The `.blend` remains an initial
setup, not claimed as an independently simulated animation. The CIPC development
adapter presently requires every integration-grid sample explicitly, and checks
an independently recomputed bend plus a non-rigid material-distance witness.

The v6 CIPC development bridge applies rigid/deforming surface targets through
the hash-bound C++ `CBA_TARGETS.TargetDriver`, bound only to existing full-body
Dirichlet entries. Both target values and actual solved positions are audited.
No prescribed contact object replaces a free volume ball, and no free cloth
vertex is teleported by the target driver. These extensions do not themselves
establish autonomous construction or a successful dynamics result.

## compose_scene 1.0

Parameters have exactly `objects`, a list of `{"object_id":...,"matrix":...}`.
Each matrix is a finite right-handed rigid 4x4 world transform, with bottom row
`[0,0,0,1]`; its 3x3 rotation must be orthonormal to tolerance 1e-10. Translation
is the last column. Scaling belongs to rest-asset generation, not composition.
Each composed object's producer must be a direct or transitive dependency.
Do not duplicate an object within the same composition operation.

## validate_and_export 1.0

Parameters are exactly `object_ids` (every produced object exactly once) and
`profile:"canonical-mesh-v1"`. Exactly one export must be the terminal operation.
It must depend, directly or transitively, on every other operation. It writes
canonical mesh files, then the owner independently rereads and checks the assets.

Implementation authority: `clothbenchagent/scene_production.py::validate_proposal`,
`clothbenchagent/production_blender.py`, `clothbenchagent/tet_sphere.py`. This
public contract describes calling conventions; no acceptance outcome is promised.
