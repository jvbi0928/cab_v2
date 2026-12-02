# cab_v2 当前代码快照（2026-12-02）

## 发布目的与边界

保存下一轮重构之前的真实实现，供代码审查和后续研究使用。新公开仓库名称为
`cab_v2`（采用用户确认的实际仓库名称），Python 包仍为 `clothbenchagent`，
不因仓库改名更改运行接口。
新仓库以当前文件树建立独立初始提交，不携带旧 Git 历史；原仓库和本地历史保留。

发布范围包括框架源码、工具、测试、接口 schema、人工维护知识、设计记录，以及
包内必要的固定参考/测试素材。运行输出、实验数据目录、视频/渲染结果、安装的人体
动作数据、第三方仓库副本、本机配置、密钥、缓存和原生编译产物均不发布。

说明文档中的本机路径和证据摘要是审查线索，不代表对应大体积数据随仓库发布。
部分历史脚本也依赖本机路径；它们保留为历史实现，不能称为开箱即用的可移植入口。

## 当前机制入口

| 部分 | 代码/说明 | 含义与限制 |
| --- | --- | --- |
| 自然语言与工作区入口 | `tools/run_workspace_scene.py`、`clothbenchagent/workspace_scene.py`、`workspace_text.py` | 驱动受预算和证据约束的内部 Agent 工作区；不是预先保证任何任务可解。 |
| 内部 Agent 与工具协议 | `workspace_session.py`、`workspace_tool_contract.py`、`workspace_tool_execution.py` | 会话延续、工具输入契约、主线协调、累计记账。 |
| 仓库调查与适配 | `repository_investigation.py`、`repository_onboarding.py`、`repository_adapter_protocol.py`、`docs/repository_adapter_protocol.md` | Agent 阅读源码、提交版本化适配器并运行探针；候选声明不等于独立验收。 |
| 素材与服装组件 | `workspace_components.py`、`workspace_garments.py`、`docs/workspace_components_api.md` | 提供专业工具和组件能力；外部组件及资产需单独安装，不能据此声称任意服装已支持。 |
| 检查与阶段调度 | `adapter_schedule.py`、`sewn_stage_checks.py`、`workspace_short_run.py` | 区分待满足条件、已证实违例、证据缺失；保留短跑、冻结和延续机制。实际观测映射仍因求解器而异。 |
| 初始化协调 | `coordinated_seam_loading.py`、`initialization_relaxation.py` | 加载、辅助撤除、真实端点和 owner 阶段衔接；不含求解器/服装参数默认值，不代替独立验收。 |
| 知识递送 | `general_engineering_knowledge.py`、`experience/`、`knowledge/` | 人工维护的通用经验和来源绑定资料；不是自动学习机制或已认证物理结论。 |
| 主动停止与收尾 | `workspace_stop.py`、`workspace_postprocess.py`、`workspace_finalization.py` | 用户停止与仿真失败分开；保留证据和费用，停止后不自动重启。 |

上表省略前缀的 Python 文件均位于 `clothbenchagent/`。

## 已验证与未验证

本轮初始化优化的相关回归为 **466 通过、7 跳过**，覆盖 21 个测试文件。这不是
全仓全部测试通过。跳过项是需显式启用的隔离运行、原生读回及本地传输测试。
开发日志和测试 XML 留在本机，未作为实验产物上传。

内部 Agent 已生成新的缝合适配候选并做了小型官方 C-IPC 测试；独立留存数组审计
确认完整重力恢复、辅助退出、候选提前就绪后继续积分。新候选仍为 DRAFT，未完成
正式能力准入，整件短袖尚未重跑。小探针初态的内插接缝交叉分类仍有边界，不能
用过程退出码或候选诊断标签代替几何与连续静置验收。

细节见：

- [初始化协调优化、失败记录和后续验收](../development/coordinated_initialization_implementation_20261201.md)
- [优化前证据与因果边界](../development/coordinated_initialization_evidence_20261201.md)
- [适配器协议与观测职责](../repository_adapter_protocol.md)
- [原生编程接口](../native_programming_api.md)

跨异构仓库的零干预迁移成功率、检查机制相对已有工作的优势，以及全部服装流程的
稳定性，仍需要独立实验，不能从目前 C-IPC 探针推导出来。

## 环境与复现提示

`pip install -e .` 只安装框架 Python 包，不会自动提供 Blender、服装生成组件、
求解器、原生观测模块、人体/动作资产和模型调用授权。安装前按具体入口检查依赖。
配置示例在 `config/`；真实 `config/local/` 不公开。不要把示例路径当作已安装环境。

所有后续 C-IPC 实验应遵守 `AGENTS.md` 的官方数值内核策略，并运行
`tools/check_cipc_solver.py` 核对所用源码和二进制。旧原型和历史工具保留不等于
允许回退到本地修改版，也不等于它们已通过新的上游验证。

## 下一轮重构：待文献调查后确定

用户提出的方向为论文输入、异构代码库迁移泛化，以及更强且有依据的检查功能。
此快照只记录这些方向，不提前虚构论文解析、方法落地或优于已有工作的结果。
收到调研材料后，应先对齐研究目标、能力边界、接口和对照实验，再确定实现方案。
