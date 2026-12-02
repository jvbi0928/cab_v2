# ClothBenchAgent Assets

This directory contains the small bundled canonical assets used by the built-in scene specs.

The assets are copied into each run directory under `canonical_assets/` before the Agent maps a scene to a solver-specific adapter. The Agent must still inspect the solver repository and supported input formats before selecting an asset.

Bundled canonical assets:

- `canonical/square21.obj`: low-resolution square cloth tier.
- `canonical/square29.obj`: medium-resolution square cloth tier.
- `canonical/square41.obj`: high-resolution base-scene square cloth tier and Track C square41 tier.
- `canonical/square57.obj`: Track C square57 Codim square cloth tier.
- `canonical/square81.obj`: Track C square81 Codim square cloth tier.
- `canonical/clean_wedge.obj`: sharp-edge obstacle candidate.
- `canonical/sphere1K.vtk`: multilayer sphere proxy candidate for solvers with VTK support.
- `canonical/sphere1K_0.3.obj`: OBJ-compatible multilayer sphere proxy candidate.

Bundled solver-reference assets:

- `solver_reference/stiffgipc/Assets/sorted_mesh/square41_sorted.16.obj` and `.part`: stiffGIPC sorted square41 compatibility reference.
- `solver_reference/stiffgipc/Assets/sorted_mesh/square57_sorted.16.obj` and `.part`: stiffGIPC sorted square57 compatibility reference.
- `solver_reference/stiffgipc/Assets/sorted_mesh/square81_sorted.16.obj` and `.part`: stiffGIPC sorted square81 compatibility reference.
- `solver_reference/stiffgipc/Assets/sorted_mesh/cube_sorted.16.msh` and `.part`: dense-contact Track C reference body.

Solver-reference assets are copied into each run directory under `solver_reference_assets/` when the matching solver is selected. They are reproducibility copies for known solver mappings, not generic canonical assets.

Boundary:

- These are benchmark-construction assets, not proof of physical validity.
- Do not silently substitute geometry outside this registry. Use `CLOTHBENCHAGENT_ASSET_ROOTS` or a solver-native official asset only when the scene mapping report records the provenance and equivalence boundary.
