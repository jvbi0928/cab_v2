# 现有 Codex 接入新场景流程：接口与实验边界

## 这次补的是什么

旧的 `run-case` / evaluation-v3 已经实际调用过 Codex。此次不是首次接入大模型，
也不是改换模型服务，而是让同一 Codex CLI 能通过新场景包的提案接口，连接
初始构建、检查反馈、受限修复、共享预算和原生仿真。

`clothbenchagent/codex_proposal.py` 是通用提案适配器；
`tools/run_codex_msc_construction.py` 是明确限定为已知 MSC 的实验配置器。
MSC 的角色、物理参数和原生执行计划不写进通用适配器。

## 实际执行顺序

1. 执行方冻结任务、可读源码、可生成文件、执行计划、Skill 开关和预算。
2. 现有 `SharedProposalCommand` 和 `IsolatedProposalCommand` 先保留额度，
   为本次调用制作带哈希的只读源码快照；不挂载整个仓库或历史答案目录。
3. 适配器只把现有登录文件复制到隔离环境的临时内存文件系统。
   不继承用户配置、用户 Skill、历史对话或插件；不把认证内容写入结果。
4. 调用模型前先跑本地 CLI 配置预检、实际只读命令及真正的 code-mode JavaScript 执行。
   只读命令通过不等于 code-mode 引擎通过；必须三项都成功。预检不调用模型。
   预检失败记为调用前失败，不虚构 token 消耗，也不返回构建答案。
5. 真正启动 `codex exec`，指定原有 `gpt-5.6-sol`、`xhigh`，
   `--ephemeral --ignore-user-config --ignore-rules --sandbox read-only --json`。
   模型自行查看上下文、源码和适用 Skill，输出结构化提案。
6. 适配器只做严格 JSON 解码与用量记录，不替模型补字段、改答案或宣告 PASS。
7. 原有构建器、映射校验器和仿真检查器接收提案，决定接受、拒绝或提供下一轮反馈。
   正常构建与修复共用预算；物理规则和检查阈值不因模型失败而放宽。

## 成本和证据如何记录

- 每次提案保留任务摘要绑定、只读源码清单、实际 prompt、CLI 版本和二进制哈希。
- `codex_events.jsonl` 是实际 CLI 事件；`codex_last_message.json` 是原始最终输出。
- `codex_usage_audit.json` 保留 CLI 报告的 input、cached input、output、完成轮数、命令事件数。
  input 已含缓存输入，不能再加一次 cached；原始 reasoning 计数仍在事件文件中。
- 一次框架提案调用不等于一次底层模型请求。无法可靠得到的服务请求次数写 `null`，
  不假装已经统计出真实 HTTP 请求数或账单金额。
- 当前 token 上限是额度预留和事后核算，不是模型服务端硬截断。
  超额如实记账且拒绝结果；没有可靠完成回执的调用按原规则保守扣留预留额度。
- CLI 传输重连后若最终存在完整 `turn.completed`，不能把这段完整用量误当成缺失。
- 即使提案解码失败，已经发生且可测的模型用量也不能丢掉。

## 隔离边界

外层 bubblewrap 只挂载系统运行时、指定只读文件、源码快照、任务和本组允许的 Skill。
`/out` 是本次输出；`/tmp` 和 `/runtime` 是不落入实验成果目录的临时文件系统。
当前 CLI 拒绝在 `/tmp` 内建立 helper aliases，因此其临时用户目录放在 `/runtime`。
工具仍使用 Codex 的只读沙箱，不采用 `danger-full-access` 或无隔离重试。
当前版本启用 `features.code_mode_host=true`；关闭它会使模型工具失败，不能作为兼容方案。

使用现有账户意味着仍然信任 Codex CLI；这不是对恶意 CLI/模型的认证保险箱。
`owner_authorized_host` 允许模型服务通信，但不是域名级出站防火墙。
原 v1/v2 provider 仍保留原来的 RLIMIT_AS。Codex provider 明确使用新 v3 协议：
8 GiB RLIMIT_DATA，加 2 TiB RLIMIT_AS。后者供 V8 预留不可访问的虚拟地址，
不是授予 2 TiB 实际内存。RLIMIT_DATA 限制可写数据分配，但不等于 RSS 上限，
也不覆盖整个进程树；文件映射等内存类别不能被冒充为已受相同限制。
原生 C-IPC 的内存配置不变，仍不宣称已有全进程树 cgroup 硬限制。
原有要求 resource envelope 的任务不能通过这个接口偷偷删掉要求。

## 已知 MSC 实验不等于什么

本轮复用之前生成并登记的 7 个资产、配置好的原生编译环境和通用观测桥接代码。
模型需要自主生成新驱动入口、配置和映射。没有调用旧的 `submit()`，
没有提供成功候选文件或修复补丁，也没有用固定响应代替模型。

但初始资产配方不是本轮模型创作，资产也不是本轮从自然语言重新生成；
场景是已知案例，不是盲测。只有最终实际跑完加载、短测和正式窗口并通过原检查，
才能说这轮自主构建完成。接口单测、Blender 固定夹具回归、模型曾被调用，
都不能替代这个结论。

## 本轮故障记录

- `output/codex_msc_20260929_r01`：真实模型服务完成了一轮，CLI 报告
  input 108798、cached input 73216、output 2138，共 110936 tokens。
  本地 code-mode 工具执行器失败，模型未能读取任务，只返回调查说明。
  当时的解析器又把已恢复的重连事件当成终止错误，旧账本保守扣留 120000 tokens。
  原记录不改写；它不是成功构建，没有原生仿真启动。
- `output/codex_msc_20260929_r02`：试图覆盖内置 `openai` provider 的
  WebSocket 设置，被当前 CLI 在配置加载阶段拒绝。没有完成轮数或用量回执；
  当时的账本按旧机制保守扣留 120000 tokens。不能将扣留数冒充账单消耗。
- 后续已移除不兼容设置，统一了大小写冲突的本地代理设置，使用普通只读命令工具，
  增加了上述禁网、空认证的真实本地启动预检。预检成功不代表新模型实验成功。

### 后续真实尝试发现并修正的遗漏

上面“使用普通只读命令工具”的尝试不能满足当前模型的工具接口。
`output/codex_msc_20260929_r03` 已真实启动，完成两轮模型工作，但工具返回
`code-mode host is disabled`。当时检查器将调查说明作为构建提案继续尝试，
最终次数用完，没有启动原生仿真。两轮 CLI token 回执分别为 23481、31344。

进一步使用本机 `codex-code-mode-host` 的 v1 IPC，分别测试握手、会话建立、
实际执行 JavaScript，发现真正根因是原 8 GiB RLIMIT_AS：握手可以成功，
执行时 V8 报 `Failed to reserve the virtual address space for the V8 sandbox`。
禁用 host 不能解决问题，只会直接禁用模型需要的工具。

新 v3 配置已通过同一个真实执行探针。留存探针中 host 的 VmSize 约 1.35 TiB，
VmRSS 约 21 MiB，表明虚拟预留和实际驻留内存不能混为一谈。
另用不触碰实际页面的 mmap 测试确认：不可访问的预留允许，可写数据申请超过
RLIMIT_DATA 时被内核拒绝。该测试不是全进程树或 RSS 压力认证。

接口现在还会识别已完成模型输出中的 host-disabled 基础设施错误：
保留实际用量，但中止构建，不把工具环境故障当作场景方案错误继续重试。

证据位于 `output/codex_v8_preflight_20260929/native_probe_pass` 和
`native_probe_legacy_failure`；两者均禁网、空认证、零模型调用。
这些探针仍然不能替代修复后的真实端到端 MSC 运行。

更换接口实现需新建不可变实验目录；`--previous-run` 将旧成本从总额度中扣除，
不是换目录重置预算。已耗尽的额度需要用户明确批准才能增加。

## 官方接口依据

[Codex 非交互调用](https://learn.chatgpt.com/docs/non-interactive-mode)说明了
`exec`、JSONL、结构化最终输出和临时运行机制；
[配置参考](https://learn.chatgpt.com/docs/config-file/config-reference)说明了
审批、多 Agent 与工具配置。实际安装的是 CLI 0.153.4；
官方参考里存在的通用配置项不保证可以覆盖本地内置 provider，因此必须实际预检。

## 后续验收

先在获准的剩余预算内跑完已知 MSC；再冻结独立故障集，隔离出题记录和答案，
检验自主诊断与修复。Skill on/off 使用同样任务、同样预算和同样验收器。
另行补初始资产配方的模型创作接口，才可声称覆盖从自然语言到全新资产的完整流程。

## 2026-09-29 后续完整执行结果

`codex_msc_20260929_r04` 已真实生成新驱动、配置和映射，但因 CLI 回报
916200 tokens 超过剩余额度而被拒绝执行。用户随后明确授权优先完成全流程，
token 继续记录，不作为本次完成验证的停止条件。

通过 `tools/continue_codex_msc_proposal.py` 继续原始模型提案，保留旧失败和成本，
只机械迁移生成文件的源码引用路径。`r05` 暴露收集结果时缺少 `combo_id` 的
框架错误；现在未填写该元数据时由执行方按候选摘要生成，非法显式标识提前拒绝。
这不是物理配置修复，不修改模型生成的文件内容。

`output/codex_msc_20260929_r06` 已完成 loaded、5 步 probe、60 步 formal，
最终 51 项必需检查全部 PASS，状态 ACCEPTED。正式窗口 1.2 秒，61 帧，
3 次成功原生执行，0 次场景修复，0 次新增模型调用。
模型生成的驱动和配置字节未改；7 个已有生成资产和原生编译环境复用。

这是“真实模型产物经授权继续及框架接口修复后，完成有效开发场景仿真”的证据，
不是新的一次从零、全程无人干预试验，也没有验证盲测修复或 Skill 因果收益。
详细来源与核验见运行目录的 `完成说明.md` 和 `completion_audit.json`。
