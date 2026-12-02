# 可组合服装纸样与 CIPC 人体动作：第一阶段

本次不是自然语言自主闭环实验。目标是核实可用来源，真正运行纸样生成，并独立验证原生服装／人体动作路径；不能把这两项拼成“新生成服装已穿到人体上”的结论。

## 实现范围

- `garment_library.py`：四个组合配方、参数范围校验、纸样边界／接缝引用检查、稳定数据序列化。不接受任意 Python 类名作为用户输入。
- `generate_garmentcode_patterns.py`：调用真实 GarmentCode 程序生成纸样，不读取现成成衣网格。保存源代码版本、文件散列、人体尺寸、完整设计参数、曲线和接缝配对。
- `cipc_garment_assets.py`：单独检查 CIPC 的纸样静止态、三维穿好状态、人体网格和动作序列。三维顶点、二维材料顶点、接缝不能当作普通 OBJ 随意丢弃。
- `probe_cipc_native_garment.py`：调用未修改的原生 `5_garments.py`，明确使用已配置的 JGSL；复用原生服装与人体。检查真实输出拓扑、人体动作误差及服装实际形变。
- 新工具仍是工程开发接口，没有注册为现有自然语言流程的“已验收新服装能力”。旧方盒服装流程保持原样，历史结果不改写。

## 来源、环境与使用边界

上游为 [GarmentCode / PyGarment](https://github.com/maria-korosteleva/GarmentCode)，固定提交 `d449629979028123a5c4dc9e732a2ec19b7fce31`。本地只下载开发所需目录，未下载 GarmentCodeData 数据集或安装其 Warp 求解器。

本地源码：`/home/gts/benchmark/projects/GarmentCode_reference`。独立 Python 3.10 环境：`/home/gts/garmentcode_env`。依赖锁定表：`tools/requirements-garmentcode-worker.txt`。没有升级／修改框架 Python 3.7 或 IPC Python 环境。

上游代码的 MIT 许可证留在其仓库。人体模型、第三方仿真模块和依赖不能简单按该许可证统一认定；本次不把这些模型或实验数据加入框架 Git。纸样示例使用上游 `mean_all.yaml` 的尺寸数据，并记录来源，不宣称已测量或适配 CIPC 人体。

CIPC 实际使用原仓库 `wm2_15k.obj` 及 `Kick`／`Rumba_Dancing`；未换成人工假人、ARCSim 布片或 GarmentCode 人体模型。原仓库许可证为 Apache-2.0；第三方资产的单独出处仍需在对外发布素材前核对。

## 已生成的纸样

| 组合 | 纸片数 | 曲线边数 | 接缝对数 |
| --- | ---: | ---: | ---: |
| 短袖 | 8 | 16 | 16 |
| 带帽上衣 | 10 | 22 | 22 |
| 腰带＋裙摆 | 4 | 0 | 6 |
| 上衣＋腰带＋裙摆 | 12 | 16 | 26 |

输出目录：`output/garment_library_20261108/patterns_v4`。每款包含二维 PNG／SVG／PDF、初始三维纸片位置示意、原始 specification、规范化 `pattern.json` 和设计参数；根目录另有生成源码、参数及上游许可证的 ZIP 存档。示意图不是穿衣效果图，不存在已仿真的新成衣网格。

纸样单位是 **厘米**；设计参数中很多是人体尺寸比例，不能直接按米解释。接入 CIPC 时必须显式转换为米。`pattern.json` 保留曲线控制参数、二维纸片、三维摆放和显式接缝，不能用最近点焊接替代。

上游组件遍历使用集合，纸片字典与接缝列表的排列可能变化。规范化只排序不具物理意义的外层次序；不改变纸片顶点／边编号、接缝两侧顺序或 `right_wrong` 标记。重复生成数据比较由 `audit_garmentcode_patterns.py` 执行，不拿图片散列证明物理一致。

## CIPC 资产合同与实际发现

`dress_knife`：15,656 个服装顶点、29,456 个三角形、851 条原生 stitch。

`multilayer`：30,464 个服装顶点、58,687 个三角形、791 条 stitch。

两种服装的 `drape.obj` 均包含 **服装＋12,811 顶点人体**，不是单独服装；人体有 25,472 个三角形。预检查对比完整有序拓扑和人体初始坐标，不能仅凭顶点数相等认定兼容。

原生 `Add_Garment_3D` 先用 `vt` 建立材料静止尺寸，随后通过 `load_frame(drape.obj)` 设置穿好的三维位置。接缝记录是零基索引，普通 OBJ 面是从 1 开始；当前原生加载器要求材料索引和物理顶点索引一一对应。程序已对这些条件做拒绝式检查。

两套本地动作都有 `shell0.obj` 至 `shell120.obj`，共 **121 帧**，均逐帧检查过有序拓扑。原生示例默认 145 步会超出素材覆盖范围。预检查会在启动仿真前拒绝越界，不重复末帧凑数。

原生初始人体转换是 `[x,z,-y]`；动作目标转换是 `[x,y-0.75,z]`。保留原生时序：第 1 个时间步读取动作 `shell0`，并非偷偷改成 `shell1`。`dt=0.04s` 来自原生示例，不宣称是动作捕捉文件本身携带的采样率。

## 本轮实际测试结论

- 四种纸样各生成两次，规范化数据逐文件 SHA-256 全部相同；结果见 `generation_audit_003.json`。该一致性仅覆盖本轮配方／人体尺寸／依赖版本，不外推任意款式。
- 新增和相关回归：`validation_005.xml`，57 passed、3 skipped；跳过项不是本轮通过项。
- 原生 `dress_knife + Kick` 申请 12 步，**600.025 秒达到本工具设置的时间上限，完整导出 10 步／11 个状态（0 至 0.40 秒）**。没有完成请求的全部 12 步，不记成功，不认为已经完成服装动作序列。
- 原生输入在运行前后未改变；已导出帧的有序拓扑完整，未发现截断导出文件。第 10 步服装相对初始位置的最大单坐标变化约 0.119877 m。此项仅证明几何实际运动，不能证明应变／碰撞／缝合质量合格。
- 人体与动作目标的最大单坐标偏差为 **0.00216195 m（约 2.16 mm）**。这里只报告测量值，不以其他桥接模式的 0.1 mm 阈值推断原生求解器错误。后续须读取原生约束与收敛语义，确定该人体动作路径的验收界限。
- 原生运行目录 `cipc_dress_kick_v2`；独立导出诊断为其 `export_diagnostic.json`，`execution_complete=false`、`physics_accepted=false`。v1 的错误二进制失败记录保留，未覆盖。
- 工具随后改为对超时／失败也自动输出结构化诊断，并支持显式 `--timeout-seconds`。退出码成功只表示完整执行与导出，不表示完整物理验收。上述历史运行不因此重新记账或改为成功。

这些文件都位于 `output/garment_library_20261108`，被 Git 忽略；本次没有提交或上传任何实验数据。

## 遇到的问题及处理

1. 代理变量实际存在，Git／curl 可连接，但 pip 默认 TLS 客户端中断。逐项测试显示同一 Python／代理使用 `ssl.create_default_context()` 可正常连接。仅在安装进程中使用该上下文，证书和主机名验证未关闭；没有修改全局代理、pip 文件或框架网络代码。具体是哪项 TLS 默认值与代理链路冲突尚未细分，不冒称已经定位到某个密码套件。
2. 上游运行时用到的 `psutil` 在最小依赖中遗漏，已补齐并纳入锁定表。
3. 上游内存中的 NumPy 标量不能直接通过框架“纯 JSON 数字”检查。现在先严格序列化为数据边界，再检查；NaN／Infinity 在序列化时拒绝，没有放宽数值检查。
4. 原生 `Drivers` 会在导入时抢先插入另一个 `../../build`，使仅设置 `PYTHONPATH` 无效；首次原生实验因此加载到旧二进制并报 `zgemm_` 缺失。现在先加载并核实指定 JGSL，再运行原始驱动；没有改库文件、安装假依赖或覆盖旧实验。
5. 上游会提示欧拉角万向锁警告。当前结果保留该警告；后续三维摆放适配需要验证旋转矩阵等价性，不能将示意图视作放置正确的独立证明。
6. 本次原生例子的单线程短测试低估了运行时间，10 分钟不足以完成所申请的 12 步。这是本次执行预算设置，不是证明 CIPC 不能仿真服装；本轮保留失败／未完成状态。后续相同规模重跑应明确给更长预算，不能静默缩短所请求的动作。
7. 额外进行 1 秒超时故障测试，确认未完成仿真时仍能写出结构化失败记录。代码审查发现初版诊断将空列表的最大误差显示为 0，已修正为 `null`，并用无帧单元测试验证，以区分“没有观测”和“误差为零”。真实复测 `timeout_receipt_probe_v2` 已写出初始帧但没有完成时间步，因此其初始人体误差 0 有对应观测，仍判定未完成。该故障测试不是物理仿真成功样本。

## 仍需实现：不能混为仓库不支持

以下属于我们自己的适配工作，不能归咎于 CIPC 能力：

1. CIPC 人体的尺寸／姿态测量及可复核的放置坐标系。当前新纸样使用上游默认尺寸，不能声称适合 CIPC 人体。
2. 曲线纸样的约束三角剖分、明确分辨率、材料二维坐标与三维顶点的稳定映射；接缝边按方向和弧长匹配，允许有意的褶皱／收省长度差。
3. 不穿透人体的初始化与缝合／静态垂落准备，输出单独的初始化阶段证据。不能通过关闭正式碰撞检查、把空间盒形当成平面材料静止形状来冒充。
4. 原生接缝、材料静止度量、人体驱动及碰撞／应变的完整观测与验收。现有通用 shell observer 明确不覆盖原生 seqDBC 路径，不能直接复用其 PASS 标签。
5. 在静态人体上新生成服装通过后，再接人体动作；然后才接回“自然语言→组合参数→新素材→CIPC→检查／修复”的自主流程。

其他仓库确实不支持的能力应标为 UNSUPPORTED；跨仓库 benchmark 选择共同支持的场景。但是“原生支持而我们尚未写适配器”必须另外标为 ADAPTER_NOT_IMPLEMENTED，不能混淆。

## 可复现命令

```bash
/home/gts/garmentcode_env/bin/python -B tools/generate_garmentcode_patterns.py \
  --repository /home/gts/benchmark/projects/GarmentCode_reference \
  --output output/NEW_PATTERN_RUN

/home/gts/anaconda3/bin/python3 -B tools/audit_cipc_garment_assets.py \
  --repository /home/gts/benchmark/projects/Codim-IPC-main \
  --garment dress_knife --sequence Kick --steps 121 \
  --output output/NEW_ASSET_AUDIT.json

/home/gts/anaconda3/bin/python3 -B tools/probe_cipc_native_garment.py \
  --repository /home/gts/benchmark/projects/Codim-IPC-main \
  --build /home/gts/ClothBenchAgent/output/cipc_native_20260924_CQ3UqC/build \
  --python /home/gts/anaconda3/envs/IPC/bin/python \
  --output output/NEW_NATIVE_RUN --steps 12
```

输出路径必须新建，不覆盖旧实验。此处没有调用大模型，也没有新建论文实验数据或上传 GitHub。
