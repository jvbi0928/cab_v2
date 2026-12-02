"""Development source identity, in addition to stable protocol/predicate versions."""
from pathlib import Path

from ..contracts.scene_package import digest, file_digest


def checker_code_digest():
    package = Path(__file__).resolve().parents[1]
    names = ("contracts/scene_package.py", "contracts/strict_io.py", "contracts/records.py", "contracts/repository_profile.py", "scene_verifier/states.py", "contracts/package_review.py", "scene_verifier/checks.py", "scene_verifier/predicates.py",
             "scene_verifier/observations.py", "scene_verifier/observer_registry.py", "scene_verifier/backend_contract.py", "native_stiffgipc.py", "native_ports/stiffgipc_snapshot_v1.hpp", "scene_verifier/diagnosis.py", "scene_verifier/applicability.py", "scene_verifier/session.py", "scene_verifier/skill_handoff.py",
             "scene_verifier/versioning.py", "scene_verifier/native_state.py", "scene_verifier/visual.py", "scene_verifier/visual_workflow.py", "scene_verifier/driver_patch.py", "agent_run.py", "skill_runtime.py",
             "capability_graph/adapter_check.py", "capability_graph/native_binding.py", "capability_graph/operations.py", "proposal_protocol.py", "capability_graph/trajectory_adapter.py",
             "schemas/scene_package.schema.json", "schemas/repository_profile.schema.json", "scene_construction.py", "proposal_provider.py", "proposal_access.py", "shared_proposal_budget.py", "workflow_budget.py", "execution_budget.py", "process_receipt.py", "resource_envelope.py", "native_cipc.py", "cipc_effective_port.py", "scene_verifier/geometry_checks.py",
             "scene_verifier/contact_checks.py", "scene_verifier/evidence_recovery.py", "evaluation/scene_packages.py", "scene_verifier/ledger.py", "scene_verifier/temporal_checks.py",
             "evaluation/campaign_v1.py", "asset_formats.py", "asset_conversion.py", "native_loaders.py", "scene_production.py", "production_blender.py", "garment_patterns.py", "provider_service.py", "scene_verifier/protocol_records.py",
             "scene_verifier/cloth_quality.py", "scene_verifier/quality_reports.py", "scene_verifier/quality_stream.py", "scene_verifier/volume_quality.py", "scene_verifier/execution_repair.py", "scene_verifier/analytic_surface.py", "scene_verifier/rectangular_grid.py", "scene_verifier/collision_policy.py", "scene_verifier/vector_parameters.py", "scene_verifier/execution_state.py", "scene_verifier/effective_quantities.py", "python_runtime.py")
    names += ('cipc_state_port.py','contracts/scalar_samples.py')
    names += ('cipc_state_diagnostics.py','scene_verifier/state_diagnostics.py','scene_verifier/initialization_repair.py')
    names += ('scene_verifier/backend_contract.py',)
    names += ('scene_verifier/solid_sphere.py',)
    names += ('scene_verifier/mesh_mass.py',)
    names += ('scene_verifier/rectangular_fixed.py','scene_verifier/parametric_surface.py','surface_regions.py','geometric_regions.py','rounded_box.py')
    hashes = {name: file_digest(package / name) for name in names}
    # Acceptance code is identical across ablation arms. Skill identity belongs
    # to the session treatment, separately bound to candidates and permits.
    return digest(hashes)
