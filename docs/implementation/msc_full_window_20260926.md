# MSC 完整开发时间窗与几何诊断补充（2026-09-26）

## 本轮任务与边界

用户同意继续[上一轮接触阶段测试](msc_contact_calibration_20260926.md)：补足同参数的 1.2 秒开发窗口，完善校准证据。本轮不重新定义 MSC 的科学通过条件，不把观测开关对照当作 Skill 开关消融，也不将任何轨迹自动标为物理真值。

证据目录：[msc_full_window_20260926_ADdNCj](../../output/msc_full_window_20260926_ADdNCj)。`launch_sources.tar.gz` 是预算参数化完成后、两次新运行启动前的执行源码与场景包快照，不是声称覆盖所有文件的修改前备份。

## 一、新运行如何与旧账关联

本轮计划：[plan.json](../../output/msc_full_window_20260926_ADdNCj/plan.json)。digest：

`d086fd0bca94b92e8d5c2dd65eada9af13badc760d4872da9bced5addb543fca`

新计划只新增两个原生执行：`normal_on` 和 `normal_off`；每个目标仍为 60 步、dt=0.02 s，从初态运行到累加时钟 `1.2000000000000006` 秒。每个上限改为 3600 秒、8 GiB 地址空间、512 MiB 输出、一个计算线程，两组独立进程并行执行；不是把单次求解器改成多线程。因此不可用这对样本推断独立机器上的观察开销。

以下不变：场景资产及其哈希、球与布的初始位置/旋转/缩放/速度、材料、摩擦、重力、时间步、碰撞设置、原生二进制、原生驱动与短测 child。仍用 IPC 环境。只给开发运行增加预算，没有放宽任何物理条件，没有重新编译求解器。

`continuation` 登记旧计划 digest、旧计划文件 SHA-256、四个旧执行记录 SHA-256。旧失败和超时不从统计中消失：本轮新计划分母是 2，连同旧计划的累计执行分母是 6。`restart_mode=from_initial_state_not_checkpoint` 明确这是重跑，不是把 OBJ 恢复成完整动力状态，也不拼接时间片段。

新入口参数：

```bash
python3 tools/run_msc_contact_calibration.py --root 新目录 plan \
  --repository /home/gts/benchmark/projects/Codim-IPC-main \
  --build-directory output/cipc_native_20260924_CQ3UqC/build \
  --config output/cipc_native_20260924_CQ3UqC/msc_probe_config.json \
  --normal-wall-seconds 3600 --case-set controls \
  --parent-plan output/msc_contact_calibration_20260926_xc4dVv/plan.json
```

预算只能写入新计划，旧 case 仍不可覆盖重跑。旧实验文件不因工具代码更新而改写。

## 二、四面体体积/方向诊断

上一轮已有布边长和材料点运动诊断，但它们不能检验体球内部单元。本轮新增 `scene_verifier/volume_quality.py`，并在通用 `cloth-quality-v1` profile 注册 `quantity=tetrahedral_deformation`，可通过原有检查管线计算，仍必须 `mandatory:false`。开发 MSC 审计同时对 `volume:0` 执行补充只读测量。

每个材料四面体计算：

```text
D(t) = det[x1(t)-x0(t), x2(t)-x0(t), x3(t)-x0(t)]
相对有符号体积比 = D(t) / D(reference)
翻转：两者符号相反；精确塌缩：D(t) = 0
```

初始节点排列为负方向不自动算翻转；比较的是同一个四面体相对参考的方向。参考来自该观测阶段起点，仍不宣称就是本构静止态。参考退化、拓扑或材料点身份变化返回证据不足；重复单元、坏索引、非法数值返回错误。

### 为什么不直接给 det 设置一个小阈值

接近共面时，普通浮点行列式的消去误差可能误判符号。[Shewchuk 的原始研究与代码说明](https://www.cs.cmu.edu/~quake/robust.html)解释了这个问题和精确符号判断的重要性。本轮没有移植其自适应 C 代码，而是独立实现二进制有理数整数化方法：每个存储的 binary64 坐标都可精确写成整数除以二的幂，将一个组件统一为整数网格后，用 Python 整数行列式判断符号。

因此方向符号对**单位归一化之后的存储坐标**是精确的，不使用经验 epsilon 把小而正的体积抹成零。体积比与体积大小在输出时仍舍入为双精度；若溢出或非零值会下溢成零，返回 UNAVAILABLE，不伪造可报告的零。

这一保证不涵盖测量误差、单位转换前的信息损失、两帧之间的状态、表面自交或外部碰撞；“四面体不翻转”不等于“仿真物理正确”。报告的各单元绝对体积之和也不是相交情况下的物体并集体积。

## 三、独立于待测公式的解析样本

[analytic_plan.json](../../output/msc_full_window_20260926_ADdNCj/analytic_plan.json)在评价执行前落盘，其文件 SHA-256 固定为：

`003f8bafd7f089bb030c01bac9953d19a91fdc7a195e2c5ebd80d343069e2b12`

12 个样本的预期结果直接由闭式数学关系给出，不从待测函数输出反推：平移、90°旋转、均匀压缩、各向异性缩放、镜像翻转、平面塌缩、反向参考编号、两个近共面符号案例、匀速、解析自由落体和两帧证据不足。

近共面案例的精确行列式为 `±(2^-40)^2`，朴素浮点计算会消去成 0；新方法必须保留其正/负方向。另用 40 组固定种子坐标，与独立的 `Fraction` 六项排列展开式逐项核对，而不是用生产行列式函数自己生成答案。

[analytic_results.json](../../output/msc_full_window_20260926_ADdNCj/analytic_results.json)结果 **12/12 与预设数学标签相符**。运动公式的 `1e-9 m/s²` 仅是这些解析样本的舍入误差核对精度，不是仿真稳定性阈值。

这些是算法正确性样本，**不是 12 次原生仿真，也不是独立正常/异常物理轨迹，更不是盲测留出集**。没有用它们拟合材料或提升硬阈值；真实物理误判率保持未估计。

## 四、阶段性原生产物复查

先对上轮保存的 32 帧、6851 个球体四面体作只读补充测量，结果无采样翻转、无精确塌缩；相对体积比范围约 0.440759–1.380037。来源：[previous_window_volume_audit.json](../../output/msc_full_window_20260926_ADdNCj/previous_window_volume_audit.json)。这个文件不改变旧报告，也不增加原生求解次数。

## 五、完整 1.2 秒的最终结果

[final_report.json](../../output/msc_full_window_20260926_ADdNCj/final_report.json)是两次新运行均结束、全部产物哈希核验后的报告。

| 项目 | 核实结果 |
|---|---|
| 原生运行 | normal_on 1004.675 秒；normal_off 989.982 秒；都退出码 0，未超时 |
| 物理窗口 | 两组均完成 60 步，到 `1.2000000000000006` 秒；on 侧 61 个快照 |
| 终止标记/输入身份 | 两组 `termination_flag=false`，执行期间登记输入均未变化 |
| Newton 迭代数 | 两组都是 673；不能据此宣称统计性能优势 |
| 全程导出几何 | 122 个逐帧 OBJ 加 1 个最终 VTK，共 **123 个文件，逐一哈希相同** |
| 最终原生状态 | 节点状态、约束、拓扑、材料等全部相同；排除本来就因观测开关而不同的 `step` 观测元数据 |
| 目标接触 | 首个正采样约 0.58 秒，60 个可观测时间步中有 30 个正采样；不是接触力或持续接触认证 |
| 对象对覆盖 | 21 对，各自 60 个已完成时间步均有观测；无缺失，t=0 接触仍不编造 |
| 边界约束 | 61 帧中底层全固定、自由组件未钉住的检查均 PASS；底层最大逐顶点位移 0 |
| 球体网格 | 6851 个四面体 × 61 个时刻：无采样翻转、无精确塌缩；相对体积比约 0.440759–1.380037 |

两次新运行的产物共 351,104,804 字节（执行记录写入前口径）。连同上一轮，累计真实执行 **6 次**，成功退出 **3 次**、旧超时 **2 次**、旧全部固定反例原生失败 **1 次**；累计各执行墙钟相加约 3200.870 秒。成功退出的三次包含一个有意漏固定底层的错误反例，**不能当成三个正确场景**。

报告仍为 `formal_msc_accepted=false`，原因是这是开发预算下的原生观测/诊断验证，不是已冻结所有科学细则的正式任务验收。

### 新旧场景包版本没有混用

两次新原生运行冻结的是 **MSC 0.3.1**。等待两个执行都完成并写入记录后，才将工作区草案升级到 **0.3.2**：只增加来源说明以及 probe/formal 两个 `loading_body` 体网格诊断 profile，共六个非强制诊断 profile。

与启动时的源码快照逐字段比较，变化仅为 `package_version`、`sources`、`metrics`；物理参数、角色、原有 checks、phases、assets、预算等不变。旧计划/报告没有改写，也不能继续执行旧计划时假称场景包文件未变。

随后通过实际 profile 管线对本次保存数据只读回放，得到 [package_probe_diagnostics.json](../../output/msc_full_window_20260926_ADdNCj/package_probe_diagnostics.json)：probe 三类诊断均 MEASURED，覆盖 7 个运动对象、6 张布和 1 个体球。它明确标记开发回放上下文、新包 digest 与原始执行身份，新增求解次数为 0，不冒充原运行按新包正式注册。

回放窗口使用累加时钟的末值；`max_sample_gap=0.020000000000000018` 来自 **给定 dt=0.02、60 次双精度累加**的最大相邻差，不是观测后放宽物理阈值，`time_tolerance=0`。原生解析另外逐步验证 `t_next=t_previous+h` 与连续序号，不允许这个表示差掩盖缺帧。

### 最终回归

[final_tests.xml](../../output/msc_full_window_20260926_ADdNCj/final_tests.xml)：**675 passed，0 skipped，6 warnings，151.44 秒**。相对上一轮 640 项新增 35 项；包含解析验证、累计执行历史防删减、完整原生产物回放，以及实际场景包 profile 接入测试。六条告警是已有依赖的弃用提示，未抑制。

```bash
CBA_NATIVE_TEST_ROOT=output/cipc_native_20260924_CQ3UqC \
CBA_CONTACT_CALIBRATION_ROOT=output/msc_contact_calibration_20260926_xc4dVv \
CBA_FULL_WINDOW_ROOT=output/msc_full_window_20260926_ADdNCj \
CBA_RUN_BLENDER_TESTS=1 \
python3 -m pytest -q --junitxml=新的报告路径.xml
```

这里的 675 是程序测试数，不是求解器运行数、有效物理样本数或误判率分母。

## 六、还不能据此宣称的事情

- 不是完整正式 MSC 科学验收；正式场景参数与预算仍需要按作者协议冻结。
- 未报告真实误判率。需要专家/独立来源标注的轨迹与留出集合，不能以本次求解器自身输出充当真值。
- 没有新增通用表面连续碰撞检测、体网格单元间自交检测或能量/动量认证。现有接触量仍只是原生最终 Newton 约束集合计数。
- 不代表其他异构后端已经完成原生适配；新体网格公式可以复用，但材料点身份、拓扑对应、坐标和真实时钟仍要逐库审计。

建议下一步先完善独立表面几何校验及 MSC 尚未绑定的工程要求，再将已有证据整理成作者可确认的正式协议；不要因为本次运行完成，就替作者填写尚未确认的 15 项科学参数和正式预算。若没有专家标注/独立参考轨迹，继续报告解析与受控反例结果，而不发布真实误判率。
