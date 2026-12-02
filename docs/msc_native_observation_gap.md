# MSC确认后：原生观测核查

后续更新（2026-09-16）：本文件是 9 月 14 日的只读调查记录，以下旧源码摘要不再标识本轮修改后的副本。现在已新增可选 C-IPC 原生出口源码及框架提取器并通过 C++ 语法/类型检查；动态库重编译和真实执行验证仍未完成。以 [本轮实施记录](native_observation_and_initial_construction.md) 为当前状态。

日期：2026-09-14。用户已确认自由下落球、5个自由布层、固定底层、中心加载必需。确认的是这四项语义，不是所有参数/表示/预算，也不是批准运行实验。

草稿升至0.1.1，仍未注册。新增必需检查 `loaded_stack_center_alignment`，复用既有空间谓词，对底层、每一层和球的中心逐一检查，而不只测球与顶层。中心算法、任务坐标轴及容差没有默认值；需确认后冻结。合成反例测试覆盖底层、中间层和球偏移，以及中心定义混用。

## 只读源码发现

本次没有导入/运行Drivers或JGSL，没有改求解器源码，没有启动物理solver。

| 源文件 | 已核查行为 | 对适配的影响 |
|---|---|---|
| `Projects/FEMShell/multilayer_sphere_contact_benchmark.py:29` | telemetry_target只能选择sphere、base_layer、top_layer之一 | 单条遥测不能证明5个层各自位置；需要同次运行多角色有效身份/范围观测 |
| 同文件 `:72` | 配置缺省layer_count是10，不是本任务确认的5 | 构建配置必须显式映射5，且加载后验证实际数量；不能直接启动默认demo并当作MSC |
| `Python/Drivers/FEMDiscreteShellBase.py:158` | configure_telemetry绑定一个顶点范围；CSV列有centroid、active_contacts、step_time等，但没有对象ID和顶点范围字段 | 不能仅由列名推出运行角色；需要与当次实际加载的范围及文件对应，不用config声明冒充实际库存 |
| `Library/FEM/Shell/DISCRETE_SHELL.h:67` | Compute_Discrete_Shell_Telemetry计算Σ(m·x)/Σm，取范围为[start,end) | CSV的centroid实际是质量中心；不能标为顶点平均中心，尤其不能与OBJ顶点平均数混用 |
| 同函数与Python `:192` | 总质量为0时位置保留0；Python丢弃返回的总质量 | 现CSV缺少中心有效性证据；不能把零位置自动判为完美居中。需要质量有效性或经确认的另一种几何中心观测 |
| Python `:180`、`:454` | active_contacts取contact_count.txt最后一行标量 | 没有目标对象对ID，也没有证明该数值采样对应关系；不作为球—层/层—层接触PASS入口 |
| Python `:458` | 输出合并shell OBJ；体球另输出vol表面OBJ | 保留组件身份与索引映射；体球表面顶点平均数不是体积质量中心 |

源码摘要（当前本地版本；不是运行验证）：

- benchmark driver：`bc2b2362ed443fc73bbc10b5b3ef2323dfb4185c30ab8f03f28a22cb652a4f8e`
- FEMDiscreteShellBase.py：`37ed71c372cff828107769dc56f2ef6031674c374094a6e130d18f1ae3aad2d6`
- DISCRETE_SHELL.h：`8cf7f6b66f983b0889ce3625e5fcd4a131c0c62964b62fcd65f874f2dbd14ca6`
- 旧框架canonical MSC YAML：`1c826759147483dcf75fcc52085b8a0adde4420522144000238246674cdc472b`

## 后续落地点

1. 居中标准先明确测什么：设计几何中心、顶点平均中心、包围盒中心、质量中心不必相等，不能只因为某接口容易导出就替作者选择。源码能证明C-IPC当前输出是什么，不能替作者决定科研标准是什么。
2. 为同一次执行增加实际对象/组件/约束范围观测；处理初始加载态和逐帧时间，保持5层独立身份。若需导出代码改动，经过修改保护并重新绑定执行输入，不能以“只改日志”无条件复用旧动态证据。
3. 为所需目标对实现具有身份和采样来源的接触观测；目前末行单个接触标量不够。先确认接触定义/时间窗口，再选择可支持它的原生出口。
4. 质量中心必须有有效质量依据；几何中心必须有一致的定义/取样集合。中心定义与容差确认后才能让新增check进入注册的自动准入标准。

此记录更新了适配细则，没有宣称C-IPC原生观测已接通或T27已完成。实验预算、物理运行和模型调用仍等待安排。
