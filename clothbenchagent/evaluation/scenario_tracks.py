"""Three separate experiment tracks; a gallery image never admits a benchmark.

All 24 source prompts remain draft tasks. Development selection is prospective;
source-group review and formal cohort approval are deliberately not inferred.
"""
import csv
from pathlib import Path

from ..contracts.scene_package import digest, file_digest, immutable_json
from ..contracts.strict_io import confined


FAMILIES = {
    "约束悬垂": "development", "边缘驱动": "development", "多层交互": "development",
    "曲面接触": "confirmatory_proposed", "摩擦运动": "confirmatory_proposed", "服装应用": "transfer_reserved",
}
PILOTS = ["S01", "S02", "S10", "S12", "S17", "S19"]
ABLATIONS = ["S02", "S05", "S12", "S13", "S17"]
BENCHMARKS = ["S01", "S05", "S10", "S13"]


def source_anchor(root, relative, needle):
    path = confined(root, relative)
    lines = path.read_text(encoding="utf-8").splitlines()
    hits = [i+1 for i, line in enumerate(lines) if needle in line]
    if not hits:
        raise ValueError("capability source anchor not found: " + needle)
    return {"path": relative, "sha256": file_digest(path), "lines": hits, "text": needle,
            "proof_scope": "source inspection only; not a native execution result"}


def inspect_cipc(repository, framework):
    native = "Python/Drivers/FEMDiscreteShellBase.py"
    features = {
        "cloth": [(native, "def add_shell_3D(")],
        "region_constraints": [(native, "def set_DBC_with_range(")],
        "dynamic_constraints": [(native, "if self.DBCPopBackCounter < self.DBCPopBackAmt")],
        "prescribed_motion": [(native, "FEM.Step_Dirichlet(self.DBCMotion, dt, self.DBC)")],
        "deforming_sequence": [("Projects/FEMShell/5_garments.py", "sim.seqDBCPath"), (native, "FEM.Load_Dirichlet(self.seqDBCPath")],
        "garment": [(native, "def add_garment_3D(")],
        "volume_elastic": [(native, "def initialize_added_objects(")],
        "multilayer": [("Projects/FEMShell/18_sphere_on_cloth_stack.py", "sim.add_shell")],
        "friction": [("Projects/FEMShell/1_table_cloth_pull.py", "sim.mu =")],
    }
    rows = {key: {"physics_expression": "SOURCE_EVIDENCE_ONLY",
                  "sources": [source_anchor(repository, path, text) for path, text in anchors],
                  "adapter_readiness": "NOT_YET_NATIVE_VERIFIED", "observation_readiness": "NOT_YET_NATIVE_VERIFIED"}
            for key, anchors in features.items()}
    boundaries = [source_anchor(framework, "clothbenchagent/cipc_scene_driver.py", "this audited initialization profile requires a volume body"),
                  source_anchor(framework, "clothbenchagent/native_cipc.py", "this native observer has not audited the selected alternate update path")]
    return {"repository_root": str(Path(repository).absolute()), "capabilities": rows,
            "framework_root": str(Path(framework).absolute()), "known_boundaries": boundaries,
            "limitations": ["old MSC bridge is not an all-scene driver",
                "native observer rejects sequence, release and several alternate update paths",
                "new shell-region bridge must be verified separately; source entry does not mean task readiness"]}


def build_plan(candidate_csv, decision_path, repository, framework):
    candidate_csv, decision_path = Path(candidate_csv), Path(decision_path)
    with candidate_csv.open(encoding="utf-8-sig", newline="") as stream:
        originals = list(csv.DictReader(stream))
    if {r["candidate_id"] for r in originals} != {"S{:02d}".format(i) for i in range(1,25)} or len(originals) != 24:
        raise ValueError("expected the 24 distinct handoff candidates")
    candidates = []
    for row in originals:
        family = row["proposed_family"]
        if family not in FAMILIES or row["status"] != "DRAFT_NOT_REGISTERED":
            raise ValueError("unreviewed candidate family/status")
        cid = row["candidate_id"]
        candidates.append(dict(row, split_proposal=FAMILIES[family], source_group_id=None,
            split_state="PENDING_SOURCE_GROUP_REVIEW", gallery_repository="cipc",
            gallery_generation_gate="DEVELOPMENT_ONLY" if FAMILIES[family] == "development" else "WAIT_FOR_COMPONENT_FREEZE",
            pilot_shortlist=cid in PILOTS, ablation_shortlist=cid in ABLATIONS, benchmark_shortlist=cid in BENCHMARKS,
            parameter_protocol=None, asset_license_review=None, execution_ready=False,
            native_observation_status="UNVERIFIED_FOR_THIS_TASK"))
    plan = {"schema_version": "paper-three-track-plan-v1", "state": "DEVELOPMENT_PLANNING",
        "formal_ready": False, "original_candidates_sha256": file_digest(candidate_csv),
        "approved_direction_source": {"path": str(decision_path.absolute()), "sha256": file_digest(decision_path)},
        "candidates": candidates, "cipc_survey": inspect_cipc(repository, framework),
        "tracks": {
            "gallery": {"candidate_ids": [r["candidate_id"] for r in candidates], "repository": "cipc",
                "authorship": "framework Agent recipe and native construction; owner implementation work recorded separately",
                "claim": "diversity and traceable production/construction on C-IPC, not cross-repository accuracy",
                "failure_policy": "retain all attempts; reused assets and human interventions explicitly identified",
                "holdout_policy": "no generation/adaptation on reserved families before component and split freeze"},
            "framework_ablation": {"candidate_ids": ABLATIONS, "primary_repository": "cipc",
                "additional_repository_count_proposal": 2, "additional_repository_ids": None,
                "conditions": {"generation": ["EA-DIRECT", "EA-STRUCT", "EA-FULL", "EA-NORECIPE", "EA-NOCHECK", "EA-NOAUDIT"],
                               "construction": ["EC-ADHOC", "EC-STRUCT", "EC-CORE", "EC-FULL"],
                               "diagnosis": ["G0", "D0", "GS", "DS", "DM"]},
                "resolution_policy": "moderate; semantic difficulty rather than compute exhaustion",
                "repeats": None, "budget": None, "formal_cohort": None,
                "claim": "paired framework mechanism effects; additional repository validation required for heterogeneity"},
            "solver_benchmark": {"candidate_ids": BENCHMARKS, "repositories": None,
                "resolution_tiers": [{"name": k, "cloth_vertices": None, "total_dofs": None} for k in ("low", "medium", "high")],
                "comparison_block": ["task", "mesh/discretization", "material interpretation", "thickness/contact semantics",
                                     "boundary/loading", "physical duration", "time integration policy", "precision", "hardware/threads", "observation overhead"],
                "failure_policy": "keep timeout/OOM/numerical failures; report completion and quality with speed",
                "msc_policy": "not presumed common: deformable volume coupling must be verified for every participant",
                "claim": "implementation comparison unless constitutive and numerical equivalence is established"}},
        "admission": {"gallery": "frozen task + asset provenance + actual native evidence + declared validation scope",
                      "formal_ablation": "approved cohort/split/budget + actual treatment/access controls + independent endpoint",
                      "benchmark": "verified three-axis capability intersection + frozen comparison block + measured quality/time"},
        "next_development_case": "S01", "sample_counts_are_not_trial_counts": True}
    plan["plan_digest"] = digest(plan)
    return plan


def validate_split(assignments):
    """Freeze only after actual family AND source groups are available."""
    seen, families, sources = set(), {}, {}
    for row in assignments:
        if row["candidate_id"] in seen:
            raise ValueError("duplicate assigned candidate")
        seen.add(row["candidate_id"])
        if row["split"] not in ("development", "confirmatory", "transfer"):
            raise ValueError("invalid finalized split")
        for field, groups in (("family_id", families), ("source_group_id", sources)):
            key = row.get(field)
            if not isinstance(key, str) or not key:
                raise ValueError("actual family/source group required before split freeze")
            if key in groups and groups[key] != row["split"]:
                raise ValueError("family/source group leaks across splits")
            groups[key] = row["split"]
    if not seen:
        raise ValueError("empty assignment cohort")
    return True


def write_plan(plan, output):
    output = Path(output).absolute()
    if output.exists() or any(p.is_symlink() for p in (output,) + tuple(output.parents)):
        raise ValueError("new nonredirected plan directory required")
    expected = dict(plan)
    expected.pop("plan_digest")
    if digest(expected) != plan["plan_digest"]:
        raise ValueError("plan changed")
    output.mkdir(parents=True)
    immutable_json(output / "three_track_plan.json", plan)
    for track, definition in plan["tracks"].items():
        immutable_json(output / (track + "_queue.json"), {"plan_digest": plan["plan_digest"], "formal_ready": False,
            "state": "DRAFT_QUEUE_NOT_EXECUTABLE", "track": track,
            "entries": [{"candidate_id": cid, "state": "PENDING_PROTOCOL_AND_READINESS"} for cid in definition["candidate_ids"]]})
    return {"plan_digest": plan["plan_digest"], "candidates": len(plan["candidates"]), "formal_ready": False,
            "tracks": {k: len(v["candidate_ids"]) for k,v in plan["tracks"].items()}}
