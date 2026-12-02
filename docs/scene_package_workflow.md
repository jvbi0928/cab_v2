# 冻结场景包工作流：当前实现与使用边界

2026-09-19：MSC 推荐路线已确认，草稿更新至 0.2.0 并绑定 17 个检查；显式部分覆盖 gap 不再被已有检查掩盖。仍未达到完整执行准入，见 [MSC 制作与标定路线](msc_baseline_20260919.md)。

2026-09-17：新增可显式选择的接触发生检查 1.1，以及预登记的同次原始输出重提取；旧 1.0 语义保留，MSC 未改。见 [检查优化说明](check_optimization_20260917.md)。

这是本轮新增代码的使用说明，不是实验成功报告。当前首个科研场景包仍是草稿，不能直接启动MSC自动验收。完整状态和T01–T33对照见 [实施记录](scene_package_implementation.md)。

2026-09-16：`scene-package run` 新增 `--skill on|off`，默认 on。off 不加载 Skill，但保留模型自主调查、同一检查器和受控修复；详见 [开关与消融边界](skill_ablation_and_msc_decisions.md)。下面流程中的“条件程序筛选”仅适用于 on，off 使用共同的必需失败路由，不推荐 Skill 程序。

同日后续：新增 `scene-package build` 自动初建、5 个通用谓词及 C-IPC 原生出口源码，Skill 更新至 0.4.1。实际接口、测试与未完成的原生 ABI/物理验证见 [本轮实施](native_observation_and_initial_construction.md)。

## 用通俗语言说，程序现在怎么工作

先确认“什么才算把这个场景做对”，再让构建方选仓库接口。检查器从真正的输出里检查；失败时只报告哪里不符合，条件程序帮助调查为什么；执行控制器审核具体改动、计次、重新执行和检查。图片只能帮助找矛盾，不能替代数值通过证据。

```text
作者确认场景包 → 登记版本 → 冻结参数实例
                           ↓
调用方审核执行与访问计划；build 自动初建，或 run 接收已有候选
                           ↓
harness检查绑定 → 加载态检查 → probe检查 → formal终验 → 完整接受/失败归档
                    ↓ 不通过
             结构化反馈 → 条件程序筛选 → 有限调查 → 具体补丁提案
                    ↑                              ↓
                    └──── harness审diff、计次、应用、新输入重验
```

重要边界：`run` 仍要求初始候选已准备好；新增 `build` 可调用提案服务完成初建并衔接运行/修复，初建和修复共享模型预算。该衔接已通过合成子进程测试；真实模型服务及其操作系统隔离尚待部署。

## 谁可以决定什么

| 角色 | 职责 | 不能做什么 |
|---|---|---|
| 场景作者/实验负责人 | 确认包、参数域、允许差异、检查标准、来源、运行预算、访问与能力证据 | 不从候选输出反推一个更容易过的容差 |
| 初始构建方/Skill调查方 | 按冻结任务查仓库、给映射/具体提案和原因依据 | 不写最终PASS；不直接改harness记录或受控输入 |
| 检查器 | 对已登记谓词执行数值判断，报告证据不足/错误/支持缺口 | 不从“看着正常”自造通过规则；不把症状当根因 |
| SceneSession | 管理实际子进程、单次产物、预算、文件变化、许可、停止与归档 | 不把probe许可当正式完成；不拼各候选最好的输出 |

内容摘要用于绑定版本，不等于操作系统防写保护。`agent_isolation_reviewed` 和 `dependency_inventory_confirmed` 是负责人前置确认，不会自动创建沙箱或扫描整个动态依赖闭包。真实模型运行必须由外部隔离机制限制读写；不能给模型同用户全目录权限后声称绝无篡改/私有材料泄漏。

## 命令入口

以下在 `/home/gts/ClothBenchAgent` 中执行。命令中的占位文件需要按真实任务准备，不是现成MSC成功配置。

```bash
python3 -m clothbenchagent.cli scene-package --help
python3 -m clothbenchagent.cli scene-package validate package.json
python3 -m clothbenchagent.cli scene-package review package.json --output review.json --markdown review.md
python3 -m clothbenchagent.cli scene-package cards --output predicate_cards.json
python3 -m clothbenchagent.cli scene-package register package.json --registry registry --confirmation confirmation.json
python3 -m clothbenchagent.cli scene-package instantiate registry/scene_id/1.0.0.json --parameters parameters.json --asset-root assets --output frozen_instance.json
```

确认文件需含 `author`、`confirmed_at`、`package_digest`。摘要可用 `clothbenchagent.contracts.scene_package.digest(package)` 计算；它对规范化JSON求摘要，不是对带缩进文件的原始字节求摘要。确认摘要不匹配、同版本内容改变、未登记参数或越界都会拒绝。注册了一个带明确支持缺口的语义定义，也不意味着它可执行。

`review`是制作期集中审阅，不是执行准入：即使预算/结构尚未填好，仍列出已知参数、要求、资产、指标及确认缺口，且不改原文件或替作者确认。成功退出只表示报告生成。当前聚焦的首包和下一步边界见 [MSC收口记录](msc_package_focus.md)。

先准备、不启动求解器：

```bash
python3 -m clothbenchagent.cli scene-package run registry/scene_id/1.0.0.json \
  --parameters parameters.json --asset-root assets \
  --input-inventory inputs.json --mapping mapping.json --capabilities capabilities.json \
  --plan execution_plan.json --repository-root /absolute/solver/repo --output /absolute/new_run
```

此时写 `.prepared.json`、带实际 Skill 文本的 `.agent-context.json` 和 `.skill/scene-mapping` 资源快照，`PREPARED`不等于绑定/物理通过。确认执行计划后，显式加 `--execute` 才调用SceneSession；输出目录必须全新，不能复用目录重置三次预算。失败返回码为2，产物仍保留。

## 需要准备的真实输入

详细可执行的合成例子见 `tests/test_scene_package_pipeline.py` 的 `package_fixture`、`mapping_fixture`、`session_fixture`。里面的数值是测试用数值，**不能复制成MSC科研判据**。

- 包：语义角色/表示/模式，带来源的参数及允许域，逐条requirement及对应check或明确gap，阶段窗口和采样，资产/私有参考访问清单、指标定义和预算。所有必需动作都必须有检查，不能遗漏。
- `inputs.json`：文件ID→绝对path/category。至少列config、source、实际executable，包含所需asset及影响执行的依赖。缺少依赖的声明不能获得真实可复用证据。
- `mapping.json`：实例digest、组合ID、repo版本、role→运行对象/组件ID、完整capability_id、field_path、data_type、unit、entrypoint、mode、representation与核实能力。不填agent自造candidate摘要，实际候选摘要由harness计算。
- `capabilities.json`：精确ID、状态、字段/类型/单位/入口、支持模式/表示、features与源文件path/sha256/symbol/line。只匹配父级名字或源码行无该symbol不能通过。首次真实能力仍需运行验证。
- `execution_plan.json`：显式 evidence_basis（`synthetic_fixture`或`measured_solver_run`）、依赖确认、loaded/probe/formal的argv/cwd/timeout_seconds/sources、允许修复JSON指针。真实测量必须记录execution_environment中的cohort、os、hardware、threads、gpu、time_step、resolution、stopping_criteria；不适用的项必须明确解释。
- 预算：max_repair_attempts固定3；max_solver_executions、max_solver_seconds、max_agent_calls、max_agent_seconds为确认的正上限。补观察的extensions必须预登记、计成本，只支持restart_mode=`from_start`，不接受改变分辨率/步长的input_overrides来授权目标配置。

每个stage的命令是argv数组而非shell字符串；`{output_dir}`会替换为该次独立输出路径，也提供`CBA_OUTPUT_DIR`、`CBA_STAGE`环境变量。程序不会导入或自动执行仓库demo来猜接口。

## 观测不是配置声明

五种入口都要求来源为实际运行导出，文件必须属于本次execution的harness摘要清单：

| adapter_id | 输入 | 关键约束 |
|---|---|---|
| runtime-json-v1 | 包含observations数组的JSON | time/time_unit、kind、subjects、value、unit等来自原生运行记录；不读取自报PASS |
| runtime-csv-v1 | 原生数值CSV及显式列映射 | 只按登记列提取；数值坏数据报ERROR；对象对必须精确 |
| world-obj-v1 | 实际世界坐标OBJ | 须绑定真实object_id/time/runtime_binding_ref；可显式选择稳定组件顶点；配置transform不是运行后几何 |
| runtime-inventory-json-v1 | 标明complete的实际运行对象清单 | 只有真实完整清单才可将缺对象判FAIL；不完整/无证据为UNAVAILABLE |
| cipc-native-jsonl-v1 | 带完整节点/单元/约束/步骤的原生快照流 | 重新推导观测、检查连续子步身份；需重编译新增绑定，当前尚无真实执行验证 |

可登记source.time_mapping转换帧时钟、source.coordinate_transform转换坐标/长度单位，必须有来源。旋转后的AABB不能由旧AABB一般性还原；非轴置换情况要求重新从几何提取，不接受随意变换包围盒后授予通过。

C-IPC 原生流第一版限定任务使用原生世界米/秒坐标，不允许以上部分转换，避免只转换几何却漏转轴向物理量。详细限制见本轮实施文档。

接触采用**原生目标对象对、指定指标、明确采样**；不以全局接触数、bbox相交或文本`contact > 0`代替。采样接触比例不是连续时间无穿透证明。纯净无输出、缺身份、窗口不足、缺采样均不补零。

## 修复提案与三次计数

2026-09-15 已接入桌面草案整理后的 Scene Mapping Skill 0.4.0；具体加载、版本绑定、项目发现入口、导出与验证边界见 [Skill接入说明](scene_mapping_skill.md)。查看实际安装内容可用 `scene-package skill-info`，导出新快照可用 `scene-package skill-export --output /absolute/new-directory/scene-mapping`。

目前程序为 `mapping.world_transform`、`mapping.constraint_selection`、`mapping.motion_binding`，均标记源码推导待solver验证。按检查家族、表示、核实能力和实际证据类型筛选；所有排除原因保留。没有适用程序不会整场景盲目重写。

使用 `--proposal-command proposal_argv.json` 可接已获准、**外部隔离**的服务。命令读`CBA_CONTEXT_PATH`和`CBA_SKILL_DIR`中的本次Skill快照，只向`CBA_PROPOSAL_PATH`写JSON，调用有次数和时间上限。返回 `type=investigation` 计调查预算；返回patch进入三次修复预算。

patch必须含当前candidate/report摘要、程序ID/版本、check_ids、选择理由/未选候选、原因和具体文件摘要/定位、因果论证、预期效果、复验check_ids及operations。原因记录只是可审查假设，不是数学证明。

当前operations只支持 `json_field_replace`：file_id、精确JSON pointer、before、after。harness重新读取原值、检查白名单及深层保护字段、生成实际diff，全部验证后应用。拒绝/no-op算一次但不启动无意义solver；实际改动后旧动态证据失效，从loaded重验所有必需条件。任意Python/C++源码补丁、改变准入标准/物理模型不会因“Skill建议”被允许。

当当前阶段通过时立即推进，不增加修复。失败但证据已充分，也复用该失败证据，不能无限重跑等成功。完整正式阶段才可能ACCEPTED；收敛/质量测量差保留测评结果，不自动移动物体或改变物理掩盖它。

## 重解析、视觉与失败产物

`scene-package replay` 支持同一candidate每阶段选择一份原始execution，再按新sources解析。`--execution`可以是记录列表JSON，`--mapping`使用candidate记录中的实际mapping；这是有代码版本的另一次审计，不是新的solver运行，也不直接产生SceneSession执行许可。

`scene-package render` 用实际几何生成带相机/时刻/摘要的视图；当前是单独辅助工具。`validate_visual_observation`验证结构化发现；`evaluate_checks(..., visual_findings=...)`接受这类辅助输入。**它们尚未自动连到真实模型和主Session的视觉调度**。数值FAIL不覆盖；有依据冲突保持未决，模型自行写resolution无效；人工解除机制尚待接入。

每次Session输出 frozen_task_instance、mapping_plan、input_inventory、execution_plan、capabilities、skill_bundle、candidates、events、execution_records、executions、checks、repairs和run_card。实际提案调用还保存agent_contexts；Skill上下文提供次数不是模型遵循证明。checks下含observations/check_results/check_summary/diagnostic_feedback/人读MD。修复与执行计数不因失败丢失。

`scene-package summarize` 分开模拟/真实测量，报告包、参数实例、组合、运行、完整观测、接受和状态分母。solver_seconds是子进程墙钟时间（含启动与求解器导出/IO），不是纯内核时间；解析/检查/agent时间单列，其他开销在elapsed_seconds中。原生残差等缺少时仍是缺失，不能拿墙钟或0代替。

旧`run-case`仍保留建包/历史报告能力，但新建契约使用`frozen-scene-v1`：旧agent CSV、NO_REPAIR_REQUIRED、diff报告不再授权新正式运行。旧prompt仅用于准备/调查。旧finalize的strict gate失败仍执行后续归档，保留非零码和错误原因。历史文件没有被“追认”为新协议通过。

## 无物理实验的复现命令

```bash
python3 -m pytest -q
python3 -m tools.scene_pipeline_demo --output /absolute/new_synthetic_demo_directory
```

demo确实启动Python子进程、改测试配置并得到新输出，但数据由夹具定义，**不是物理solver，不是模型自主修复，不是T27真实配对修复**。它用于复查计次、diff、阶段许可和归档机制。
