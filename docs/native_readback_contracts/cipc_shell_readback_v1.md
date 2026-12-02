# C-IPC fresh-shell readback data contract v1

This describes evidence exchange, not an adapter implementation. Investigate
the granted Drivers and approved read-only observation headers yourself. The
observation binary contains upstream numerical code plus disclosed read-only
additions. Do not load the pristine or historical modified binary instead.

Declare `execution.protocol="adapter-session-v2"` and
`execution.observations={"native_state":"cipc-shell-readback-v1"}`. Each
initialize/advance response must include
`observations.native_state={"path":"relative/output/file.json","format":"cipc-shell-readback-v1"}`.
Keep geometry/state arrays in this file, never the control response or context.

The JSON file has exactly these fields:

- `schema_version`: `cipc-shell-readback-v1`.
- `driver_time_s`: the real native driver's time, not a separate requested-step accumulator.
- `snapshot`: unmodified JSON-compatible result of the approved runtime storage snapshot binding.
- `trace`: unmodified JSON-compatible integration trace with `process_integrator_calls` and `input_json`.
- `input`: at fresh initialization, complete native shell storage and parameters; after an advance, decode the actual integrator's `trace.input_json`. Do not replace it with post-step storage or requested configuration.

Capture the live state that actually produced this response's mesh. Enable the
read-only observation mechanism before integration. Never reset counters per
step, fabricate availability, substitute a second simulation or infer missing
velocities. The initial process has zero entries/completions; every requested
step must have corresponding actual entry/completion evidence. Investigate the
native argument order, types, lifecycle and scope from the supplied source;
this contract supplies no native call implementation.

Owner validation reads these bytes without importing your code. It compares
actual native arrays/material/constraints/parameters, time and entry/completion
counts against independent references; checks previous completed position AND
velocity against the next consumed input; and binds positions/topology to the
candidate's OBJ. Source/version and finite positive/negative test evidence are
also required. These are still candidate-reader data, not a cryptographically
authenticated channel. Do not submit your own PASS or registry state.

Scope: fresh single triangle shell, uniform material, zero initial velocity,
stationary fixed/free vertices. No volume, garment/seam, animation substitution,
checkpoint qualification or automatic self-contact coverage claim. Unknown
capabilities stay unknown. Exact source and environment identity must accompany
any new adapter version.
