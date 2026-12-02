# 布料 benchmark 调研与框架落地：2026-09-26

## 结论和范围

本轮不是只补论文列表：已经把真实时间运动诊断、布片边长变形诊断、显式范数和时间匹配的参考点云比较接入实际代码，并在 MSC 原生短测中验证前两条计算链。**新增的是有来源的诊断和评价能力，不是未经校准的物理正确性认证。**

研究范围是本轮讨论的五项工作：RA-L 2024 Cloth Sim-to-Real Benchmark、RGBench、4D-DRESS、GarmentLab、SoftGym。核对其论文相关章节、官方仓库目录和选定执行/观测/评价路径，共登记 **19 个文件（16 个源码/数据说明文件及 3 个许可证文件头）**。不是全文逐行复现五个完整工程，也不是声称交接包全部 18 组来源都在本轮重新审计过。

[源码身份清单](benchmark_sources_20260926.json) 保存仓库 commit、文件 blob SHA、永久链接、阅读范围和未执行边界。按 branch 获取的选定文件均与所登记 commit 的 tree blob SHA 核对一致。代码独立实现，未复制第三方实现进框架，未安装上游的 Isaac Sim、Flex 或模型权重。

证据目录：[benchmark_transfer_20260926_gBPWmu](../../output/benchmark_transfer_20260926_gBPWmu)。修改前相关源码备份为该目录的 `before.tar.gz`；保留用户原有脏工作区，未提交、推送或覆盖历史实验。

用通俗的话说，现在新增流程是：**先确认读到的是同一个对象、同一批材料点和真实时间，再检查数据是否覆盖要求的窗口，然后计算运动/变形，最后把“测到了多少”与“任务是否通过”分开报告。** 需要真实参考的比较单独在评价侧执行，不把参考答案交给构建 Agent。

## 一、逐项学到了什么，以及不能照搬什么

### 1. Benchmarking the Sim-to-Real Gap in Cloth Manipulation

依据：[论文 v2 §III-B–D、式(2)–(4)](https://arxiv.org/html/2310.09543v2)；仓库 `dblanm/benchmarking_cloth`，commit `178a9b9722191c51cf0dcbc3cf0dc03701b09eb3`。

核心是共同动作语义、坐标转换、按求解器频率构造轨迹，再将现实差异、动态稳定性和运行成本分开评价。

实际代码路径：

- `bcm/envs/__init__.py::get_env`：按环境名和 MuJoCo 主版本选择后端，不是所有后端共享一份求解器配置。
- `bcm/__main__.py::main`：驱动轨迹，调用 `env.step`，收集 `info["vertices"]` 和执行时间。
- `compute_cost`：单向 Chamfer 和 Hausdorff；`compute_metrics` 用频率关系选择比较帧。
- `bcm/utils.py::get_dynamic_target_cutoff`：按布料/任务名称手工列出的切换帧，并非通用接触检测。

借鉴：把“对象在什么物理时刻是什么状态”作为评价输入；完整保存时间、顶点和计量定义。

限制：其材料拟合、预稳定化时间、目标点云、接触切换帧、`env.step` 计时都不能直接成为 MSC 协议。该计时包含后端执行路径中的工作，不是纯求解内核耗时。论文时间平滑式不能只拿一帧顶点来算。

### 2. RGBench

依据：[论文的 Eval Preprocess / Eval Metrics](https://arxiv.org/html/2511.06434v1)；仓库 `hwk0809/RGBench`，commit `5cc3d07209362b3bfdbfbc067168dea9a791690a`。

核心是以世界坐标和统一时间连接各后端，分别报告 sim→real 和 real→sim 的差异，避免只给一个掩盖可见性差异的分数。

实际代码路径：

- `rgbench/envs/base.py::BaseEnvWrapper`：`step`、`step_to_time`、`get_sim_vertices`、`get_current_sim_time`、`get_master_start_time`。
- `scripts/run_benchmark.py::load_target_pcds`：时间戳归一化、相机到世界坐标、按时间排序。
- `main`：调用 `step_to_time` 后读取实际时间和顶点；存在空顶点跳过和无指标时仅告警的路径。
- `rgbench/metrics.py`：CPU/GPU Chamfer 路径以及 `calculate_cloth_sim_stability`。

不能照搬的具体点：

1. `compute_cost` 给稳定性函数的是单帧 `(N,3)`，函数却沿第 0 维取邻近三行。这里是顶点顺序，不是时间序列；顶点重排可能改变结果。
2. CPU Chamfer 对三维输入只取第一个 batch，而 GPU 路径归约 batch；本轮新函数只接受明确的单帧 `N×3`，批序列在外层逐帧处理。
3. 空帧不能直接跳过后仍视为完整测量；缺测必须留在计划分母。
4. `detect_unstable_vertices` 的过滤返回语句被注释，不能根据函数名声称完成穿地修复或校验。
5. 不把论文的范数表述与第三方函数默认值混为一谈；新实现明确选择 L1、L2 或平方 L2。

以上是选定调用路径的静态核查，**不是推翻整篇论文实验的结论**。

### 3. 4D-DRESS

依据：[论文 §6.1、补充 §11.3，式(7)–(8)](https://arxiv.org/html/2404.18630v1)；仓库 `eth-ait/4d-dress`，commit `d1685e18b438587f00227df41ec7659e67f04df1`。

核心是把现实形状差异和相对模板的边长变化分别测量，形状像不等于变形合理。

实际发布代码核对：

- `dataset/benchmarks.py::SUBJ_OUTFIT_SEQ_CLOTHSIMULATION`：按服装类别、对象和序列显式列出评测集合。
- `dataset/README.md`：模板、扫描网格、语义标签和相机数据的结构；发布列表为 16 件服装、96 条序列。
- `dataset/extract_garment.py::extract_label_meshes`：按标签选择顶点和完全属于该标签的三角面，并重建局部顶点编号；另有明确相机坐标转换。

重要边界：扫描网格/语义抽取后的局部编号不自动成为跨帧材料点对应。本轮没有在这些发布路径中核实论文完整 CD/拉伸计分器；边长计算是依据论文公式独立实现，不能说复制并复现了官方计分代码。正文、补充文字和发布列表对服装数量的描述也有差异，应保留各自版本，不替原文静默统一。

本框架报告 `mean_squared_edge_length_change_m2 = mean((l(t)-l(phase_start))²)`，以及无量纲相对边应变。与论文式(8)的计算形式相关，但参考换成实际阶段起点，单位使用米；**不把该值叫作本构能量/J，不直接比较论文表格数值，不宣称阶段起点就是材料静止态。**

### 4. GarmentLab

依据：[论文附录 A、B.1–B.2](https://arxiv.org/html/2411.01200v1)；仓库 `GarmentLab/GarmentLab`，commit `6ee0620fddb8083d5eab554fa343cdc966c61d5f`。

核心是区分对象资产、环境、物理设置、任务动作和任务成功条件；某一帧达到目标不一定等于最终稳定成功。论文对有关任务使用持续保持条件，并说明覆盖面积对复杂服装可能不够。

实际代码核对：`Env/env/BaseEnv.py`、`Env/env/FoldEnv.py`、`Env/Config/GarmentConfig.py`、`Env/Garment/Garment.py`。配置实际传给 ParticleSystem、ParticleMaterial、ClothPrim；顶点读取存在 `_get_points_pose` 和 `get_world_positions` 两个路径，不能根据“vertices”名称直接认定坐标系。`BaseEnv.step` 包含渲染；`FoldEnv` 有导入时启动 SimulationApp 的行为，不能直接当无副作用的指标库导入。

另核对 `LearningBaseline/rl_hang/rl_utils/task_defne.py`，其中该版本 `HangTask` 仍含 Cartpole 示例状态/奖励路径；因此不把文件名当成“已经找到服装悬挂评分器”的证据。也未核实发布代码中通用的“五秒保持”实现，不声称本轮移植了它。

借鉴落点：诊断配置留在场景包，核心只实现通用算法；保持角色、阶段、原生表示及物理量语义明确。**不将其五秒阈值、铺展/折叠目标或 Isaac Sim 参数强加给 MSC。** 根目录未发现统一 LICENSE 文件，本轮不复制该项目代码或资产。

### 5. SoftGym

依据：[CoRL 2020 论文，PMLR 2021 版本](https://proceedings.mlr.press/v155/lin21a/lin21a.pdf)；仓库 `Xingyu-Lin/softgym`，commit `bb383f64cd488062587714abbae38f27ed9f2457`。

实际代码核对：

- `softgym/envs/flex_env.py::get_cached_configs_and_states`：缓存配置与真实初始状态；`get_state/set_state` 同时处理粒子位置、速度、形状和 phase。
- `reset`：选择配置/初态；`step`：一次动作包含 `action_repeat` 次内部推进，因此动作次数不等于求解步数/物理秒数。
- `softgym/envs/cloth_flatten.py`：初态生成时拾取、释放和等待稳定；覆盖面积在 XZ 平面栅格上计算；`_get_info` 归一化任务表现。

借鉴：同初始状态比较、把原始状态和任务得分分开、明确动作步与原生物理时钟。现有框架已有状态/配置哈希和开关对照基础，本轮不把它们重复算新增成果。

不照搬：平铺面积不是无穿透/无爆炸证明；归一化分母可能退化，需要独立处理。源码的两个稳定等待分支中，速度判断是否取绝对值也不同；不把该启发式变成我们的通用稳定性判据。pickle 状态缓存不会引入当前数据契约。

## 二、本轮真实代码落点

| 代码 | 新行为 | 明确边界 |
|---|---|---|
| `scene_verifier/cloth_quality.py` | 不等时间步运动量、唯一无向边变形、双向点云 CD/HD | 不内置物理失败阈值；不滤除坏点；不拟合材料 |
| `scene_verifier/quality_reports.py` | 场景选择的版本化诊断 profile，逐角色/对象/阶段报告 | `MEASURED` 只表示量已算出，不等于 `PASS` |
| `scene_verifier/checks.py` | 真实检查管线执行 profile，写 `quality_diagnostics.json` | 不改变验收汇总、不产生物理修复权限 |
| `contracts/scene_package.py` | 验证 profile、角色、来源、阶段和 evaluator | 必须 `mandatory:false`；未知项拒绝，不默默执行 |
| `native_cipc.py`、`observations.py` | 审计过的固定组件区间提供材料点身份；普通候选 JSON 的自报身份被剥离 | 其他库需明确源绑定；仅同样顶点数不够 |
| `evaluation_truth/geometry_sequence.py` | 按冻结物理时间计划逐项配对，记录实际时刻偏差 | 不按行号对齐、不插值、不寻找“最有利”延迟 |
| `tools/compare_geometry_sequences.py` | 独立评价侧文件入口，核验参考哈希和输入读取前后身份 | 参考数据可靠性仍由独立来源保证；本工具不认证真值 |
| `tools/report_native_cloth_quality.py` | 原生 MSC 开发探针的只读回放，执行场景选择的 probe profiles | 明确标识开发上下文，不注册正式 T、不新增求解执行 |
| MSC 草案 `0.3.1` | probe/formal 各一项运动和布片变形诊断 | 原 18 项检查、科学参数、预算不改，不替作者确认 |

`checker_code_digest` 已纳入新增诊断实现；选定源文件身份另有清单。旧冻结任务不自动得到新指标，历史报告和旧指标定义不被覆盖。

### 运动公式与误判控制

对同一材料点的三个相邻时刻，令 `h0=t1-t0`，`h1=t2-t1`：

```text
a = 2 * ((x2-x1)/h1 - (x1-x0)/h0) / (h0+h1)
r = (h1*x0+h0*x2)/(h0+h1) - x1
```

报告加速度范数和线性插值残差，内部平均使用明确的双侧时间权重。它是受到时序平滑评价启发的新定义，不冒用原论文 `L_s` 名称。正常匀速在不等时间步下仍为零；自由落体会有重力加速度，不能因此判不稳定；接触冲击也可能带来真实的大加速度。

### 网格与观测前提

- 顶点为有来源的稳定材料点 ID；要求完整组件。只改变字典顺序不改变结果。
- 布片参考边来自完整三角面，公共边只统计一次；实际几何/拓扑时间同步。
- 重网格、缺点、缺帧、缺来源保持 `UNAVAILABLE`；畸形数值/坏索引为 `ERROR`，不删坏点后给好分。
- 阶段窗口和最大采样间隔仍取场景包；未满窗口不能凭已有几帧作完整报告。
- 指标基于存储坐标，不是传播了所有测量误差的物理判定；报告显式说明这一点。
- 不把表面边变化冒充体积球应变，不把点云距离冒充拓扑/碰撞检测。

### 点云比较前提

支持 L1、L2、平方 L2，返回两个方向的均值/极值，明确对称 Chamfer 是两向**求和**。输入先显式换成世界米制；KD tree 避免分配完整 `N×M` 距离矩阵。没有自动 ICP、自动缩放、异常点删除或隐藏的随机表面采样。

计划中的每个时刻都保留：缺帧、空帧、时间歧义、实际/参考时间偏差过大、一帧重复充当多个计划时刻，都不会变成完整测量。参考缺失时不补零，不将另一个求解器的输出默认认证为真值。

当前 MSC 没有独立真实/解析参考形状，因此**不把 CD/HD 填入 MSC 成功条件**。比较工具已实现并有测试，但没有声称完成 MSC sim-to-real 评测。

## 三、实际测试与原生证据

| 执行 | 本轮结果 | 证明范围 |
|---|---|---|
| 修改前回归 | 563 passed，6 warnings | 原有基线；[baseline.xml](../../output/benchmark_transfer_20260926_gBPWmu/baseline.xml) |
| 新诊断针对性测试 | 39 passed | 解析正反例、报告集成、参考文件锁和原生回放；[quality_tests.xml](../../output/benchmark_transfer_20260926_gBPWmu/quality_tests.xml) |
| 全量回归，启用 C-IPC 与 Blender | **602 passed，0 skipped，6 warnings** | 包含上述测试，不能把数量再相加；[最终回归 final_tests.xml](../../output/benchmark_transfer_20260926_gBPWmu/final_tests.xml)；首次全回归另保留 `full_tests.xml` |
| IPC 环境新执行 MSC 5 步 | 退出 0，实际时间 0.1 秒，含初始状态共 6 帧，总 Newton 迭代 24 | 新的原生开发短测，不是完整 MSC |
| 正常窗口回放 | 7 对象运动 + 6 布片变形均 `MEASURED` | [native_quality_final.json](../../output/benchmark_transfer_20260926_gBPWmu/native_quality_final.json)；首次回放另保留 `native_quality.json` |
| 将要求窗口扩至 0.12 秒，仍只提供 0.1 秒数据 | 实际返回未决，工具退出 2 | [native_incomplete_window.json](../../output/benchmark_transfer_20260926_gBPWmu/native_incomplete_window.json)；这是评价计划反例，不是另一次求解执行 |

短测复用已经独立构建的 `JGSL`，SHA-256 `29532f60dbf336525334d6403db86cc3f0da4426ae45778219751a4c91610211`。未修改原生求解器或重新编译。配置 SHA-256 `5d7d78f4ac3b56ccd16d52e3240107a63a63d78b66e87d830ef9a899c23a4052`，没有调材料/步长来降低诊断值。

本次实际观测：固定底层最大加速度、相对边长变化均为零；五层自由布的最大绝对相对边应变约 `0.00248515`，体积球最大三帧估计加速度约 `9.85646 m/s²`。这些只是该短窗口的量，**不解释为已通过材料正确性、能量守恒或球—五层布接触验收**。

39 项新增测试覆盖：自由落体与匀速、不等采样、单个顶点突变、顶点顺序、刚体运动/单位转换、平方距离/方向/异常点、缺帧/缺身份/缺拓扑、空点云、非有限数、时间歧义/重复使用帧、过期映射、候选自报身份、错误参考哈希和已有输出拒绝覆盖。6 条 warning 是已有 Python 3.7 依赖弃用提示。

最终回归耗时 72.36 秒。框架测试环境实测为 Python 3.7.0、NumPy 1.15.1、SciPy 1.1.0、pytest 3.8.0；未升级依赖。13 个本轮涉及的实现/场景/测试文件身份保存在 [final_code.sha256](../../output/benchmark_transfer_20260926_gBPWmu/final_code.sha256)，可在仓库根目录用 `sha256sum -c` 复核；这不是完整传递依赖锁。

## 四、复现

框架回归在项目根目录：

```bash
CBA_NATIVE_TEST_ROOT=output/cipc_native_20260924_CQ3UqC \
CBA_RUN_BLENDER_TESTS=1 python3 -m pytest -q
```

重新做原生短测时必须选择新的输出目录，并使用 IPC 环境：

```bash
source /home/gts/anaconda3/bin/activate IPC
python tools/run_cipc_observation_probe.py \
  --repository /home/gts/benchmark/projects/Codim-IPC-main \
  --build-directory output/cipc_native_20260924_CQ3UqC/build \
  --config output/cipc_native_20260924_CQ3UqC/msc_probe_config.json \
  --output output/msc_quality_new_run \
  --steps 5 --observe on --constraints base_range \
  --timeout-seconds 120 --memory-mib 8192
```

只读重算本次已有原生数据，无需再启动求解器：

```bash
python3 tools/report_native_cloth_quality.py \
  --probe output/benchmark_transfer_20260926_gBPWmu/msc_observe_on \
  --end-seconds 0.1 --max-sample-gap 0.0200000001 \
  --output output/msc_quality_new_report.json
```

这里的 `0.0200000001` 仅为开发回放明确提供的采样容差余量，处理浮点时钟相减；没有写成 MSC 正式参数默认值。工具拒绝覆盖已有报告。

## 五、尚未完成及继续路线

1. 五个上游完整环境/论文实验均未复现；4D-DRESS 官方完整评分脚本、GarmentLab 通用任务保持评分器尚未核实，不能据此宣布“全部代码已经吃透”。现有登记给出已读具体路径，后续按实际采用组件继续追踪。
2. MSC 完整接触窗口、原有剩余必需检查绑定、校准/冻结和四条正式闭环路径仍未由本轮关闭。0.1 秒不是正式观察窗口。
3. 新变形/运动值暂不作为硬失败门槛。下一步在独立开发例中加入“正常接触冲击、不同合法材料行为、已知爆炸/缺帧/重网格”等对照，先测误判，再决定是否需要新增明确的版本化验收谓词。不能把正常大变形或加速度判为映射错，也不能通过修改物理参数制造通过。
4. 第二仓库应先证明材料点身份/重网格对应、世界坐标和原生物理时间，再接这些共用诊断。当前通用算法和显式来源接口可复用，不等于已完成 ARCSim/PF/PNCG 的运行级验证。
5. 边长和点云指标不是碰撞检测；穿透、持续接触和体积单元应变要有独立算法/原生证据，仍不能由这些指标替代。
6. 旧 `evaluation_truth/compare.py` 的历史行序号比较并未在本轮静默改义；新的显式时间入口是 `geometry_sequence.py`。旧 CSV 报告如果迁移，需重新声明坐标、单位、时间和版本，不能把历史值包装成新协议结果。

本轮没有新增模型费用/外发数据、没有改 Skill 的知识内容或开关实验条件、没有把检查实现放进候选可自报 PASS 的文本链。需要继续的是 MSC 的实际观测与校准，而不是继续堆论文名。
