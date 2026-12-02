# Instrumentation Plan

Case: Demo Drag Case
Solver: DemoSolver
Adapter: GenericSolver

## Workflow boundary
- Agent-side modifications must remain non-physical.
- Allowed targets include logging routines, telemetry exporters, CSV writers, mesh-frame exporters, batch scripts, parsers, post-processing scripts, summary constructors, and audit package generators.
- Forbidden physical modifications include contact formulation, friction law, material model, time integration scheme, solver stopping criteria, and collision response logic.

## Missing or weakly covered telemetry
- status_flag
- iterations
- contact proxy count
- keyframe bundle unavailable

## Recommended artifact types
- parser
- post-processing script
- audit generator

## Recommended actions
- parser/post-processing artifact generated: No solver-source patch; parser/post-processing artifact generated. derive or normalize 'status_flag' through non-physical parsing/export logic
- parser/post-processing artifact generated: No solver-source patch; parser/post-processing artifact generated. derive or normalize 'iterations' through non-physical parsing/export logic
- parser/post-processing artifact generated: No solver-source patch; parser/post-processing artifact generated. derive or normalize 'contact proxy count' through non-physical parsing/export logic
- parser/post-processing artifact generated: No solver-source patch; parser/post-processing artifact generated. derive or normalize 'keyframe bundle unavailable' through non-physical parsing/export logic

## Verification note
- This plan does not authorize any physical-logic modification.
- If a proposed action is close to solver-source instrumentation, keep `physical_logic_modified = no` only when the change is clearly benchmark-facing and non-physical; otherwise use `requires author verification`.
