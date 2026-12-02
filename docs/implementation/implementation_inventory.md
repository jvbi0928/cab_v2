# 技术交接 v1.0 实施盘点（2026-09-24）

当前仓库 `/home/gts/ClothBenchAgent`，main，HEAD `d8c4419dbad476e756a7f4b6af792255912c4a35`。
大量既有未提交修改（含旧包删除及新包未跟踪）属于用户；保留，不回退到交接包旧基线，不重命名。
原交接包保存于本轮 output/handoff_v1_20260924_AoKI4q/source；503 项文档检查通过，仅为交付完整性。
修改前备份 framework_before.tar.gz；基线 pytest：519 passed，6 条依赖弃用警告，41.16 秒。

## 生产者 / 校验者 / 消费者 / 导出

| 字段或实体 | 当前生产者 | 校验/消费 | 待补 |
|---|---|---|---|
| S / 冻结 T | contracts/scene_package.py | instantiate_task / SceneConstruction / SceneSession | 制作来源、原意审计、严格通用记录 |
| 初始 C | scene_construction.py | capability_graph/adapter_check.py / session | 候选快照与恢复 |
| R / O | session.py / observations.py / native_cipc.py | checks.py / predicates.py | 原生二进制接口实测、发布封存 |
| Q / permit | checks.py / session.py | session / run_card / evaluation | 显式分轴状态、事务原子失效 |
| 修复提案 | agent_run.py + Skill | skill_handoff.validate_patch | 持久化幂等、并发和崩溃恢复 |
| 制作配方 | 尚无 typed 生产链 | 新 scene_generation 薄层 | DAG、Blender、实际回读、审计与发布 |
| 计划及评价 | evaluation 多模块 | 当前汇总主要以已有 run_dir 为入口 | 全计划分母、独立标签/访问锁 |

## 环境与实施边界

- 核心 Python 3.7 保持兼容；Blender 4.5.4 LTS（b3efe983cc58）独立后台；C-IPC 激活 IPC 环境。
- 已核对 Blender background/factory-startup/disable-autoexec/python-exit-code/offline-mode 本地 help。
- 不更改物理核心；只读原生绑定/导出改动及独立编译已向用户单独询问，获准前不实施。
- 无实际账号/挂载隔离时只声明防误操作，不宣称能抵御同用户任意代码攻击。
- 不调用付费模型、不上传私有源码、不安装外部依赖、不发布/推送仓库。
- 现有 0.2.0 MSC 的参数/预算缺口保持可见；不能用夹具阈值授予正式运行许可。

## 版本迁移

保留旧包 1.0 和 frozen-scene-v1 语义；新增 handoff-record-v1 通用来源记录及分轴状态。
旧报告的 status 不覆盖，新增 axes 给出明确版本映射。新版谓词用新 ID 或显式 1.1，不改变旧冻结谓词。
原交接的147项登记只读；另建本轮执行记录，注明单元/真实工具/真实solver/独立评价，不自动把同名测试当完整验收。

## 实施顺序

W01 严格数据/引用与状态；W07 持久化事务及安全恢复；W02/03 真实制作与回读；W05 通用检查补齐；
W06 Skill 程序前提与回归；W04 依授权验证原生观测；W08/09 在已批准协议下真实运行；
W10/11 完整计划、独立评价、许可/发布校验及可继续记录。缺数值只阻断有关正式实例。
