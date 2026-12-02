# 2026-11-10 实现审查入口

## 本次提交是什么

这是当前工作区的代码审查快照，不是“全部细则已实现”的验收结论。
基线为 `a2652d3e88b4d1984c180c1d3d38ee397329a4f3`，审查分支为 `review/implementation-20261110`。
本轮上传整理不修改仿真算法、检查阈值或历史实验结论；仅补充审查导航、排除本地产物和整理配置示例。

纳入框架源码、原生接口补丁源码、测试、工具、实现说明、自然语言输入和配置示例。
不新增实验网格、人体或动作资产、原生二进制、图片、视频、运行日志、模型会话、实验输出、缓存或凭据。
仓库基线已有的小型规范资产和示例仍保留；“本轮不上传产出数据”不代表删除既有资产或重写 Git 历史。
开发说明中的结果摘要、摘要哈希和本机路径是审计线索，不等于对应原始产物已上传。

## 建议按实际执行链审查

最新自然语言入口是 [`tools/run_natural_scene.py`](../../tools/run_natural_scene.py)。仓库还保留旧任务书入口、开发试验脚本和复跑工具；不能把它们当作同一个工作流。

| 环节 | 主要源码 | 需要重点核对的边界 |
|---|---|---|
| 原文理解、独立复读、出处和单位校验 | `text_scene_plan.py`、`natural_workflows.py`、`intent_*` | 两次模型解释一致不等于理解必然正确；未支持或冲突要求会停止，不能暗中丢弃 |
| 编译素材配方与检查声明 | `text_scene_plan.py`、`text_scene_runtime.py`、`scene_production.py` | 配方和检查由已注册能力编译器生成，不是让模型任意发明验收规则；新增能力仍需要程序实现 |
| 真实模型构建与修复 | `scene_construction.py`、`codex_proposal.py`、`scene_verifier/session.py` | 普通场景的映射/配置由实际模型提交，但驱动受注册委托、源码锚点和权限约束，不是任意求解器代码生成 |
| 原生加载、短试、正式执行和观测 | `cipc_shell_driver.py`、`cipc_scene_driver.py`、`native_cipc.py`、`cipc_state_port.py`、`native_patches/` | 原生状态、候选摘要与运行回执需绑定；结构/覆盖检查不能替代求解精度检查 |
| 检查、诊断与修复权限 | `scene_verifier/checks.py`、`predicates.py`、`execution_repair.py`、`initialization_repair.py` | 检查证据是否真正来自本轮；修复是否越权改变原文、阈值或物理目标 |
| 预算和中断恢复 | `execution_budget.py`、`shared_proposal_budget.py`、`codex_monitor.py`、`stage_token_allocation.py` | 构建与修复共用账本；缺失用量要区分保守核算与确认消费，不能伪装成精确统计 |
| 完整服装生成与原生适配 | `garment_public_entry.py`、`garment_library.py`、`sewn_catalog_plan.py`、`sewn_catalog_production.py`、`sewn_garment_runtime.py` | 公共入口隐藏组件/人体实现名称，但内部保留来源；能力是已注册服装/变体/组合，不是任意款式或任意人体动作 |
| 场景队列与展示 | `tools/run_fifty_scene_campaign.py`、`tools/deliver_natural_scene.py`、`tools/redeliver_observed_scene.py` | 队列登记不等于完成；展示必须验证正式回执、帧、HTML/视频与摘要，不能只看退出码 |
| 新增旁路动力学筛查 | `tools/observe_natural_scene.py`、`tests/test_passive_motion_screen.py` | 目前是独立观察器，尚未成为所有入口的强制验收门或自动修复触发器 |

表中未带目录的 Python 模块位于 `clothbenchagent/`。相关测试位于 `tests/`。
普通自然语言入口当前设置 `skill_mode='off'`，主要约束在程序机制中执行；不应把当前结果归因于 skill 提示词。
普通场景的材料参数由 `text_scene_runtime.engineering_policy()` 读取所选原生材料表并冻结，模型不能随意修改。
这既避免自由调参改变任务，也意味着尚未实现按实物标定或按动力学异常自动选择正确材料/数值参数。

## 必须保留的已知缺口

### 1. 流程通过与动力学合格仍没有在主流程中彻底分开

B01 的 100 步自主复跑完整执行了 100 次积分，保留初态共 101 个状态；不是运行到 40 步就结束。
但第 41 → 42 步（0.82 → 0.84 s）自由顶点动能由约 `2.3161e-3 J` 降为 `1.1230e-10 J`，之后几乎不动。
相同现象在原先 200 步运行中也存在。现有 37 项正式检查通过，主流程仍记录 `ACCEPTED`。
旁路补充结论为 `REVIEW_REQUIRED / NOT_ACCEPTED_FOR_DYNAMICS`；不能把 B01 计作动力学质量合格样本。

已经确认是原生状态中的异常停滞，不只是播放器卡住；尚未通过精度/阻尼隔离对照证实唯一根因。
旁路动能突降阈值只是候选异常筛查，不是通用物理定律。不能据此将所有碰撞衰减判错，也不能把无报警视为物理正确。
待做：跨场景动力学证据与质量门、未解释异常的拒收/待审状态、受权限约束的诊断和修复闭环。
细节见 [B01 被动复现记录](../implementation/b01_passive_reproduction_20261110.md)。

### 2. 自然语言能力仍有明确范围，50 场景尚未完成

公共服装入口当前限定注册服装变体、默认无头发成年人体、已登记的舞蹈片段（最多 80 步）等条件。
普通布料/实体入口也仅覆盖已实现的形状、边界和组合。不能宣称任意运动夹持、任意服装、人体或异构仓库均可直接自主运行。

首批队列中，B01 流程完成但动力学有上述问题；B02 在解释阶段因测量/交付要求的协议表达问题停止；B03、B06 未进入运行。
其余登记项不能算成已成功或已失败的试验。B02 暴露了“仿真意图、测量要求、交付要求”的接口划分仍需完善。
历史批次时间线见 [50 场景开发记录](../implementation/fifty_scene_campaign_20261110.md)；其中较早的 B01 ACCEPTED 不能覆盖本页及 B01 记录的后续质量否定。

### 3. 框架通用机制不等于所有求解器已有等价适配

能力/检查/预算/证据机制可以复用，但最新自然语言与缝制服装闭环主要接在已配置 CIPC 原生路径上。
迁移到其他求解器仍需真实驱动、参数映射和观测适配，不能仅改仓库名称或 profile 即宣称支持。
注册委托和专用原生适配器是明确存在的工程边界；审查应区分可复用机制、能力族实现和求解器绑定。

### 4. 展示错误已修正，但不能掩盖原失败记录

B01 首次渲染因合法原生 ID 与计划角色 ID 不同而失败，且 Blender 的零退出码曾被误记为交付成功。
当前代码通过正式回执绑定的角色映射解析样式，并核验清单、全部帧、HTML 和视频摘要；增加脚本异常退出码。
原失败记录保留，后续仅重做展示，没有重跑求解器或改变物理结果。
播放器做过 JavaScript 模拟 DOM 检查，未做真实浏览器交互验收。

### 5. 独立环境复现仍需安装准备

本提交不打包第三方求解器、参数化服装组件、人体动作数据或原生构建产物。
配置示例为 [`config/garment_runtime.example.json`](../../config/garment_runtime.example.json)；实际配置在被忽略的 `config/local/`。
历史 `docs/development_texts/sewn_garment_runtime_20261108.json` 是本机配置，保留在本机但不提交。
部分历史工具（如 `probe_sewn_garment_geometry.py`）仍默认指向该文件，外部审查者须显式传入自己的 `--runtime`。

源码和 profile 中仍存在 `/home/gts/...`、`output/...` 等本机安装/实验路径；不能承诺仅 clone 后即可重现所有原生试验。
原生补丁源码和 overlay 准备工具已纳入，但当前实际 CIPC 基线还存在本地数值实现差异（包括阻尼、CG 和收敛处理），不应冒称纯上游论文默认设置。
本次未把外部求解器整个工作区或其全部差异打包为可移植发布物；这属于复现交付的待补工作，不能靠 framework 单仓库测试通过来替代。

## 本次实际验证

在当前已配置工作站运行：

```bash
/home/gts/anaconda3/bin/python3 -B -m pytest -q --tb=short \
  --junitxml=output/review_snapshot_20261110_regression.xml
```

结果：**3408 passed, 124 skipped, 0 failed, 6 warnings，180.36 秒**。
Python 为本机 3.7 环境；警告为依赖中的弃用提示。
124 项跳过主要涉及未启用的原生构建/留存实测证据、Blender、CGAL 或系统隔离检查。没有将跳过记为通过。
测试包含合成夹具、协议/逻辑单元测试；这个数字不是 3408 次真实模型或原生仿真实验。
本次上传没有追加模型调用或重跑原生仿真。测试 XML 留在本机 `output/`，不上传运行数据。

此前需求落实记录可从 [v0.19 使用与边界](../implementation/v019_usage_20261104.md) 和 [v0.19 测试矩阵](../implementation/v019_test_matrix_20261104.md) 追溯。
这些记录属于对应日期的实现说明；审查结论应以当前代码、测试范围和本页明确列出的缺口共同判断，不能仅依据早期“完成”措辞。
