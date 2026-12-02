"""Framework-level evaluation harness for ClothBenchAgent."""

from .agent_baselines import write_baseline_protocols
from .aggregate import aggregate_evaluation
from .ablations import run_ablation_suite, run_factorial_ablation
from .collect import add_registry_run, collect_registry, collect_run_evidence
from .campaign_import import import_campaign
from .common_audit import audit_common
from .export_latex import export_paper_assets
from .human_audit import build_human_audit_packets, score_human_audit
from .process_metrics import extract_process_metrics
from .protocols import init_evaluation_suite, write_controlled_protocol
from .report import write_evaluation_report
from .score import score_construction_run, score_registry
from .v3_protocol import freeze_evaluation_v3
from .v3_common_events import validate_common_instrumentation
from .v3_campaign import (
    prepare_v3_run,
    execute_v3_run,
    reprepare_infrastructure_v3_run,
)

__all__ = [
    "add_registry_run",
    "aggregate_evaluation",
    "collect_registry",
    "collect_run_evidence",
    "import_campaign",
    "audit_common",
    "build_human_audit_packets",
    "extract_process_metrics",
    "export_paper_assets",
    "init_evaluation_suite",
    "run_ablation_suite",
    "run_factorial_ablation",
    "score_construction_run",
    "score_human_audit",
    "score_registry",
    "freeze_evaluation_v3",
    "validate_common_instrumentation",
    "prepare_v3_run",
    "execute_v3_run",
    "reprepare_infrastructure_v3_run",
    "write_baseline_protocols",
    "write_controlled_protocol",
    "write_evaluation_report",
]
