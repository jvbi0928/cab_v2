# MSC 后续补齐：隔离提案入口与可恢复素材纠偏

## 本轮范围和结论

这是后续计划的第一批代码落地，**不是整个框架已经收尾**。新增的是提案执行与素材制作的管控机制，不改 MSC 物理检查标准，不改 Skill 正文，不回写旧实验结果。

已实际运行：内核隔离中的离线测试提案程序、真实 Blender 制作和重做、完整旧测试回归。固定测试提案程序不是大模型，也不能用于证明 Skill 提升了模型能力。

MSC 素材测试的最终目录是 `output/managed_workflows_20260928_final`。它使用此前 MSC 开发场景的请求、配方和意图核对条件，不读取旧网格作为制作输入。主动将底层布宽度从 1 米改为 2 米，得到 `INTENT_REJECTED`；测试程序只提出恢复宽度的建议，框架审查后再次调用 Blender，得到七项新资产和 `PRODUCED`。两次实际 Blender 启动，共 18 个注册操作、1 次素材纠偏、1 次隔离测试程序调用。球仍为自由弹性四面体球：1331 个节点、6000 个四面体，不是运动序列回放。

本轮 MSC 测试的真实模型 API 调用数和原生求解器启动数均为 0。测试程序填写的 1 个输入 token、2 个输出 token 是**合成接口测试值，不是计费数据**。`PRODUCED` 只表示制作和素材意图核对通过，不能解读为原生仿真 `ACCEPTED`，也不是正式科学验收。

## 1. 提案入口做了什么

新增 `clothbenchagent/proposal_provider.py`。现有 `SceneProposalCommand` 接受两种输入：原有 JSON argv 数组保持兼容；新版本的配置对象使用隔离入口。后者可接入构建及运行阶段的现有提案接口，但真实模型适配器还需单独配置与验收。

隔离入口启动前检查可执行文件和授权只读文件的 SHA-256；使用 Linux bubblewrap 创建独立文件视图与进程命名空间。只挂载系统运行时、逐个批准的文件、当次上下文，以及可写的 `/out`。提案程序无法直接写框架检查记录、预算账本和候选输入。隔离启动失败就停止，**没有绕过隔离再执行的后备路径**。

Skill on 时挂载本次摘要匹配的只读 Skill 副本；off 时不挂载，并拒绝上下文携带 Skill 材料或显式读取原 Skill 文件。测试确实验证了文件不可读/不可写和 on/off 的可见性差异。这不等于已经证明所有提示信息都不存在泄漏：授权文件仍需人工审核，不能把带有 Skill 内容的任意副本当作干净的 off 输入。

配置提供固定的 `ledger_root`；换一个调用输出目录、重新启动命令，不能获得新预算。账本同时绑定配置、工作目录、执行器代码摘要、任务身份和 Skill 开关。

### 版本化配置

`schema_version` 为 `isolated-proposal-command-v1`。必须提供：

- `ledger_root`：本条任务谱系的绝对路径，不能每次重试换目录来清零。
- `argv`、`executable_sha256`：绝对可执行路径和命令参数、实际摘要，不执行 shell 字符串。
- `runtime_roots`：目前只支持 `/usr`、`/bin`、`/lib`、`/lib64` 中明确列出的系统运行时目录。
- `read_files`：逐文件的绝对 `path` 和 `sha256`；不接受整仓库随意挂载。
- `network`：`disabled`，或经所有者授权的 `owner_authorized_host`。
- `environment`：只允许显式的 `PROVIDER_*` 字符串；不继承宿主环境的凭据。**不要将密钥写入配置：配置会归档。**
- `usage_required`：是否要求当次用量记录。
- `limits`：正整数 `max_calls`、`max_seconds`、`seconds_per_call`、`max_tokens`、`tokens_per_call`、`max_output_bytes`、`max_memory_bytes`。

适配器读取 `CBA_CONTEXT_PATH`，将 JSON 对象写入 `CBA_PROPOSAL_PATH`。可读取 `CBA_TOKEN_ALLOWANCE`、`CBA_CONTEXT_DIGEST`、`CBA_SKILL_MODE`，on 时另有 `CBA_SKILL_DIR`。若返回用量，写入 `CBA_USAGE_PATH`：

```json
{
  "context_digest": "实际 CBA_CONTEXT_DIGEST",
  "input_tokens": 123,
  "output_tokens": 45,
  "source": "说明模型服务用量字段的来源"
}
```

用量必须与当次上下文对应。缺失用量不按零计算，而是保留完整 token 预留并标记未知；实际超额也不截断成预算以内。

限制要讲清楚：这是**适配器报告的用量**，不是框架独立读取账单。token 上限传给适配器，真实适配器还必须正确限制模型请求；事后发现超额会记录并阻止继续，不能追回已发生费用。host 网络模式不是目标域名白名单，本轮只验证了禁网模式。内存限制是进程地址空间限制，不是整个多进程树的 cgroup 总内存限制；文件监测也不是完整磁盘配额。不能据此宣称已经完成面对任意恶意程序的资源隔离或干净机器发行验收。

## 2. 素材纠偏怎样运行

新增 `clothbenchagent/production_workflow.py`，包裹已有的真实 `SceneProduction`，不替换 Blender 为假输出。

流程为：冻结所有者任务、意图核对条件、初始配方和预算 → 预留制作预算 → 审查提案 → 真实制作 → 回读实际文件 → 核对意图 → 失败时申请受控配方修正 → 审查后在新目录重新制作。

`managed-production-v1` 所有者输入包含 `request`、`initial_proposal`、`intent_audit`、`policy`、`asset_registry`、`asset_root`、`allowed_recipe_fields`、`max_attempt_seconds` 和 `skill_mode`。旧制作策略中的预算，在这里解释为**整条素材制作流程的总预算**；每次实际执行的子预算由框架分配，不由提案程序自行重设。

`allowed_recipe_fields` 指定确切的配方参数路径，例如 `/recipe/0/parameters/size/0`。修正只能落在这些位置。任务文本、需求、对象职责、场景包、检查条件、阈值、工具版本及未授权参数一旦变化就拒绝。需要改变任务本身时，必须另行确认，不能叫作修复。

普通重试和素材修正分别计入 `max_retries`、`max_asset_repairs`；调用失败、提案被拒绝、程序中断都不能凭重新运行清零。素材制作和提案调用共享整条流程的累计时间上限，但不把人工暂停时间当作执行时间。实际耗时超过本次预留时保留实际超额并返回 `BUDGET_EXCEEDED`，不向下游放行。下游三次仿真修复账本不由这个模块重置。

对配方变化计算依赖闭包，记录哪些操作被影响。目前采取保守做法：**每个被接纳的制作尝试都完整生成新资产**，同时重新产生区域、摘要和场景包草稿，不复用上一个候选的检查许可。没有声称实现增量资产缓存；这部分后续可以在依赖证据充分时优化。

制作成功仍停在所有者登记边界。不得让模型自动批准自己产生的新场景包，也不能把本模块单独说成“素材到原生仿真的无人值守全闭环”。

## 3. 中断恢复与证据防串用

新增 `workflow_budget.py`，使用 SQLite 事务在工作开始前预留预算，再结算实际消耗。单写锁防止同谱系并发重复消费。幂等键对应固定请求，不能用相同键提交不同内容。

保留请求、提案、执行命令、标准输出/错误、子进程身份、制作产物、结果和结算记录。已完成响应在下一步之前中断时，恢复会核对并复用同一响应，不再调用提案程序。结算前中断时，可根据已落盘的所有者记录完成结算。

真正未完成的调用必须显式调和。记录进程 PID、Linux 启动标识和启动时刻，防止 PID 复用误判；进程仍活着不能重试。不能确定是否已启动或是否结束时停下来，不能凭“文件没了”认定零成本。确认子进程已结束但用量未知时保留全额预留。

恢复读取 `PRODUCED` 结果时重新核对结果摘要及已登记的所有产物摘要。资产被替换或修改，即使账本中历史状态是成功，也不能沿用旧成功继续运行。旧失败目录不会被后来的成功覆盖。

### 命令入口

```bash
python3 -m clothbenchagent scene-package produce-managed \
  --output /绝对路径/新流程目录 \
  --authority /绝对路径/owner_authority.json \
  --proposal-command /绝对路径/provider.json --execute
```

重新打开同一流程时不再传 `--authority`。确认需要恢复后使用 `--reconcile-attempt N`，或 `--reconcile-agent-call N`；后者在需要核对子进程时还需同一隔离提案配置。无 `--execute` 时只查看准备/账本状态，不启动 Blender 或提案程序。

不提供提案程序也可以先执行一次制作并保留结果。原有 `produce` 命令仍可使用。新的管理入口不是将旧目录就地升级：代码/所有者协议改变需要明确迁移，新旧实验结果不得混为一条谱系。

## 4. 实验与回归证据

新增 `tests/test_managed_workflows.py` 覆盖预算、并发锁、字段越权、格式错误、重复提案、防篡改、断点恢复及真实隔离/Blender 路径。故障注入和预录提案均有明确标签，不伪装为模型独立诊断。

最终完整回归结果：**793 passed，0 failed，0 skipped，6 条已有依赖弃用警告，144.00 秒**。其中新增管理流程测试 32 项；其余为已有回归。测试数量不等于原生仿真实验次数。

MSC 素材实验可复现命令（输出必须是新目录）：

```bash
python3 tools/test_managed_msc_production.py \
  --baseline output/msc_all_generated_20260928 \
  --output /绝对路径/新的MSC素材测试目录
```

此脚本故意使用 `tests/fixtures/proposal_adapter_fixture.py`，只验证素材纠偏线路。本轮最终结果见 `output/managed_workflows_20260928_final/report.json`；失败和成功分别保存在 `production/attempt_1`、`production/attempt_2`。完整测试汇总在同目录 `final_tests.xml`，应读取实际结果，不以测试数量代替物理仿真数量。

先前一轮结果保留在 `output/managed_workflows_20260928`：当时全量回归 792 项通过。随后增加制作实际耗时超额不能放行的保护，重新创建上述 `_final` 谱系，不覆盖先前输出；两个谱系实现摘要不同，不能把旧账本当作新代码下的同一执行。

最终代码快照为 `_final/implementation_sources.tar.gz`，包含框架源码、工具、测试及实现文档；这只是本机研发快照，**不是已完成的可移植发行包**。复核工具会核对当前源码与快照、两次制作产物、提案记录、预算及完整 JUnit 报告：

```bash
python3 tools/report_managed_workflows.py \
  --root output/managed_workflows_20260928_final \
  --output /tmp/managed_workflows_audit_fresh.json
```

输出选择新的路径；源码版本发生变化时复核失败需要明确迁移，不应强行回填旧实现摘要。全量回归命令：

```bash
CBA_NATIVE_TEST_ROOT=output/cipc_native_20260924_CQ3UqC \
CBA_CONTACT_CALIBRATION_ROOT=output/msc_contact_calibration_20260926_xc4dVv \
CBA_FULL_WINDOW_ROOT=output/msc_full_window_20260926_ADdNCj \
CBA_CLOSED_LOOP_ROOT=output/msc_closed_loop_20260927 \
CBA_ALL_GENERATED_ROOT=output/msc_all_generated_20260928 \
CBA_NATIVE_FAULT_ROOT=output/msc_native_faults_20260928_run \
CBA_MODE_REPAIR_ROOT=output/msc_mode_repair_20260928 \
CBA_MANAGED_MSC_ROOT=output/managed_workflows_20260928_final \
CBA_RUN_BLENDER_TESTS=1 CBA_RUN_ISOLATION_TESTS=1 \
python3 -m pytest -q --junitxml=/tmp/managed_workflows_tests_fresh.xml
```

## 5. 尚未完成，不能混称“只等确认”

需要用户决定的是：真实模型/服务入口、具体模型、可授权读取的源码范围以及调用预算。还没有真实模型自动调用和费用验证。

后续由实现方继续承担的代码与实验工作包括：

1. 按选定模型实现真实适配器、凭据安全供应和可核对用量；补齐构建与修复中当前候选文件的受控动态只读交付。现在是静态逐文件授权，不能默认整仓库可见。
2. 将素材纠偏、所有者确认登记、冻结任务、构建和原生运行联测；当前上游预算与下游修复账本有明确边界，但还不是跨全部阶段、跨全部崩溃窗口的统一总账与自动迁移系统。
3. 扩大 MSC 故障、正常变化及误判边界的原生测试，不能只靠本次已知尺寸错误推断通用可靠性。
4. 将 MSC 开发协议整理为正式版本，并逐条重核交接清单的 147 项状态。旧清单统计未在这次自动改成全部完成。
5. 固定真实模型、输入权限、预算和版本后再做 Skill on/off 对照；完成独立标签、跨机器环境锁定、清洁环境复现和发行封装。

上述工作没有用测试桩充当完成证据，也没有靠调宽 MSC 检查阈值制造成功。
