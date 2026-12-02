# ClothBenchAgent 技术交接 v1.0：本轮实施与测试报告

日期：2026-09-24。结论：**已经修改真实代码并完成本轮回归，但整个交接规格尚未实现完成。本文是阶段性交付，不是“全部完成”报告。**

后续授权增量：作者已批准 C-IPC 最小只读绑定和独立重建。现已构建成功、完成真实短步正反例与 563 项全回归，详见 [C-IPC 原生实测报告](cipc_native_20260924.md)。下文测试数量、147 项统计及“尚未获答复”描述保留为授权前的历史状态；当前不再存在这项授权阻塞。

## 1. 依据、基线与保护边界

实际收到的压缩包是 `/home/gts/下载/ClothBenchAgent_完整技术交接_v1.0_20260924.zip`。已通读当前 00–06 文档、147 项登记及相应实现资料，以当前规格为准，没有退回旧版设计。

仓库：`/home/gts/ClothBenchAgent`，基线 HEAD `d8c4419dbad476e756a7f4b6af792255912c4a35`。工作区原先就有大量修改，包括旧包删除和新包未跟踪；已保留。改动前备份、原交接包、测试、中间失败现场均在 [证据目录](../../output/handoff_v1_20260924_AoKI4q)。

本轮没有：改求解器物理核心、调整科学阈值来通过、把自由弹性球改成动画、调用付费模型、上传私有数据、对外发布、创建 Git 提交或推送。C-IPC 源码绑定修改和独立重编译已询问权限，但尚未获答复，因此未实施。

## 2. 已实际实现的部分

| 工作 | 真实落点与效果 | 仍需注意的边界 |
|---|---|---|
| 严格输入与记录 | `contracts/strict_io.py`、`contracts/records.py`：拒绝重复键/非有限数字、限制数据和路径；S/T/X/C/R/O/Q 类型记录及引用图校验 | 旧协议扩展字段和旧候选路径哈希没有全量迁移；旧结果的缺失来源不补造 |
| 分轴状态 | `scene_verifier/states.py`、`checks.py`：区分未到阶段、依赖阻断、判定、能力、执行和终止原因 | 保留历史 status；没有把旧结果批量改为新版 PASS |
| 三次共享修复与恢复 | `ledger.py`、`session.py`：SQLite 预占、幂等回执、跨进程锁、候选快照、许可失效、部分写入回滚、显式 resume | 不支持未经核实的原生 checkpoint 续跑；崩溃后无法确认子进程/模型费用时保守阻断 |
| 通用检查 | `temporal_checks.py`、`geometry_checks.py`：按物理时间统计接触比例、逐对观测覆盖、逐自由度约束、运行时网格有效性 | 要求真实观测；合成夹具不证明某个原生接口可用 |
| 非有限数分类 | `runtime-numeric-state-csv-v1` 与 `numerical.finite_state`：来源已登记的 NaN/Inf 为数值违反，坏数据/解析溢出为工具错 | 只适用于明确冻结的导出编码和字段，不把旧 CSV 错误自动重判；C-IPC 导出尚待接入 |
| 真实场景制作 | `scene_production.py`、`production_blender.py`：有来源的原子要求、实现/验证双出口、类型化配方 DAG、真实 Blender、导出回读、独立意图记录、作者确认登记 | 目前接受结构化提案和独立审计记录；还不是完整自动自然语言生成/纠偏服务 |
| 资产格式 | `asset_formats.py`：受限 OBJ、legacy ASCII VTK tet4、Gmsh 2.2 ASCII tet4、ARCSim 几何、NPZ 运动序列；区域双射、拓扑、UV/缝合保留 | 高阶元素/未登记语义明确拒绝；没有宣称支持任意 meshio 格式或通用体网格生成 |
| Skill 0.5.0 | 更新现有 scene-mapping 主入口和 SK-A/B/C 程序卡；初建也消费，按阶段/表示/版本/能力/证据筛选；保留开关 | 按 skill-creator 的结构要求把触发与流程放主入口、细节放程序卡；不是答案库，也不自行授予 PASS |
| MSC 草案 0.3.0 | 五对相邻布层的完整观测设为强制检查，零接触仍为合法完整数据；接触发生本身继续仅作诊断 | 仍为草案，18 项已绑定检查不等于全部科学义务；没有登记成正式可执行任务 |
| 评估基础 | `evaluation/campaign_v1.py`：计划表、配对/划分约束、独立标签入口、全计划分母、缺失成本、簇级统计、访问文件审计 | 没有实际跑完 E1–E7；访问清单不是操作系统隔离 |

主要入口已经接入 `python3 -m clothbenchagent scene-package`：新增 `produce`、`register-production`、`resume`、`campaign-summary`；原有 build/run/replay 等路径继续保留。

可审查的 [实际代码差异](../../output/handoff_v1_20260924_AoKI4q/changes_final/source.diff) 和 [逐文件前后哈希](../../output/handoff_v1_20260924_AoKI4q/changes_final/changes.json) 对比的是本轮改动前备份，不是把用户已有未提交修改算作本轮成果。

## 3. 实际测试，不混算证据等级

| 执行 | 结果 | 证据 |
|---|---|---|
| 修改前全回归 | 519 passed，41.16 秒 | [baseline_tests.xml](../../output/handoff_v1_20260924_AoKI4q/baseline_tests.xml) |
| 修改后全回归 | **556 passed，3 skipped，6 warnings，63.91 秒** | [final_tests.xml](../../output/handoff_v1_20260924_AoKI4q/final_tests.xml) |
| Blender 专门测试集 | **6 passed，1.78 秒**；其中 3 条是真实 Blender 集成，另 3 条为制作契约单测 | [blender_final.xml](../../output/handoff_v1_20260924_AoKI4q/blender_final.xml) |
| Skill 校验 | `Skill is valid!` | 官方本地 quick_validate 程序实际执行；只证明 Skill 结构 |
| ARCSim 开发现实探针 | 原生 simulateoffline + 原生 generate 均退出 0；0 / 0.04 / 0.08 秒三帧几何回读成功 | [probe_report.json](../../output/handoff_v1_20260924_AoKI4q/arcsim_probe_03/probe_report.json) |
| C-IPC 只读接口探针 | 原生模块缺观测绑定、Vector4i 不能索引；默认导入还有链接错误 | [cipc_bindings_probe.json](../../output/handoff_v1_20260924_AoKI4q/cipc_bindings_probe.json) |

默认回归跳过的 3 项就是需要显式开关的 Blender 集成，均已在专门测试集实际通过。两个测试集有重叠，不能简单相加当成独立测试数量。6 条警告来自当前 Python 3.7 依赖的弃用提示，没有为消除警告擅自升级环境。

真实 Blender 场景包括矩形布与球体、带孔环形布与两圈规定运动、复用 ARCSim 已初始化 T 恤；实际文件、独立审计夹具、日志在 [blender_final](../../output/handoff_v1_20260924_AoKI4q/blender_final)。实际成衣保留 330 个顶点、604 个三角面、426 个 UV 坐标和缝合对应。测试作者确认不是 MSC 科学协议确认。

ARCSim 只验证了它自己支持的短时布片任务及原生几何导出，不是自由体积球 MSC，也不证明有效约束或逐对接触已经可观测。不把它称为跨仓库闭环完成。

## 4. 147 项验收对账

最终统计：**39 PASS、70 PARTIAL、38 NOT_RUN；108 条尚未完整关闭。**

- PASS：人工核对的该条断言在指定范围内有实际通过证据，范围可能只是单元夹具，不能上升为真实仿真或整个工作包完成。
- PARTIAL：有相关测试/实现，但缺少该条要求的完整路径或真实原生证据。
- NOT_RUN：尚无足够的对应执行记录，不代表代码一定不存在。

完整 [逐行表](../../output/handoff_v1_20260924_AoKI4q/acceptance_evidence.md) 和 [机器可读证据](../../output/handoff_v1_20260924_AoKI4q/acceptance_evidence.json) 保留测试节点、参数化样例、JUnit 与源码哈希。没有用测试名的 T 编号自动推断通过，也没有修改原交接包中的登记状态。39 条不是本轮新增条数，其中包含原有功能本轮重新验证的条目。

[final_code_lock.json](../../output/handoff_v1_20260924_AoKI4q/final_code_lock.json) 记录 230 个源码/测试/工具相关文件身份，摘要 `991a1993f2deafc98f9d41fa4d578682c1fa383a3f1a8a1666a31a1a2ae06bf3`。这是本轮测试代码锁，不是完整部署依赖锁或发布许可证明。

## 5. 尚未解决的问题和缺失

只列尚未解决项。已修复的中间报错不列为你的待办。

### 需要权限或协议决定的 3 组事项

1. **C-IPC 最小只读绑定修改与独立重编译授权。** 已激活 IPC 环境实际验证：直接 import 报 `undefined symbol: zgemm_`；仅对子进程预加载系统 OpenBLAS 可导入，但 `CBA_Runtime_Snapshot`、`CBA_Reset_Observation` 均不存在，`Vector4i` 不可索引。推荐批准只读绑定、正确链接及独立构建目录，不覆盖当前二进制、不修改物理核心。临时预加载只是诊断，不作为正式数值后端锁。
2. **MSC 科学参数与预算冻结。** 仍有 15 个无默认必需参数、4 个预算未填写；详见 [最新准备度清单](../../output/handoff_v1_20260924_AoKI4q/msc_readiness_final.md)。不能让你盲填数值：实现者应先完成原生量来源审计及独立开发校准，再提交数值、来源、误差依据供确认。4 个预算为 solver 次数/秒数、agent 次数/秒数。
3. **正式实验和发布边界。** E1–E7 的计划规模、模型费用/数据外发、独立标注与发布范围需要冻结；当前未调用外部模型、未发布。可以继续本地无付费工程实现，不需要以此为由停下全部工作。

### 仍由实现者负责的 8 组工程工作

这些不是“等作者确认”的替代说法，也不是需要你自己写的代码。

| ID | 未完成工作 | 阻断位置 | 最小后继动作 |
|---|---|---|---|
| ENG-01 | 自动自然语言提案与独立审计提供方；制作纠偏/重试总账；参数变化后的依赖重物化和缓存 | W02–W03 | 在现有 typed 制作链上接可审计 provider、独立制作 ledger；先用录制提案做正反例，不产生付费调用 |
| ENG-02 | 新旧契约完整严格字段策略、集合语义摘要与绝对路径剥离迁移 | W01 | 新版本 loader 与兼容分派；保持旧记录身份，新增可迁移的语义摘要，不改历史结论 |
| ENG-03 | C-IPC O1/O2/O3 原生闭环、绑定/链接修复、插桩无影响验证 | W04、W08 | 授权后独立编译，先 t=0，再短步；同时保留未插桩对照，不以源码存在代替可调用性 |
| ENG-04 | MSC 余下 5 个工程要求绑定，以及正常零修复/合法修复/证据不足/运行失败四条真实路径 | W05、W08 | 实际旋转/支撑范围/重力/材料时间步/体球初态绑定，检查参数一一追溯到冻结 T |
| ENG-05 | 检查器更多完整边界例、时变 DOF 与原生非有限状态导出、恢复后的子进程/费用对账 | W05、W07 | 增加独立反例与故障矩阵；未知进程不重启、不退款、不伪造数值违反 |
| ENG-06 | E1–E7 原始产物统一导入、定位指标、全过程成本、真实访问隔离/读取追踪、正式独立评测 | W10 | 先实现不依赖本系统 metadata 的 importer 与 fixture，失败/超时/取消都保留在计划分母 |
| ENG-07 | 第二仓库同任务构建与修复闭环 | W09 | 选双方实际支持的共同布片任务，冻结共同协议后验证；不能要求 ARCSim 冒充自由体积球能力 |
| ENG-08 | 完整依赖/工具锁、逐资产许可发布门禁、受限资料分离、干净环境复现 | W11 | 实现发布审计和本地可重放打包；许可不明拒绝打包，不先编公开下载地址 |

15 个未冻结参数是：`alignment_tolerance`、`probe_end_seconds`、`formal_end_seconds`、`max_sample_gap`、`time_tolerance`、`layer_gap_minimum`、`layer_gap_maximum`、`base_drift_tolerance`、`motion_center_definition`、`probe_downward_minimum`、`probe_downward_maximum`、`contact_metric`、`contact_threshold`、`contact_start_seconds`、`max_contact_sample_gap`。这不是 15 项都要求作者现在直接选值；来源调查和校准首先属于实现者的工作。

## 6. 下一步与复现

优先顺序和每步退出条件见 [继续实施方案](handoff_v1_continuation.md)。复跑本轮测试的命令见同文。要继续真实 MSC 主线，目前最直接需要的是第 1 项只读绑定与独立编译授权。

当前可证明的是：多项 L1 工程控制已工作，部分 L2 真实资产制作已工作；**未达到完整 C-IPC MSC 的 L3，更未达到 L4/L5 泛化与独立研究评价完成。**
