# cab_v2 — ClothBenchAgent

## Current code snapshot — 2026-12-02

This repository preserves the current implementation before the next research
and architecture review. Start with the
[cab_v2 snapshot guide](docs/reviews/cba_v2_snapshot_20261202.md) for current entry
points, tested scope, external dependencies and unresolved limitations.

The latest initialization-coordination changes passed 466 related regression
tests, with 7 opt-in tests skipped. Small upstream C-IPC adapter probes ran, but
the new garment adapter is still a draft: a complete short-sleeve rerun and formal
adapter acceptance have **not** been completed. This is a development baseline,
not a claim of solver-independent correctness or a finished paper evaluation.

Experiment outputs, machine-local configurations, installed third-party datasets,
credentials and caches are not included. Paper-input support, broader
heterogeneous-repository generalization, and stronger checking relative to prior
work are topics for the next design review, **not implemented claims**.

## Historical implementation review snapshot — 2026-11-10

The following review and the older usage sections document earlier iterations;
consult the current snapshot guide above before treating them as current status.

See the [current implementation review guide](docs/reviews/implementation_snapshot_20261110.md)
for source entry points, validation scope, installation dependencies, and known gaps.
In particular, B01 reproduced an unexplained native motion arrest despite passing
the existing pipeline checks. The passive dynamics screen is not yet integrated
into the main acceptance/repair loop. This snapshot is for code review, not a
claim that all requested functionality or physical validation is complete.

The follow-up [autonomous repository workflow implementation plan](docs/development/autonomous_repository_workflow_20261110.md)
tracks the changes against the original requirements. The new
`tools/run_repository_investigation.py` entry point is **source investigation only**,
not autonomous native-driver execution or scene acceptance. Existing natural-language
runs now explicitly report their preintegrated-capability provenance.

ClothBenchAgent is a reusable **human-in-the-loop agentic benchmark construction framework** for cloth simulation projects.

It is designed for the workflow **around** physics solvers, not inside them:

- repository inspection,
- scene-entry discovery,
- non-physical telemetry instrumentation,
- export standardization,
- parser generation,
- post-processing,
- metric audit,
- paper-table construction,
- public-release sanitization,
- and human review packaging.

It treats the agent as an execution-and-artifact coordinator under human review, not as a source of independent physical validation, and it does **not** require changing contact models, material laws, time integration schemes, or solver stopping criteria.

## What this framework is

ClothBenchAgent formalizes this chain:

`task spec -> instrumentation / execution / artifact-construction -> normalized telemetry -> audit report -> paper table / figure source -> human review`

Its output is a **benchmark-level artifact package**, not a solver and not a physics engine.

## What this framework is not

- It is not a cloth simulator.
- It is not a replacement for human physical interpretation.
- It is not an autonomous scientific discovery system.
- It should not be used to over-claim external proxies as strict physical guarantees.

## Framework essence

The core idea is simple:

> An LLM-based coding/research agent is most useful here not as a physics oracle, but as a structured artifact-construction agent that turns heterogeneous solver repositories and execution artifacts into traceable, auditable, publication-ready benchmark materials under human review.

That means the framework evaluates:

- task-spec completeness,
- telemetry coverage,
- instrumentation coverage,
- artifact completeness,
- audit traceability,
- and human review checkpoints.

It does **not** evaluate whether the agent independently proves physical truth.

## Repository structure

- `clothbenchagent/`
  Python package and CLI.
- `examples/`
  Minimal example workspace that you can build immediately.
- `setup.py` / `pyproject.toml`
  Lightweight packaging metadata.
- `PROJECT_OVERVIEW.md`
  Developer-facing codebase guide.

## Installation

Editable install:

```bash
pip install -e .
```

Or use the CLI without installation:

```bash
python3 -m clothbenchagent
```

## Package and CLI

The Python package and CLI command are both named `clothbenchagent`:

```bash
python3 -m clothbenchagent --help
clothbenchagent --help
```

## Commands

For a new solver repository, use the high-level built-in case entry point:

```bash
python3 -m clothbenchagent run-case \
  --solver-repo /path/to/solver_repo \
  --solver-name MySolver \
  --case sharp_edge_drag \
  --mode execute \
  --agent-backend codex \
  --run-root ./cab_runs \
  --frames 300 \
  --execute-agent \
  --auto-finalize
```

Built-in cases currently supported by `run-case`:

- `creep_test`
- `sharp_edge_drag`
- `multilayer_sphere_contact`
- `gpu_contact_scalability`

`gpu_contact_scalability` is currently the A3 Track C dense-contact GPU group: a cloth-cube pile scene at square41, square57, and square81 tiers with a 140-frame target. It is not bound to stiffGIPC; stiffGIPC is the current solver method we use to map and run this group. Other GPU-capable solvers can map the same Track C case through solver-specific scene adapters.

The built-in scene registry currently uses `scene-spec-v0.5` and `asset-library-v0.3`.
Each run writes `canonical_scene_spec.yaml`, `contracts/task_contract.yaml`, `contracts/contract_validation_report.json`, `contracts/contract_validation_report.md`, `asset_manifest.yaml`, `canonical_asset_inventory.csv`, `asset_format_candidates.csv`, `asset_selection_policy.md`, `asset_binding_summary.csv`, `experiment_plan_summary.csv`, and `run_progress.csv`.
The terminal also prints progress lines for preparation, workspace creation, scene generation, Agent invocation, and finalize status.
The generated Agent prompt additionally requires combo-level progress output during solver execution and an `agent_progress.csv` file under the Agent run directory. During `--execute-agent`, `run-case` tails `agent_progress.csv` as separate experiment sections. Inside a section, same-line frame-style progress bars are used when the Agent reports `frame=<n> total_frames=<N>` or `saved_obj_files=<n> total_frames=<N>`. Raw Agent stdout/stderr are quiet by default and are saved to `agent_execution_stdout.txt` and `agent_execution_stderr.txt`; pass `--show-agent-output` only when interactive debugging needs the full Agent stream in the terminal.

Timeout, failed, skipped, partial, manual-setup, or failed-repair combinations are treated as execution-limited evidence. Review-assist recommends `not used in main text` for those combinations by default, while still preserving the failure evidence, available frames, missing telemetry, and claim boundary for discussion or limitations. Execution-limited combinations must still write complete schema files such as `execution_limited_summary.csv` and `normalized_telemetry_<case>.csv`; unavailable quantities are recorded as `unavailable` and non-applicable outputs as `not_applicable`.

## Task Contracts

Every `run-case` now generates a machine-verifiable task contract under `contracts/task_contract.yaml`. The contract defines the benchmark case, canonical scene, allowed agent actions, forbidden physical modifications, telemetry requirements, required evidence artifacts, claim boundaries, and human-review policy.

The contract is validated before Agent execution. It does not validate physical correctness; it validates task completeness and safety boundaries.

Contract commands:

```bash
python3 -m clothbenchagent contract build --run-dir ./cab_runs/cipc_multilayer
python3 -m clothbenchagent contract validate --run-dir ./cab_runs/cipc_multilayer
python3 -m clothbenchagent contract report --run-dir ./cab_runs/cipc_multilayer
```

## Solver Capability Graphs

Every Agent run is also expected to produce a Solver Capability Graph before the scene adapter is accepted. The graph records repository evidence for runners, native drivers, scene loaders, config parsers, asset formats, object and motion support, contact/friction-exposed fields, exporters, telemetry outputs, unsupported fields, and human-review boundaries.

The graph is not a decorative diagram and does not validate physical correctness. It is a machine-readable support model that checks whether canonical scene requirements, telemetry requirements, and `baseline_scene_adapter.json` fields are backed by solver-repository evidence or explicitly marked unavailable / requiring author decision.

Capability graph commands:

```bash
python3 -m clothbenchagent capability-graph build --run-dir ./cab_runs/cipc_multilayer
python3 -m clothbenchagent capability-graph validate --run-dir ./cab_runs/cipc_multilayer
python3 -m clothbenchagent capability-graph render --run-dir ./cab_runs/cipc_multilayer
python3 -m clothbenchagent capability-graph check-adapter --run-dir ./cab_runs/cipc_multilayer
```

`build` prefers an Agent-authored `solver_capability_graph.json`. If that is missing, it can synthesize a partial graph from inventory artifacts and marks the result as fallback evidence. If neither graph nor inventories exist, it writes an unavailable stub so the failure is explicit.

## Probe-Gated Scene/Action Verifier

Every finalized execution run can now produce a run-level scene/action gate under `scene_verification/`. This verifier checks whether the intended benchmark scene and action are evidenced before a completed solver run is promoted to benchmark use.

It detects return-code-only false passes such as a cloth missing the inclined plane, a static wedge in sharp-edge drag, a single merged object in a five-layer stack, a static sphere in multilayer loading, missing contact-window evidence, or forbidden physical repair. It does not certify physical correctness, strict non-penetration, exact frictional validity, or solver superiority.

Scene/action commands:

```bash
python3 -m clothbenchagent scene-action-verify --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent scene-action-verify --run-dir ./cab_runs/argus_creep_test --strict
python3 -m clothbenchagent planted-failure-benchmark --output ./phase3_verifier_benchmark
python3 -m clothbenchagent planted-failure-benchmark --output ./phase3_verifier_benchmark --case sharp_edge_drag
```

The planted-failure benchmark creates synthetic wrong-scene fixtures and measures whether the verifier catches them. It evaluates scene/action integrity detection, not physical correctness.

## Typed Claim Gate

The typed claim gate maps evidence artifacts to allowed manuscript claims. It prevents benchmark artifacts from being over-interpreted: execution evidence can support completion status, scene/action evidence can support intended-action evidence, and proxy evidence can support diagnostic-proxy wording, but none of those certify physical correctness.

Claim Gate v2 evaluates a structured `ClaimRule` rather than accepting the first evidence-pair match. Each rule declares `required_all`, `required_any`, `contradictory_evidence`, `permitted_scope`, `missing_evidence_decision`, and `safe_wording`. Its deterministic priority is contradiction → `BLOCK`, missing mandatory evidence → `INSUFFICIENT_EVIDENCE`, warning-only mandatory evidence → `REVIEW`, and complete compatible evidence → support or qualified wording. The legacy pair table remains as a compatibility and explanatory artifact.

Typed claim commands:

```bash
python3 -m clothbenchagent typed-claim-gate build --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent typed-claim-gate validate --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent typed-claim-gate report --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent typed-claim-gate build --artifact-pack ./my_artifact_pack
python3 -m clothbenchagent typed-claim-gate benchmark --output ./typed_claim_gate_benchmark
```

The typed claim benchmark generates 50 synthetic claim cases covering execution completion, physical-correctness overclaims, proxy/non-penetration wording, timeout boundaries, scalability wording, autonomous-agent overclaims, and scene/action-evidence claims.

## Run Cards and Dashboard

Phase 5 adds visual-auditable run cards and an offline artifact dashboard. A run card summarizes one solver/case/combo evidence chain: task contract, capability graph, scene/action verifier, execution status, telemetry status, typed claim gate, human review, paper-use decision, missing evidence, and relative artifact links. The dashboard aggregates run cards across an artifact package into solver/case, evidence-coverage, claim-risk, and paper-use matrices.

Run-card commands:

```bash
python3 -m clothbenchagent run-card build --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent run-card build --run-dir ./cab_runs/argus_creep_test --combo creep_primary --strict
```

Dashboard command:

```bash
python3 -m clothbenchagent dashboard build --artifact-pack ./my_artifact_pack
```

`run-case --auto-finalize` builds run cards before artifact-pack generation and then builds the dashboard after the artifact pack is created. The HTML outputs are static, offline, and do not claim physical correctness.

## Evaluation Harness

Phase 6 adds a framework-level evaluation harness for construction quality. It scores evidence completeness, scene/action safety, typed-claim safety, run-card/dashboard readiness, public-release hygiene, and human-review status. It does not score solver physics quality.

Phase 7 adds an evaluation-truth layer. It records diagnostic physics metrics from available trajectories or normalized telemetry, optional reference-replay status, trajectory-comparison availability, controlled-protocol rows, 16-condition counterfactual ablations, and protocol-only framework comparisons. Missing telemetry or reference data is written as `unavailable`; reference replay is optional and disabled/dry-run by default. This layer is evidence bookkeeping for benchmark construction, not physical correctness certification.

Physics metrics are diagnostic proxies. Dry-run replay records availability only. Factorial ablation is counterfactual construction scoring unless measured reruns are explicitly supplied. Protocol-only baselines must not be reported as measured performance.

Basic evaluation commands:

```bash
python3 -m clothbenchagent evaluation init-suite --output ./evaluation
python3 -m clothbenchagent evaluation add-run --evaluation-root ./evaluation --method-id cab_full --task-id argus_creep_test --run-dir ./cab_runs/argus_creep_test --evidence-basis measured_run
python3 -m clothbenchagent evaluation score --evaluation-root ./evaluation
python3 -m clothbenchagent evaluation baselines --evaluation-root ./evaluation
python3 -m clothbenchagent evaluation ablate --evaluation-root ./evaluation --eval-run-id <eval_run_id> --output ./evaluation/ablations
python3 -m clothbenchagent evaluation aggregate --evaluation-root ./evaluation
python3 -m clothbenchagent evaluation report --evaluation-root ./evaluation
```

Every evaluation row carries an explicit `evidence_basis`: `measured_run`, `synthetic_fixture`, `manual_annotation`, `not_run`, or `unavailable`. Synthetic fixtures and not-run baseline protocols are never treated as real solver execution evidence.

Phase 7 run/artifact commands:

```bash
python3 -m clothbenchagent evaluation-truth build --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent evaluation-truth build --artifact-pack ./my_artifact_pack
python3 -m clothbenchagent evaluation-truth init-reference-registry --output ./cab_runs/argus_creep_test/evaluation_truth
python3 -m clothbenchagent evaluation-truth validate-reference-registry --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent evaluation protocol --output ./evaluation
python3 -m clothbenchagent evaluation score --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent evaluation ablate --artifact-pack ./my_artifact_pack
python3 -m clothbenchagent evaluation report --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent evaluation report --artifact-pack ./my_artifact_pack
```

`run-case --auto-finalize` now builds evaluation-truth and evaluation reports for both the run directory and the final artifact pack before dashboard and quality checks.

Low-level commands remain available from the repository root, without installation:

```bash
python3 -m clothbenchagent init-workspace ./my_workspace --project-name "My Cloth Benchmark"
python3 -m clothbenchagent add-case ./my_workspace creep_test --display "Creep Test" --solver "C-IPC / ADMM" --mode "execution mode"
python3 -m clothbenchagent agent-run ./my_workspace --case creep_test --solver-repo /path/to/solver_repo --canonical-scene /path/to/canonical_scene.yaml --mode execute --agent-backend codex
python3 -m clothbenchagent contract validate --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent capability-graph build --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent scene-action-verify --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent planted-failure-benchmark --output ./phase3_verifier_benchmark
python3 -m clothbenchagent typed-claim-gate build --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent run-card build --run-dir ./cab_runs/argus_creep_test
python3 -m clothbenchagent validate ./my_workspace --schema
python3 -m clothbenchagent instrument ./my_workspace --case creep_test
python3 -m clothbenchagent scene-integrity ./my_workspace
python3 -m clothbenchagent supervise-execution ./my_workspace --case creep_test
python3 -m clothbenchagent review-assist ./my_workspace --author-initials GTS
python3 -m clothbenchagent review-status ./my_workspace
python3 -m clothbenchagent figure-index ./my_workspace
python3 -m clothbenchagent audit ./my_workspace
python3 -m clothbenchagent build ./my_workspace ./my_artifact_pack
python3 -m clothbenchagent quality-check ./my_artifact_pack
python3 -m clothbenchagent dashboard build --artifact-pack ./my_artifact_pack
python3 -m clothbenchagent evaluation init-suite --output ./evaluation
python3 -m clothbenchagent evaluation score --evaluation-root ./evaluation
python3 -m clothbenchagent evaluation-truth build --artifact-pack ./my_artifact_pack
python3 -m clothbenchagent evaluation-truth validate-reference-registry --artifact-pack ./my_artifact_pack
python3 -m clothbenchagent evaluation report --artifact-pack ./my_artifact_pack
python3 -m clothbenchagent package-run --run-dir ./cab_runs/argus_creep_test --output ./packages/argus_creep_full
python3 -m clothbenchagent synthesize-run --run-dir ./cab_runs/argus_creep_test --output ./packages/argus_creep_synthesis
python3 -m clothbenchagent package-method --solver-name Argus --runs ./cab_runs/argus_creep_test ./cab_runs/argus_sharp_edge ./cab_runs/argus_multilayer --output ./packages/argus_method_full
python3 -m clothbenchagent synthesize-method --method-pack ./packages/argus_method_full --run-synthesis-packs ./packages/argus_creep_synthesis ./packages/argus_sharp_synthesis ./packages/argus_multilayer_synthesis --output ./packages/argus_method_synthesis
python3 -m clothbenchagent package-benchmark --method-packs ./packages/argus_method_full ./packages/cipc_method_full --output ./packages/benchmark_full
python3 -m clothbenchagent synthesize-benchmark --benchmark-pack ./packages/benchmark_full --method-synthesis-packs ./packages/argus_method_synthesis ./packages/cipc_method_synthesis --output ./packages/benchmark_synthesis
```

After installation:

```bash
clothbenchagent run-case --solver-repo /path/to/solver_repo --solver-name MySolver --case sharp_edge_drag --mode execute --agent-backend codex --run-root ./cab_runs --frames 300 --execute-agent --auto-finalize
clothbenchagent init-workspace ./my_workspace --project-name "My Cloth Benchmark"
clothbenchagent add-case ./my_workspace creep_test --display "Creep Test" --solver "C-IPC / ADMM" --mode "execution mode"
clothbenchagent agent-run ./my_workspace --case creep_test --solver-repo /path/to/solver_repo --canonical-scene /path/to/canonical_scene.yaml --mode execute --agent-backend codex
clothbenchagent contract validate --run-dir ./cab_runs/argus_creep_test
clothbenchagent capability-graph build --run-dir ./cab_runs/argus_creep_test
clothbenchagent scene-action-verify --run-dir ./cab_runs/argus_creep_test
clothbenchagent planted-failure-benchmark --output ./phase3_verifier_benchmark
clothbenchagent typed-claim-gate build --run-dir ./cab_runs/argus_creep_test
clothbenchagent run-card build --run-dir ./cab_runs/argus_creep_test
clothbenchagent validate ./my_workspace --schema
clothbenchagent instrument ./my_workspace --case creep_test
clothbenchagent scene-integrity ./my_workspace
clothbenchagent supervise-execution ./my_workspace --case creep_test
clothbenchagent review-assist ./my_workspace --author-initials GTS
clothbenchagent review-status ./my_workspace
clothbenchagent figure-index ./my_workspace
clothbenchagent audit ./my_workspace
clothbenchagent build ./my_workspace ./my_artifact_pack
clothbenchagent quality-check ./my_artifact_pack
clothbenchagent dashboard build --artifact-pack ./my_artifact_pack
clothbenchagent evaluation init-suite --output ./evaluation
clothbenchagent evaluation score --evaluation-root ./evaluation
clothbenchagent package-run --run-dir ./cab_runs/argus_creep_test --output ./packages/argus_creep_full
clothbenchagent synthesize-run --run-dir ./cab_runs/argus_creep_test --output ./packages/argus_creep_synthesis
clothbenchagent package-method --solver-name Argus --runs ./cab_runs/argus_creep_test ./cab_runs/argus_sharp_edge ./cab_runs/argus_multilayer --output ./packages/argus_method_full
clothbenchagent synthesize-method --method-pack ./packages/argus_method_full --run-synthesis-packs ./packages/argus_creep_synthesis ./packages/argus_sharp_synthesis ./packages/argus_multilayer_synthesis --output ./packages/argus_method_synthesis
clothbenchagent package-benchmark --method-packs ./packages/argus_method_full ./packages/cipc_method_full --output ./packages/benchmark_full
clothbenchagent synthesize-benchmark --benchmark-pack ./packages/benchmark_full --method-synthesis-packs ./packages/argus_method_synthesis ./packages/cipc_method_synthesis --output ./packages/benchmark_synthesis
```

## Quick test

There is a minimal workspace under:

```text
examples/minimal_workspace/
```

You can test the framework end to end with:

```bash
python3 -m clothbenchagent build examples/minimal_workspace ./demo_artifact_pack
```

Run the regression tests with:

```bash
python3 -m unittest discover
```

## Expected input model

A workspace contains:

- `project.json`
- `source_labels.csv`
- `raw_data_inventory_private.csv`
- `cases/<case_slug>/case.json`
- `cases/<case_slug>/audit_report.md`
- `cases/<case_slug>/case_summary.md`
- `cases/<case_slug>/human_review.md`
- `cases/<case_slug>/work_log.json`

The builder turns those into a publication-facing artifact package with:

- task specs,
- agent work logs,
- raw-data index,
- normalized telemetry,
- audit reports,
- paper tables,
- figure-source descriptors,
- human review outputs,
- public-release safe copies.

## Additional interface modules

ClothBenchAgent now also includes:

- formal schema validation via `schemas/*.schema.json` and `validate --schema`,
- machine-verifiable task contracts via `contract build|validate|report`,
- Solver Capability Graph generation, validation, rendering, and adapter checking via `capability-graph build|validate|render|check-adapter`,
- semantic benchmark-safety audit via `audit`,
- instrumentation planning via `instrument`,
- scene/action checking via `scene-integrity`,
- execution-status supervision and failure-safe telemetry fallback via `supervise-execution`,
- agent-assisted author review recommendations via `review-assist`,
- human-review closure summary via `review-status`,
- author-review matrix generation for scene mapping, execution status, telemetry status, metric interpretation, and paper-use decisions,
- publication-facing package hygiene checks via `quality-check`,
- figure-manifest generation via `figure-index`,
- high-level built-in case preparation via `run-case`,
- constrained environment-Agent task bundle generation via `agent-run`,
- hierarchical full/synthesis packaging via `package-run`, `synthesize-run`, `package-method`, `synthesize-method`, `package-benchmark`, and `synthesize-benchmark`,
- and parser/checker adapters under `clothbenchagent/adapters/`.

## Hierarchical Packaging And Synthesis

ClothBenchAgent separates complete evidence packages from synthesis packages.

- Run level: one solver/case execution, for example Argus + `creep_test`.
- Method level: one solver's base experiments, for example Argus + `creep_test`, `sharp_edge_drag`, and `multilayer_sphere_contact`.
- Benchmark level: all prepared solver/method packages.

Each level has two outputs:

- Full package: complete data, logs, workspace, artifact pack, raw-output indexes, and provenance.
- Synthesis package: summary tables, relationship analysis, claim boundaries, human-review status, quality reports, and source indexes.

Synthesis does not delete or replace the full data. It adds relationship-level summaries and paper-facing indexes. Raw mesh/frame outputs remain in full packages and are referenced by traceable indexes.

The synthesis commands can run deterministically, or call an environment Agent with `--execute-agent`. When Agent execution is enabled, the Agent receives summary tables and indexes by default, not a blind dump of every raw solver output.

Agent execution uses two separate phases. The first phase is the solver-running Agent created by `run-case --execute-agent`; it inspects the repository, maps the canonical scene, runs or records the solver workflow, and writes execution artifacts. The finalizer then runs `scene-integrity` and `supervise-execution` before `review-assist`, so timeout, failed scene-action, missing-telemetry, and manual-setup cases still produce schema-complete failure artifacts. After human-review decisions are filled and finalization is rerun, synthesis may start a new Codex process to summarize already-generated tables and indexes. This second Agent does not rerun the solver and does not receive raw data dumps by default.

For Codex-backed synthesis, ClothBenchAgent creates a temporary writable Codex home outside the output package, copies the local Codex authentication/configuration needed to start the process, and removes that temporary directory after the run. If the synthesis Agent fails, the package is still written with `agent_execution_summary.json`, stdout/stderr logs, and a failing `SYNTHESIS_QUALITY_CHECK_REPORT`; the CLI returns a non-zero exit code so method-level and benchmark-level workflows do not silently continue.

When `run-case --execute-agent --auto-finalize` is used, run-level synthesis is generated automatically at `<run_dir>/run_synthesis_package`. Method-level and benchmark-level packaging/synthesis remain explicit commands because they require multiple completed runs.

Example hierarchy:

```bash
# single experiment
python3 -m clothbenchagent package-run --run-dir /path/to/argus_creep_run --output /path/to/argus_creep_full
python3 -m clothbenchagent synthesize-run --run-dir /path/to/argus_creep_run --output /path/to/argus_creep_synthesis --execute-agent

# one solver/method
python3 -m clothbenchagent package-method \
  --solver-name Argus \
  --runs /path/to/argus_creep_run /path/to/argus_sharp_run /path/to/argus_multilayer_run \
  --output /path/to/argus_method_full

python3 -m clothbenchagent synthesize-method \
  --method-pack /path/to/argus_method_full \
  --run-synthesis-packs /path/to/argus_creep_synthesis /path/to/argus_sharp_synthesis /path/to/argus_multilayer_synthesis \
  --output /path/to/argus_method_synthesis \
  --execute-agent

# whole benchmark
python3 -m clothbenchagent package-benchmark \
  --method-packs /path/to/argus_method_full /path/to/cipc_method_full \
  --output /path/to/benchmark_full

python3 -m clothbenchagent synthesize-benchmark \
  --benchmark-pack /path/to/benchmark_full \
  --method-synthesis-packs /path/to/argus_method_synthesis /path/to/cipc_method_synthesis \
  --output /path/to/benchmark_synthesis \
  --execute-agent
```

## Modes

ClothBenchAgent uses three workflow modes:

- `instrumentation mode`
  Agent-side non-physical logging/export augmentation.
- `execution mode`
  Controlled run orchestration and execution-artifact capture.
- `artifact-construction mode`
  Telemetry normalization, metric audit, paper-table generation, and public-release packaging.

## Agent-run bridge

The existing Codex backend also has a proposal-only adapter for the newer scene-package
construction/repair workflow. See [interface, accounting and experiment boundaries](docs/implementation/codex_scene_proposal_20260929.md).
Adapter tests or a completed model call are not evidence that an autonomous native MSC run passed.

`run-case` is the preferred one-command preparation path for a new solver repository. It creates:

- a fresh workspace,
- a built-in canonical scene spec,
- a canonical shared asset inventory for `square21 / square29 / square41` when available,
- a semantic asset candidate inventory,
- an asset selection policy that prioritizes official same-format project assets,
- a reference asset binding summary for the named solver,
- an experiment plan summary for the selected case,
- a case scaffold,
- a constrained Agent task bundle,
- and a finalize script for audit/build/quality-check after Agent execution.

Example:

```bash
python3 -m clothbenchagent run-case \
  --solver-repo /path/to/solver_repo \
  --solver-name MySolver \
  --case multilayer_sphere_contact \
  --mode execute \
  --agent-backend codex \
  --run-root ./cab_runs \
  --frames 300 \
  --execute-agent \
  --auto-finalize
```

`run-case` does not skip repository inspection, native-driver discovery, source-code capability understanding, scene mapping, preflight, probe execution, provenance, or audit. It packages them behind one entry point.

Each built-in scene has a default frame count. Use `--frames N` to override that default for a specific run; the override is recorded as a human CLI parameter. The Agent may map the effective frame count into a solver-specific config, but it may not change other physical scene parameters without human review.

Built-in defaults:

- `creep_test`: 300 frames.
- `sharp_edge_drag`: 300 frames.
- `multilayer_sphere_contact`: 140 frames.
- `gpu_contact_scalability`: 140-frame default for the active Track C dense-contact square41/square57/square81 sweep unless overridden by a human CLI frame parameter.

The built-in scenes include experiment plans. Creep test uses low/medium/high cloth resolution tiers and primary/boundary time steps. Sharp-edge drag uses low/medium/high square-cloth tiers with the registered wedge obstacle. Multilayer sphere contact uses three five-layer variants: mild, primary, and hard. The active GPU contact scalability group uses only the Track C dense cloth-cube pile regime with square41/square57/square81 tiers. These plans guide Agent mapping; they do not permit the Agent to change physical parameters on its own.

Before writing a solver-specific adapter, the Agent must discover native scene drivers and understand the solver source code paths that load scene fields. Example configs are treated as evidence, not as the full capability boundary. The Agent must distinguish `native_example_field`, `code_supported_field`, `canonical_required_field`, `unavailable`, and `requires author decision` in its field inventories. This prevents both under-mapping a supported field and inventing an unsupported field.

The required adapter strategy is mimic-and-transfer: mimic the closest native runner/config structure, then transfer canonical scene parameters into fields that the native examples or source code support. If the short scene-action probe fails, the Agent may repair only non-physical mapping infrastructure such as asset binding, coordinate mapping, transforms, runner parameter binding, fixed-handle/DBC scene mapping, object binding, logging/export, parser, or post-processing. It may not modify contact formulation, friction law, material model, time integration, collision response logic, or solver stopping criteria. The repair loop is bounded to two attempts; after that the combo is recorded as mapping-limited or `FAIL_AFTER_REPAIR` rather than as a valid main physical result.

Contract v1.2 adds an executable Repair Guard around that loop. Before each repair the guard hashes the union of declared snapshot, globally allowed, and protected paths, including extensionless generated runners. After repair it computes the real file diff, requires `repair_attempt_N.json::changed_files` to match that diff exactly, checks every changed file against both the global allowlist and the declared operation's narrower path boundary, checks protected fields and declared translation/rotation/scale bounds, and enforces the attempt budget. It also reruns the deterministic scene/action verifier without using Agent-authored `scene_integrity_attempt_N.csv` statuses as verifier evidence; the resulting independent report is retained under `repair_guard/attempt_N/`. The finalizer recomputes these checks before promoting or packaging a formal result; a rejected or missing guard report stops finalization, and only a matching `PASS_AFTER_REPAIR` gate permits formal-result promotion. The guard detects and gates repository changes rather than acting as an operating-system write sandbox or rolling changes back. Runs created with older contracts are preserved as `LEGACY_UNVERIFIABLE` when a historical pre-repair snapshot is unavailable rather than being retroactively failed.

Repair Guard can also be invoked directly inside an Agent task:

```bash
python3 -m clothbenchagent.scene_verifier.repair_guard snapshot --run-dir <agent_run_dir> --attempt 1
python3 -m clothbenchagent.scene_verifier.repair_guard verify --run-dir <agent_run_dir> --attempt 1 --manifest <agent_run_dir>/repair_attempt_1.json
python3 -m clothbenchagent.scene_verifier.repair_guard gate --run-dir <agent_run_dir>
```

For every built-in case, the Agent must first establish an accepted baseline scene adapter before running parameter sweeps. The baseline records object roles, support/obstacle orientation, initial normal gap, projected center relation, coverage, contact/friction field binding, and required motion/action mapping. Each case also has a position relation contract: creep requires the cloth to start with a small positive clearance above the inclined plane and then settle onto it, sharp-edge drag follows the successful C-IPC-style setup where cloth settles onto `clean_wedge` during a hold phase before the wedge moves and drags it, and multilayer contact follows the successful C-IPC-style setup with one fixed base, five free layers, and a gravity-loaded sphere above the stack. Later rows in the experiment plan may only change declared variables such as resolution, time step, friction, layer count, loading height, track id, or frame count. Resolution or asset changes must preserve the baseline spatial relations rather than reuse raw mesh coordinates blindly. Contact-action thresholds may be solver-specific and proxy-level; initial separation is allowed for drop/settle/load phases, but missing contact evidence in the expected contact window is a blocking scene failure for the three base scenes. The required evidence files are `baseline_scene_adapter.json`, `baseline_placement_report.csv`, `position_relation_report.csv`, `position_invariant_diff_report.csv`, `controlled_parameter_diff_report.csv`, and, when repair is needed, `placement_repair_report.csv`.

Timeouts use the same execution-limited output strategy as failed probe repairs. They are not treated as missing data, and they are not promoted into successful benchmark results. The Agent writes a status row, placeholder normalized telemetry row(s), logs, provenance, and claim-gate evidence so later analysis can separate valid results from limitation evidence without schema warnings.

The repository includes a small bundled canonical asset set under `clothbenchagent/assets/canonical/`: registered square cloth meshes, `clean_wedge.obj` for sharp-edge drag, and sphere proxy candidates `sphere1K.vtk` / `sphere1K_0.3.obj` for multilayer sphere contact. Each run copies these files into `<run_dir>/canonical_assets/` before Agent mapping. The Agent still has to inspect the solver-supported input formats before selecting one. `CLOTHBENCHAGENT_ASSET_ROOTS` is optional and is only needed for external or replacement assets.

Use `--execute-agent` to invoke the configured Agent runtime immediately after preparing the task bundle. With `--agent-backend codex`, ClothBenchAgent calls `codex exec` non-interactively and records `agent_execution_stdout.txt`, `agent_execution_stderr.txt`, and `agent_execution_summary.json` in the run directory. The terminal shows framework status and `agent_progress.csv` progress by default, not the full Agent stdout/stderr stream. Add `--show-agent-output` when you need raw Agent output in the terminal. Use `--auto-finalize` to run validate/instrument/audit/review/figure-index/build/quality-check after the Agent command exits successfully. The finalizer also creates the run-level `run_synthesis_package`; if the original run used the Codex backend, this run-level synthesis step automatically invokes Codex on summary/index inputs.

If the local Codex CLI is not available or a different Agent runtime is needed, pass `--agent-command`. The command receives the generated prompt on stdin and may use `{prompt_file}`, `{run_dir}`, `{workspace}`, and `{solver_repo}` placeholders.

`agent-run` is the bridge between the framework and an environment Agent such as Codex.

It creates a constrained task bundle under `workspace/agent_runs/<run_label>/`:

- `agent_task_spec.yaml`
- `agent_prompt.md`
- `command_manifest.json`
- `expected_artifacts.csv`
- `run_status.json`

The task bundle requires the Agent to create these source-understanding and probe-gate artifacts before formal execution:

- `reference_driver_discovery_report.md`
- `reference_scene_candidates.csv`
- `selected_reference_driver.md`
- `solver_scene_capability_report.md`
- `solver_config_field_inventory.csv`
- `runner_parameter_inventory.csv`
- `scene_loader_capability_matrix.csv`
- `scene_adapter_design_rationale.md`
- `baseline_scene_adapter.json`
- `baseline_placement_report.csv`
- `position_relation_report.csv`
- `position_invariant_diff_report.csv`
- `controlled_parameter_diff_report.csv`
- `placement_repair_report.csv`
- `probe_execution_log_attempt_0.txt`
- `scene_integrity_attempt_0.csv`
- `scene_repair_summary.csv`
- `execution_limited_summary.csv`

Example:

```bash
python3 -m clothbenchagent agent-run ./my_workspace \
  --case sharp_edge_drag \
  --solver-repo /path/to/solver_repo \
  --canonical-scene /path/to/canonical_scene.yaml \
  --mode execute \
  --agent-backend codex \
  --run-label sharp_edge_drag_codex_demo
```

This command does not pretend that ordinary Python code is a physics-running Agent. It packages the exact instructions, boundaries, and required outputs for the external environment Agent. The Agent then consumes `agent_prompt.md`, reads the solver repository and source-code scene loaders, follows README/build instructions, discovers native scene drivers, builds a mimic-and-transfer adapter, runs probe/preflight/execution when allowed, collects outputs, and returns the benchmark artifacts.

## Human Review Matrix

`run-case` prepares combo-level review rows in `case.json`.
`review-assist` reads Agent execution artifacts and creates:

- `human_review/agent_review_assist/agent_review_recommendation.md`
- `human_review/agent_review_assist/agent_review_recommendation.csv`
- `human_review/agent_review_assist/author_decision_template.csv`
- `human_review/agent_review_assist/evidence_summary.json`
- `human_review/POST_RUN_HUMAN_REVIEW_PROMPT.md`

Fill `author_decision`, `author_notes`, and `author_initials` in `author_decision_template.csv`; `date` is generated automatically and should only be edited if needed. Then rerun `finalize_after_agent.sh`, or run `review-status`, `build`, and `quality-check` manually.

`review-status` turns author decisions and case review metadata into:

- `paper_tables/table_author_review_matrix.csv`
- `paper_tables/table_human_review_final_status.csv`
- `human_review/author_review_matrix_template.csv`
- `human_review/author_confirmation_template.md`

The matrix asks the author to confirm scene mapping, execution status, telemetry availability, metric interpretation, paper-use level, wording limits, and supporting artifacts. It is a manuscript-safety gate, not a physical-correctness score.

## Boundary on code modification

Allowed agent-side modifications:

- logging routines,
- telemetry exporters,
- CSV writers,
- mesh-frame exporters,
- batch scripts,
- parsers,
- post-processing scripts,
- audit scripts.

Forbidden physical modifications:

- contact formulation,
- friction law,
- material model,
- time integration scheme,
- solver stopping criteria,
- collision response logic.

If a workspace cannot verify whether a change touched physical logic, use:

```text
requires author verification
```

not `Yes` or `No`.
