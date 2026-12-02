"""Explicit evidence additions; preserve the original registry and old review.

Only explicitly reviewed functional assertions close here. Broader
claims retain PARTIAL even when their associated tests all pass.
"""
import argparse
import copy
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json, file_digest


def bind(file, tests, note, closure=False, scope='unit_fixture'):
    return {'test_file': 'tests/'+file, 'tests': tests, 'closure': closure, 'scope': scope, 'note': note}


UPDATES = {
    'GEN-T22': bind('test_scene_production.py', ['test_real_blender_cloth_body_reread_and_replay'],
        '真实 Blender 零纠偏制作、回读、所有者登记及实例化均有断言；此条不要求跨候选缓存。', True, 'real_blender'),
    'GEN-T23': bind('test_managed_workflows.py', ['test_retries_and_repairs_are_separate_and_never_reset', 'test_malformed_recipe_is_settled_not_orphaned'],
        '已执行拒绝、重复尝试的持久预算测试；尚未覆盖所有生产工具故障与 no-op 纠偏组合。'),
    'GEN-T25': bind('test_managed_workflows.py', ['test_real_isolated_recorded_adapter_repairs_actual_blender_production'],
        '真实 Blender 错尺寸纠偏，成功产物被篡改后恢复拒绝；尚非所有依赖/参数类型的完整证据失效矩阵。', False, 'real_blender'),
    'GEN-T28': bind('test_managed_workflows.py', ['test_recipe_dependency_invalidation_does_not_reuse_outputs', 'test_real_blender_failed_intent_then_corrected_materialization'],
        '参数纠偏实际重新物化、记录依赖闭包；尚非所有合法参数域的原生覆盖。', False, 'real_blender'),
    'GEN-T37': bind('test_msc_closed_loop.py', ['test_real_production_construction_native_session_lineage'],
        '完整 MSC 开发实例的七资产制作、登记、构建、三阶段原生接收及摘要闭合；非无人值守模型或正式科学协议验收。', False, 'retained_real_cipc'),
    'T27': bind('test_inventory_mode_routing.py', ['test_real_mode_repair_preserves_failure_and_completes_full_regression'],
        '独立新原生运行完成错固定对象诊断、单字段修复、四次执行及 51 项必需检查；旧失败保留。交互式已知故障，不是盲测。', True, 'retained_real_cipc'),
    'M01': bind('test_generated_tet_sphere.py', ['test_real_all_generated_msc_run_uses_no_external_meshes'],
        '真实七资产 MSC 开发实例成功；正式 MSC 科学协议与独立确认仍未完成。', False, 'retained_real_cipc'),
    'M06': bind('test_inventory_mode_routing.py', ['test_real_mode_repair_preserves_failure_and_completes_full_regression'],
        '真实错误上层固定检测并修复，恢复底层 441 固定节点；尚缺底层局部漏固定的完整原生矩阵。', False, 'retained_real_cipc'),
    'M08': bind('test_msc_loaded_matrix.py', ['test_real_loaded_matrix_preserves_tolerance_and_detects_native_faults'],
        '新原生加载测试检出反向重力；坐标轴/单位复合变换仍需扩展，不以 loaded 替代 dynamics。', False, 'retained_real_cipc'),
    'M12': bind('test_msc_loaded_matrix.py', ['test_real_loaded_matrix_preserves_tolerance_and_detects_native_faults'],
        '新原生测试允许 0.5 微米偏移、拒绝 2 微米偏移（冻结容差 1 微米）；回弹/褶皱差异仍缺成套原生验证。', False, 'retained_real_cipc'),
    'NATIVE-T08': bind('test_msc_loaded_matrix.py', ['test_real_loaded_matrix_preserves_tolerance_and_detects_native_faults'],
        '新实际加载测试覆盖重力、摩擦和居中容差；单位、重复旋转、时钟错位尚未全部覆盖。', False, 'retained_real_cipc'),
    'NATIVE-T17': bind('test_msc_loaded_matrix.py', ['test_real_loaded_matrix_preserves_tolerance_and_detects_native_faults'],
        '新增球体固定在原生 loaded 被拒；尚非一次修复同时引入另一错误的完整路径。', False, 'retained_real_cipc'),
    'X17': bind('test_cipc_native_rebuild.py', ['test_real_native_ports_and_counterexamples', 'test_real_raw_artifact_tamper_is_rejected'],
        '原生 tet/DOF 证据与摘要防篡改已实测；surface-only 替代路径继续按独立缺证据测试补核。', False, 'retained_real_cipc'),
    'X18': bind('test_inventory_mode_routing.py', ['test_real_mode_repair_preserves_failure_and_completes_full_regression'],
        '实际六布、错误 DBC 对象及正确恢复有证据；N10/缺层/调用顺序全部组合尚未闭合。', False, 'retained_real_cipc'),
    'X19': bind('test_cloth_benchmark_transfer.py', ['test_irregular_constant_velocity_and_vertex_permutation_are_not_jitter', 'test_temporal_metric_detects_motion_of_noncentral_vertex'],
        '登记的逐点物理时间指标已验证重编号不变性与非中心点运动；不声称未知重网格对应也可比较。', True),
    'X23': bind('test_proposal_access.py', ['test_actual_isolated_provider_reads_new_versions_only_through_readonly_snapshots', 'test_source_delivery_denies_unauthorized_or_stale_input'],
        '实际命名空间阻断宿主文件读取与快照写入；ID/类别/摘要/路径核对已执行，尚未证明所有复制/检索渠道无污染。', False, 'kernel_isolation'),
    'X25': bind('test_construction_recovery.py', ['test_saved_proposal_survives_crash_without_another_provider_call', 'test_call_receipt_reconciles_crash_before_budget_settlement', 'test_resume_keeps_spent_budget_and_rejected_history'],
        '构建阶段响应、拒绝和恢复预算持久化；素材/构建/solver 统一总账与真实模型账单仍未整体完成。'),
    'X26': bind('test_msc_full_window.py', ['test_actual_completed_msc_window_and_retained_history'],
        'CPU MSC 完整窗口观测开关状态/导出相同，失败尝试保留；非 GPU 同步性能验收或统计充分的通用零影响声明。', False, 'retained_real_cipc'),
}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-bindings', required=True)
    parser.add_argument('--registry', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    baseline, registry = load(args.baseline_bindings), load(args.registry)
    ids = {row['id'] for row in registry}
    if len(ids) != 147 or not set(UPDATES).issubset(ids):
        raise ValueError('expected exact original 147-item registry')
    merged = copy.deepcopy(baseline)
    merged.update(UPDATES)
    immutable_json(args.output, merged)
    immutable_json(str(args.output)+'.review.json', {'original_registry_sha256': file_digest(args.registry),
        'baseline_bindings_sha256': file_digest(args.baseline_bindings), 'reviewed_registry_ids': sorted(ids),
        'explicit_updates': sorted(UPDATES), 'meaning': 'all original obligations retained; new assertions curated explicitly; unclosed items remain visible'})
    print('Prepared 147-item reconciliation with {} explicit evidence updates.'.format(len(UPDATES)))
