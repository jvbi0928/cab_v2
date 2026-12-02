"""Versioned, solver-neutral working guidance, not a driver or acceptance policy.

Kept in a Python data module so existing frozen *.py implementation inventories
bind its exact contents as well as the context digest. No task/solver lookup,
execution, permission grant, profile promotion or learned-success claim occurs.
"""
from .contracts.scene_package import digest


def general_engineering_knowledge():
    """Return independent data for each call; callers cannot alter later runs.

    These are externally curated general lessons from user feedback and
    engineering work. Repository facts must still be discovered and verified
    separately. Relevance, investigation order and implementation are agent
    decisions within the actual task and authorized tool boundary.
    """
    value = dict(
        schema_version='general-engineering-knowledge-v1',
        version='1.5.0',
        origin='externally_curated_generalization_of_user_feedback_and_engineering_experience',
        evidence_status='engineering_guidance_not_measured_success_or_native_capability_proof',
        role='guidance_not_task_answer_permission_or_acceptance_policy',
        usage=[
            'Use relevant lessons to choose your own investigation, implementation and experiments; this is not a mandatory fixed pipeline.',
            'The original user requirements, confirmed task contract, independent checks and actual tool permissions remain authoritative. Guidance changes none of them.',
            'Use authorized coding, execution and inspection tools when available. If this stage only permits proposals or source reading, report the missing tool capability; never claim an experiment was performed.',
            'No repository interface, numeric material preset, target driver, asset identity or successful target output is supplied by this knowledge.',
            'Separate general methods, versioned repository facts and current-task working notes. Do not promote one task solution or an unverified model explanation into universal knowledge.',
            'A missing tool, unavailable observation or restricted source scope is not evidence that the native solver lacks the underlying physics.',
            'For first-time integration, distinguish an authorized repository experimentation environment from a verified adapter. If repository_environment is granted, read source/adaptation/README.md, investigate and implement the necessary adapter with ordinary coding tools. Do not wait for a prewritten port or treat your submitted bundle and self-tests as admission. Independent base validation, a public-entry full-flow task and a changed-task reuse test are distinct evidence stages.'
        ],
        lessons=[
            dict(id='intent_and_defaults', when='Interpreting natural language or filling missing information',
                guidance='Separate explicit requirements, derived quantities, disclosed defaults and unresolved ambiguity. Distinguish object dimensions, mesh edge size, subdivisions and vertex counts. Preserve object count, spatial relations, supports, motions and requested duration. A schema limitation is a representation gap, not permission to simplify the requested task.',
                evidence='Keep links from interpreted quantities to the original text or a declared default and conversion. Material ambiguity that changes the experiment must remain visible.',
                avoid='Do not require users to name an implementation component, native asset or solver API. Do not add objects or silently replace a requested garment or motion with a supported approximation.'),
            dict(id='source_to_behavior', when='Investigating a native repository or mapping a requirement',
                guidance='Follow relevant definitions, callers and actual consumers. Establish argument units, coordinate conventions, initialization order, defaults and later overwrites. Native examples are clues about usage, not automatically the right settings for the new task. Distinguish official examples and assets from official numerical code; compare the effective compiled source and drivers against a pinned upstream revision.',
                evidence='Record source identity, binary/build provenance and the question each excerpt answers. Separate numerical modifications from read-only instrumentation. Distinguish source-supported interpretation from behavior confirmed by a minimal runtime test.',
                avoid='A citation, successful import, compilation or a model explanation alone does not prove native behavior. Empty search results do not establish lack of support. Do not attribute a modified build failure to upstream, or infer a parameter cause while changing the solver implementation too.'),
            dict(id='asset_geometry_and_resolution', when='Generating or converting geometric assets',
                guidance='Inspect exported data, not only generator settings: units, bounds, connectivity, indices, degeneracy, orientation and any required rest or reference geometry. Relate mesh spacing to the requested dimensions and curvature; subdivision count and vertex count are different quantities. Preserve material coordinates and object identity through conversions.',
                evidence='Check the actual exported inventory and geometry against the task. Keep full geometry on disk and provide bounded summaries or targeted subsets for reasoning.',
                avoid='Do not infer mesh quality from a smooth render, assume a conversion preserves indexing, or dump complete mesh and sequence arrays into every model context.'),
            dict(id='coordinates_and_constraints', when='Placing objects, selecting supports or attaching motion',
                guidance='Establish world, local, material and normalized coordinate meanings independently. Apply transforms exactly once. Check selected vertex IDs, constrained degrees of freedom, target positions and their changes over time; a point, edge and finite-width patch are different supports.',
                evidence='Compare an independently computed geometric selection with actual native constraints and observed constrained motion. Inspect proportions and placement, not just a nonzero fixed count.',
                avoid='Do not copy an example selection box, assume normalized regions are native coordinates, or widen supports to stabilize an otherwise different experiment.'),
            dict(id='physical_and_numerical_parameters', when='Selecting defaults, mapping materials or diagnosing unexpected stiffness',
                guidance='Distinguish physical material parameters, discretization-dependent quantities, contact distances and numerical convergence settings. Establish dimensions and scaling from the implementation or documented model. Confirm the values consumed after initialization rather than only values assigned in a script.',
                evidence='Record default provenance, unit conversions and effective native readback where available. State when a material is an engineering default rather than calibrated measurement.',
                avoid='Do not treat thickness, contact clearance and collision tolerance as interchangeable, or change gravity, stiffness, damping or convergence tolerance merely to make a picture look plausible.'),
            dict(id='parameter_transfer_and_controls', when='Reusing example settings or interpreting an unexpected trajectory',
                guidance='Compare physical scale, discretization, boundary conditions, loads/motion, contact, constitutive model and numerical settings. Inspect example launch arguments as well as defaults. Explain coupled quantities and distinguish known differences from unknown reference conditions. Source support is a starting point, not validation of suitability.',
                evidence='Bind the chosen reference and migration rationale to the task. When uncertainty matters, propose a discriminating controlled experiment, record intended changes before execution, and compare actual consumed settings and preserved conditions. Keep target and diagnostic variants separate; an improved diagnostic variant cannot silently replace the requested experiment.',
                avoid='Do not demand arbitrary repeated baselines or one form per action. Do not promote self-reported suitability, a clean short run, or a different physical problem into a calibrated result. Report unavailable controls or observations rather than claiming a completed comparison.'),
            dict(id='time_motion_and_completion', when='Driving time-dependent motion or checking simulation coverage',
                guidance='Separate integration steps, physical time, prescribed-motion samples, output cadence and playback frames. Establish interpolation and sequence-end behavior. The end of a prescribed motion does not itself end passive dynamics. Verify the requested physical interval and genuine state advancement.',
                evidence='Use actual integrator counters, time increments and state sequences. For apparent freezing inspect motion, energy, convergence, constraints and output freshness together.',
                avoid='Do not infer completion from the last filename or a video length. Do not equate all static states with failure, or use a fixed step number as a universal anomaly rule.'),
            dict(id='contact_and_initialization', when='Preparing interacting objects or diagnosing immediate failure',
                guidance='Check relative placement, initial overlap or clearance, orientation, thickness conventions and participating collision pairs. Distinguish initialization feasibility from later dynamic contact. Use geometric and native observations together to localize the earliest inconsistency.',
                evidence='Retain measured initial gaps or intersections with their spatial scale and the native contact settings actually in use. Report missing observation separately from an observed violation.',
                avoid='Do not assume enabling a collision flag proves correct contact, or insert an undeclared settling phase, teleportation or hidden offset to make initialization pass.'),
            dict(id='garment_fit_and_seams', when='Working with sewn or assembled wearable geometry',
                guidance='Separate simulation-ready fit from attractiveness. Check panel coordinates, pairing, body clearance, ease and motion envelope. Tighten quiet stalled open seams within declared bounds. Restore load using safe assembly bounds, then verify unassisted response. Bind controls to native semantics; never fabricate residuals.',
                evidence='Track physical seam gaps, strains, actual controls and pre-reset velocities. For weighted constraints inspect endpoint and interior cases, active versus zero-weight endpoints, contact exclusions and logical topology. Prove imports, material/seam mapping, active contact, initialization and motion separately. Old success may depend on a modified solver; record build/source differences before transferring parameters.',
                avoid='Do not impose a universal seam/body tolerance, enlarge every failed design, exempt all seam-related intersections, copy a target driver as knowledge, or assume a no-contact API test validates sewing under collision. Loading advice never replaces independent acceptance.'),
            dict(id='initialization_dissipation_and_release', when='Planning assembly, sewing or staged initialization',
                guidance='Bind supported assistance or justified natural decay to native readback. Retain completed motion before intervention. Restore target load within safe assembly bounds while assistance is available; withdraw based on full-load response within its allowance. Re-assistance is bounded and initialization-only. Final unassisted quietness is not the first-load gate. Keep target physical damping and the existing static window.',
                evidence='Compare actual pre/post speed and kinetic energy at native call boundaries. Closed seams do not prove stability. Compare geometry, rest metrics, source/build and controls before transferring old successes. High speed alone does not establish the cause of intersection.',
                avoid='Zero speed does not remove elastic strain. Do not wait until a maximum allowance after safe early release, broaden final acceptance, erase failures or alter official kernels. Distinguish unloaded, open-stalled and closed-but-unquiet states. Advice is not success evidence.'),
            dict(id='minimal_experiments_and_native_types', when='An API meaning or low-level behavior is uncertain',
                guidance='Choose a small experiment that answers a specific question with independently observable expectations. Exercise a changed dimension or layout when testing a proposed coordinate rule. Keep low-level binding tests isolated; use known type and dimension bounds when reading native data.',
                evidence='Retain the program, inputs, actual outputs and scope of each test. A small test establishes only what it exercised; full contact and dynamic behavior still need relevant validation.',
                avoid='Do not iterate unknown native containers until an assumed exception, call arbitrary native signatures to discover behavior, or label a tiny interface test as full-scene success.'),
            dict(id='fault_localization_and_repair', when='A proposal, process or check fails',
                guidance='Classify evidence before choosing a repair: task interpretation, geometry, interface mapping, environment, execution harness, native process or dynamics. Locate the earliest failed stage and the last completed operation. Prefer a targeted experiment and a justified change; preserve unresolved alternatives.',
                evidence='Keep bounded relevant logs, exit status, call trace and prior attempts. Distinguish malformed program output from a crash in the execution or observation layer. Recheck affected requirements after repair.',
                avoid='Do not repeatedly spend scene-repair calls on an unchanged infrastructure failure, classify every crash as a material problem, reset cumulative costs or conceal failed candidates.'),
            dict(id='checks_and_uncertainty', when='Designing or interpreting verification',
                guidance='Separate input conformance, execution completeness, native effective-state checks, task-specific physical claims and visual diagnostics. Declare metric units, applicability, evidence and tolerance basis. Interpret energy or motion patterns in the presence of loading, constraints, contact and dissipation.',
                evidence='Distinguish observed violation, inconclusive evidence and review-triggering heuristic. Test checkers with positive and negative cases; distinguish corrupted-record tests from native fault injection.',
                avoid='Do not turn a heuristic into an unexplained universal rejection threshold, loosen a frozen check after seeing failure, or treat finite coordinates and an exit code as proof of valid physics.'),
            dict(id='reusable_knowledge_and_working_notes', when='Continuing work or reusing prior investigation',
                guidance='Retain the current task, hypotheses, source links, changed files, experiments, results and next question in concise working notes. Repository facts require source and build identity, prerequisites, tested range and invalidation conditions. General lessons retain the method, not repository-specific answers.',
                evidence='Separate externally curated guidance, internally investigated facts, unverified hypotheses and current-task artifacts. Identify cold-start versus knowledge-reusing trials and any reused target solution.',
                avoid='Do not silently inject previous target drivers as general knowledge, treat a summary as a source-read receipt, or forget unresolved failures while preserving only successful conclusions.'),
            dict(id='resources_and_incremental_work', when='Scheduling generation, builds, execution or long investigations',
                guidance='Check interpreter and dependency compatibility, available disk and memory, and authorized execution resources. Reuse compatible builds and unchanged artifacts when allowed; rebuild the affected dependency closure when necessary. Keep cumulative costs and bounded evidence summaries.',
                evidence='Bind reused artifacts to input and build identities. Preserve full evidence outside the model context; record interrupted or unknown usage honestly and verify any authorized data migration.',
                avoid='Do not rebuild everything after every driver edit without a dependency reason, assume a configured limit is an enforced hard limit, delete data without authority, or reuse assets when fresh generation was requested.'),
            dict(id='presentation_and_truthful_handoff', when='Producing previews, reports or final results',
                guidance='Tie images and playback frames to actual simulated states and physical times. Provide the requested dynamic demonstration without hiding failed or missing intervals. Separate visualization quality, execution completion, check results and unresolved physical validity.',
                evidence='Retain input, generated driver, artifact identities, execution records, checks, repair history and authorship. Declare reuse and external intervention. A changed implementation starts a separately identified trial.',
                avoid='Do not pad a failed trajectory with repeated frames, smooth away anomalies without disclosure, replace simulation with invented motion, or present externally repaired runs as uninterrupted internal autonomy.')
        ])
    value['content_digest'] = digest(value)
    return value
