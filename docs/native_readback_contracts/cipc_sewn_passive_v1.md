# Sewn paper/body passive readback v1

This is an observation exchange contract, **not a target driver, initialization
recipe, native convergence certificate or registered execution capability**.
The numerical module must be the exact approved pristine upstream JGSL. The
separate CBAReadOnly module copies native arrays; it has no setters or solve
operation. Its Python Driver fields are explicitly not C++ consumed arguments.

Declare `adapter-session-v3` and one observation stream with format
`cipc-sewn-passive-readback-v1`. Save each response's sidecar as:

```json
{
  "schema_version": "cipc-sewn-passive-readback-v1",
  "before": null,
  "after": {},
  "counter_text": "",
  "components": [
    {"object_id":"<task object id>","vertex_range":[0,0],"triangle_range":[0,0]}
  ]
}
```

This is a shape illustration only, not valid example data. `after` is the
unmodified pure-data result of `CBAReadOnly.snapshot(sim)` after initialization
or return from the requested native interval. `before` is null only at the
initial export; otherwise freshly call the reader immediately before the
native solve, after any explicitly allowed initialization control or pose
loading. Do not copy the previous saved output as if it were a fresh read.
`counter_text` is the complete actual upstream `counter.txt` text, empty before
any solve. No fabricated native counters, residuals or convergence booleans.

Ranges are half-open, global native indices, with complete non-overlapping
ownership of all vertices and triangles. Objects use the semantic roles
`paper_garment` (one composed paper asset) and `prescribed_surface` (body).
The paper input format is `cipc-unwelded-paper-obj-v1`: position/texture indices
must agree; `vt` contains metric paper coordinates, not normalized image UV;
zero-based weighted `stitch i j k ratio` records remain intact. The body and
ordered pose assets use `obj-tri-v1`. Output each object's actual positions and
triangles in input vertex order as `obj-tri-v1`; paper UV/stitches remain in
the separately frozen original asset. A surface export is not a new rest mesh.

The task configuration's native parameter and motion-binding fields are
designed by the internal Agent from source, with explicit units and an exact
input schema. Bulk paper and pose geometry stays in external hashed assets.
Do not hide meshes/driver code in configuration or invent scene-name branches.

## State and phase semantics

Initial response has native time/counters zero and freshly loaded staged paper
positions; zero velocities; the paper reference metric and mass derive from
paper material coordinates. Do not load an old dressed/draped state or solve
inside `initialize`. Official examples that load `drape.obj` are not evidence
of fresh initialization. Investigate native loading, material initialization,
staged-position restoration, mannequin constraints, sewing and pose APIs in
the actual source, including their order and coordinate conventions.

In staged requests `advance` supplies `dt`, `stage`, and a one-based
`stage_step`. The currently covered semantic stages are `initialization`,
`static`, and `motion`, in that order. One request completes exactly one native
interval; global time never resets. Every initialization interval is observable.
The adapter implements source-derived native operations but cannot declare
itself ready. For the final target, the owner decides transitions from actual
readback; diagnostic probes use fixed bounded stage counts only.

- During initialization, bounded uniform gravity scaling from zero to the
  declared physical gravity, positive sewing stiffness changes and an explicit
  velocity reset before a call may be used. Keep actual driver gravity equal
  to declared gravity and report effective body force separately via the native
  array. Each returned velocity must still correspond to that interval's
  position difference. No topology, rest metric, mass, material or position
  overwrite is permitted after the initial response.
- At entry to static, restore full physical gravity. Thereafter no velocity
  reset, gravity scaling, sewing-strength change, reload or restart. Static is
  one continuous window of completed intervals with the preceding endpoint;
  nonquiet intervals reset only continuity, not total settling allowance.
- Motion binds ordered source poses to the complete body vertex range. Keep
  cloth vertices free. Use one predeclared common world/metre coordinate frame
  for body and all poses; do not tune individual poses to match simulated output.
  One requested motion interval consumes exactly the corresponding pose. Pose
  zero may coincide with the initial body: it does not establish motion by
  itself. Short-prefix acceptance must include subsequent actual body movement.

The independent checks compare initial paper/body geometry, weighted seams,
material reference, mass, effective gravity, ordered body targets, complete
native counter history, clock, boundary continuity and velocity updates.
Source-permitted adaptive strain stiffness is distinguished from arbitrary
editing. Missing internal slack triggers, residuals, total energy and native
contact-pair identity remain limitations. Geometric intersection/strain and
task-specific seam/body/stability bounds require the separate owner checker.

Fresh garment pattern/meshing/placement and default-body/pose provenance come
from actual component receipts, not a sidecar success field. Only templates,
body and motions explicitly registered in the task may be reused. Diagnostic
adapter fixtures are not final target assets. Registering this format in a
bundle does not grant it target admission or formal solver certification.
