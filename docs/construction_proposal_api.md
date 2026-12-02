# Public initial-construction return format

This describes the existing generic admission API, not an accepted candidate.
The same format applies with Skill on and off. Use the frozen task, approved
source evidence and public asset summaries to author your own proposal.

Return exactly these top-level fields: `type` (the string `construction`),
`instance_digest`, `files`, `mapping`, `capabilities`. Copy the current frozen
instance digest from context. Do not return an execution plan, budget, check
definition, success label, or an unapproved file. Genuine missing evidence can
instead be reported as an `investigation`; do not fabricate implementation.

## Files

`files` is an object mapping every ID in `construction_policy.files` to its
complete UTF-8 text content. Values are strings, not paths or nested parsed
JSON. Include every approved file and no extra one. JSON files must parse to
finite JSON; Python files must parse as Python. Respect `max_generated_bytes`.
The owner writes the content into `candidate_directory`; the proposal agent
cannot write files or run a solver. Use existing approved public execution APIs
when appropriate, with correct imports and the owner-specified command args.

## Mapping

`mapping` supplies `instance_digest`, `repository_version`, and `roles`.
Use an explicit source-pinned version identifier consistent with capabilities.
Do not invent a git revision. The owner computes the final `candidate_digest`;
omit it in an initial proposal. `combo_id` is optional; if supplied it must be a
nonempty string, otherwise the owner derives it from the candidate identity.

Each entry in `roles` is keyed by an actual frozen task role and has:

- `object_ids`: unique IDs actually used by the driver/native observations;
- `capability_id`: the ID of the supporting capability node;
- `field_path`, `data_type`, `unit`, `entrypoint`: explicit, nonempty descriptions
  matching the capability node exactly and grounded in the actual field consumer;
- `mode`: exactly the frozen role's mode, not a substitute mechanical behavior;
- `representation`: supported by both the frozen role and native capability;
- `verified_features`: only descriptions evidenced and declared by the node;
- `verified_operations`: required public operation IDs from the context's
  `capability_contract`, with the versioned operation declaration described below.

`field_path` identifies the actual configuration field, not a mere matching
English word. `entrypoint` identifies its actual consumer. A dimensionless mode
field has a dimensionless unit; do not give every field a length unit.

## Capabilities and operations

`capabilities` supplies `repository_version` (matching mapping) and a
`capabilities` list. Each node has a unique `capability_id`, `status`,
`field_path`, `data_type`, `unit`, `entrypoint`, `modes`, `representations`,
`features`, and `source_refs`. `supported` is an evidence-backed source claim,
not proof that the resulting simulation will pass.

Every source reference has `path`, `sha256`, `symbol`, `line`. Use the original
repository-relative path and SHA256 in the approved source catalog, not the
`/inputs/` delivery path. `line` is a positive one-based integer and the exact
`symbol` text must occur on that actual source line. If anchoring a newly authored
file, its hash must be of the exact proposed UTF-8 content; do not guess it.

When required operations are present, set `capability_contract_version` on both
mapping and capabilities to the context's `capability_contract.version`.
Each relevant node has `operations`, keyed by registered operation ID, with
exactly `field_path`, `modes`, `source_refs`, and `argument` for that operation.
Its field equals the node field; operation modes are supported node modes and
include the frozen role mode. `argument` explains source-to-native behavior.
The matching role declares that ID in `verified_operations`. A descriptive
feature label alone does not implement an operation.

The actual admission implementation remains readable in the approved catalog:
`capability_graph/adapter_check.py` (`validate_mapping_bindings`) and
`capability_graph/operations.py` (`validate_operations`). Read those when the
format above leaves a specific question, rather than scanning unrelated owner
registration internals. Whole dependencies are not automatically read grants.

No completed driver/config/mapping example or desired check outcome is included
here. Runtime inventory, constraints, state and motion still require native checks.
