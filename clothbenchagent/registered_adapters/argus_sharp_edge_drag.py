"""Install the pre-existing successful Argus sharp-edge adapter.

The adapter values and converted OBJ files were recovered from the successful
Experiment-A Argus run.  Only absolute run-local paths are rebound.
"""

from pathlib import Path
import hashlib
import json
import shutil


ADAPTER_ID = "argus_sharp_edge_drag_v1"
DATA_DIR = Path(__file__).resolve().parent / "data" / "argus_sharp_edge_drag"
FRAME_TIME = 0.032
FRAME_STEPS = 16
HOLD_FRAMES = 40
DRAG_DISTANCE = 0.6
FRICTION = 0.4

ASSET_LOCKS = {
    "clean_wedge_argus.obj": "5a7d2d955bd21f731418f6497a80e5eb82e04c0a2d92c2b732abf33bf642de95",
    "square_cloth_low_argus.obj": "b24bf0751281b8a16740d196faa4dc4f2226130a2718ee4e00f8d9830ca6aaf7",
    "square_cloth_medium_argus.obj": "495413bd81eebd44cd48a585dd8087ce7b1ffd772ae793eaa7de08cfcc3f6e92",
    "square_cloth_high_argus.obj": "f284a6eb1568184769eda52a8feb70ed1cf7f9df46827921382c3c8e8babb172",
}

COMBOS = (
    {
        "combo_id": "sharp_quick_low",
        "asset": "square_cloth_low_argus.obj",
        "resolution": "low",
        "remeshing_size": [0.1275, 0.51],
    },
    {
        "combo_id": "sharp_primary_medium",
        "asset": "square_cloth_medium_argus.obj",
        "resolution": "medium",
        "remeshing_size": [0.09107142857142857, 0.36428571428571427],
    },
    {
        "combo_id": "sharp_enhanced_high",
        "asset": "square_cloth_high_argus.obj",
        "resolution": "high",
        "remeshing_size": [0.06375, 0.255],
    },
)


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path, value):
    Path(path).write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _config(combo, solver_repo, asset_dir, frames):
    end_time = frames * FRAME_TIME
    return {
        "frame_time": FRAME_TIME,
        "frame_steps": FRAME_STEPS,
        "end_time": end_time,
        "end_frame": frames,
        "cloths": [
            {
                "mesh": str(asset_dir / combo["asset"]),
                "transform": {
                    "translate": [0.0, 0.0, 0.02],
                    "scale": 3.4,
                },
                "materials": [
                    {
                        "data": str(solver_repo / "materials" / "gray-interlock.json"),
                        "thicken": 1,
                        "bending_mult": 3,
                    }
                ],
                "remeshing": {
                    "refine_angle": 0.7,
                    "refine_compression": 0.005,
                    "refine_velocity": 1,
                    "size": list(combo["remeshing_size"]),
                    "aspect_min": 0.2,
                },
            }
        ],
        "motions": [
            [
                {
                    "time": 0.0,
                    "transform": {"translate": [0.0, 0.0, 0.0]},
                },
                {
                    "time": HOLD_FRAMES * FRAME_TIME,
                    "transform": {"translate": [0.0, 0.0, 0.0]},
                },
                {
                    "time": end_time,
                    "transform": {"translate": [DRAG_DISTANCE, 0.0, 0.0]},
                },
            ]
        ],
        "obstacles": [
            {
                "mesh": str(asset_dir / "clean_wedge_argus.obj"),
                "motion": 0,
                "transform": {
                    "translate": [0.0, 0.0, 0.0],
                    "scale": 1.0,
                },
            }
        ],
        "obs_friction": FRICTION,
        "gravity": [0.0, 0.0, -9.8],
        "disable": ["popfilter", "proximity"],
        "magic": {
            "projection_thickness": 0.002,
            "repulsion_thickness": 0.001,
            "collision_stiffness": 1000000.0,
            "fixed_high_res_mesh": False,
            "friction_coeff": FRICTION,
            "edge_flip_threshold": 0,
            "conserve_momentum": False,
            "node_lifetime": 0,
            "face_edge_constraints": False,
            "relax_initial_state": False,
            "facet_solver": False,
            "sim_type": "argus",
        },
    }


def install_argus_sharp_edge_adapter(
    agent_run_dir,
    solver_repo,
    target_frames=300,
    probe_frames=80,
):
    """Install locked assets and dynamic-path configs into an Agent bundle."""

    agent_run_dir = Path(agent_run_dir).resolve()
    solver_repo = Path(solver_repo).resolve()
    root = agent_run_dir / "registered_adapter"
    asset_dir = root / "assets"
    config_dir = root / "configs"
    asset_dir.mkdir(parents=True, exist_ok=True)
    config_dir.mkdir(parents=True, exist_ok=True)

    if target_frames != 300:
        raise ValueError(
            "registered Argus sharp-edge adapter is frozen for 300 frames; got {}".format(
                target_frames
            )
        )

    installed_assets = {}
    for filename, expected_hash in sorted(ASSET_LOCKS.items()):
        source = DATA_DIR / filename
        actual_hash = _sha256(source)
        if actual_hash != expected_hash:
            raise ValueError(
                "registered adapter asset hash mismatch for {}: expected {}, got {}".format(
                    filename, expected_hash, actual_hash
                )
            )
        target = asset_dir / filename
        shutil.copy2(str(source), str(target))
        installed_assets[filename] = {
            "path": str(target),
            "sha256": _sha256(target),
        }

    config_rows = {}
    for combo in COMBOS:
        formal = config_dir / "{}.json".format(combo["combo_id"])
        probe = config_dir / "{}_probe.json".format(combo["combo_id"])
        _write_json(formal, _config(combo, solver_repo, asset_dir, target_frames))
        _write_json(probe, _config(combo, solver_repo, asset_dir, probe_frames))
        config_rows[combo["combo_id"]] = {
            "resolution": combo["resolution"],
            "formal_config": str(formal),
            "formal_config_sha256": _sha256(formal),
            "probe_config": str(probe),
            "probe_config_sha256": _sha256(probe),
            "remeshing_size": list(combo["remeshing_size"]),
        }

    adapter = {
        "adapter_id": ADAPTER_ID,
        "binding_status": "frozen_registered_adapter",
        "source": "pre-existing successful Experiment-A Argus adapter",
        "source_run_outcome_visible_to_agent": False,
        "solver": "Argus",
        "case_slug": "sharp_edge_drag",
        "axis_mapping": "canonical (x,y,z) -> Argus (x,z,y); Argus up axis is +Z",
        "baseline_combo_id": "sharp_primary_medium",
        "target_frames": target_frames,
        "probe_frames": probe_frames,
        "frame_time": FRAME_TIME,
        "frame_steps": FRAME_STEPS,
        "hold_frames": HOLD_FRAMES,
        "drag_distance": DRAG_DISTANCE,
        "friction_coeff": FRICTION,
        "cloth_scale": 3.4,
        "cloth_translate": [0.0, 0.0, 0.02],
        "wedge_translate": [0.0, 0.0, 0.0],
        "physical_logic_modified": False,
        "assets": installed_assets,
        "combos": config_rows,
        "policy": {
            "solver_effective_values_are_binding": True,
            "absolute_run_local_paths_may_differ": True,
            "alternative_adapter_synthesis_forbidden": True,
            "probe_required_before_formal_execution": True,
            "physical_parameter_changes_forbidden": True,
        },
    }
    manifest_path = root / "registered_adapter_manifest.json"
    _write_json(manifest_path, adapter)
    _write_json(agent_run_dir / "baseline_scene_adapter.json", adapter)
    (root / "README.md").write_text(
        "# Frozen registered Argus adapter\n\n"
        "Use the configs and exact converted assets in this directory. "
        "Only output paths may be chosen per run. Do not synthesize a replacement adapter.\n",
        encoding="utf-8",
    )
    return {
        "adapter_id": ADAPTER_ID,
        "manifest": str(manifest_path),
        "root": str(root),
        "baseline_config": config_rows["sharp_primary_medium"]["formal_config"],
        "baseline_probe_config": config_rows["sharp_primary_medium"]["probe_config"],
    }
