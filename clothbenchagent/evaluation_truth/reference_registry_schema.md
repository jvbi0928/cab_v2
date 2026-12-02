# Reference Registry Schema

`reference_registry.yaml` registers optional reference trajectories for diagnostic comparison.

Required top-level field:

- `references`: list of reference entries.

Required reference fields:

- `reference_id`
- `solver`
- `case_slug`
- `combo_id`
- `backend`
- `enabled`
- `expected_trajectory`

Optional fields:

- `command`: required only when `enabled: true`.
- `cwd`: command working directory; defaults to the registry root.
- `timeout`: command timeout in seconds.
- `expected_telemetry`
- `notes`

Boundary:

Reference replay is disabled by default. Dry-run mode records availability only. A reference comparison is diagnostic and does not certify physical correctness, strict non-penetration, exact friction validity, or solver superiority.
