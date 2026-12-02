import json
from pathlib import Path

from clothbenchagent.registered_adapters import install_argus_sharp_edge_adapter


def test_registered_argus_adapter_restores_successful_solver_effective_values(tmpdir):
    tmp_path = Path(str(tmpdir))
    solver_repo = tmp_path / "argus"
    (solver_repo / "materials").mkdir(parents=True)
    (solver_repo / "materials" / "gray-interlock.json").write_text(
        "{}\n", encoding="utf-8"
    )
    agent_run_dir = tmp_path / "agent_run"
    agent_run_dir.mkdir()

    installed = install_argus_sharp_edge_adapter(
        agent_run_dir=agent_run_dir,
        solver_repo=solver_repo,
        target_frames=300,
        probe_frames=80,
    )

    manifest = json.loads(Path(installed["manifest"]).read_text(encoding="utf-8"))
    primary = json.loads(
        Path(installed["baseline_config"]).read_text(encoding="utf-8")
    )
    probe = json.loads(
        Path(installed["baseline_probe_config"]).read_text(encoding="utf-8")
    )

    assert manifest["adapter_id"] == "argus_sharp_edge_drag_v1"
    assert manifest["policy"]["alternative_adapter_synthesis_forbidden"] is True
    assert primary["end_frame"] == 300
    assert primary["end_time"] == 9.6
    assert probe["end_frame"] == 80
    assert probe["end_time"] == 2.56
    assert primary["cloths"][0]["transform"] == {
        "scale": 3.4,
        "translate": [0.0, 0.0, 0.02],
    }
    assert primary["cloths"][0]["remeshing"]["size"] == [
        0.09107142857142857,
        0.36428571428571427,
    ]
    assert primary["motions"][0] == [
        {"time": 0.0, "transform": {"translate": [0.0, 0.0, 0.0]}},
        {"time": 1.28, "transform": {"translate": [0.0, 0.0, 0.0]}},
        {"time": 9.6, "transform": {"translate": [0.6, 0.0, 0.0]}},
    ]
    assert primary["magic"]["friction_coeff"] == 0.4
    assert primary["obs_friction"] == 0.4
    assert primary["magic"]["relax_initial_state"] is False
    assert primary["magic"]["facet_solver"] is False
    assert primary["magic"]["sim_type"] == "argus"
