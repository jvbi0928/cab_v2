# ClothBenchAgent Project Overview

This document explains the **entire ClothBenchAgent project as code**, not just as a paper concept.

It is intended for:

- understanding the repository structure,
- understanding how the CLI works,
- understanding what data the framework expects,
- understanding what the builder generates,
- and identifying where to extend the system later.

## 1. What this project is

ClothBenchAgent is a **human-in-the-loop benchmark artifact framework** for cloth simulation research.

It is **not**:

- a cloth simulator,
- a solver wrapper that changes physical logic,
- an autonomous physics-validation system,
- or a generic experiment runner.

It is a framework for turning heterogeneous solver repositories and execution artifacts into:

- task specs,
- telemetry indexes,
- audit reports,
- benchmark-level paper tables,
- figure-source descriptors,
- and human-review packages.

In one sentence:

> ClothBenchAgent structures the part of the benchmarking workflow that sits around solver code: instrumentation, artifact capture, normalization, audit, and paper-facing packaging.

## 2. Core design idea

The framework encodes this pipeline:

`task spec -> instrumentation / execution / artifact-construction -> normalized telemetry -> audit report -> paper tables / figure sources -> human review`

That means the system is organized around **benchmark artifacts**, not around direct numerical simulation.

## 3. Repository layout

Top level:

- `README.md`
  User-facing project summary and quick start.
- `PROJECT_OVERVIEW.md`
  This developer-oriented explanation.
- `setup.py`
  Lightweight setuptools entry point.
- `pyproject.toml`
  Build metadata for packaging.
- `.gitignore`
  Ignore Python caches and local build outputs.
- `clothbenchagent/`
  Actual Python package.
- `examples/`
  Example input workspaces.
- `schemas/`
  Public JSON schemas used by workspaces and exported evidence packages.
- `tools/`
  Reproducible launch, inspection, rendering, archiving, and paper-export tools.
- `tests/`
  Unit, integration, isolation, native-observation, scene-production, and
  experiment-protocol regression tests.
- `native_patches/`
  Narrow, reviewable native-solver patches used by registered integrations.
- `docs/`
  User guides, implementation records, protocol decisions, and reproducibility
  notes.

The repository deliberately does not track `output/`, `experiments/`, or
`.agents/`. These directories contain machine-local executions, rendered
frames, solver trajectories, copied repositories, model transcripts, or local
agent state. Reproducible source, schemas, scene packages, tests, and protocol
documents remain tracked; generated evidence is exported separately when a
release package is prepared.

## 4. Python package layout

Inside `clothbenchagent/`:

- `__init__.py`
  Version marker.
- `__main__.py`
  Allows `python3 -m clothbenchagent ...`.
- `cli.py`
  Command-line entry point and subcommand dispatch.
- `schema_defs.py`
  Internal schema definitions mirrored by the repository-level `schemas/` directory.
- `schema_validation.py`
  Formal schema-aware validation for project and case metadata.
- `contracts/`
  Machine-verifiable task-contract generation, validation, schema loading, and report writing.
- `capability_graph/`
  Solver Capability Graph builder, validator, renderer, adapter-field checker, and report writer.
- `scene_verifier/`
  Probe-gated scene/action verifier, bounded repair policy checker, planted-failure fixture generator, and detection metrics.
- `typed_claim_gate/`
  Evidence-to-claim type system, claim classifier, rule validator, report writer, and synthetic claim benchmark.
- `run_cards/`
  Per solver/case/combo run-card collector, Markdown renderer, static HTML renderer, and artifact-link reporter.
- `dashboard/`
  Artifact-pack dashboard collector, status-matrix writer, claim-risk summarizer, and static offline HTML renderer.
- `evaluation/`
  Framework-level construction evaluation suite, deterministic scoring, ablation runner, baseline prompt protocols, paper-table aggregation, and report rendering.
- `scaffold.py`
  Creates new workspaces and new case skeletons.
- `instrumentation.py`
  Case-level instrumentation planning and telemetry-gap reporting.
- `semantic_audit.py`
  Semantic benchmark-safety and claim-boundary audit.
- `review_status.py`
  Human-review status aggregation and summary generation.
- `quality.py`
  Artifact-pack hygiene checks for publication-facing outputs.
- `figure_index.py`
  Visual-evidence index and figure-manifest generation.
- `agent_run.py`
  Creates constrained task bundles for environment-Agent execution.
- `run_case.py`
  One-command built-in scene workflow for solver repository inspection, scene mapping, Agent execution, and artifact packaging.
- `builder.py`
  Reads a workspace and generates a benchmark artifact package.
- `canonical_scenes/`
  Built-in human-defined scene specs for the three base scenes plus the separate `gpu_contact_scalability` GPU group.
- `asset_library/`
  Semantic asset registry, multi-format candidates, and reference solver bindings used by built-in scene mapping.
- `contracts/scene_package.py` and `canonical_scenes/packages/`
  Extensible scene-package contracts: common checks live in the framework and
  scene-specific semantics travel with each package.
- `scene_construction.py`, `scene_production.py`, and `production_workflow.py`
  Planner-to-Blender asset production, validation, backend manifests, and
  delivery orchestration.
- `native_cipc.py`, `cipc_scene_driver.py`, and `cipc_shell_driver.py`
  C-IPC repository/build discovery, native launch wiring, target generation,
  and shell-scene integration.
- `scene_verifier/observations.py`, `checks.py`, and `session.py`
  Native-observation normalization, staged common/special checks, evidence
  ledgers, and bounded repair sessions.
- `proposal_provider.py`, `provider_service.py`, and `codex_proposal.py`
  Real model/agent proposal boundary, service retry, retained proposal records,
  and deterministic fallback handling.
- `execution_budget.py`, `shared_proposal_budget.py`, `workflow_budget.py`, and
  `resource_envelope.py`
  Shared construction/repair budgets, live context accounting, time limits,
  and memory enforcement.
- `evaluation/`
  Experiment campaigns, baselines, ablations, paper exports, provenance,
  process metrics, and human audit support.
- `skills/scene-mapping/`
  Packaged general scene-mapping skill. It first inspects common repository and
  execution conditions, then loads solver capabilities and scene-package rules
  without baking one repository's assumptions into the generic workflow.
- `adapters/`
  Solver-family parser/checker adapters that recommend non-physical instrumentation actions.
- `templates.py`
  Default project/case content and default text templates.
- `utils.py`
  Shared helpers for JSON/CSV/YAML-like writing, directory creation, and small utility logic.

## 5. Entry points and command flow

The project has two equivalent entry modes:

1. Without installation:

```bash
python3 -m clothbenchagent <subcommand> ...
```

2. After installation:

```bash
clothbenchagent <subcommand> ...
```

Current subcommands:

- `init-workspace`
- `add-case`
- `validate`
- `audit`
- `instrument`
- `review-status`
- `quality-check`
- `figure-index`
- `agent-run`
- `run-case`
- `contract`
- `capability-graph`
- `scene-action-verify`
- `planted-failure-benchmark`
- `typed-claim-gate`
- `run-card`
- `dashboard`
- `evaluation`
- `build`

## Phase 1 Framework Upgrade: Machine-Verifiable Task Contracts

Phase 1 adds a formal task-contract layer to ClothBenchAgent. The goal is to make the Simulation-Agent Interface more than a long Agent prompt: every `run-case` now writes a structured contract before Agent execution, validates it, and passes it into the Agent bundle.

The contract differs from the prompt in scope and enforcement. The prompt explains the workflow in natural language; `contracts/task_contract.yaml` declares the solver, case, canonical scene semantics, experiment variables, asset policy, environment policy, allowed Agent actions, forbidden physical modifications, telemetry contract, claim boundary, paper-use policy, and human-review policy in machine-readable form.

Generated run-case files:

- `contracts/task_contract.yaml`
- `contracts/task_contract.schema.json`
- `contracts/contract_validation_report.json`
- `contracts/contract_validation_report.md`
- `workspace/agent_runs/agent_<case>/task_contract.yaml`
- `workspace/agent_runs/agent_<case>/contract_validation_report.json`
- `workspace/agent_runs/agent_<case>/contract_validation_report.md`

Contract validation checks task completeness and safety boundaries. It rejects unsafe settings such as missing forbidden physical modifications, treating return code zero as physical validity, allowing the Agent to make final scientific decisions, or mapping timeouts to method failure. It does not validate physical correctness.

The Agent prompt now includes a `Machine-Verifiable Task Contract` section. If the free-form prompt conflicts with the contract, the Agent must follow the contract and record the issue in `contract_conflict_report.md`.

CLI commands:

```bash
python3 -m clothbenchagent contract build --run-dir ./cab_runs/example_run
python3 -m clothbenchagent contract validate --run-dir ./cab_runs/example_run
python3 -m clothbenchagent contract report --run-dir ./cab_runs/example_run
```

This supports the paper contribution by making ClothBenchAgent a contract-constrained Simulation-Agent Interface: the reviewer can inspect the run directory and see what the Agent was allowed to inspect, what it was allowed to change, what it was forbidden to change, what evidence it had to produce, and which claims still require human review.

## Phase 2 Framework Upgrade: Solver Capability Graph

Phase 2 adds a Solver Capability Graph layer. Its purpose is to make source-code capability extraction machine-readable and machine-validatable. Instead of only asking the Agent to write Markdown reports and CSV inventories, the Agent must produce `solver_capability_graph.json` before accepting a solver-specific scene adapter.

The graph records repository-backed capability nodes and edges: solver repository, build system, runners, native drivers, scene loaders, config parsers, config fields, mesh loaders, asset formats, object types, motion mechanisms, contact/friction-exposed fields, exporters, output artifacts, telemetry fields, unavailable fields, author-decision fields, and safety boundaries.

Generated Agent-run files:

- `solver_capability_graph.json`
- `solver_capability_graph.graphml`
- `solver_capability_graph.dot`
- `solver_capability_graph.svg`
- `capability_graph_report.md`
- `capability_graph_validation_report.json`
- `capability_graph_validation_report.md`
- `capability_graph_guided_adapter_check.csv`

CLI commands:

```bash
python3 -m clothbenchagent capability-graph build --run-dir ./cab_runs/example_run
python3 -m clothbenchagent capability-graph validate --run-dir ./cab_runs/example_run
python3 -m clothbenchagent capability-graph render --run-dir ./cab_runs/example_run
python3 -m clothbenchagent capability-graph check-adapter --run-dir ./cab_runs/example_run
```

The graph builder prefers Agent-authored graphs. If the Agent graph is missing but source-inspection inventories exist, the framework synthesizes a partial graph and marks `created_by=framework_synthesized_from_inventories`. If neither graph nor inventories exist, it writes an unavailable stub. This is deliberate: missing capability evidence should be visible as a benchmark-construction limitation rather than silently skipped.

The graph validator checks required node/edge structure, evidence, contract coverage, telemetry coverage, forbidden physical-modification boundaries, and adapter-field support. A graph can record that a solver exposes physical parameters, but the graph does not authorize the Agent to change contact formulation, friction law, material model, time integration, collision response, or stopping criteria. Final interpretation still requires human review.

## Phase 3 Framework Upgrade: Probe-Gated Scene/Action Verifier

Phase 3 adds a run-level Scene/Action Verifier. Its purpose is to prevent solver return code 0 from becoming benchmark evidence when the mapped scene or intended action is wrong.

The verifier reads the task contract, Solver Capability Graph, scene adapter, placement reports, probe artifacts, motion traces, execution-limited records, frame inventories, and bounded-repair reports. It writes:

- `scene_verification/scene_action_score.csv`
- `scene_verification/scene_action_summary.csv`
- `scene_verification/scene_action_verification_report.json`
- `scene_verification/scene_action_verification_report.md`
- `scene_verification/bounded_repair_policy_check.csv`

Case-specific rules check scene/action evidence, not physical correctness. For example, creep requires cloth/support/contact/freefall evidence, sharp-edge drag requires wedge orientation plus hold-then-drag motion, multilayer loading requires five layer identities and downward sphere/loading evidence, and the GPU group records native track execution or execution-limited status.

The verifier also checks bounded repair. Allowed operations are non-physical mapping/export changes such as asset selection, coordinate-axis mapping, face-winding correction, scene-adapter transforms, runner argument binding, and logging/export/parser/postprocess changes. Forbidden operations include contact formulation, friction law, material model, time integration scheme, collision response logic, solver tolerance/convergence/stopping fields, and solver stopping criteria.

Contract v1.2 makes this boundary executable through `scene_verifier/repair_guard.py`. Each repair attempt receives a pre-repair SHA-256 inventory covering the union of snapshot, allowed, and protected paths, including extensionless allowed runners. The post-repair guard binds the manifest's declared files and operation-specific path boundary to the real diff, rejects protected physical-field changes, checks contract-declared transform bounds and attempt budget, and independently reruns the deterministic scene/action verifier while excluding Agent-authored scene-integrity verdict CSVs from its evidence. Finalization recomputes the latest repair diff and stops formal-result promotion or packaging unless `formal_execution_gate.json` matches a `PASS_AFTER_REPAIR` decision. This is an auditable promotion gate, not an operating-system write sandbox or automatic rollback mechanism. Historical runs without a pre-repair snapshot remain available under `LEGACY_UNVERIFIABLE`; they are not upgraded into evidence for the stronger mechanism.

Phase 3 also adds a planted-failure benchmark. It creates synthetic run directories with intentionally corrupted mappings, such as static wedge, static sphere, one-layer stack, missing contact window, invalid freefall, forbidden friction-law repair, and timeout misclassified as method failure. This benchmark evaluates whether the verifier detects scene/action integrity failures. It does not evaluate physical correctness.

CLI commands:

```bash
python3 -m clothbenchagent scene-action-verify --run-dir ./cab_runs/example_run
python3 -m clothbenchagent scene-action-verify --run-dir ./cab_runs/example_run --strict
python3 -m clothbenchagent planted-failure-benchmark --output ./phase3_verifier_benchmark
python3 -m clothbenchagent planted-failure-benchmark --output ./phase3_verifier_benchmark --case multilayer_sphere_contact
```

The finalizer runs scene-action verification after capability-graph checks and before the older workspace-level `scene-integrity` report. `scene_integrity.py` remains available as a compatibility and lower-level probe report; `scene_verifier/` is the stronger run-level gate used for paper-facing scene/action validity boundaries.

## Phase 4 Framework Upgrade: Typed Claim Gate

Phase 4 adds an Evidence-to-Claim Type System. The principle is that benchmark artifacts do not automatically justify manuscript claims. For example, execution evidence supports execution-completion wording, not physical correctness; scene/action evidence supports intended-action evidence, not strict non-penetration; proxy evidence supports diagnostic-proxy wording, not geometric guarantees; timeout evidence supports execution-budget or capability-boundary wording, not method failure.

Claim Gate v2 aggregates all solver/case/combo-scoped evidence under explicit `ClaimRule` records. A rule can require all named evidence types, require any member of an alternative set, list contradictory evidence/status combinations, restrict permitted scope, define the missing-evidence decision, and provide safe wording. Decisions use a fixed priority: contradiction → `BLOCK`; missing mandatory evidence → `INSUFFICIENT_EVIDENCE`; warning-only mandatory evidence → `REVIEW`; complete compatible evidence → support or qualify. No LLM judgment is used in this decision path.

The typed claim gate writes:

- `claim_gate/typed_evidence_inventory.csv`
- `claim_gate/typed_claim_inventory.csv`
- `claim_gate/evidence_to_claim_rules.csv`
- `claim_gate/claim_rules_v2.csv`
- `claim_gate/claim_rules_v2.json`
- `claim_gate/typed_claim_gate_report.csv`
- `claim_gate/typed_claim_gate_report.json`
- `claim_gate/typed_claim_gate_report.md`
- `claim_gate/claim_rewrite_suggestions.csv`

It also mirrors paper-facing tables:

- `paper_tables/table_typed_claim_gate.csv`
- `paper_tables/table_evidence_to_claim_mapping.csv`
- `paper_tables/table_claim_rewrite_suggestions.csv`

Typed claim gate commands:

```bash
python3 -m clothbenchagent typed-claim-gate build --run-dir ./cab_runs/example_run
python3 -m clothbenchagent typed-claim-gate validate --run-dir ./cab_runs/example_run
python3 -m clothbenchagent typed-claim-gate report --run-dir ./cab_runs/example_run
python3 -m clothbenchagent typed-claim-gate build --artifact-pack ./artifact_pack
python3 -m clothbenchagent typed-claim-gate benchmark --output ./typed_claim_gate_benchmark
```

The benchmark generates 50 synthetic claim cases and reports classification, rule-status, false-allow, false-block, and block-recall metrics. It evaluates claim-boundary safety, not physical correctness.

Phase 4 also tightens Phase 3 scene/action verification: declared zero-friction values no longer fail solely because they are zero, no-freefall checks require positive support/contact/placement evidence, multilayer rotations require five distinct layer rotations or an explicit author-equivalence boundary, and numeric motion traces are checked for nonzero displacement.

## Phase 5 Framework Upgrade: Run Cards, Dashboard, and Scoped Claim Validation

Phase 5 adds a paper-facing inspection layer on top of the existing execution and audit artifacts. The goal is to make every run easy to inspect visually and structurally without overstating solver or Agent ability.

Typed claim validation is now scoped by solver, case, and combo. `filter_evidence_for_claim()` classifies evidence support as `exact_combo`, `exact_case`, `case_level`, `cross_case_framework_evidence`, or `no_match`. Solver/case-specific claims cannot be supported by unrelated cross-case evidence. Framework claims can use framework-level evidence, but execution, scene/action, proxy, telemetry, and scalability claims require compatible run evidence.

The validation semantics distinguish paper use. A blocked main-text claim is a failure. A blocked claim that is not used in the main text, or is only supplementary/execution evidence with safe rewrite wording, is not a failure. Pending main-text human review is a warning by default and becomes a failure under `CAB_FRAMEWORK_STRICT=1`. Main-text insufficient evidence remains a failure.

Run cards write:

- `run_cards/run_card_<solver>_<case>_<combo>.json`
- `run_cards/run_card_<solver>_<case>_<combo>.md`
- `run_cards/run_card_<solver>_<case>_<combo>.html`
- `run_cards/run_card_links_<solver>_<case>_<combo>.csv`
- `run_cards/run_card_summary.csv`
- `run_cards/run_card_artifact_links.csv`

Each run card contains status summary, evidence chain, paper-use decision, limitations and missing evidence, relative artifact links, and a boundary note that it does not certify physical correctness.

Dashboard build writes:

- `dashboard/index.html`
- `dashboard/dashboard_summary.json`
- `dashboard/solver_case_matrix.csv`
- `dashboard/evidence_coverage_matrix.csv`
- `dashboard/claim_risk_summary.csv`
- `dashboard/paper_use_decision_matrix.csv`
- `dashboard/dashboard_manifest.csv`

The dashboard is static offline HTML with inline CSS and no external scripts, styles, fonts, or fabricated thumbnails. If `public_release/` exists, dashboard files are mirrored to `public_release/dashboard/`; run cards are mirrored to `public_release/run_cards/` by the artifact builder.

CLI commands:

```bash
python3 -m clothbenchagent run-card build --run-dir ./cab_runs/example_run
python3 -m clothbenchagent run-card build --run-dir ./cab_runs/example_run --combo creep_primary --strict
python3 -m clothbenchagent dashboard build --artifact-pack ./artifact_pack
```

The run-case finalizer order is now: audit, review-status, figure-index, typed-claim-gate build/validate/report, run-card build, artifact-pack build, dashboard build, quality-check, and optional run synthesis. This makes the run card and dashboard consume already-gated evidence rather than pre-audit fragments.

## Phase 6 Framework Upgrade: Evaluation Harness

Phase 6 adds a framework-level evaluation harness. Its purpose is to evaluate benchmark-construction quality, not solver physics. The harness consumes run-case directories and artifact packs, then scores contract availability, capability graph support, native-driver evidence, scene/action verification, bounded repair, execution classification, telemetry, typed claim gate status, run-card/dashboard readiness, human review, local path safety, and forbidden physical-modification risk.

The evaluation package writes:

- `construction_task_suite.csv`
- `construction_method_protocols.csv`
- `construction_run_registry.csv`
- `construction_quality_score.csv`
- `construction_error_taxonomy.csv`
- `ablation_results.csv`
- `baselines/ad_hoc_agent_prompt.md`
- `baselines/structured_prompt_agent_prompt.md`
- `baselines/cab_full_prompt_reference.md`
- `paper_tables/table_framework_level_comparison.csv`
- `paper_tables/table_ablation_study.csv`
- `paper_tables/table_construction_error_taxonomy.csv`
- `paper_tables/table_evaluation_task_suite.csv`
- `paper_tables/table_evaluation_protocols.csv`
- `paper_tables/table_claim_and_scene_benchmark_summary.csv`
- `evaluation_summary.json`
- `evaluation_report.md`

Each registry row has an explicit `evidence_basis`: `measured_run`, `synthetic_fixture`, `manual_annotation`, `not_run`, or `unavailable`. This prevents planted failures, typed-claim synthetic fixtures, or unrun baseline protocols from being confused with real solver execution evidence.

Evaluation commands:

```bash
python3 -m clothbenchagent evaluation init-suite --output ./evaluation
python3 -m clothbenchagent evaluation add-run --evaluation-root ./evaluation --method-id cab_full --task-id argus_creep_test --run-dir ./cab_runs/argus_creep_test --evidence-basis measured_run
python3 -m clothbenchagent evaluation score --evaluation-root ./evaluation
python3 -m clothbenchagent evaluation baselines --evaluation-root ./evaluation
python3 -m clothbenchagent evaluation ablate --evaluation-root ./evaluation --eval-run-id <eval_run_id> --output ./evaluation/ablations
python3 -m clothbenchagent evaluation aggregate --evaluation-root ./evaluation
python3 -m clothbenchagent evaluation report --evaluation-root ./evaluation
```

The ablation suite copies run directories into a separate output directory and removes selected artifacts such as contracts, capability graphs, scene/action verifier outputs, typed claim gates, run cards, dashboards, human-review files, or telemetry. It never mutates original run directories.

Ad-hoc and structured Agent baselines are protocol generators by default. The framework writes baseline prompts and records them as `not_run` until real baseline output directories are supplied.

## Phase 7 Framework Upgrade: Evaluation Truth Layer

Phase 7 adds an evaluation-truth layer on top of the Phase 6 construction-evaluation harness. Its purpose is to make the evidence boundary clearer: ClothBenchAgent may compute diagnostic metrics from solver outputs, record reference replay availability, and compare trajectories when a reference trajectory exists, but it still does not certify physical correctness.

The completeness patch hardens this layer in three ways. First, metric extraction excludes `evaluation/`, `evaluation_truth/`, `dashboard/`, `paper_tables/`, and `public_release/` outputs so evaluation CSVs cannot become metric inputs. Second, run-card main-claim counters only count typed claims marked `main_text` or `main_text_candidate`. Third, Phase 7 ablations are explicitly labeled as counterfactual construction scoring unless measured reruns are explicitly supplied.

New package:

- `clothbenchagent/evaluation_truth/fields.py`
  Stable CSV schemas for truth-source inventory, physics metrics, reference replay, trajectory comparison, controlled protocol, ablation, and framework comparison rows.
- `clothbenchagent/evaluation_truth/trajectory_io.py`
  Finds and parses normalized telemetry or trajectory CSV files.
- `clothbenchagent/evaluation_truth/physics_metrics.py`
  Computes required diagnostic metric rows when fields exist and writes explicit `unavailable` rows when fields are absent.
- `clothbenchagent/evaluation_truth/replay_registry.py`
  Loads optional `reference_registry.yaml` files.
- `clothbenchagent/evaluation_truth/reference_replay.py`
  Records reference replay availability and supports explicit execution only when requested.
- `clothbenchagent/evaluation_truth/validate_registry.py`
  Validates optional reference registry structure and writes public-safe JSON/Markdown reports.
- `clothbenchagent/evaluation_truth/compare.py`
  Compares system and reference trajectories when both are parseable.
- `clothbenchagent/evaluation_truth/report.py`
  Writes `evaluation_truth/` artifacts and paper-safe tables.

New or extended commands:

```bash
python3 -m clothbenchagent evaluation-truth build --run-dir ./cab_runs/example_run
python3 -m clothbenchagent evaluation-truth build --artifact-pack ./artifact_pack
python3 -m clothbenchagent evaluation-truth build --artifact-pack ./artifact_pack --execute-reference
python3 -m clothbenchagent evaluation-truth init-reference-registry --output ./cab_runs/example_run/evaluation_truth
python3 -m clothbenchagent evaluation-truth validate-reference-registry --run-dir ./cab_runs/example_run
python3 -m clothbenchagent evaluation protocol --output ./evaluation
python3 -m clothbenchagent evaluation score --run-dir ./cab_runs/example_run
python3 -m clothbenchagent evaluation ablate --artifact-pack ./artifact_pack
python3 -m clothbenchagent evaluation report --run-dir ./cab_runs/example_run
python3 -m clothbenchagent evaluation report --artifact-pack ./artifact_pack
```

The run/artifact evaluation report now writes:

- `evaluation/controlled_protocol.csv`
- `evaluation/construction_task_suite.csv`
- `evaluation/construction_method_protocols.csv`
- `evaluation/construction_run_registry.csv`
- `evaluation/construction_quality_score.csv`
- `evaluation/construction_error_taxonomy.csv`
- `evaluation/ablation_results.csv`
- `evaluation/framework_level_comparison.csv`
- `evaluation/paper_tables/table_framework_level_comparison.csv`
- `evaluation/paper_tables/table_ablation_study.csv`
- `evaluation/paper_tables/table_phase7_factorial_ablation.csv`
- `evaluation/paper_tables/table_construction_error_taxonomy.csv`
- `evaluation/evaluation_summary.json`
- `evaluation/evaluation_report.md`

The evaluation-truth package writes:

- `evaluation_truth/truth_source_inventory.csv`
- `evaluation_truth/reference_replay_manifest.csv`
- `evaluation_truth/physics_metrics.csv`
- `evaluation_truth/trajectory_comparison.csv`
- `evaluation_truth/reference_registry_validation_report.json`
- `evaluation_truth/reference_registry_validation_report.md`

The Phase 7 ablation is a 16-condition counterfactual artifact ablation over four framework factors: task contract, capability graph, scene/action verifier, and typed claim gate. It does not rerun solvers and does not claim statistical significance, speedup, or solver superiority.

Reference replay is optional and disabled by default. Dry-run replay records whether a registered reference trajectory is available and parseable; it does not execute the reference command. If `--execute-reference` is used, command execution status and return code are recorded separately from comparison eligibility.

The dashboard now includes:

- `physics_metric_matrix.csv`
- `reference_replay_matrix.csv`
- `ablation_summary_matrix.csv`
- `framework_comparison_matrix.csv`

The quality checker adds Phase 7 checks such as `EVALUATION_TRUTH_MISSING`, `PHYSICS_METRICS_MISSING`, `REFERENCE_REPLAY_STATUS_MISSING`, `TRAJECTORY_COMPARISON_MISSING`, `EVALUATION_REPORT_MISSING`, `FRAMEWORK_COMPARISON_MISSING`, `ABLATION_STUDY_MISSING`, `EVALUATION_ABLATION_BOUNDARY`, `EVALUATION_LOCAL_PATH_LEAKAGE`, `REFERENCE_REPLAY_UNAVAILABLE`, and `PHYSICS_METRIC_COVERAGE_LOW`.

The finalizer order now runs the Phase 7 steps after artifact-pack build and before dashboard/quality/synthesis:

```text
build artifact pack
evaluation-truth build --run-dir
evaluation report --run-dir
evaluation-truth build --artifact-pack
evaluation report --artifact-pack
dashboard build
quality-check
synthesize-run
```

Public release copies sanitized evaluation and evaluation-truth outputs while omitting path-sensitive internal registry files.

### 5.1 `init-workspace`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/scaffold.py`

What it does:

- creates a new workspace directory,
- writes a default `project.json`,
- creates empty `source_labels.csv`,
- creates empty `raw_data_inventory_private.csv`,
- creates `cases/` and `notes/`,
- writes a small workspace `README.md`.

This is the starting point for adapting ClothBenchAgent to a new project.

### 5.2 `add-case`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/scaffold.py`

What it does:

- creates `cases/<case_slug>/`,
- writes `case.json`,
- writes `audit_report.md`,
- writes `case_summary.md`,
- writes `human_review.md`,
- writes `work_log.json`.

This gives you one structured case record that can later be built into paper artifacts.

### 5.3 `validate`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/schema_validation.py`

What it checks:

- `project.json` exists,
- `source_labels.csv` exists,
- `raw_data_inventory_private.csv` exists,
- at least one case exists under `cases/`,
- each case contains:
  - `case.json`
  - `audit_report.md`
  - `case_summary.md`
  - `human_review.md`
  - `work_log.json`

This is a structure validator by default. With `--schema`, it also validates the workspace metadata against the formal project/case schemas.

It does **not** verify:

- whether the physics interpretation is correct,
- whether the telemetry is complete enough for a real paper claim,
- or whether a case’s wording is safe.

Those are handled through audit artifacts and human review.

### 5.4 `audit`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/semantic_audit.py`

What it checks:

- metric overclaim,
- claim-boundary risk,
- forbidden physical modification ambiguity,
- pending human review,
- local path leakage,
- missing telemetry,
- and agent-autonomy overclaim.

Outputs:

- `QUALITY_CHECK_REPORT.md`
- `paper_tables/table_semantic_audit_findings.csv`

This is a benchmark-safety audit, not a physical-correctness validator.

### 5.5 `instrument`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/instrumentation.py`
- `clothbenchagent/adapters/*.py`

What it does:

- compares required telemetry with declared coverage,
- distinguishes solver-source patch, export hook, parser, post-processing script, and audit generator actions,
- and writes a case-level instrumentation plan.

Outputs:

- `cases/<case>/instrumentation/instrumentation_plan.md`
- `cases/<case>/instrumentation/telemetry_gap_report.csv`
- `cases/<case>/instrumentation/instrumentation_patch_summary.csv`

### 5.6 `review-status`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/review_status.py`

What it does:

- summarizes accepted / accepted with wording revision / rejected / requires final author confirmation,
- and emits human-review closure summaries.
- builds an author-review matrix covering scene mapping, execution status, telemetry status, metric interpretation, paper use level, wording limits, and evidence artifacts.

Outputs:

- `human_review/HUMAN_REVIEW_SUMMARY.md`
- `human_review/author_review_matrix_template.csv`
- `human_review/author_confirmation_template.md`
- `paper_tables/table_human_review_final_status.csv`
- `paper_tables/table_author_review_matrix.csv`

### 5.7 `quality-check`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/quality.py`

What it checks on a built artifact pack:

- path leakage in `public_release/` and `paper_tables/`,
- risky wording about old-data reuse,
- agent-autonomy overclaim,
- all-pending human-review states,
- and missing public-release scaffolding such as schemas, task specs, and telemetry samples.
- Phase 5 run-card presence, run-card paper-use safety, run-card local path leakage,
- dashboard presence, dashboard local path leakage, dashboard status matrices,
- typed-claim evidence-scope mismatch,
- and Phase 5 typed-claim validation semantics.
- evaluation-suite presence, empty registry, missing score tables, evaluation local path leakage,
- baseline overclaim, ablation availability, synthetic-fixture misuse, and evaluation paper-table completeness.

### 5.8 `figure-index`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/figure_index.py`

What it does:

- creates a visual-evidence index,
- creates a figure manifest,
- and generates Mermaid workflow figures.

### 5.9 `build`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/builder.py`

This is the heart of the framework.

It consumes a workspace and generates a **publication-facing artifact package**.

### 5.10 `agent-run`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/agent_run.py`

What it does:

- writes an Agent task spec,
- writes an Agent prompt,
- lists expected execution artifacts,
- and records the execution boundary.

This command prepares an environment-Agent run. It does not itself claim solver execution unless an Agent runtime consumes the generated prompt and returns artifacts.

### 5.11 `run-case`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/run_case.py`
- `clothbenchagent/canonical_scenes/*.yaml`
- `clothbenchagent/asset_library/asset_manifest.yaml`

What it does:

- creates a fresh workspace for a solver repository,
- selects one built-in human-defined scene,
- writes `scene-spec-v0.4` canonical scene files,
- writes semantic asset candidates, the asset selection policy, reference solver bindings, and experiment-plan summaries,
- creates the constrained Agent task bundle,
- optionally invokes Codex or a custom Agent command,
- optionally runs final validation/audit/build/quality-check,
- and records progress in the terminal plus `run_progress.csv`.

This is the preferred entry point for testing a new solver repository through the repository-to-artifact Simulation-Agent Interface.

Asset selection is not keyed only by solver name. The generated Agent task requires repository inspection first: identify supported mesh/scene formats, prefer official same-format project assets when they match the canonical semantic role, then fall back to registered same-format candidates with provenance. If no compatible asset exists, the run records `requires author decision`.

### 5.12 `run-card`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/run_cards/collect.py`
- `clothbenchagent/run_cards/render.py`
- `clothbenchagent/run_cards/report.py`

What it does:

- collects one run directory into solver/case/combo cards,
- reads task-contract, capability-graph, scene/action, execution-limited, telemetry, typed-claim, and human-review status,
- computes conservative paper-use decision,
- writes JSON, Markdown, static HTML, summary CSV, and artifact-link CSV.

This command is an inspection layer. It does not run a solver and does not certify physical correctness.

### 5.13 `dashboard`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/dashboard/collect.py`
- `clothbenchagent/dashboard/render.py`
- `clothbenchagent/dashboard/report.py`

What it does:

- aggregates run cards from an artifact package,
- falls back to synthesized cards from paper tables when run cards are unavailable,
- writes solver/case matrix, evidence-coverage matrix, claim-risk summary, paper-use decision matrix, dashboard manifest, and static offline HTML,
- mirrors files into `public_release/dashboard/` when public release exists.

This command gives a compact artifact explorer for the final package. It exposes status and limitations; it does not convert failed or timed-out runs into physical claims.

### 5.14 `evaluation`

Implemented in:

- `clothbenchagent/cli.py`
- `clothbenchagent/evaluation/protocols.py`
- `clothbenchagent/evaluation/collect.py`
- `clothbenchagent/evaluation/score.py`
- `clothbenchagent/evaluation/ablations.py`
- `clothbenchagent/evaluation/agent_baselines.py`
- `clothbenchagent/evaluation/aggregate.py`
- `clothbenchagent/evaluation/report.py`
- `clothbenchagent/evaluation/render.py`

What it does:

- creates a default construction task suite and method-protocol definitions,
- registers measured, synthetic, manual, not-run, or unavailable evaluation rows,
- collects evidence from run directories and artifact packs,
- scores construction quality deterministically,
- emits an error taxonomy with paper risks and recommended actions,
- creates artifact-removal ablations from copies,
- writes baseline Agent prompts without running external Agents,
- aggregates paper-facing evaluation tables,
- and writes a Markdown evaluation report.

This command is for framework evaluation. It does not rank solvers by physics quality.

## 6. Workspace input model

A ClothBenchAgent workspace is an editable project input.

Expected structure:

```text
workspace/
  project.json
  source_labels.csv
  raw_data_inventory_private.csv
  cases/
    <case_slug>/
      case.json
      audit_report.md
      case_summary.md
      human_review.md
      work_log.json
```

### 6.1 `project.json`

This file describes project-level metadata, including:

- project title,
- paper title,
- workflow name,
- chapter mapping,
- construction-mode comparison,
- global limitations,
- claim-to-evidence mapping,
- failure modes and mitigations.

In practice, this file controls the **global paper-facing logic**.

### 6.2 `source_labels.csv`

This maps private or local data sources to:

- `source_label`
- `artifact_label`
- `artifact_type`
- `purpose`

This is how the framework separates:

- private/internal provenance,
- from paper-safe/public-facing provenance.

### 6.3 `raw_data_inventory_private.csv`

This is the private raw data index.

It may contain local paths for internal use during project development.
The builder later converts this into public-facing label-based summaries.

### 6.4 `case.json`

This is the case’s structured metadata record.

Typical contents:

- case identity,
- task type,
- mode,
- solver name,
- scene description,
- input labels,
- required outputs,
- allowed agent actions,
- forbidden physical modifications,
- required telemetry,
- required benchmark artifacts,
- success criteria,
- human review checkpoints,
- completeness,
- telemetry coverage,
- instrumentation summary,
- before/after metric audit,
- action trace examples,
- human review outcomes.

This file is the **single most important structured input** at case level.

### 6.5 `audit_report.md`

Narrative audit note for the case.

This is where you describe:

- what the case covers,
- available telemetry,
- proxy boundaries,
- timing boundaries,
- missing evidence,
- and why human review is still needed.

### 6.6 `case_summary.md`

High-level summary of:

- what the agent did,
- what was generated,
- and what the final paper-facing role of the case is.

### 6.7 `human_review.md`

Case-specific manual review draft.

This is where the framework explicitly leaves space for the human author to:

- approve wording,
- approve fairness boundaries,
- approve exclusions,
- and approve final paper claims.

### 6.8 `work_log.json`

Action-oriented case log.

This is not a physics log.

It records:

- agent actions,
- files inspected,
- files created,
- scripts generated,
- commands executed,
- issues detected,
- warnings,
- review items,
- final status.

## 7. Builder output model

The `build` command generates a benchmark artifact package.

The resulting package includes:

- `framework_schema/`
- `task_specs/`
- `agent_work_logs/`
- `raw_data_index/`
- `normalized_telemetry/`
- `audit_reports/`
- `paper_tables/`
- `figures_source/`
- `human_review/`
- `case_summaries/`
- `public_release/`
- `artifact_manifest.csv`

### 7.1 `framework_schema/`

Generated by `build_framework_schema()` in `builder.py`.

Contains generic templates for:

- task spec schema,
- telemetry schema,
- work log schema,
- human review checklist,
- artifact schema.

Purpose:

- make the workflow explicit,
- make the paper framework reproducible,
- define what “complete enough” means structurally.

### 7.2 `task_specs/`

Generated by `build_case_files()` in `builder.py`.

Each case becomes a structured YAML task spec.

These task specs explicitly include:

- allowed agent actions,
- forbidden physical modifications,
- required telemetry,
- required benchmark artifacts,
- success criteria,
- human review checkpoints.

This is where the framework enforces that agents are allowed to modify only:

- logging/export code,
- parsers,
- post-processing,
- audit packaging,

and not:

- contact formulation,
- friction law,
- material model,
- time integration,
- stopping logic,
- collision response logic.

### 7.3 `agent_work_logs/`

Also generated by `build_case_files()`.

These are JSON summaries of what the agent did for each case.

Important boundary:

they describe **artifact work**, not physical proof.

### 7.4 `raw_data_index/`

Generated by `build_indexes()`.

Contains:

- `source_label_inventory.csv`
- `raw_data_inventory.csv`

This layer preserves traceability between:

- internal source data,
- case-level provenance,
- and public-facing labels.

### 7.5 `normalized_telemetry/`

Currently generated as:

- `telemetry_index.csv`

and mirrored in public release as representative sample CSV files when full telemetry is not redistributed.

This is intentionally schema-level and benchmark-facing, not a replacement for full raw solver outputs.

### 7.6 `audit_reports/`

Contains:

- one report per case,
- one `overall_agentic_workflow_audit.md`.

This is where paper-safe interpretation boundaries are documented.

### 7.7 `paper_tables/`

Generated by `build_paper_tables()`.

This is the main paper-facing output of the system.

Important tables include:

- `table_agent_tasks_paper_safe.csv`
- `table_artifact_completeness_paper_safe.csv`
- `table_telemetry_coverage_paper_safe.csv`
- `table_instrumentation_patch_summary.csv`
- `table_task_completion_criteria.csv`
- `table_before_after_metric_audit.csv`
- `table_human_review_checkpoints.csv`
- `table_human_review_outcomes_author_confirmed.csv`
- `table_agent_action_trace_examples.csv`
- `table_construction_mode_comparison.csv`
- `table_claim_to_evidence_mapping.csv`
- `table_failure_modes_and_mitigations.csv`
- `table_agent_limitations_paper_safe.csv`

These tables are the strongest evidence that the framework produces:

- benchmark-level artifacts,
- instrumentation summaries,
- metric-audit corrections,
- human-review checkpoints,
- and public-facing evidence mappings.

### 7.8 `figures_source/`

Generated by `build_figures()`.

Currently includes:

- `fig_simulation_agent_interface.mmd`
- `fig_artifact_construction_pipeline.mmd`
- `agentic_workflow_figure_script.md`

This is the workflow-figure source layer.

### 7.9 `human_review/`

Contains case-level human review drafts.

These are not decorative files.

They are structurally important, because they encode the paper’s main boundary:

> the framework generates benchmark artifacts, but human authors remain responsible for final physical interpretation.

### 7.10 `public_release/`

Generated by `build_public_release()`.

This is the paper-safe/public-facing version of key outputs.

Its purpose is to strip local/private provenance such as:

- local paths,
- desktop/download locations,
- manuscript filenames,
- machine-specific directory names.

This is critical for GitHub release and paper supplement packaging.

The public release now also includes:

- `framework_schema/`
- `task_specs/`
- representative telemetry samples
- post-processing notes
- `README_reproducibility.md`

### 7.11 `artifact_manifest.csv`

Generated by `build_manifest()`.

This is the package-wide file inventory.

It helps track:

- what files exist,
- what category they belong to,
- whether they are paper-safe.

## 8. How the code is organized logically

The code is intentionally small and compositional.

### 8.1 `templates.py` = policy defaults

This file defines:

- default project metadata,
- default case metadata,
- default limitations,
- default claims,
- default failure-mode descriptions,
- and markdown text templates.

It is the easiest place to modify if you want:

- different default claim language,
- different paper chapter mapping,
- different allowed action boundaries,
- or different default review wording.

### 8.2 `scaffold.py` = editable input creation

This file creates new workspaces and new cases.

If you want to change what a “fresh case” contains, edit here.

### 8.3 `cli.py` = user interface

This file is deliberately thin.

It should remain a small dispatch layer, not a place for benchmark logic.

### 8.4 `builder.py` = system core

This file is the main transformation engine.

It:

- loads workspace metadata,
- converts it into case-level and project-level artifacts,
- writes schemas,
- writes indexes,
- writes paper tables,
- writes public-safe outputs,
- writes figure-source descriptions,
- writes overall audit files.

If ClothBenchAgent grows later, this is the file that will most likely split into multiple modules.

### 8.5 `utils.py` = infrastructure helpers

This file intentionally holds:

- JSON/CSV read-write,
- text writing,
- simple completeness scoring,
- YAML-like dumping,
- path-safe checks,
- directory listing,
- file copying.

It is designed to avoid external dependencies and remain Python 3.7 compatible.

## 9. Recommended code reading order

If you want to understand the project quickly, read in this order:

1. `README.md`
2. `PROJECT_OVERVIEW.md`
3. `clothbenchagent/cli.py`
4. `clothbenchagent/scaffold.py`
5. `clothbenchagent/templates.py`
6. `clothbenchagent/builder.py`
7. `clothbenchagent/utils.py`
8. `examples/minimal_workspace/`

Why this order:

- first understand the conceptual boundary,
- then the CLI,
- then the input scaffold,
- then the default metadata model,
- then the build pipeline,
- and finally the concrete example.

## 10. What is safe to extend

Good extension points:

- add new CLI commands,
- add new paper tables,
- add richer telemetry coverage schemas,
- add new public-release sanitization steps,
- add case-type-specific builders,
- add execution-orchestration helpers,
- add optional adapters for specific solver repositories.

Examples:

- `instrument` command for generating telemetry patch plans,
- `sanitize` command for public release,
- `compare` command for workspace-level audits,
- `adapter` folder for solver-specific parsers.

## 11. What should remain constrained

Do **not** casually expand the framework into:

- a physics engine,
- a solver orchestrator that silently changes physics,
- an automated physical validator,
- or a benchmark paper generator that makes scientific claims without human review.

That would break the main research boundary.

The most important invariant in the codebase is:

> Agent-side modifications are limited to non-physical infrastructure and benchmark-artifact construction.

## 12. Known current limitations

This first version is intentionally minimal.

Current limitations:

- validation is structural, not semantic;
- YAML output is lightweight and hand-rolled;
- no plugin system yet;
- no native solver adapter layer yet;
- no live action trace capture yet;
- no execution scheduler yet;
- no formal schema validator yet.

These are acceptable for the first GitHub-ready version because the core goal is:

- a reusable framework skeleton,
- a consistent workspace format,
- and a working artifact builder.

## 13. What this means for your paper

From a paper perspective, this repository is the **system implementation** of the ClothBenchAgent idea.

The existing `agentic_benchmark_artifacts_v4/` package is a **produced benchmark artifact package**.

The new `ClothBenchAgent/` repository is the **reusable framework** that can generate similar packages for new solver studies and new benchmark projects.

That separation is important:

- `agentic_benchmark_artifacts_v4/` = one concrete research evidence package
- `ClothBenchAgent/` = reusable framework/tooling repository

## 14. Short summary

If you only remember one thing, remember this:

**ClothBenchAgent is a framework for constructing and auditing benchmark artifacts around cloth simulation solvers, not a framework for autonomously validating cloth simulation physics.**
