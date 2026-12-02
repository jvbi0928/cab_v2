# Demo Drag Case Audit Report

## Scope

This demo case shows how ClothBenchAgent packages a localized-contact benchmark case into benchmark-level artifacts without changing physical solver logic.

## Available telemetry

- frame
- time
- step time
- status flag
- geometry proxy

## Metric and proxy boundary

The geometry quantity in this example is treated as an **external diagnostic proxy**. It must not be described as a strict contact guarantee or agent-certified physical correctness.

## Human review boundary

Final physical interpretation remains under human review.
