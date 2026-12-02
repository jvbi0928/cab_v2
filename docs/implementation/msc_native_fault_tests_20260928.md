# MSC 原生故障发现与受控修复测试（2026-09-28）

用户批准对成功场景植入位置/固定对象错误，测试是否能发现并修复。

证据根目录：[msc_native_faults_20260928_run](../../output/msc_native_faults_20260928_run)。基线为上一轮七项素材全部生成的 [msc_all_generated_20260928](../../output/msc_all_generated_20260928)。本轮有意复用这批已生成资产，保证变量只来自映射错误；不是重新声称制作了一套素材。

## 测试范围和诚实边界

本轮新增 [原生故障注入驱动](../../tools/msc_fault_driver.py)，它提供两个显式配置入口：原生 loader 的初始平移、整对象 DBC 的目标 ID。它真实调用 C-IPC，原生观测从实际节点、单元和约束生成，没有替换观测器或伪造检查结果。

这是为了制造可控、可定位的输入错误。原成功驱动仍保持世界资产单位变换、按 static 对象固定的行为，没有被改成另一套配置接口。因此结论限定为“框架在这个真实原生故障夹具上的表现”，不能声称任意驱动源码错误都可通过 JSON 补丁修复。

任务实例、51 项必需检查、容差、物理参数、Skill 内容、求解器二进制均沿用基线。新增源文件和精确可写字段在运行前登记。每个案例独立输出、独立预算；错误输入、失败输出和修复记录都保留。

故障由当前工程操作者植入，当前交互式 Agent 也知道测试意图，因此**不是盲测、不是无人值守模型基准、不是 Skill on/off 效果证明**。修复提案经实际邮箱上下文提交，框架审核、写入、计次和重新执行。未知的对话 token 成本不记为零。

准备阶段曾生成 `output/msc_native_faults_20260928`，发现源码锚点需要精确指定原生提取函数后，保留该目录而另建 `_run` 目录。前者未启动求解器，不计为一次物理实验，也不删除或伪装成成功试验。

## 预先植入的两个错误

| 案例 | 单一错误 | 预先许可的修复范围 |
|---|---|---|
| ball_offset | 球的原生初始 X 平移额外增加 0.2 m | 仅 `/translations/volume:0/0` |
| wrong_support | 固定对象由 `shell:0`（底层）错绑到 `shell:1`（第一自由层） | 仅 `/fixed_object_ids/0` |

两者均先执行 loaded 初始化，只有当前阶段检查满足后才可进入 probe / formal。完整窗口仍是 60 步、1.2 秒，不因为错误测试而缩短；每例仍最多三次修复、六次原生启动、4200 秒原生预算。

## 球偏移：已发现、已修复、完整重跑通过

首次实际加载：34 项到期必需检查 PASS、2 项 FAIL。横向中心误差恰为 0.2 m；完整材料点检查发现球最大位置误差约 0.200000006 m，其他对象和拓扑匹配。

另行直接比较所有 1331 个原生球节点与输入 VTK：每个点的差均为 `[0.2,0,0]`。这与源码读取 `translations['volume:0']` 后调用 `add_object_3D` 的路径一致，不仅是根据故障标签猜原因。

框架将两个空间失败都路由到 `mapping.world_transform@1.2`。当前 Agent 阅读真实反馈、原始节点与源码后提交 [补丁提案](../../output/msc_native_faults_20260928_run/ball_offset/agent_patch.json)：只将 X 的额外平移由 0.2 改为 0。

框架审核通过并计一次修复，未修改网格、材料、重力、摩擦、dt、阈值、窗口或其他配置。原错误候选没有进入 probe/formal。新候选从 loaded 重跑：36 项 PASS，probe 后 41 项 PASS；formal 后 **51 项必需检查全部 PASS、1 项可选检查 PASS，最终 ACCEPTED**。

完整原生重跑 60 步，实际时间 1.2000000000000006 秒，700 次 Newton 迭代。原生启动共 4 次（错误 loaded、修复后 loaded、probe、formal），修复 1 次，Agent 调用 1 次。各次原生执行总耗时 965.93 秒，其中 formal 为 953.91 秒；这个时间不包含全部框架审计或交互等待。

修复后的配置与运行前声明的正确配置摘要完全一致。将新执行的 61 份 shell OBJ、61 份 volume OBJ、1 份最终 VTK 与上一轮成功执行逐文件比较，**123/123 字节相同**。这些文件来自独立原生执行，而非复制旧输出。这里只证明这两次已保存执行的一致性，不宣称普遍确定性或物理真值。

固定底层最大节点漂移为 0；球与顶层布第一次采样阳性接触为约 0.58 秒。对应 [实际四帧预览](../../output/msc_native_faults_20260928_run/ball_offset/preview/index.html) 使用这次新执行的原始网格，帧 0、20、40、60；渲染源网格和图片均留有摘要。预览只是辅助观察，不代替验收检查。

## 固定对象错误：发现，但当前修复入口被阻断

真实原生约束：底层 `shell:0` 选中了 **0 个节点**；第一自由层 `shell:1` 的 **841 个节点被固定**。观测器据此报告底层 `free_dynamics`、第一层 `static`，其余对象身份和表示存在。

`loaded_objects_and_modes` 判 FAIL；依赖它的 35 项检查成为 UNAVAILABLE，其中包括 `loaded_whole_base_constraints` 和 `loaded_free_components_unpinned`。这 35 项不是数据一定缺失：底层/第一层的完整约束数据实际上已输出，状态来自依赖阻断。

当前修复程序按检查族筛选。唯一 FAIL 属于 `objects`，现有程序覆盖 spatial/boundary/motion/interaction，因此没有可用修复程序。实际结果：**FAIL，原生启动 1 次，修复 0 次，Agent 调用 0 次**。许可字段虽然存在，也没有越过筛选器直接修改。

这不是漏检，也不是将正常仿真误判；是一个真实的诊断/修复衔接缺口。失败记录原样保留，没有手工改成正确值后写成“自动修复成功”。

## 总体结论与证据

**两个错误均被发现，一个完成受控修复闭环，一个因诊断路由缺口停止。不能写成“两个故障都已自动修复”。**

[机器可读审计报告](../../output/msc_native_faults_20260928_run/final_report.json) 检查了实际输入资产、原生输出完整清单与文件摘要、检查报告与事件摘要、生产来源绑定、补丁边界、运行计数和记录引用。球偏移案例核验 63 条类型化记录，固定对象案例 58 条。两个案例均未让错误候选进入 probe/formal。

可复核命令：

```bash
python3 tools/report_msc_native_faults.py \
  --root output/msc_native_faults_20260928_run \
  --output /tmp/msc_native_faults_audit_fresh.json
```

输出文件须选尚不存在的路径，避免覆盖已有证据。本轮新增测试代码归档见 `output/msc_native_faults_20260928_run/test_sources.tar.gz`，与当前对应源文件已逐一核对。输入合同单测与真实原生证据测试分别标注；合同单测不冒充仿真测试。

## 回归测试

本轮全量回归：**735 passed，0 failed，0 skipped，6 条已有依赖弃用警告，176.54 秒**。留存 [JUnit 报告](../../output/msc_native_faults_20260928_run/final_tests.xml)。真实故障测试明确断言固定对象案例仍为 FAIL、未发生修复，故测试套件全通过不等于两个原生案例均修复成功。

```bash
CBA_NATIVE_TEST_ROOT=output/cipc_native_20260924_CQ3UqC \
CBA_CONTACT_CALIBRATION_ROOT=output/msc_contact_calibration_20260926_xc4dVv \
CBA_FULL_WINDOW_ROOT=output/msc_full_window_20260926_ADdNCj \
CBA_CLOSED_LOOP_ROOT=output/msc_closed_loop_20260927 \
CBA_ALL_GENERATED_ROOT=output/msc_all_generated_20260928 \
CBA_NATIVE_FAULT_ROOT=output/msc_native_faults_20260928_run \
CBA_RUN_BLENDER_TESTS=1 \
python3 -m pytest -q --junitxml=/tmp/msc_native_faults_tests_fresh.xml
```

## 待决的后续修改

建议增加严格的“仅运行模式不符”诊断分流：只有身份、数量、表示齐全，且原生模式确实违反冻结要求时，才进入有源码能力支撑的模式/约束调查。对象丢失、身份混淆或表示错误不能混入这条路径。

保持所有原有验收条件、数值阈值和保护字段不变，不把 `loaded_objects_and_modes` 改成 PASS，也不忽略它的失败。修复必须仍来自真实源码/约束证据，经过白名单补丁，并重新跑全部阶段。

这项变更已经向用户单独提出。本轮尚未获得答复，不擅自修改现有检查或 Skill 来使故障测试“全绿”。若批准，先为诊断分流补充正反例测试，再另建独立目录重测固定对象案例；当前失败证据继续保留。
