# 2026-11-23：MSC 工具协调更新后的自主全流程复验

## 结论和边界

本次从原始自然语言开始，内部 Agent 自主完成新素材生成、原生源码查询、参数选择、场景映射、短跑、配置冻结、同进程续跑、完整检查和交接。框架自动交付动态 HTML 和视频。外部维护者只设置实验入口与权限、监控和事后核对，没有修改目标素材、驱动、参数、阈值或运行中的框架实现，没有替内部 Agent 修复场景。

结果为 `TARGET_MAPPING_VERIFIED_DYNAMICS_UNCERTIFIED`，交付为 `DELIVERED_UNCERTIFIED_EVIDENCE`。这意味着本轮全流程完成、目标绑定检查通过且未筛查到运动异常；**不意味着完整物理认证或适配器正式资格通过**。因此原始记录中的 `scene_accepted=false`、`physics_certified=false` 保留，不篡改为通过。

本轮仅复用之前内部 Agent 编写的适配器及源代码绑定的仓库知识，不是新仓库冷启动。旧严格参考数值差异、原生对象对身份、完整残差历史和内部应变触发不可观测等限制全部保留。

## 输入、运行和产物

- 原文：[adaptation_a03_multilayer_ball_20261120.txt](../development_texts/adaptation_a03_multilayer_ball_20261120.txt)，SHA256 `898c4f41f9063eaf37716453b7c840370b38b95984407976877a2cbfc6f080d1`，与上次不变。
- 统一入口：`tools/run_workspace_scene.py --adapter-selection ... --render`。本轮不设 token 停止线，保留工具、时间、作业、安全和物理修复限制。
- 输出根：`/media/gts/Lenovo/ClothBenchAgent_data/new_runs/20261123_msc_tool_coordination_fullflow_v2`。
- [动态 HTML](/media/gts/Lenovo/ClothBenchAgent_data/new_runs/20261123_msc_tool_coordination_fullflow_v2/delivery/index.html)、[原速视频](/media/gts/Lenovo/ClothBenchAgent_data/new_runs/20261123_msc_tool_coordination_fullflow_v2/delivery/original.mp4)。
- [完整检查](/media/gts/Lenovo/ClothBenchAgent_data/new_runs/20261123_msc_tool_coordination_fullflow_v2/workspace/owner/scene_checks/job_0009/scene_check.json)、[内部交接报告](/media/gts/Lenovo/ClothBenchAgent_data/new_runs/20261123_msc_tool_coordination_fullflow_v2/workspace/work/handoff.md)。
- 外部事后审计：`output/msc_tool_coordination_fullflow_20261123/external_audit.json`，保存计数、用量、回执核验、时间和证据哈希。这是维护者的审计，不冒充内部 Agent 产物。
- 本轮选择文件为 `output/msc_tool_coordination_fullflow_20261123/trial_authority/selection.json`；会计父工作区为上次 MSC 的 `workspace`，不是跳回较便宜的适配祖先。追加授权记录为 `config/local/msc_tool_coordination_repeat_20261123.json`，沿用既有明示 metered validation 窗口。

官方数值内核启动前再次核验：上游提交 `9c6cbe3a5bef09a967ca8d420056adfafdf1fc9a`，二进制 SHA256 `2ee2e81a9cf2b5530c8342fb82c2f478771d7e79135cf2d9660978dee76d8755`。适配器 `cipc_mixed_shell_tet_session` 0.4.0 的 bundle 摘要为 `18083a9dd8ae6fab92c03c2b0ac08857696c9a86a061f275a53cc2e73455fb77`。被动数组读回不改变官方数值内核，但其证据边界仍须披露。

## 实际发生的流程

1. 两次独立自然语言读取完成，要求保持六张布、一个可变形体积球、仅底布固定、指定尺寸/离散/位置/旋转、1.2 秒时长、真实接触和逐积分步输出。未指定步长不在解析阶段暗填。
2. `job_0001..0007` 分别从零生成六张布和体积球，`job_0008` 检查初态。每个作业均为本轮真实生成，不供应旧网格；确定性生成相同字节不等于复用旧产物。总计 5977 顶点、8640 布三角形、6000 四面体，底布 441 顶点全部固定，其余自由。
3. 内部 Agent 阅读官方 `18_sphere_on_cloth_stack.py` 及材料、初始化和步进消费者，自行提交引用、适用性分析和映射。选择原生棉布膜模量 8210 Pa、密度 472.641509 kg/m³、厚度 0.000318 m、Poisson 比 0.243、弯曲倍率 100、应变上限 1.0608、刚度 [1000,0]、摩擦 0.1、激活距离 1 mm，步长 0.02 s。它记录了网格与原生示例不同、示例资产尺度未完全披露等风险。外部未提供上一轮参数作为答案。
4. `job_0009` 为唯一物理作业，完整计划 60 步。第 35 步完成短跑独立检查并冻结；同一会话、socket 和原生进程继续到第 60 步，无状态重置，无第二次物理启动，无物理修复。
5. 完整检查、诊断和观测查询结束后，内部 Agent 同线程正常完成交接。框架的交付服务自动渲染所有真实状态，没有外部补跑整理脚本。

短跑冻结摘要为 `72b2448d9b60e987f9bd1b325e59c7c4a3b54ecc8f9b23044df952f5bea7a924`。全过程外部候选修改数为 0；不存在外部在中途帮忙改驱动后仍称无干预成功的情况。

## 核验结果

- 原生进程退出码 0，60 次积分、61 个状态、744 次非线性迭代；没有报零迭代的积分步。原生日志在接触慢步期间仍有牛顿迭代、线搜索和碰撞计算输出，未因变慢而中断。
- 固定底布最大漂移为 0。完整检查 `TARGET_BINDING_VERIFIED`，`issues=[]`；诊断 `NO_SCREENED_ANOMALY_NOT_PHYSICS_PASS`，`flags=[]`。
- 第 29 步、0.58 s 取得球—最上层布的表面近接样本，距离约 0.000149507 m，同时原生总接触计数 29541。该证据不是全局最小距离、原生接触对象对身份或连续无穿透认证。
- 9 个启动全部使用 `wait=true`。逐一核验 `launch_result.json` 的 SHA256、启动作业编号和最终返回作业编号一致，9 个不同作业各启动一次，`replayed=false`；没有悬而未决的工具请求，没有模型侧 `await_job` 搬运编号。底层 owner 等待仍正常轮询进程，不能把“模型不轮询”写成系统没有轮询。
- 61 张 PNG、HTML、manifest、MP4 共 64 个发布文件的大小与 SHA256 全部对应交付回执。抽看第 29 和第 60 帧可见球压缩后恢复和布层形变。未做额外独立视频解码逐帧验收，不把可视检查当作数值认证。
- 物理时长 1.2 s；视频 50 fps、61 帧、1.22 s，包含末帧 0.02 s 显示停留，无几何插值或修补。

## 与前次的实际对照

| 项目 | 上次 MSC | 本轮 MSC |
| --- | ---: | ---: |
| 内部工具调用 | 112 | 91 |
| 工具拒绝 | 12 | 0 |
| 物理目标作业 | 1 | 1 |
| 物理修复 | 0 | 0 |
| 完整积分步 | 60 | 60 |
| 含自然语言解析的新增可见 tokens | 4,377,884 | 5,139,515 |

这是一对工程复验，不是固定知识快照、多随机种子和相同模型决策轨迹的严格消融。证据支持本轮协调错误减少，**不支持已经省 token**；本轮可见用量反而增加 761,631，约 17.4%。不能用工具调用数下降替代 token 核算。

本轮工作区新增可见 5,103,723 tokens：输入 5,080,497，输出 23,226，其中缓存输入 4,937,216 已包含在输入中，不能重复加总。两次自然语言读取共 35,792，合计 5,139,515。输入包含反复提交的缓存上下文，不等于去重文本量或服务商账单；外部维护对话不包含在此数字中。

继承工作区历史可见用量 54,103,752；旧未知预留 10,177,396 和 3 份未定价尾部继续保留。本轮唯一模型 turn 正常完成、usage 完整、未知预留 0，没有新增未知尾部。总链条 `usage_complete=false` 是保留历史不确定性，不把它改成完整账单。

从 handoff 发布到最终交付文件发布约 2139.83 s，即 35 分 40 秒；自然语言读取约 229.86 s；原生进程实际 679.01 s，监督/准备口径计费 686.18 s；完整检查服务 123.45 s；渲染服务 46.70 s。工具回执时间差显示 `diagnose` 约 118.53 s，两次 `observation_query` 合计约 234.77 s。这些服务时间有包含关系，不能简单相加当作总耗时，时间戳口径也不等于 CPU 时间。

## 暴露的后续优化项

1. 已解决的协调问题在本轮没有复现：缺等待编号、活动作业冲突、JSON 分页超限、错误知识分类等全部为零。单次零错误不保证以后所有任务都零错误。
2. 尚未证明成本收益。此次仍有 14 次帮助读取和 16 次 JSON 分页读取。应按原始事件分析高占用的上下文与报告读取，提供可验证的紧凑摘要/精确字段查询，避免让 Agent 为拿少量结论反复搬运长报告；不能通过隐藏失败或限制有价值的源码调查降低计数。
3. 少量帧的观测查询仍有明显后处理耗时。后续应核查是否重复进行整段读取/验证；若缓存，只能按完整证据身份缓存已经验证的结果，不能绕开证据失效检查。本轮不在运行中修补，不虚称已优化。
4. 正式适配资格、原生不可见观测与异构求解器泛化仍未由这次实验解决。当前可确认的是这一个 MSC 任务的更新后自主全流程衔接已经完成。

本轮未上传实验产物或推送 GitHub；没有为获取本轮结果另改求解器或放宽检查。
