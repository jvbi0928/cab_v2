# MSC 固定对象错误：诊断分流修复与独立复测

本轮获得用户批准，补齐上一轮实际暴露的“能检出、不能进入修复”的缺口。

前次失败保留在 [原测试目录](../../output/msc_native_faults_20260928_run/wrong_support)，复测使用独立的 [新目录](../../output/msc_mode_repair_20260928)。不是覆盖原结果，也不是重新评价旧报告后将它改成成功。

## 改了什么

只修改框架诊断和程序筛选的衔接，未修改 Skill 包、程序表、原生观测器、求解器或场景要求。

1. `object.inventory` 的报告附带从冻结任务复制的角色期望：数量、模式和允许的表示。原谓词参数、计算、判定不变。
2. 只有实际 FAIL 且证据充足，所有绑定身份独立完整、数量正确、对象确实存在、表示符合要求、模式为已知合法类型，差异仅为运行模式不符时，才标记 `runtime_mode_only`。
3. 原检查族仍是 `objects`，原 FAIL 和依赖阻断保留；额外明确 `investigation_family: motion`。这只说明调查方向，不证明约束选择就是根因，`root_cause` 仍为 `not_established`。
4. 程序筛选重新依据报告推导该分类，不相信任意添加的分类标签。仍需通过阶段、表示、源码能力、观测种类等原有条件，才可使用既有 `mapping.motion_binding@1.1`。
5. Agent 必须调查真实源码与原生约束，提交允许范围内的补丁。框架审核、计次、使旧证据失效，并从 loaded 开始重新跑全部阶段。

缺对象、数量错误、身份重叠、表示不符、未知或缺失模式、缺证据、旧报告无冻结期望，以及能力未核实等情况不能借这条分流获得适用程序。没有增加不受约束的通用修复入口。

这套分类不检查 MSC、C-IPC、`shell:0` 等名称。它使用场景包的角色要求和当前仓库的实际能力。名称和具体节点数只出现在下面这个原生测试及其审计中，未写入 Skill 或通用选择逻辑。方法可复用，但尚不代表所有异构仓库已通过运行验证。

## 已验证的代码路径

新增正反例与原有管线、Skill、开关、补丁账本相关测试共 **137 项通过**。包括 loaded/probe/formal 阶段的模式分流；确认原 FAIL 不变、依赖未放行、缺能力仍拒绝，并拒绝伪造 `investigation_family` 标签。

## 独立原生复测：ACCEPTED

沿用此前生成的七项资产、同一个冻结任务和同一个单一错误配置：`fixed_object_ids[0] = shell:1`。原生二进制、驱动、时间窗、物理参数、51 项必需检查、容差和预算不变。新目录由既有准备器创建，其中 `ball_offset` 只生成输入，**没有启动第二个球偏移实验**。

新加载再次观测到底层固定节点 0、第一自由层固定节点 841。初次检查仍是 1 项 FAIL、35 项依赖阻断，与旧测试一致。这次成功进入 `mapping.motion_binding@1.1`，没有降低失败标准。

当前交互式 Agent 查阅实际 `object_state`、完整约束、加载驱动和原生模式推导代码后，提交 [补丁](../../output/msc_mode_repair_20260928/wrong_support/agent_patch.json)。只修改 `/fixed_object_ids/0`，由 `shell:1` 改回冻结底层绑定 `shell:0`。不修改任务中的模式定义、不改变材料或刚度，也不改变原生约束实现。

框架审核通过，计一次修复。新候选 loaded 后 36 项 PASS，probe 后 41 项 PASS；formal 后 **51 项必需检查全部 PASS、1 项可选检查 PASS，最终 ACCEPTED**。

原生完整运行 60 步，实际时间 1.2000000000000006 秒、700 次 Newton 迭代。四次原生启动分别为错误 loaded、修复后 loaded、probe、formal；总原生执行墙钟时间 969.50 秒，含启动、原生观测和导出，不是纯求解内核时间。本轮另有一轮测试套件与 formal 并行，因此不据此做性能比较。

实际修复后的约束为：底层 `shell:0` 固定 **441 个节点**；五层自由布和球均固定 **0 个节点**。配置完全恢复到执行前声明的正确配置。错误候选未进入 probe/formal，补丁后的新候选从 loaded 重新检查，未沿用旧许可。

新的 61 份 shell OBJ、61 份 volume OBJ 和最终 VTK 共 **123/123 份文件与此前正确基线字节一致**。它们来自本轮新执行，不是复制旧轨迹。这个比较仅证明这两次已保存运行的一致性，不证明普遍确定性或物理真值。

[实际输出预览](../../output/msc_mode_repair_20260928/wrong_support/preview/index.html) 展示本次原始网格的第 0、20、40、60 帧，渲染源与图片摘要均保留；预览不代替数值判定。

## 审计与诚实边界

旧失败目录的文件摘要保存在 `previous_failure_reference.json`；[最终审计](../../output/msc_mode_repair_20260928/final_report.json) 已核对其 **154 个文件均未改变**，并确认新旧冻结实例、初始错误配置、第一次检查汇总、Skill 身份一致。新运行的输入输出摘要、补丁边界、63 条类型化记录、最终原生固定节点和 60 步完成证据均通过核验。检查器源码摘要不同，明确标识本次诊断实现变更。

本轮属于已知故障、交互式 Agent 参与的开发测试，不是盲测、Skill on/off 对照或无人值守模型评测。额外模型 API 调用为 0，不可据此声称对话 token 成本为 0；该成本接口未提供。

原测试文档描述的是当时的失败，不应回写成“当时已经成功”。新实现与测试源码归档在 `implementation_sources.tar.gz`，已与当前文件逐一核对。

审计复核命令（输出须选未存在的路径）：

```bash
python3 tools/report_msc_mode_repair.py \
  --root output/msc_mode_repair_20260928 \
  --output /tmp/msc_mode_repair_audit_fresh.json
```

## 全量回归

完整仿真运行期间的一轮回归为 760 passed、1 skipped、6 条已有依赖警告，耗时 177.99 秒。跳过项为当时尚未完成的本次原生复测证据检查，不伪装成通过。

仿真和独立审计完成后，启用该检查重新运行全量回归，结果为 **761 passed、0 failed、0 skipped、6 条已有依赖弃用警告，194.04 秒**。见 [最终 JUnit 报告](../../output/msc_mode_repair_20260928/final_tests.xml)。其中既核验旧原生案例仍是当时的 FAIL，也核验新独立案例经过一次受控修复后 ACCEPTED。命令：

```bash
CBA_NATIVE_TEST_ROOT=output/cipc_native_20260924_CQ3UqC \
CBA_CONTACT_CALIBRATION_ROOT=output/msc_contact_calibration_20260926_xc4dVv \
CBA_FULL_WINDOW_ROOT=output/msc_full_window_20260926_ADdNCj \
CBA_CLOSED_LOOP_ROOT=output/msc_closed_loop_20260927 \
CBA_ALL_GENERATED_ROOT=output/msc_all_generated_20260928 \
CBA_NATIVE_FAULT_ROOT=output/msc_native_faults_20260928_run \
CBA_MODE_REPAIR_ROOT=output/msc_mode_repair_20260928 \
CBA_RUN_BLENDER_TESTS=1 \
python3 -m pytest -q --junitxml=/tmp/msc_mode_repair_tests_fresh.xml
```
