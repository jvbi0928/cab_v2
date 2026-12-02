# Semantic Audit Report

## Scope
This semantic audit checks paper-facing ClothBenchAgent artifacts for claim safety, path hygiene, human-review closure, physical-modification ambiguity, public-release readiness, and visual-evidence wording.

## Summary
- PASS: 4
- WARN: 4
- FAIL: 0

## Findings
### SAI-AUDIT-001 [WARN] missing supporting telemetry
- Location: cases/demo_drag_case/case.json
- Detected text or condition: Demo Drag Case: missing or weakly covered telemetry fields: status_flag, iterations, contact proxy count, keyframe bundle unavailable
- Recommended action: declare unavailable fields explicitly and add non-physical instrumentation, parser, or audit-package generation where permitted
- Blocks submission: no

### SAI-AUDIT-002 [WARN] unresolved human review
- Location: cases/demo_drag_case/case.json
- Detected text or condition: Demo Drag Case: one or more human-review outcomes remain requires final author confirmation
- Recommended action: close author-review checkpoints before submission; treat this warning as blocking in final submission mode
- Blocks submission: no

### SAI-AUDIT-003 [PASS] local/private path leakage
- Location: paper-facing files
- Detected text or condition: no local/private path token detected in paper-facing files
- Recommended action: continue using source labels and artifact labels
- Blocks submission: no

### SAI-AUDIT-004 [PASS] unsafe paper-facing terms
- Location: paper-facing files
- Detected text or condition: no non-negated unsafe term detected in paper-facing files
- Recommended action: keep proxy and validation wording bounded
- Blocks submission: no

### SAI-AUDIT-005 [WARN] missing supporting artifact for paper claim
- Location: project.json
- Detected text or condition: claim 2 missing framework_schema/task_spec_template.yaml; claim 3 missing overall_agentic_workflow_audit.md, table_agent_limitations_paper_safe.csv; claim 4 missing table_before_after_metric_audit.csv; claim 5 missing table_human_review_checkpoints.csv, table_human_review_outcomes_author_confirmed.csv
- Recommended action: generate or relabel the supporting artifacts before freezing claim-to-evidence mapping
- Blocks submission: no

### SAI-AUDIT-006 [PASS] construction comparison overclaim
- Location: project.json:construction_mode_comparison
- Detected text or condition: no controlled-study, outperformance, or speedup wording detected
- Recommended action: keep the comparison framed as construction capability, not a controlled user study
- Blocks submission: no

### SAI-AUDIT-007 [WARN] public release completeness
- Location: public_release/
- Detected text or condition: public_release directory is not present in this workspace
- Recommended action: run the build command and quality-check the generated artifact package
- Blocks submission: no

### SAI-AUDIT-008 [PASS] planned visual evidence wording
- Location: paper_tables/table_visual_evidence_index.csv
- Detected text or condition: planned figure entries are either absent or explicitly marked as planned/not ready
- Recommended action: keep planned visuals out of final claims until source evidence exists
- Blocks submission: no

## Boundary Note
This report audits benchmark-artifact and manuscript-safety evidence. It does not certify physical correctness.
