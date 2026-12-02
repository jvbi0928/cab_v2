# 原生观测、通用检查与自动初建：本轮实施

日期：2026-09-16。代码已实现，验证层次分开记录：框架程序测试、合成子进程闭环、C++ 语法/类型检查，不等于真实模型或 MSC 物理实验通过。

## 用通俗语言说

以前需要先有人把配置和映射写好，程序才能接着检查。现在可以先让构建模型读取冻结任务和允许访问的仓库，提出配置/驱动内容；框架审核并保存候选，再接原有“加载检查 → 短跑检查 → 正式检查 → 必要时修复”的流程。

与此同时，检查不能再只问“配置写的是不是固定”。新增原生出口会读求解器真正装进去的顶点、实际约束、材料参数和接触约束，再交给独立检查器判断。层序也不能把高度排个序就当作正确：检查的是任务指定的第 1 层、第 2 层等实际身份。

通用部分不知道 MSC 有几层、允许什么间距或摩擦值；这些由场景包规定。C-IPC 专用部分只负责把该仓库的内存数据翻译为通用观测，不替场景作者写判据。

## 1. 自动初建

入口：`scene-package build`，实现：`clothbenchagent/scene_construction.py`。

调用方先提供已注册的场景包、参数实例、仓库路径和 `scene-construction-v1` 构建政策：

- `candidate_namespace`：仓库内允许生成候选的相对目录。每轮另建 UUID/调用号目录，不覆盖仓库原文件。
- `files`：完整文件白名单，文件 ID 对应相对路径和 `config`/`source` 类别。第一版只支持 JSON 配置、Python 驱动。
- `max_generated_bytes`：显式总字节上限。
- `dependencies`：已审核的实际依赖路径、类别和 sha256，至少连同生成物覆盖配置、源码和可执行程序。资产必须在构建可见清单中。
- `plan`：调用方预先审核的加载/短跑/正式命令、输出来源、单次时限及 JSON 修复白名单。支持 `{candidate_dir}` 和 `{input:文件ID}` 替换。
- `evidence_basis`：明确合成夹具或真实求解器执行，并与计划一致。
- `dependency_inventory_confirmed`、`agent_isolation_reviewed`：调用方确认标记，**不是自动依赖扫描或操作系统沙箱**。

模型只返回 `type / instance_digest / files / mapping / capabilities`。`files` 是文件内容，不是另给的写入路径；执行权限不能由模型通过附加 `plan` 授予。框架检查完整白名单、文件语法/大小、真实源码锚点、角色与能力绑定、实际输入指纹和既有执行计划约束。

三种调用模式：

```bash
# 占位文件须按实际任务准备；这不是可直接运行的 MSC 配置。
python3 -m clothbenchagent.cli scene-package build registered-record.json \
  --policy construction-policy.json --repository-root /absolute/repository \
  --output /absolute/new-output --skill on
```

不带 `--execute`：只准备上下文，模型/solver 均为零次。增加 `--execute --proposal-command argv.json`：调用已授权的提案服务生成候选，但仍不启动 solver。再加 `--run-after-build`：接入既有 SceneSession 检查与修复；提案服务须能处理初建和修复两种上下文。每次使用新输出目录。

初建、初建拒绝、纯调查消耗共享模型次数和时间；转入修复不归零。初建拒绝不占三次运行诊断修复额度。记录保留初建单独开销与全流程累计开销；`BUILT` 仅为静态准入，不能解释成 `ACCEPTED`。Session 的 `elapsed_seconds` 只计该 Session，而 `agent_seconds` 含初建，记录中已说明。

现有限制：生成 Python 的 AST 检查不是安全证明；真实外部模型须部署读写隔离。修复仍只允许获准 JSON 字段替换，不自动改任意 Python/C++ 源码。初建失败目录和提案保留，不拼接不同候选的有利结果。

## 2. 新增的通用检查

实现：`scene_verifier/geometry_checks.py`、`predicates.py`，注册谓词从 11 个增至 16 个。

| 检查 | 真正比较什么 | 不冒充什么 |
|---|---|---|
| `spatial.ordered_stack` | 冻结的角色/索引顺序，相邻上下表面有符号间距 | 不按测量高度重排身份；只支持瞬时加载几何 |
| `boundary.component_selection` | 完整组件的全部实际顶点与完整约束集，要求全选或全不选 | 不用“固定参数存在”证明底层固定 |
| `boundary.component_stationary` | 整个采样窗口内每个顶点的最大漂移 | 不用中心不动掩盖布面形变 |
| `spatial.landmark_frame` | 两条有方向的材料边的长度、方向和非退化平面 | 不用对称物体的包围盒/PCA 猜姿态；不是任意整体形状或支撑覆盖检查 |
| `physics.parameter_range` | 指定单位、上下界内的实际生效参数观测 | 不把配置声明直接当运行值；不自动授权修改物理参数 |

接触检查另支持显式 `pairs`，例如“球与第 5 层”，不必要求球与所有层构成笛卡尔积。选择器形式为 `{"role":"角色ID","index":0}`；角色须属于本项检查，实际对象身份来自映射与原生库存。

缺完整身份/采样/材料点时返回证据不足，不补零。方向、尺寸、间距、漂移阈值、接触定义和时间窗口仍由冻结包提供。新算法不是已经替 MSC 填完全部判据。

## 3. C-IPC 原生出口

本轮修改的是 `/home/gts/benchmark/projects/Codim-IPC-main` 这一副本，**没有同步覆盖桌面或其他 C-IPC 副本**：

- 新增 `Library/FEM/Shell/CBA_OBSERVATION.h`：可选复制完成子步的最后一组 Newton 接触约束及求解记录。
- `IMPLICIT_EULER.h`：在现有更新结束后调用记录器；不改变求解公式、碰撞集构造或数值参数。
- `DISCRETE_SHELL.h`：导出真实节点、约束、网格单元、质量、速度、体力、材料与步骤记录的 Python 绑定。
- `Python/Drivers/FEMDiscreteShellBase.py`：可选记录初始态和每个完成子步。
- `Projects/FEMShell/multilayer_sphere_contact_benchmark.py`：以 loader 真正返回的范围注册底层、每层、体球；不在观测器里硬编码“5 层”。

框架对应 `clothbenchagent/native_cipc.py` 与 `cipc-native-jsonl-v1` 提取器。记录保存原始快照；提取时重新计算观测，不采用夹带的 PASS 或预先计算结果。完整库存用于证明映射对象缺失；节点/单元跨组件、重复约束、跳步、重排时钟、跨执行记录均拒绝。

执行计划显式声明：

```json
{
  "native_observer": {
    "adapter": "cipc-native-v1",
    "center_definition": "centroid",
    "length_unit": "m"
  }
}
```

上面的 `centroid` 只是接口示例，**不是替 MSC 选择中心算法**。实际计划须使用已确认的 `centroid`（全组件顶点均值）、`bbox_center` 或 `center_of_mass`；质量为零不产生假的零质量中心。阶段来源登记为 `{"path":"native/observations.jsonl","origin":"runtime_export","adapter_id":"cipc-native-jsonl-v1"}`。

SceneSession 为当次执行提供 `CBA_RUN_ID`，明确开启观察；原生记录和普通 C-IPC 输出均进入本次独立输出目录。未开启时原驱动行为保留。实际解释器、模块、驱动、依赖、资产及参数仍须进入审核后的计划/输入清单；不自动导入示例猜配置。

### 数据含义与边界

- `ipc_final_constraint_count`：指定组件对在完成 Newton 步最后约束集中的 stencil 数量。仅在启用碰撞且收敛时给出；没有初始接触快照就不伪造 t=0 的零。负编码中 PP/PE 的重数不会误当节点 ID。
- 它不是接触力、穿透深度、摩擦力或连续时间无穿透证明。接触窗口须从实际有数据的子步开始，不能为配合出口偷偷改冻结窗口。
- `ipc_newton_direction_rms_per_dt`：该动态算法退出时用于判停的 Newton 方向残差量，单位 m/s；不是通用力平衡残差。没有声明纯内核计时已完成。
- `configured_dt` 等来自实际 Python 驱动状态；`integrator_dt`、`integrator_collision_enabled`、`integrator_uniform_friction_mu` 来自实际传入完成子步的参数。两类不混称。
- 材料输出实际单元 Lamé λ、剪切 μ 的范围；摩擦 μ 单独命名。只支持均匀摩擦系数，非空组件摩擦表不压成全局常数。
- 体力/质量既给整体平均，也给逐节点最小/最大值，防止平均值掩盖非均匀加载。它证明的是实际体力，不单靠变量名认定“纯重力”。
- 第一版限 3D/double 动态壳＋体网格、固定拓扑、原生世界米/秒坐标。静态/split/flow、未审计的边界切换和额外缩放路径明确拒绝。原生流暂不接受部分轴/时间转换，避免只转几何而漏转轴向物理量。
- 已发现原驱动用 `self.dt` 调 solver、用传入 `dt` 累加时钟。在二者不同时，观测模式拒绝运行，不暗改求解步长。读入记录也检查实际子步序号和时钟增量。

### 尚未完成的原生验证

完整 `EXPORTER.cpp` 的 C++ 语法/类型检查已通过，包含新增导出绑定和模板调用。第一次诊断命令遗漏 Release 的 NDEBUG 宏且 4 GiB 内存不足；保留失败报告。校正宏后在 55 秒/8 GiB 上限内 40.39 秒通过，未修改旧 CMake 缓存。

**现有 JGSL 动态库未重编译，原生 ABI 和真实物理执行尚未验证。** 记录器遇到旧库会明确报“缺少绑定，需要重编译”，不会悄悄退回旧 telemetry。旧编译缓存指向桌面副本，后续需要针对所选源码和依赖准备隔离构建、验证模块身份，再安排已冻结预算的场景运行。不能把本轮 C++ 检查算作 T27。

## 4. Skill 与实验边界

按 skill-creator 的窄范围更新原则，Skill 升至 0.4.1：补充自动初建交接格式，`mapping.world_transform` 升至 1.1 并识别真实材料顶点证据。没有新增仓库专属答案或 MSC 数值；其余程序仍为 1.0。

on/off 使用相同初建政策、观测器、谓词、修复保护及预算。off 不读取本包正文/程序表、不导出 Skill 目录，仍能经共同接口自主提出合规配置和修复。Skill 是否更有效仍需真实消融，不由“上下文被提供过”推断。

本轮未替作者填 MSC 容差、中心算法、坐标轴、观察窗口/采样、材料/交互或运行预算；草稿仍为 0.1.2，未注册。一般支撑覆盖、任意姿态/轨迹、任意源码修复、视觉主循环、OS 隔离、跨库原生出口和真实配对实验也没有因此自动完成。

## 5. 验证与回退

测试重点：完整与缺失库存、真实约束、各类接触编码、非收敛/禁碰撞不补零、材料点与全顶点检查、时间跳步、指定对象对、模型越权提案、预算不退款、on/off 初建后修复、真正外部子进程提案桥接。数据明确标为 synthetic_fixture，没有调用真实模型或物理 solver。

证据目录：`output/native_build_20260916/`；最终测试记录见 `tests_final_2.xml`，之前轮次保留。C++ 成功记录见 `cpp_syntax_2/result.json`。源码修改前快照位于 `/tmp/cba-native-build-C3qhqS/framework-before.tar.gz` 与 `cipc-before.tar.gz`；交付目录另存备份副本、源码补丁和前后摘要。没有删除原场景或覆盖旧实验结果。回退应按本轮补丁逐文件审阅，不能对这个已有大量改动的工作区做整体 reset。
