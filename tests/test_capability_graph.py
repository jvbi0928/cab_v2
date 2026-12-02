import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

from clothbenchagent.capability_graph import (
    build_capability_graph_for_run,
    check_adapter_against_graph,
    render_capability_graph,
    validate_capability_graph,
    write_capability_graph_bundle,
)
from clothbenchagent.contracts import build_task_contract, write_contract_bundle
from clothbenchagent.utils import read_json, write_json


REPO_ROOT = Path(__file__).resolve().parents[1]


def _evidence(label="source.py"):
    return [
        {
            "evidence_type": "source_file",
            "location_label": label,
            "detail": "test evidence",
            "confidence": "high",
        }
    ]


def _contract(tmp_path, case_slug="creep_test"):
    run_dir = tmp_path / "run"
    workspace = run_dir / "workspace"
    solver_repo = tmp_path / "solver_repo"
    workspace.mkdir(parents=True, exist_ok=True)
    solver_repo.mkdir(parents=True, exist_ok=True)
    return build_task_contract(
        run_dir=run_dir,
        workspace=workspace,
        solver_repo=str(solver_repo),
        solver_name="TestSolver",
        case_slug=case_slug,
        canonical_scene=None,
        mode="execute",
        case_cfg={
            "display": "Creep Test",
            "experiment_plan": [
                {
                    "combo_id": "creep_primary_medium",
                    "role": "primary",
                    "resolution": "medium",
                    "dt_seconds": "0.016",
                    "friction": "0.36",
                }
            ],
        },
        case_meta={"scene_spec_version": "scene-spec-v0.4", "case_name": "Creep Test"},
        frame_count=300,
        solver_timeout_policy={"formal_combo_timeout_seconds": 3600},
    )


def _minimal_graph(contract):
    telemetry_nodes = []
    for field in contract["telemetry_contract"]["required_fields"]:
        telemetry_nodes.append(
            {
                "node_id": "telemetry_{}".format(field),
                "node_type": "TimingField" if field == "step_time_ms" else "TelemetryField",
                "label": field,
                "status": "supported",
                "source_basis": "code_supported_field",
                "evidence": _evidence("exporter.py"),
                "satisfies_contract_field": field,
            }
        )
    nodes = [
        {
            "node_id": "repo",
            "node_type": "SolverRepository",
            "label": "TestSolver repository",
            "status": "supported",
            "source_basis": "readme_documented",
            "evidence": _evidence("README.md"),
        },
        {
            "node_id": "runner",
            "node_type": "Runner",
            "label": "main runner",
            "status": "supported",
            "source_basis": "native_example_field",
            "evidence": _evidence("run.py"),
        },
        {
            "node_id": "loader",
            "node_type": "SceneLoader",
            "label": "scene loader",
            "status": "supported",
            "source_basis": "code_supported_field",
            "evidence": _evidence("scene_loader.py"),
        },
        {
            "node_id": "parser",
            "node_type": "ConfigParser",
            "label": "config parser",
            "status": "supported",
            "source_basis": "code_supported_field",
            "evidence": _evidence("config.py"),
        },
        {
            "node_id": "cloth_patch",
            "node_type": "ClothObject",
            "label": "cloth_patch",
            "status": "supported",
            "source_basis": "code_supported_field",
            "evidence": _evidence("scene.py"),
        },
        {
            "node_id": "inclined_support",
            "node_type": "SupportObject",
            "label": "inclined_support frictional_support",
            "status": "supported",
            "source_basis": "code_supported_field",
            "evidence": _evidence("scene.py"),
        },
        {
            "node_id": "settle_motion",
            "node_type": "MotionType",
            "label": "cloth_settles_on_support motion transform",
            "status": "supported",
            "source_basis": "code_supported_field",
            "evidence": _evidence("motion.py"),
        },
        {
            "node_id": "exporter",
            "node_type": "Exporter",
            "label": "mesh and csv exporter",
            "status": "supported",
            "source_basis": "code_supported_field",
            "evidence": _evidence("exporter.py"),
        },
        {
            "node_id": "contact_field",
            "node_type": "ContactField",
            "label": "contact_count field",
            "status": "supported",
            "source_basis": "code_supported_field",
            "evidence": _evidence("contact.py"),
        },
    ] + telemetry_nodes
    for action in contract["canonical_scene"]["required_actions"]:
        action_id = action["action_id"]
        nodes.append(
            {
                "node_id": "action_{}".format(action_id),
                "node_type": "SceneAdapterField",
                "label": action_id,
                "status": "supported",
                "source_basis": "code_supported_field",
                "evidence": _evidence("scene_adapter.py"),
                "satisfies_contract_action": action_id,
            }
        )
    edges = [
        {
            "edge_id": "repo_runner",
            "source": "repo",
            "target": "runner",
            "edge_type": "REPOSITORY_HAS_RUNNER",
            "status": "supported",
            "evidence": _evidence("README.md"),
        },
        {
            "edge_id": "runner_loader",
            "source": "runner",
            "target": "loader",
            "edge_type": "RUNNER_USES_SCENE_LOADER",
            "status": "supported",
            "evidence": _evidence("run.py"),
        },
        {
            "edge_id": "loader_parser",
            "source": "loader",
            "target": "parser",
            "edge_type": "SCENE_LOADER_USES_CONFIG_PARSER",
            "status": "supported",
            "evidence": _evidence("scene_loader.py"),
        },
        {
            "edge_id": "runner_output",
            "source": "runner",
            "target": "exporter",
            "edge_type": "RUNNER_WRITES_OUTPUT_ARTIFACT",
            "status": "supported",
            "evidence": _evidence("exporter.py"),
        },
    ]
    return {
        "graph_schema_version": "1.0",
        "solver": {
            "name": "TestSolver",
            "repository_label": "solver_repo",
            "repository_path_label": "solver_repo",
            "inspection_status": "completed",
        },
        "case": {
            "case_slug": "creep_test",
            "contract_id": contract["contract_id"],
            "task_contract": "contracts/task_contract.yaml",
        },
        "graph_status": "complete",
        "created_by": "agent_or_framework",
        "created_at": "2026-06-18T00:00:00Z",
        "nodes": nodes,
        "edges": edges,
        "canonical_requirements": [],
        "telemetry_requirements": [],
        "adapter_field_requirements": [],
        "graph_summary": {},
    }


class CapabilityGraphTest(unittest.TestCase):
    def test_valid_minimal_graph_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _contract(Path(tmp))
            graph = _minimal_graph(contract)
            report = validate_capability_graph(graph, task_contract=contract)

            self.assertNotEqual(report["status"], "FAIL")
            self.assertEqual(report["counts"]["FAIL"], 0)

    def test_missing_runner_fails_in_execute_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _contract(Path(tmp))
            graph = _minimal_graph(contract)
            graph["nodes"] = [node for node in graph["nodes"] if node["node_type"] != "Runner"]

            report = validate_capability_graph(graph, task_contract=contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(row["category"] == "missing_required_node" for row in report["findings"]))

    def test_supported_node_without_evidence_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _contract(Path(tmp))
            graph = _minimal_graph(contract)
            for node in graph["nodes"]:
                if node["node_id"] == "contact_field":
                    node["evidence"] = []

            report = validate_capability_graph(graph, task_contract=contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(row["category"] == "missing_evidence" for row in report["findings"]))

    def test_canonical_requirement_missing_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _contract(Path(tmp), case_slug="multilayer_sphere_contact")
            graph = _minimal_graph(contract)
            graph["case"]["case_slug"] = "multilayer_sphere_contact"

            report = validate_capability_graph(graph, task_contract=contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(row["category"] == "missing_canonical_requirement" for row in report["findings"]))

    def test_generic_runner_does_not_satisfy_required_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _contract(Path(tmp))
            graph = _minimal_graph(contract)
            graph["nodes"] = [
                node for node in graph["nodes"]
                if not str(node.get("node_id", "")).startswith("action_")
                and node.get("node_type") not in ("MotionType", "TransformField", "SceneAdapterField")
            ]

            report = validate_capability_graph(graph, task_contract=contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(
                any(row["category"] == "missing_canonical_requirement" for row in report["findings"])
            )
            self.assertTrue(
                any(row["category"] == "generic_runner_not_action_evidence" for row in report["findings"])
            )

    def test_required_telemetry_unavailable_warns_when_policy_allows(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _contract(Path(tmp))
            graph = _minimal_graph(contract)
            graph["nodes"] = [node for node in graph["nodes"] if node.get("label") != "step_time_ms"]

            missing = validate_capability_graph(graph, task_contract=contract)
            self.assertEqual(missing["status"], "FAIL")

            graph["nodes"].append(
                {
                    "node_id": "telemetry_step_time_unavailable",
                    "node_type": "UnavailableField",
                    "label": "step_time_ms",
                    "status": "unavailable",
                    "source_basis": "unavailable",
                    "evidence": [
                        {
                            "evidence_type": "missing_evidence",
                            "location_label": "capability graph test",
                            "detail": "field unavailable",
                            "confidence": "unavailable",
                        }
                    ],
                    "reason": "solver does not expose step timing",
                }
            )
            unavailable = validate_capability_graph(graph, task_contract=contract)
            self.assertNotEqual(unavailable["status"], "FAIL")
            self.assertTrue(any(row["category"] == "telemetry_unavailable" for row in unavailable["findings"]))

    def test_forbidden_physical_modification_edge_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = _contract(Path(tmp))
            graph = _minimal_graph(contract)
            graph["edges"].append(
                {
                    "edge_id": "agent_may_change_friction_law",
                    "source": "runner",
                    "target": "contact_field",
                    "edge_type": "ACTION_ALLOWED_BY_CONTRACT",
                    "status": "supported",
                    "evidence": _evidence("bad.md"),
                }
            )

            report = validate_capability_graph(graph, task_contract=contract)

            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(any(row["category"] == "unsafe_physical_boundary" for row in report["findings"]))

    def test_adapter_unsupported_field_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            contract = _contract(tmp_path)
            graph = _minimal_graph(contract)
            adapter = tmp_path / "baseline_scene_adapter.json"
            adapter.write_text(json.dumps({"magic": {"new_contact_model": "unsafe"}}) + "\n", encoding="utf-8")

            rows = check_adapter_against_graph(graph, adapter)
            report = validate_capability_graph(graph, task_contract=contract, scene_adapter=adapter)

            self.assertTrue(any(row["status"] == "FAIL" for row in rows))
            self.assertEqual(report["status"], "FAIL")

    def test_contact_trace_path_is_non_physical_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph = _minimal_graph(_contract(Path(tmp)))
            rows = check_adapter_against_graph(
                graph,
                {
                    "contact_proxy_trace": "/tmp/contact_proxy_trace.csv",
                    "combo_probe_evidence": {
                        "case_primary": {"contact_proxy_trace": "output/contact_proxy_trace.csv"}
                    },
                },
            )

            self.assertTrue(rows)
            self.assertFalse(any(row["status"] == "FAIL" for row in rows))
            self.assertTrue(all(
                row["field_category"] == "logging_export_parser_postprocess"
                for row in rows
            ))

    def test_rendering_writes_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            contract = _contract(tmp_path)
            graph = _minimal_graph(contract)

            outputs = render_capability_graph(graph, tmp_path, validation_report={"status": "PASS", "counts": {}})

            self.assertTrue(outputs["graphml"].exists())
            self.assertTrue(outputs["dot"].exists())
            self.assertTrue(outputs["svg"].exists())
            self.assertTrue(outputs["report"].exists())

    def test_cli_smoke_and_fallback_synthesis_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            run_dir = tmp_path / "run"
            workspace = run_dir / "workspace"
            agent_dir = workspace / "agent_runs" / "agent_creep_test"
            case_dir = workspace / "cases" / "creep_test"
            case_dir.mkdir(parents=True)
            agent_dir.mkdir(parents=True)
            contract = _contract(tmp_path)
            write_contract_bundle(run_dir, contract)
            write_json(
                run_dir / "run_case_manifest.json",
                {
                    "solver_name": "TestSolver",
                    "case": "creep_test",
                    "workspace": str(workspace),
                    "agent_run_dir": str(agent_dir),
                },
            )
            write_json(case_dir / "case.json", {"case_name": "Creep Test", "solver": "TestSolver"})
            (agent_dir / "runner_parameter_inventory.csv").write_text(
                "parameter_name,source_basis,available_for_mapping,notes\n--scene,command_line_help,yes,scene path\n",
                encoding="utf-8",
            )
            (agent_dir / "scene_loader_capability_matrix.csv").write_text(
                "capability,available,source_basis,notes\ncloth object,yes,code_supported_field,cloth support\n",
                encoding="utf-8",
            )
            (agent_dir / "solver_config_field_inventory.csv").write_text(
                "field_name,semantic_role,source_basis,available_for_mapping,notes\nframe_time,dt_seconds,code_supported_field,yes,dt\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["PYTHONPATH"] = str(REPO_ROOT)
            for command in ["build", "validate", "render"]:
                result = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "clothbenchagent",
                        "capability-graph",
                        command,
                        "--run-dir",
                        str(run_dir),
                    ],
                    cwd=str(REPO_ROOT),
                    env=env,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

            graph = read_json(agent_dir / "solver_capability_graph.json")
            report = read_json(agent_dir / "capability_graph_validation_report.json")
            self.assertEqual(graph["created_by"], "framework_synthesized_from_inventories")
            self.assertIn(report["status"], ["WARN", "FAIL"])
            self.assertTrue((agent_dir / "solver_capability_graph.graphml").exists())
            self.assertTrue((agent_dir / "solver_capability_graph.dot").exists())
            self.assertTrue((agent_dir / "solver_capability_graph.svg").exists())


if __name__ == "__main__":
    unittest.main()
