# Examples

This directory contains testable example inputs for the ClothBenchAgent framework.

## minimal_workspace

A small, self-contained workspace you can use to test the framework immediately:

```bash
python3 -m clothbenchagent build examples/minimal_workspace ./demo_artifact_pack
```

The generated output is not a physics benchmark result. It is a **benchmark-level artifact package** showing how the framework organizes:

- task specs,
- telemetry coverage,
- metric audit,
- instrumentation summaries,
- human review checkpoints,
- and public-release safe tables.
