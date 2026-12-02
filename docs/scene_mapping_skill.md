# Scene Mapping Skill 0.4.0：接入说明

日期：2026-09-15。基于桌面 0.3 草案增量整理。通用调查方法保留，新增当前框架的真实交接，而不是重新声称原稿缺少所有机制。

2026-09-16 更新：框架入口新增 `--skill on|off`，默认 on；关闭时保留独立调查、检查和受控修复。检查器身份与 Skill 资源身份分离，组别和资源另外绑定运行候选/许可。下文为最初 on 模式接入记录；最新开关、消融边界和待定细则见 [Skill 开关说明](skill_ablation_and_msc_decisions.md)。Skill 正文仍为 0.4.0。

## 现在接在哪里

唯一维护源是 `clothbenchagent/skills/scene-mapping/`；项目发现入口 `.agents/skills/scene-mapping` 是指向它的相对软链接，不是第二份待同步副本。桌面 `scene-mapping-skill-0.4.0/scene-mapping` 是本次审阅快照；没有写入用户全局 Skill 目录，也没有创建插件。

Codex 官方文档说明仓库可使用 `.agents/skills`，并支持指向 Skill 目录的软链接。此处核验了文件布局和链接，不把它说成已跑过模型调用。若客户端尚未显示，需要在框架目录启动/刷新会话。[OpenAI Skill 文档](https://learn.chatgpt.com/docs/build-skills)

| 使用位置 | 实际行为 | 留存证据 |
|---|---|---|
| 初始冻结任务上下文 | `build_scene_agent_context` 注入完整 SKILL.md 及通用、调查和交接参考 | `.agent-context.json` 和 `.skill/scene-mapping` 快照 |
| 诊断后程序选择 | `select_procedures` 直接读取 Skill 中 procedures.json，不再维护另一份 Python 程序表 | eligible/excluded、程序 ID/版本、原始反馈 |
| 诊断提案调用 | 加载通用检查、诊断和框架交接，以及适用程序的详细说明 | `agent_contexts/call_N.json`、事件与 Skill 摘要 |
| 外部命令桥接 | 提供 CBA_CONTEXT_PATH、CBA_PROPOSAL_PATH、CBA_SKILL_DIR；检查供应输入是否被改动 | 每次完整 Skill 快照、执行结果及 stdout/stderr |
| 旧 case 任务准备 | 将实际 Skill 文本追加到准备 prompt 并导出资源 | scene_mapping_skill_context.json、任务清单；不授予新正式执行许可 |
| 分发 | setup.py/MANIFEST.in 包含全部运行资源，支持从其他工作目录加载 | build_py 后在 /tmp 调用得到相同内容摘要 |

首次接入曾把 Skill 内容及程序表摘要加入检查引擎身份。2026-09-16 起改为单独绑定运行组别：on 模式改变 Skill 后不复用旧阶段许可，off 模式不依赖未使用的 Skill 资源；两组检查代码相同。这是版本绑定，不代表哈希能证明因果、模型遵循或提供 OS 防写隔离。

## 怎样工作

先读冻结要求；再查对象、位置、边界、动作、物理条件和输出；随后沿当前仓库真实 parser/loader/update/export 调查特殊机制；选择兼容实现并核对生成物；最后提交实际证据，由检查器判断。失败后按证据和能力筛选程序，先调查，再提允许范围内的补丁，由 harness 应用并回归。

框架特有字段、三次共享预算和当前 JSON 补丁限制集中放在 `references/framework-handoff.md`，不当作所有框架的通用规则。`skill-creator` 的分层要求影响了这种组织：通用主线、按需参考、框架协议分开。

三个程序为 `mapping.world_transform`、`mapping.constraint_selection`、`mapping.motion_binding`。既有程序范围未扩为任意物理表示；按失败家族、表示、核实能力和实际观测筛选，不按仓库名命中。选中只是允许进一步调查，不表示已经证明根因。

逐仓库资料没有被销毁：原 0.3 完整稿保留，桌面新版作者审阅区另存归档。运行包默认不携带历史绝对路径、目标驱动答案或私有证据；其中可迁移的机制保留在通用参考和程序中。需要使用具体旧经验时，须在当前材料权限下重新核查版本，不能把整套作者归档挂给 masked agent。

## 命令

```bash
python3 -m clothbenchagent scene-package skill-info
python3 -m clothbenchagent scene-package skill-export --output /absolute/new-directory/scene-mapping
python3 -m pytest -q tests/test_scene_mapping_skill.py
```

导出是自包含快照：同内容可幂等复查；目标有其他内容、符号链接跳转或上下文版本已变化时拒绝覆盖。更新应先修改框架中的维护源、更新版本/清单并复测，再导出新目录。不要分别修改桌面快照和项目软链接背后的同一份内容。

## 实际验证和未完成边界

本轮新增30项测试；全量 **309 passed，34.98秒，6项原有依赖警告**。XML 在 `output/skill_integration_20260915/tests.xml`。覆盖真实入口文本注入、按需加载、单一程序来源、新仓库名不改变筛选、缺证据排除、旧卡/越界资源/篡改拒绝、外部进程读取快照、受控补丁、零修复路径、旧入口和分发资源。

四条保留的合成过程位于 `output/skill_integration_20260915/synthetic_traces`：首次通过0次修复/3次子进程；修复成功1次/4次；三次no-op耗尽但仅1次子进程；正式阶段失败。数据由测试夹具产生，不是物理仿真或模型自主修复。

未完成项仍明确保留：

- 新入口仍需要初始构建方先提供配置、mapping、capabilities、输入清单和执行计划；本轮不是完整初次生成调度器。
- OS级 agent 隔离、真实模型遵循和真实 solver 效果尚未部署/验证；`skill_context_calls` 只统计提供过上下文，不是“模型用好了”的分数。
- 场景包具体未确认参数、原生逐对象/逐对观测、现有谓词未覆盖的要求仍需后续完成。
- 三个程序都是源码推导，真实配对修复 T27、留出泛化及有无 Skill 对照尚未运行；不声称准确率提升。

没有改 solver、论文、原90次实验、原始标签或总落地方案，没有编译/运行求解器或调用模型。build_py 只复制 Python 分发文件及资源到临时目录。
