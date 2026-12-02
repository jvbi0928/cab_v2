# MSC 工程补齐：当前文件交付、构建恢复、原生反例与验收重核

## 本轮实际完成的范围

继续执行用户批准的六类后续工作，优先完成不依赖模型服务的工程部分。没有将六类整体标为完成，也没有发起额外模型 API 调用。

“真实模型接入”是指框架自动把代码与反馈发送给大语言模型，由它现场产生提案。固定测试程序返回已知修正可以验证管道，但不证明模型自行诊断成功；当前对话中的交互式分析也不等于框架已经无人值守运行。

本轮新增：

1. 受控交付当前候选代码/配置的只读副本，真正放进隔离进程。
2. 构建调用持久预算、响应保存、断点恢复，以及恢复后向现有原生运行流程交接。
3. 六个新 C-IPC 原生加载案例，含正确场景、容差边界和错误物理/约束配置。
4. MSC 七资产协议审阅稿，完整保留现行工程参数与 52 项检查，不自动批准正式协议。
5. 对原始 147 项义务重新关联当前测试，显式更新 18 项证据绑定；未覆盖的部分继续保留缺口。

旧 `managed_workflows_20260928*`、全部历史 MSC 输出及原始交接文件不覆盖。新结果分别位于 `output/engineering_completion_20260928` 和 `output/msc_loaded_matrix_20260928`。

## 当前文件如何交给提案程序

新增 `proposal_access.py`。构建与修复的所有者在调用前从自己的输入清单提取 `source_inventory`，记录当前文件类别、路径、长度和 SHA-256，不允许提案程序自行列出想读取的路径。

新配置版本为 `isolated-proposal-command-v2`，在原有 v1 全部字段之外增加：

```json
{
  "candidate_access": {
    "repository_root": "/明确批准的仓库绝对路径",
    "file_ids": {"config": "config", "driver": "source"},
    "max_file_bytes": 1048576,
    "max_total_bytes": 2097152
  }
}
```

这些数值仅为接口示例，实际实验需要所有者冻结预算。只支持显式指定的 `source` / `config` ID，不自动暴露可执行文件、网格、私有标签或整个目录。初始构建尚不存在的候选文件不会虚构；在后续修复中才由当前输入清单提供。

调用前再次检查：仓库匹配、类别匹配、路径不能越界或走软链接、文件不能位于提案账本或 Skill 原目录、大小受限、内容与调用前所有者摘要一致。随后生成每次独立的快照，并只读挂载为 `/inputs/<file_id>`。

上下文中的 `source_view.files` 告诉提案程序副本位置、真实仓库相对路径和摘要。读代码使用副本位置，提交原因证据使用真实相对路径与摘要。Skill 仍单独按 on/off 挂载，不能借文件副本接口绕过。

所有者原上下文与实际交付上下文分别保存。账本/父流程绑定原上下文；服务用量绑定实际交付上下文。修改后的文件只进入下一次快照，不改变上一轮提案看过的内容。

真实内核测试验证了：能读到授权的当前版本、不能写只读副本、不能借原路径读宿主候选文件；下一次看到修改后的新版本，旧快照保持原内容。另以明确标注的合成提案和合成运行进程测试了 on/off 两个分支的构建—失败—修复—重新检查路径。这不是 Skill 效果实验或真实大模型能力测试。

边界：这里阻止的是未授权路径访问，不会自动判断已授权源码里是否藏有标签副本。检索、外部缓存、联网目标和凭据供应的完整审计仍待补。

## 构建阶段怎样恢复

`SceneConstruction` 新建 `construction_budget`，提案调用前持久化预留调用次数和时间。返回的提案、调用回执、接纳结果分别保存。成功、失败、拒绝与中断不通过重启清零。

新增 `SceneConstruction.resume` 和命令：

```bash
python3 -m clothbenchagent scene-package resume-build \
  --output /已有构建目录 --execute --run-after-build \
  --proposal-command /授权的提案配置.json
```

若已有可复用响应且不需要新调用，可以不提供 `--proposal-command`。需要新提案而没有 provider 时，明确停止，不虚扣一次模型调用。

已验证的中断点：

- 提案已返回、尚未生成候选文件：复用已保存响应，不重复调用。
- 只写出部分候选文件：逐字节核对已写文件，仅补未写部分；出现额外文件、软链接或内容变化就拒绝。
- 所有者回执已写出、预算尚未结算：使用 `--reconcile-call N` 核对回执后结算，保留原预算。
- 构建完成、尚未运行：恢复后交给原有 `SceneSession`，携带已消费的构建调用预算。
- 原生会话已经完成：不隐式重新运行，要求独立复核历史证据。

原 `build_summary.json` 保持不可变；恢复产生的新汇总写入 `resume_summaries`。代码身份、策略、任务或响应发生变化都不能假装为原流程继续。

仍未关闭的窗口必须说明：预留后既无所有者回执、也无法证明调用状态时，恢复保持阻断，不凭推测退还预算；目前 `reconcile_call` 不自动把未知子进程判为结束。素材、构建、提案与 solver 尚未合成覆盖所有窗口的一份统一总账。以上保护是明确进展，不是全部恢复问题已解决。

## 六个新原生加载测试

由 `tools/test_msc_loaded_matrix.py` 发起六次独立 C-IPC 加载，使用现有配置好的 IPC Python/原生库及真实网格，不修改物理核心、检查器阈值或旧场景任务。

| 测试输入 | 预期与实际 |
|---|---|
| 正常 MSC | loaded 通过 |
| 球偏移 0.5 微米，冻结容差为 1 微米 | loaded 通过 |
| 球偏移 2 微米 | 居中检查失败 |
| 重力改为向上 | 有效重力检查失败 |
| 摩擦系数从 0.1 改为 0.2 | 有效摩擦检查失败 |
| 额外固定自由球 | 对象模式检查失败 |

每个案例实际步数 0、物理时间 0、模型调用 0、修复尝试 0，只检验加载态。会话结果明确不标 `ACCEPTED`。这批证据不替代动态接触、回弹、褶皱差异或完整误判率评估，也不能声称验证了所有合法几何变化。

每个案例保留新原生输出、原始文件摘要、检查报告和实验预期。结果见 `output/msc_loaded_matrix_20260928/report.json`；`preparation_only` 中的两个旧故障模板只做了准备，没有执行，不计入六次加载。

复测必须选新目录：

```bash
python3 tools/test_msc_loaded_matrix.py \
  --root /新目录/msc_loaded_matrix \
  --baseline output/msc_all_generated_20260928
```

## MSC 协议与 147 项核对

`output/engineering_completion_20260928/msc_protocol_review/审阅说明.md` 提供完整参数、范围和待确认事项，旁边保留候选场景包与实际工程配置。候选无缺失的必需参数/预算，沿用 51 项必需检查和 1 项诊断检查，没有从成功结果倒推放宽阈值。

它仍是 draft，没有创建所有者 confirmation，也没有改写原始 MSC 草案。需要确认的是是否采用这一特定生成网格版本作为首个协议，以及工程验收时间窗/口径；独立物理真值和正式科学评价不能靠改版本号获得。

147 项重新对账使用原始登记、旧审阅绑定、新的显式补充、运行前代码锁及本轮实际 JUnit。源码锁与测试不一致就拒绝出表。相关测试通过但未覆盖整个义务的项目保留 PARTIAL，缺少测试的保留 NOT_RUN。

实际对账结果为 **42 PASS、78 PARTIAL、27 NOT_RUN**，合计 147 项。这是保守的义务证据状态，不是代码功能的百分比：NOT_RUN 表示尚未建立足够的该条执行证据，不等于代码一定不存在。仍有 105 条未完整关闭。

`acceptance_bindings.json.review.json` 记录原始登记与旧审阅的摘要、147 个原始 ID 和 18 项更新。具体状态与缺口见新的 `acceptance_evidence.md` / `.json`。旧 39/70/38 统计是历史记录，不回写成新结果。

X19 的当前通过范围是保留稳定物质点 ID 时的存储顺序不变性；不宣称未知重网格对应或任意 ID 变更也能自动比较。

## 本轮完整回归与代码快照

实际完整回归：**821 passed，0 failed，0 skipped，6 条已有依赖弃用警告，149.36 秒**。其中新增 28 个测试实例，既有回归 793 个。JUnit 只执行了一轮；147 项对账中的 unit/blender 两个视图引用同一份已启用真实 Blender 与内核隔离测试的 XML，不把它算作两轮执行。

`output/engineering_completion_20260928/code_lock.json` 在测试前锁定 278 个源码/测试/工具文件。`final_tests.xml` 是本轮运行结果，`implementation_sources.tar.gz` 保存相应本机代码快照，不是已完成的可移植发行包。

复测命令（XML 选择新路径）：

```bash
CBA_NATIVE_TEST_ROOT=output/cipc_native_20260924_CQ3UqC \
CBA_CONTACT_CALIBRATION_ROOT=output/msc_contact_calibration_20260926_xc4dVv \
CBA_FULL_WINDOW_ROOT=output/msc_full_window_20260926_ADdNCj \
CBA_CLOSED_LOOP_ROOT=output/msc_closed_loop_20260927 \
CBA_ALL_GENERATED_ROOT=output/msc_all_generated_20260928 \
CBA_NATIVE_FAULT_ROOT=output/msc_native_faults_20260928_run \
CBA_MODE_REPAIR_ROOT=output/msc_mode_repair_20260928 \
CBA_MANAGED_MSC_ROOT=output/managed_workflows_20260928_final \
CBA_LOADED_MATRIX_ROOT=output/msc_loaded_matrix_20260928 \
CBA_RUN_BLENDER_TESTS=1 CBA_RUN_ISOLATION_TESTS=1 \
python3 -m pytest -q --junitxml=/tmp/engineering_completion_tests_fresh.xml
```

## 尚需继续的工作

1. 选定模型入口后，实现真实调用适配器、凭据供应、模型侧 token 限额与真实用量核对，再跑无人值守闭环。
2. 继续统一素材到构建/原生阶段的全程预算与恢复；补未知调用状态的可证明调和与跨阶段故障矩阵。
3. 新增动态 MSC 正常/异常对照；当前六次只是 loaded，不作为更广泛物理准确性证据。
4. 审阅候选协议后做明确版本登记；继续补 147 项中未关闭的具体义务。
5. 冻结模型、相同知识范围和预算后做 Skill on/off 多次对照；完善独立标签、完整环境锁、许可证门禁、清洁环境复现与最终封装。

因此，本轮没有宣称“只差你提供模型”，也没有把全量测试数量当作任务完成百分比。
