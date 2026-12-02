# ClothBenchAgent 交接：frozen-scene-v1

仅在调用方提供该协议上下文时使用；通用仓库调查不依赖这些文件名、字段或次数。

## 输入与实际职责

`build_scene_agent_context` 提供 `task_type`、`frozen_instance_digest`、`construction_view`、`mapping`、`feedback`、`procedures` 和 `skill`。构建视图去掉私有资产/参考内容和不可见来源；实例摘要仍标识完整的已冻结实例，不要重写或按裁剪视图重算它。

`skill` 包含版本、全包/程序表摘要、文件摘要、已加载资源及文本。按需读其他参考；外部提案子进程的 `CBA_SKILL_DIR` 指向该次完整快照，`CBA_CONTEXT_PATH` 和 `CBA_PROPOSAL_PATH` 分别指定上下文输入与提案输出。这些路径不是额外访问权；遵守实际隔离和可见范围。

`scene-package run` 接收已有候选；`scene-package build` 提供自动初建。初建上下文的 `task_type` 为 `initial_scene_construction`，`construction_policy` 给出调用方批准的文件 ID、路径、字节预算、依赖和执行计划，`candidate_relative` 给出本次候选的仓库相对路径。

初建只返回恰好包含 `type: "construction"`、`instance_digest`、`files`、`mapping`、`capabilities` 的对象。`instance_digest` 使用输入的 `frozen_instance_digest`；`files` 是全部获准文件 ID 到 UTF-8 内容的映射，不直接写候选目录。源码锚点按实际生成内容计算 sha256，路径包含本次 `candidate_relative`。实际输入清单由框架生成，执行计划由调用方提供；不要在提案中添加 argv、权限或验收状态。

若政策提供 `material_review`，它是调用方预先选择的公共材料契约，不是新的提案字段：含参数/单位/配置指针、原生证据和验证局限。`task_prescribed` 不表示材质已校准；`source_informed` 需要开发验证证据。构建准入核对候选中的冻结数值，on/off 相同。原生材料文件通过限定 source IDs 的只读快照提供；缺失时返回调查缺口，不谎报已阅读。框架记录和静态数值一致性检查不证明模型遵循或物理适配性。

使用当前仓库既有 schema/API；`mapping.roles` 的角色 ID 必须来自实例，表示、动力学模式、字段/类型/单位/入口、能力 ID 及源码证据必须真实一致。不要发明场景要求或猜一个可以通过 schema 的值。`BUILT` 只表示候选通过静态准入，尚未证明物理场景正确。

上下文的 `capability_contract` 是公共机器接口，on/off 相同。若构建政策要求操作，`mapping` 和 `capabilities` 均声明 `capability_contract_version`；能力节点用 `operations` 记录规定 ID、实际字段、支持模式、源码锚点和因果说明；角色用 `verified_operations` 引用。`features` 仍可保留自然描述，但不能代替操作证据。字段的消费和激活链未查清时交调查结果，不虚报已支持。

若提供 `native_binding_contract`，按其中已注册的 interface、observer、reader 和 metric 建立 `mapping.native_binding`：每条要求包含原生调用、发生阶段、生效操作链、有效状态检查及缺口。遵守 interface 的 package/asset 支持范围，不能把已验证的小资产例升级为任意网格支持。能力存在、驱动已接通、观测足够是三个不同结论。档案和注册表是 on/off 共用基础设施，不是 Skill 的独占知识。

CPU/GPU 的请求标签不是实际后端证据。使用执行方冻结的 binary/build/source 身份；GPU 有效状态来自权威设备数组及完成同步/读回，不以旧主机镜像或渲染使用 GPU 证明求解后端。遇到 OOM、缺设备、构建不匹配，保留分类和原始记录，不自行改精度、降低分辨率或回退 CPU。

## 诊断与程序选择

框架先检查 loaded，再 probe，最后 formal。六种检查状态是 PASS、FAIL、UNAVAILABLE、UNSUPPORTED、NOT_APPLICABLE、ERROR；总运行状态另有 ACCEPTED/BUDGET_EXHAUSTED 等，不混写。视觉矛盾的待审说明不另造第七种检查状态。

新增 `state_axes_version: "1.0"` 将执行状态、判定和能力分开；旧 `status` 留作历史兼容。`not_due` 和 `blocked_by_dependency` 的 verdict 为空，UNAVAILABLE 对应 UNRESOLVED、ERROR 对应 TOOL_ERROR。已知 FAIL 不能被另一项缺证据覆盖。

`feedback.issues` 携带必需问题、expected/observed、绑定引用、实际证据和路由。只有满足程序族、表示、已核实能力、实际观测条件的卡才进入 `procedures[].eligible`。`excluded` 给出不适用原因。默认机器条件来自本 Skill 的 `procedures.json`，不是另一套提示词判断。

有完整失败证据但缺少适用能力或卡时，控制器可在原有预算内请求一次只读调查，随后报告缺口；调查不能修改输入或自授新能力。新能力须另行准入。存在适用卡也须先调查，不能仅凭卡名输出补丁。

若提供 `hypothesis_contract`，按其注册查询提出少量可区分的原因假设，注明支持与反驳的预测、当前候选/报告身份及剩余不确定性。实际查询结果和假设状态由 harness 计算；查询失败不是反驳，某项证据支持也不等于唯一根因。政策要求 `require_hypotheses` 时，补丁只能引用当前记录中获得支持的假设，仍须通过原有 diff guard。

`NOT_APPLICABLE` 只能来自冻结包与注册适用域；缺字段、缺实现或读不到不能改报 NA。辅助视觉只消费冻结触发、时刻、对象和相机下的真实几何；遮挡保留未决，具体矛盾不能由同一视觉模型自证解除，视觉不能授予 PASS 或覆盖数值 FAIL。

## 提案接口和写入边界

外部命令是无 shell 的 argv 数组；读取上下文并将一个 JSON 对象写入 `CBA_PROPOSAL_PATH`。它应处于调用方已审核的隔离环境；超时和散列审计不等于 OS 只读沙箱。

只调查时返回 `{"type": "investigation", "findings": ..., "evidence_gaps": ...}`，没有最终 PASS 权。修改提案的关键字段为：

- `type: "patch"`，当前 `candidate_digest`、`check_report_digest`。
- 可选 `idempotency_key`：同键同请求复用原回执；同键不同请求拒绝。不提供时每次提交是不同尝试。
- 所选 `procedure_id`、`procedure_version`、`selection_reason`、`alternatives` 和目标 `check_ids`。
- `cause`、`cause_evidence`（获准仓库相对 `path`、实际 `sha256`、可定位 `locator`）、`causal_argument`。
- `expected_effect`、`recheck_ids`、`operations`。
- 普通配置操作为 `operation: "json_field_replace"`、`file_id`、精确 JSON `pointer`、实际 `before` 与建议 `after`。
- 只有冻结政策明确提供 `python_driver_slots` 时，才可提交 `python_driver_literal_replace`：`file_id`、`slot`、实际 `before` 与建议 `after`。必须是已审阅 Python 场景驱动的指定顶层字面量，值、语义字段和关联检查均在预先批准范围内；周围代码摘要保持不变。不得自行增加槽位、改控制流、读回器、内核或精度。

JSON 的 `file_id/pointer` 必须在实际 `repair_policy.allowed_json_fields` 中，且为配置文件；受保护物理/求解器字段即使列入白名单也不能改。不要自行添加白名单、替换父对象隐藏保护字段或输出任意源代码补丁；这些不在当前受控修复 API 内。能力记录不能授予写入权限。驱动修改若使已注册 profile/build/source binding 失效，框架回滚并要求离线新审计，不能让模型改摘要自批。

唯一额外例外是执行方预先冻结的 `frozen_value_restorations`：必须绑定冻结参数、来源、模型和实际消费者源码，只能精确恢复该值及已批准单位换算。Agent 自报“这是恢复”无效；普通白名单仍不能授予调物理参数的权限。

## 执行、计次、失效与记录

执行归 harness 所有；Skill 不自行启动 solver/probe/formal。该协议 loaded/probe/formal 共用最多三次修复尝试，拒绝和 no-op 都计次；纯调查使用 agent 次数/时间预算，不另给无限重试。初次即通过则零修复；成功改动后控制器保守地从 loaded 完整回归。

计次由持久化事务账本在语义审查前预占；进程重启不清零。只有 harness 可执行 `scene-package resume --execute`。有未确认退出的子进程时拒绝继续；这不是原生 solver checkpoint 接续。新候选有只读输入快照，发布时原许可失效。

自动初建、被拒绝的初建和初建阶段纯调查都消耗同一份 agent 次数/时间预算；进入检查与修复时不归零。初建拒绝不占三次运行诊断修复额度。Skill 开关贯穿初建与修复；off 不载入本包或程序表，但保留相同公共任务、提案协议、检查、写入保护和预算。

已完成模型调用若输出格式不合法，框架保留原文、实际费用和解析诊断；`construction_feedback` 或 `proposal_feedback` 给出原因，程序不代写模型答案。**初建阶段**的格式重提只消耗共用 agent 预算；**已有初始候选后的修复提交**中，格式错误、被拒绝、失败和 no-op 都占共享三次额度，不能以“重提格式”绕过。传输层服务重试不是修复提交，但仍计实际调用/时间；超时、认证、隔离或不完整用量不能伪装成格式重提。第三次有效修改后仍执行完整复验。

同候选有效输出可共享检查；输入、能力/映射、任务、提取器/检查器及 Skill 内容身份按框架规则绑定，旧许可不能用于变更后的条件。仅有预登记且预算允许的覆盖扩展可补运行；当前仅支持从头运行，不声称 checkpoint 继续已集成。

会话记录 `skill_bundle.json` 和每次 `agent_contexts/call_N.json`，外部命令另存输入、Skill 快照、stdout/stderr、执行结果。run card 的 `skill_context_calls` 只说明框架提供过 Skill 上下文，不证明模型阅读、遵循或因此更强。程序仍是源码推导；最终状态只能由实际检查链产生。
