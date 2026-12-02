# Repository semantic profile v1 implementation

Date: 2026-11-03

## Scope

This change implements work package 1 of the native repository-check plan. It
does not yet generalize `SceneSession.native_observer` dispatch and does not
change solver physics, task thresholds, repair budgets, or existing C-IPC
execution behavior.

The profile separates three questions:

1. Is the profile structurally and semantically valid?
2. Are its cited source files and run/build artifacts still present with the
   exact recorded content?
3. Is it safe to register this exact version immutably?

A profile can therefore be definition-valid while evidence verification is
unavailable. It becomes registration-ready only when it is `confirmed` and all
local source/evidence identities verify.

## Implemented files

- `clothbenchagent/schemas/repository_profile.schema.json`: closed Draft-07
  data schema; unknown fields are rejected.
- `clothbenchagent/contracts/repository_profile.py`: strict load, semantic
  validation, source/artifact verification, source-manifest or Git identity
  verification, and immutable registration/load.
- `clothbenchagent/repository_profiles/cipc_cpu_observer_20260924.json`: first
  evidence-bound C-IPC profile.
- `tests/test_repository_profile.py`: positive, negative, mutation and real
  local-evidence tests.

The contract and schema are included in `checker_code_digest`. The schema and
built-in profile are included in package data and source distributions.

## Contract behavior

The profile records:

- repository/source identity and the exact scope of that identity;
- source anchors by root, relative path, SHA-256, symbol and pinned line;
- build, binary, backend, precision, state owner and completion boundary;
- loaders, object identity, coordinates/units, constraints, material state,
  time, contact, execution and observation interfaces;
- native example construction order and prerequisites;
- native metric meaning, unit, object scope, sampling point, prerequisites,
  reader, allowed checker use and limitations;
- observer configuration, output, authoritative state, completion/readback and
  version/backend compatibility;
- separate capability, adaptation and observation readiness axes; and
- explicit open gaps.

Verified facts require both source anchors and validation artifacts. Unknown or
unsupported interfaces cannot advertise requirement support. Predicate-evidence
metrics must point to a registered predicate/version and a verified reader. In
particular, the current contact-occurrence binding requires a dimensionless
native object-pair contact metric; a force or impulse cannot be relabelled as a
constraint count.

Registration writes an immutable profile and a verification receipt. Loading a
registered profile rechecks the profile digest, repository identity, every
source/artifact hash and receipt mapping. A changed source, artifact, symbol
line, repository version or tracked Git dirty state invalidates the evidence.

## C-IPC evidence boundary

The local source directory used by the validated path has no `.git` metadata.
The profile therefore does not invent a commit or clean-worktree state. Its
primary repository identity is the normalized SHA-256 map of the 110 C++ files
recorded by the isolated observer build. Python drivers are not covered by that
manifest and are pinned separately by file hash and source anchor.

The profile verifies the existing isolated CPU/double JGSL binary, build
manifest/result, raw native JSONL observations and native audit. It preserves
the recorded limits:

- the pair metric is the final Newton IPC constraint count for a completed,
  converged, collision-enabled step;
- it is not force, impulse, penetration, continuous contact or a cross-solver
  quality score;
- no artificial contact value is created at initialization or on an ineligible
  step;
- the observer on/off comparison is bounded to the recorded short CPU case;
- GPU/mixed execution, alternate driver paths, whole-repository identity and
  formal MSC acceptance remain open gaps.

Thus the profile is reusable as a precise capability boundary, not as a claim
that C-IPC generally passes all tasks.

## Validation result

The implementation was checked against the real local C-IPC source and native
evidence. The repository-profile suite includes rejection tests for unknown
fields, unknown schema versions, changed source, incompatible repository
versions, false support claims, unregistered predicates, metric semantic
mislabeling, draft registration and same-version mutation.

After the final metric-binding additions, the complete framework suite passed
with 1770 tests and 96 environment/optional skips. The targeted
repository/native/ablation regression passed with 80 tests.

## Next implementation boundary

The next work package should add a small controlled observer registry and make
`SceneSession` dispatch by registered observer ID/version/profile identity.
That work must consume this profile contract and retain the existing C-IPC
behavior as a regression baseline. This v1 change intentionally does not claim
that dispatch work is already complete.
