# Professional components in the autonomous workspace

Call `components()` to discover actual availability. A component is an asset
operation, not a complete scene, native driver, fitted garment, or physics pass.
You select and compose calls, inspect the artifacts and author the native mapping.
Missing tools are framework gaps, not evidence that a solver lacks the physics.
`components(component="asset.inspect")` returns one operation with its required,
optional and example-shaped fields. Placeholders are not runnable defaults.
Malformed request objects return the expected and actual fields with a contract
link before spending a job. Discovery also reports dependencies, side effects,
qualitative cost and the shared resource boundary.

Call `component_exec(component="...", request={"output":"work/...","parameters":{...}}, seconds=...)`
with the operation's actual parameters (inline JSON, up to 64 KiB). The existing
`request="work/request.json"` file route remains supported. Both use the same
validators and immutable request identity; no temporary form file is required.
Use `await_job(job)` until terminal. Every request has exactly `output` (a new `work/...` directory)
and `parameters`. Existing output is never overwritten; repairs use a new directory.
Input paths must name actual workspace files. No host paths, code, shell commands
or arbitrary executable names are accepted. Failure and partial output are retained.

## Coordinate and initial geometry tools

These four system-Python components need no garment runtime. They operate on
explicit files, not a scene name or a saved target driver. The artifact descriptor
has exactly the following fields (this is an illustrative metre declaration, not
a default for an unknown file):

```json
{
  "mesh": "work/mesh.obj",
  "profile": "obj-tri-v1",
  "coordinates": {
    "frame_id": "declared_world",
    "length_unit": "m",
    "up_axis": "+y",
    "handedness": "right",
    "origin": "Origin established from the generator or loading source"
  },
  "material_reference": "none",
  "poses": [],
  "panel_mesh": null
}
```

Supported profiles are `obj-tri-v1`, `cipc-unwelded-paper-obj-v1` and
`vtk-legacy-ascii-tet4-v1`. The paper profile requires
`material_reference="embedded_rest_m"`; VTK requires `"none"`. Generic OBJ also
allows `"texture_uv"`, `"embedded_rest_m"`, or `"unknown"` as declarations.
Texture files/material libraries are not imported or interpreted. Connectivity
and embedded UV/rest/seam records are the preservation boundary.

`length_unit` is `m`, `cm`, `mm`, or null; `up_axis` is a signed axis (`+x`,
`-x`, `+y`, `-y`, `+z`, `-z`) or null; handedness is `right`, `left`, or null.
Origin may also be null. Inspection accepts unknown semantics and leaves metric
values unavailable when units are unknown. Alignment and transformation require
all coordinate semantics. Do not infer them from object size or filenames.
They remain caller declarations until independently verified against source/native
readback. A frame label alone is not proof of the physical coordinate convention.

`poses` contains 0..128 explicit `{ "mesh": "work/pose.obj", "time_s": 0.04 }`
records, with distinct paths and nonnegative strictly increasing times. All
declared poses must already share the base's coordinate convention, vertex count,
connectivity and material reference. Raw default body and raw exported motion
must not simply be listed as one sequence when their conventions differ.
`panel_mesh` is null or the matching material-panel-mesh-v1 JSON for a paper
stage; rest, placed positions, faces, seams and metre units are checked.

| Component | Exact parameters | Result and boundary |
| --- | --- | --- |
| `asset.inspect` | `artifact` | Counts, bounds, connectivity, edge scales, seam gap and pose consistency; no native or fit verdict |
| `scene.inspect_initial` | `objects`, `constraints` | Object summaries, comparable-frame AABB bounds and declared constraint extents; not surface clearance |
| `assembly.propose_alignment` | `source`, `target`, `anchor_pairs`, `max_error_m` | Proper rigid transform proposal and all anchor residuals; does not modify files |
| `artifact.apply_transform` | `artifact`, `rotation`, `translation_m`, `target_coordinates` | Fresh mesh, all declared poses, optional updated panel companion, artifact manifest and geometry report |

`asset.measure_features` additionally uses the installed geometry environment.
Parameters are `artifact`, `sections`, `vertex_groups`; supply at most eight of
each, at least one overall. A section has `{id, axis, level_m, tolerance_m}`:
axis is integer 0/1/2 in the artifact's declared frame, level and tolerance are
metres. Tolerance is positive and at most 0.001 m. A vertex group has
`{id, vertex_ids}`, selecting 1..256 distinct indices. IDs are caller labels,
not automatically recognized anatomy. `features.json` provides exact selected
positions, bounds, closed-contour perimeters and bounded samples. Open,
degenerate or absent cuts return `UNAVAILABLE`, not zero circumference.
Multiple contours remain separate; at most eight contours per plane are shown,
with the full count and truncation flag. The vertex average is not an area
centroid. Use these measurements to select explicit alignment correspondences;
they do not establish fit or contact clearance.

`objects` has 1..16 `{object_id, artifact}` entries, with unique IDs.
`constraints` has 0..32 `{object_id, vertex_ids}` groups; each selects 1..4096
distinct actual indices. These are declared selections, not proof that a solver
enforces them. Only objects with matching declared frame, axes, origin and
handedness are compared. An overlapping AABB is neither penetration nor fit;
use `mesh.surface_audit` for actual triangle intersections.

Alignment uses 3..16 distinct one-to-one `[source_vertex, target_vertex]` pairs.
The first three must be non-collinear. They define an oriented basis, and **all**
pairs are checked against the explicit `max_error_m` in (0, 1]. This is not
least-squares fitting or automatic anatomical landmark detection. A residual
review status is useful diagnostic output, not a certified alignment.

Transformation uses a proper orthonormal 3x3 `rotation` and a finite three-vector
`translation_m`. Its formula is
`target = (rotation @ (source * source_unit_in_metres) + translation_m) / target_unit_in_metres`.
Reflection, shear and physical resizing are rejected. Embedded material lengths
are unchanged. A panel companion must remain in metres; its placed coordinates
are updated and old audits are marked historical. Every declared pose receives
the same transform and retains its time. Missing undeclared poses cannot be
inferred by this tool.

The output `artifact.json` uses paths relative to its own directory. Rebase these
to `work/<output>/...` before a subsequent component request. Output directories
must be fresh and cannot contain any input path. Inputs are hash-bound by the
owner; operation reports record their hashes and do not grant scene acceptance.
Each input is limited to 64 MiB, each mesh to 200000 vertices and 400000 stored
cells, and the operation to 256 MiB of explicit inputs. The normal job time,
memory and output limits still apply; these are not unlimited owner-side reads.

The wearable checker traces a transformed **base paper mesh** back through
component receipts (up to 16 operations) to the fresh paper generator. It also
traces a body and **every ordered motion pose together** through up to 16 rigid
transform operations, back to their registered export. Only a common verified
export frame is eligible; body-only transforms, missing/reordered poses,
changed pose times and unrelated transform producers are rejected. The final
body/motion inputs must use metres. Actual native loading coordinates and target
consumption remain independently checked; lineage is not a placement verdict.

## Mesh primitives

`mesh.primitive` parameters: `shape`, `geometry`, `center=[x,y,z]` in metres,
`rotation_degrees=[rx,ry,rz]` (intrinsic XYZ, applied before translation).
Existing generators are reused, not target-scene templates. Shape geometry:

| Shape | Geometry |
| --- | --- |
| rectangle | size=[length_x,length_z], segments=[cells_x,cells_z] |
| disk | radius, segments=[circumferential_cells,radial_cells] |
| annulus | radii=[inner,outer], segments=[circumferential_cells,radial_cells] |
| sphere | radius, segments (circumferential), rings |
| cylinder | radius, height (axial full length), segments (circumferential) |
| rounded_box | size=[x,y,z], rounding_radius, rounding_segments |
| solid_sphere | radius, subdivisions (even 2..24, spherified cube tetrahedra) |

Rectangles/disks/annuli lie in local XZ; cylinder axis is local Y. Check actual
geometry after applying your desired orientation. A cylinder is a closed surface,
not a deformable volume. solid_sphere produces mesh.vtk, others mesh.obj.
Generated coordinates use existing Blender precision; no exact-real claim.
Surface/tet format, degeneracy and resource checks are performed; they do not
replace independent comparison to original task requirements.

## Garments and bodies

- `body.measure`: `lower_body` boolean. Uses the installed default body's
  registered landmarks and section measurements. Output body_measurements.yaml
  and body_profile_receipt.json distinguish measured proxies and estimated fields.
  The receipt also exposes the actual hash-pinned recipe's coordinate mapping
  and centimetre/degree measurement units. This mapping is component-specific,
  not a universal body alignment or a prescription for native loading.
- `garment.pattern`: `style` (tshirt, hooded_shirt, skirt, dress, straight_pants),
  `design_overrides` (explicit object; {} allowed), `body_measurements` (workspace
  YAML path). Calls the existing parametric paper generator. Numeric design
  ratios are not physical lengths. Source, defaults and final design are recorded.
- `garment.compose`: `items=[{id,style,design_overrides},...]` and
  `patterns={id:workspace_pattern_path,...}`. Exactly 2..8 independent garments,
  no implicit new cross-item seams. Output pattern.json and composition.json.
- `garment.mesh`: `pattern` (workspace pattern JSON), `spacing_m` (.0025..01),
  `floor_y_m` (explicit placement offset, not a floor object), optionally
  `placement` (JSON mapping EVERY panel name to a translation in metres).
  Existing mesher retains separate paper vertices, material UV and native stitch
  correspondences. Output stage.obj, panel_mesh.json, receipt.json. No fitted
  mesh is reused; successful triangulation does not prove collision-free placement.
  The component summary records the centimetre-to-metre conversion, Y-up
  convention, explicit Y offset and any per-panel translation input.
- `body.export`: `motion=null,steps=0` for the default body alone, or
  `motion="dance_v1",steps=1..80` for verified poses. Optional `coordinate_frame`
  is `source` (default: unchanged raw files with different body/pose frames), or
  `measurement` (the verified common Y-up metre frame of `body.measure`).
  `body_assets.json` records source/measurement/motion frames, hashes, transforms,
  and the measured frame-zero discrepancy. This relation belongs to the pinned
  human package, not all bodies or solvers. Optional `pose_interval_s` declares
  source pose spacing in (0, 0.1] seconds; it must match the task when checked.
  Measurement-frame export with an explicit pose interval (or no motion) also
  provides `artifact.json`, suitable for whole-sequence rigid transformation.
  No automatic frame rate, anatomical resizing or motion retargeting is applied.
  Pose count is not integration duration. Never describe these assets as newly
  generated anatomy or replace an unsupported requested motion with this one.
- `garment.place`: `panel_mesh`, `stage`, `body` (workspace files),
  `body_transform={translation,scale,rotation_center,rotation_axis,angle_degrees}`,
  `clearance_m` (0.001..0.05), `search_policy` (a schema version declared in
  `source/asset_component_source/garment_placement.py`). The existing bounded
  rigid-paper search checks surfaces and straight seam paths; it may fail.
  It preserves material coordinates, faces and seams. It uses an explicitly
  transformed geometric body proposal, **not fabricated native readback**.
  Final placement still needs actual native input verification.
- `mesh.surface_audit`: `surface` (triangle OBJ), `obstacles` (0..8 triangle OBJ
  files), `seam_reference` (null or a paper stage with the SAME vertex count and
  faces), `seam_tolerance_m` (0..0.05, explicitly recorded). Use actual world
  coordinates; no implicit rotation, welding or repair. Returns exact-predicate
  self/obstacle intersection counts and bounded triangle-pair examples. The
  legacy result field `body_triangle_intersections` means all supplied obstacles.
  This is a reusable geometry tool, not a garment driver. For a completed native
  short-step experiment, `observe(job)` provides readonly states; write a small
  streaming exporter to split the actual component ranges into surface/obstacle
  OBJ files, then audit those files. Keep paper seams in the separate reference.
  A seam-related intersection is still an intersection. Use the frozen task's
  adjacency tolerance; increasing a diagnostic tolerance cannot change acceptance.
  Candidate exports do not certify native provenance. Final independent checks
  always read the owner originals and do not trust this component's report as a pass.

The worker does NOT invoke the old fixed garment binding or orchestrator. It
does not choose the solver, initialization schedule, material or repair plan.
Native garment execution/observation is a separate capability; do not claim it
is connected merely because patterns and meshes can be produced.

Output hashes and operation receipts are retained outside editable work files.
Changing an artifact later changes its identity. Candidate summaries cannot grant
acceptance, and component completion is never counted as an integrated simulation.

## Optional initialization methods

Discovery includes `initialization_methods`. These are candidate-side algorithm
helpers, not asset jobs or complete native drivers. Read
`source/runtime/initialization_methods.py` and the optional-method section of
`source/runtime/README.md` when native execution is installed. You may use them
or author your own controller. Every numerical parameter and observation/control
binding is explicit; historical `policy()` defaults are not automatically used.
