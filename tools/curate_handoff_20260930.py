"""Explicit reviewed updates to the original 147 obligations; no inferred PASS.

Only refreshed evidence/notes, not edits to original requirements or results.
Run build_handoff_evidence against a fresh locked JUnit suite afterwards.
"""
import argparse
import copy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from clothbenchagent.contracts.strict_io import load
from clothbenchagent.contracts.scene_package import immutable_json,file_digest
from tools.curate_handoff_20260928 import bind


UPDATES={
 'GEN-T07':bind('test_generated_tet_sphere.py',['test_generated_mesh_audit_rejects_actual_corruption'],
     '实际生成体网格的退化/重复/坏索引反例有测试；尚非所有资产格式与生产出口的错误定位矩阵。'),
 'GEN-T12':bind('test_managed_workflows.py',['test_recipe_dependency_invalidation_does_not_reuse_outputs'],
     '依赖闭包会使旧资产/区域失效；具体分辨率改变后重新映射区域的完整原生链仍缺专项。'),
 'GEN-T17':bind('test_scene_package_extended.py',['test_T29_rigid_sequence_conversion_and_deformation_rejection'],
     '显式表示适配拒绝用刚体变换替代形变；非完整自然语言到原生形变序列实验。'),
 'GEN-T18':bind('test_scene_package_pipeline.py',['test_T31_free_dynamics_cannot_be_animation'],
     '模式谓词拒绝播放替代自由动力学；生成器到原生播放接口负例仍需补。'),
 'GEN-T19':bind('test_managed_workflows.py',['test_real_blender_failed_intent_then_corrected_materialization'],
     '实际 Blender 导出回读检出不符并重新制作；尚非内存对象正确而导出器单独损坏的故障注入。',False,'real_blender'),
 'GEN-T21':bind('test_managed_workflows.py',['test_actual_wall_overrun_is_retained_and_not_promoted'],
     '工具耗时超限保留失败并阻止成功；磁盘硬配额及所有工具崩溃窗口仍缺完整验证。'),
 'GEN-T24':bind('test_managed_workflows.py',['test_managed_production_cannot_redefine_task_or_expand_recipe_authority'],
     '制作纠偏不能改任务或扩权；修好一项同时破坏另一项的真实生成工具反例仍待补。'),
 'GEN-T34':bind('test_proposal_access.py',['test_actual_isolated_provider_reads_new_versions_only_through_readonly_snapshots','test_source_delivery_denies_unauthorized_or_stale_input'],
     '真实隔离与授权文件快照阻断路径越权；不能保证授权文本内部没有被复制的私有标签。',False,'kernel_isolation'),
 'GEN-T36':bind('test_managed_workflows.py',['test_managed_production_cannot_redefine_task_or_expand_recipe_authority','test_provider_factory_and_reopening_cannot_reset_budgets'],
     '阶段内语义/预算不能重置；冻结仿真后返回上游的新版本工作流仍未整体实现。'),
 'GEN-T37':bind('test_msc_from_zero.py',['test_real_model_fresh_assets_native_full_window_and_token_accounting'],
     '真实模型配方、七个新资产、真实构建和 60 步原生输出完成且身份闭合；只关闭该开发 MSC 下游接收义务，不升级正式科学协议。',True,'retained_real_cipc'),
 'GEN-T38':bind('test_scene_package_extended.py',['test_T33_poor_solver_metric_not_automatic_mapping_patch','test_timeout_archived_as_execution_error_not_mapping_failure'],
     '数值差/超时与映射修复分离并留档；不是模型自主处理所有数值失败的实验证明。'),
 'NATIVE-T01':bind('test_scene_package_pipeline.py',['test_T01_draft_and_missing_defaults','test_T05_T06_coverage_and_predicate_gap'],
     '缺参数/版本在准入阻断；这是冻结协议入口实测，不是新原生运行。',True),
 'NATIVE-T02':bind('test_msc_completion_evidence.py',['test_actual_boundary_matrix_and_two_normal_full_windows'],
     '原生入口检出资产摘要不符并拒绝加载；缺观测与场景 FAIL 分开；不是所有格式替换均已测试。',False,'retained_real_cipc'),
 'NATIVE-T13':bind('test_msc_completion_evidence.py',['test_actual_boundary_matrix_and_two_normal_full_windows'],
     '正常与 0.5 微米合法偏移均执行完整 60 步；仍非任意褶皱、重分辨率或回弹差异的误判率。',False,'retained_real_cipc'),
 'NATIVE-T21':bind('test_managed_workflows.py',['test_managed_production_cannot_redefine_task_or_expand_recipe_authority','test_provider_factory_and_reopening_cannot_reset_budgets'],
     '重开已有记录不能刷新预算；上游新版本/新任务的完整受控回退流程仍待实现。'),
 'T17':bind('test_capability_operations.py',['test_missing_skill_capability_allows_readonly_investigation_but_no_patch'],
     '能力不足时有限只读调查，即使模型提出补丁也不执行；不自授新能力。',True),
 'T27':bind('test_msc_interface_repair_evidence.py',['test_new_build_and_three_genuine_model_repairs_with_old_failures_retained'],
     '真实模型对三个原生模式故障给出并执行补丁，完整 60 步回归、原提案和失败费用保留；非盲测泛化结论。',True,'retained_real_cipc'),
 'M02':bind('test_scene_package_extended.py',['test_complete_runtime_inventory_absence_is_failure'],
     '完整运行时清单缺对象判 FAIL；少层/重复层真实 CIPC 专项仍缺。'),
 'M12':bind('test_msc_completion_evidence.py',['test_actual_boundary_matrix_and_two_normal_full_windows'],
     '合法偏移正常组从 loaded 扩到完整 60 步通过；未估计真实误判率，未覆盖任意外观变化。',False,'retained_real_cipc'),
 'M14':bind('test_msc_completion_evidence.py',['test_actual_boundary_matrix_and_two_normal_full_windows'],
     '实际运行缺观测不伪造物理 FAIL，资产摘要错误保留执行失败；全部旧帧/坏解析分类仍依赖独立测试。',False,'retained_real_cipc'),
 'M22':bind('test_msc_render_components.py',['test_semantic_object_ids_use_native_representation_not_prefix','test_component_evidence_mismatch_is_rejected','test_cross_component_face_is_rejected'],
     '渲染按真实原生组件身份分配几何，拒绝跨组件面与错误证据；尚无故意用期望轨迹渲染代理的完整反例。'),
 'X03':bind('test_msc_completion_evidence.py',['test_actual_formal_receipt_resume_does_not_repeat_solver_or_model'],
     '真实 formal 进程完成后父流程中断，回执恢复后验收通过；只启动 loaded/probe/formal 共三次。其他补丁窗口沿用既有测试，不声称求解器中途 checkpoint。',True,'retained_real_cipc'),
 'X24':bind('test_msc_completion_study.py',['test_predeclared_denominators_and_counterbalanced_pairs','test_report_counts_not_run_and_dispatch_failure_separately'],
     '明确计划分母，未执行和无终态启动失败分开，不把未知用量写成完整零费用；各类指标的全实验统计仍需继续核对。'),
 'X25':bind('test_execution_budget.py',['test_leaf_roles_share_one_total_and_replay_does_not_double_charge','test_unknown_crash_keeps_reservation_and_blocks_other_roles','test_completed_solver_crash_recovers_without_duplicate_execution'],
     '素材/提案/solver 已共用持久总账，真实模型用量另有原始回执。未知中断保留预留而非归零；全部跨阶段故障与独立账单尚未闭合。'),
}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry',required=True)
    parser.add_argument('--baseline-bindings',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    registry=load(args.registry)
    ids={r['id'] for r in registry}
    if len(ids)!=147 or not set(UPDATES).issubset(ids): raise ValueError('original 147 obligations required')
    merged=copy.deepcopy(load(args.baseline_bindings)); merged.update(UPDATES)
    immutable_json(args.output,merged)
    immutable_json(args.output+'.review.json',{'original_registry_sha256':file_digest(args.registry),
        'baseline_bindings_sha256':file_digest(args.baseline_bindings),'reviewed_registry_ids':sorted(ids),
        'explicit_updates':sorted(UPDATES),'scope':'review of all original expected assertions; unchanged partial/not-run claims retained'})
    print('Prepared {} explicit updates; no tests/results inferred.'.format(len(UPDATES)))
