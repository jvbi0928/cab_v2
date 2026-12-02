# C-IPC 独立重建与原生观测实测

日期：2026-09-24。依据：作者授权“允许，可复制成功构建仓库配置”。

**结论：独立构建成功，原生观测短步正反例通过；原先的绑定/链接阻塞已解除。不是完整 MSC 场景验收，也不是 147 项交接全部完成。**

本次证据在 [cipc_native_20260924_CQ3UqC](../../output/cipc_native_20260924_CQ3UqC)。原交接包和上轮证据不改写。

## 1. 实际改了什么，保护了什么

- 原生仓库：`/home/gts/benchmark/projects/Codim-IPC-main`。它没有 `.git`，因此以 [改动前备份](../../output/cipc_native_20260924_CQ3UqC/native_before.tar.gz) 和逐文件 SHA-256 记录身份，不编造 commit。
- 本次原生源码只改 `Library/Math/VECTOR.h`：为 loader 返回的 `Vector4i` 增加长度和只读索引，支持负索引，越界抛错，不能赋值。备份对比确认其余已备份源码未变。
- 编译了原来已经写在源码里的 `CBA_Runtime_Snapshot`、`CBA_Reset_Observation` 和只读步末采集；本次没有修改积分、本构、碰撞、收敛或停止算法。
- 复用 `/home/gts/cipc/build_full_success_copy_not_active_20260618` 的成功编译配置及已有静态依赖。旧路径被明确重定位；没有直接运行带旧路径的 Makefile，没有下载依赖，也没有覆盖成功仓库。
- 新增 [独立构建程序](../../tools/build_cipc_observer.py)、[短步执行程序](../../tools/run_cipc_observation_probe.py)、[原始证据复核程序](../../tools/audit_cipc_observation_probe.py)、[显式二进制启动入口](../../tools/launch_cipc_native.py) 和 [回归测试](../../tests/test_cipc_native_rebuild.py)。修正了 [绑定探针](../../tools/probe_cipc_bindings.py) 的命名空间检查。

旧二进制保持原位，SHA-256 仍为 `8bcaba1612d9c7f66c0c0877f24baab2e1b4a5ef3d41bf98711693bbe03b9286`。

新二进制：

```text
/home/gts/ClothBenchAgent/output/cipc_native_20260924_CQ3UqC/build/JGSL.cpython-310-x86_64-linux-gnu.so
SHA-256: 29532f60dbf336525334d6403db86cc3f0da4426ae45778219751a4c91610211
```

构建使用 IPC Python 3.10.4、g++ 9.4.0，保留原有优化、CHOLMOD 等编译选项；链接 MKL 的 LP64 接口、sequential 线程层和 core，设置对应运行库路径。无需 `LD_PRELOAD` 即可导入；没有将原来诊断时的 OpenBLAS 预加载当成正式配置。旧 CMake 配置没有被覆盖，**重新构建本配置须使用新增程序，不能假定旧 CMake 已修好**。

编译单任务、每命令上限 1200 秒/16 GiB；两个编译命令用时约 73.78/0.77 秒，链接约 40.83 秒，子进程累计峰值 RSS 约 6.74 GiB。见 [构建清单](../../output/cipc_native_20260924_CQ3UqC/build/build_manifest.json) 和 [构建结果](../../output/cipc_native_20260924_CQ3UqC/build/build_result.json)。复核时 110 个原生源码哈希和 15 个已登记依赖/配置哈希均未变化。这仍不是包括全部传递头文件、系统运行库和许可证的发布级依赖锁。

绑定位于 `JGSL.FEM.DiscreteShell`，不是顶层 `JGSL`。本次也更正了早期探针查错命名空间的问题：旧模块其实有 `Compute_Telemetry`，但仍没有两个 CBA 观测端口，且 `Vector4i` 不能索引。可分别查看 [旧模块复核](../../output/cipc_native_20260924_CQ3UqC/original_bindings_corrected_namespace.json) 和 [新模块复核](../../output/cipc_native_20260924_CQ3UqC/rebuilt_bindings.json)。

## 2. 原生观测现在具体读到什么

“原生”表示读取实际加载/求解的数据，不是读配置后猜测仿真做了什么。

| 内容 | 真实来源 | 本次验证与限制 |
|---|---|---|
| 组件、节点、面、体单元 | loader 实际返回区间；`CBA_Runtime_Snapshot` 中的 X、Elem、tet | 6 片布、1 个体积球；6406 节点、8640 三角面、6851 四面体。球不是用表面 OBJ 冒充体网格 |
| 固定/自由约束 | 实际 DBC 和 DBCMotion；逐节点 XYZ 位置自由度 | 底层 441 个节点、1323 个位置自由度；其余布和球未固定；底层在短测中不漂移 |
| 位置、速度、质量、材料和体力 | 求解器节点属性、单元材料和 bodyForce 存储 | 已导出原始数据；不等于 MSC 的材料/重力检查已经全部绑定到正式任务 |
| 步长、时钟、迭代和收敛字段 | 实际积分参数 h、原生步末记录及驱动时钟 | t=0、0.02、0.04 秒；原生步序列和 h 对应；不支持把不同 dt 的驱动时钟混成同一证据 |
| 指定对象对的接触 | 原生最终 Newton 约束集合，按顶点所属组件分对 | 指标名 `ipc_final_constraint_count`；不是接触力、穿透量或连续时间接触保证 |

来源代码：原生 `Library/FEM/Shell/{DISCRETE_SHELL.h,CBA_OBSERVATION.h,IMPLICIT_EULER.h}`、`Python/Drivers/FEMDiscreteShellBase.py`；框架转换在 [native_cipc.py](../../clothbenchagent/native_cipc.py)。转换检查实际组件区间、元素归属、节点覆盖、约束和步序列。复核程序重新读取 JSONL 中的原始快照，不信任导出文件中自报的检查结论。

t=0 尚未进行求解，不能捏造接触为零；只有可用、已收敛且碰撞开启的原生步末集合，才产生逐对计数。缺少某对观测继续是 `UNAVAILABLE`，不补成 0。

## 3. 真正执行过的测试

| 执行 | 结果 | 范围 |
|---|---|---|
| MSC 主布局，观测开/关各 2 步 | 均完成 0.04 秒，总 Newton 迭代均为 9；最终节点及属性、约束、材料、拓扑逐值一致，原生 OBJ/VTK 文件哈希一致 | 同一新二进制的单组 CPU 短测，不是旧二进制对照，也不是长期/所有平台无影响证明 |
| 故意全场固定 | 实际固定 6406 节点，框架检出本应自由的组件被约束 | 明确注入的开发反例，未声称自动修复成功 |
| 故意遗漏底层约束 | 实际 DBC 为空，底层约束检查失败 | 明确注入的开发反例 |
| 独立小接触场景 | 0.04 秒固定平面—自由四面体为 7 个原生接触约束；远处布片—体物体为 0 | 真实接触正例，明确不是 MSC 球接触五层布的证明 |
| 回放删除一对接触数据 | 覆盖检查返回 `UNAVAILABLE` | 仅回放数据干预，不算新的原生执行 |
| 14 项原生证据复核 | **14/14 PASS** | [native_audit.json](../../output/cipc_native_20260924_CQ3UqC/native_audit.json) |
| 新增测试集 | **4 passed** | [native_tests.xml](../../output/cipc_native_20260924_CQ3UqC/native_tests.xml)；含原生索引只读/边界和产物篡改拒绝 |
| 全框架回归，启用原生证据及 Blender | **563 passed，0 skipped，6 warnings，68.73 秒** | [full_tests.xml](../../output/cipc_native_20260924_CQ3UqC/full_tests.xml)；包含前一行测试，不能重复相加 |

全回归代码锁为 [framework_code_lock.json](../../output/cipc_native_20260924_CQ3UqC/framework_code_lock.json)，235 个文件，摘要 `25dcf6ebcedd230e7881df9e16a73ede3be8e70e09b3bf19c3613d3682120ebc`；测试后复核摘要不变。6 个 warning 为已有 Python 3.7 依赖弃用提示。

MSC 短测还没有发生球—布接触，不能将独立小接触场景的正例移植成 MSC 通过。观测开/关单次仿真加导出计时约 4.01/3.46 秒；两次当时并行运行，有资源竞争且包含 IO，**不据此计算可信的开销比例或性能结论**。

## 4. 怎样复用新构建

在框架根目录运行。每个输出路径必须是新的，程序拒绝覆盖已有证据。

重建（输出目录只是新建示例；不要重复覆盖本次 build）：

```bash
source /home/gts/anaconda3/bin/activate IPC
python tools/build_cipc_observer.py \
  --repository /home/gts/benchmark/projects/Codim-IPC-main \
  --dependency-build /home/gts/cipc/build_full_success_copy_not_active_20260618 \
  --output /home/gts/ClothBenchAgent/output/cipc_native_rebuild_new \
  --mkl-library-directory /opt/intel/oneapi/mkl/2025.3/lib \
  --timeout-seconds 1200 --memory-mib 16384
```

复跑一个已定义的开发短测：

```bash
source /home/gts/anaconda3/bin/activate IPC
python tools/run_cipc_observation_probe.py \
  --repository /home/gts/benchmark/projects/Codim-IPC-main \
  --build-directory output/cipc_native_20260924_CQ3UqC/build \
  --config output/cipc_native_20260924_CQ3UqC/msc_probe_config.json \
  --output output/cipc_native_probe_new \
  --steps 2 --observe on --constraints base_range
```

回归测试用框架 Python 3.7；原生子测试会按构建清单选择 IPC Python：

```bash
CBA_NATIVE_TEST_ROOT=output/cipc_native_20260924_CQ3UqC \
CBA_RUN_BLENDER_TESTS=1 /home/gts/anaconda3/bin/python3 -m pytest -q
```

框架后续的冻结执行计划可以使用 `tools/launch_cipc_native.py`，明确给出 `--repository`、`--binary`、`--binary-sha256`、仓库内相对路径 `--driver` 和该驱动真正接受的 `--config`。入口先校验二进制哈希并预载精确模块，避免驱动重新选到旧 build。它拒绝重定向的二进制路径和未登记的 `LD_PRELOAD`。`--check-only` 只证明 ABI 就绪，不运行或验收场景。

**开发探针的 `msc_probe_config.json` 与原仓库 benchmark 驱动的配置不是同一个格式，不可直接互换。** 启动入口不会代替场景映射转换、输入依赖登记、观测环境和资源预算冻结。本次已验证其 ABI 检查，没有声称该入口已完成整个 SceneSession 的正式 MSC 三阶段运行。

## 5. 本次之后还缺什么，以及继续顺序

本次只解除原生绑定/链接及短步端口可调用性阻塞；不再需要作者重复批准这一工作。

1. **工程实现：**将新模块的显式启动和依赖身份接入 MSC 候选的完整 loaded/probe/formal 计划。补余下 5 组场景检查绑定：实际旋转/材料方向、支撑范围、重力、有效材料/摩擦/步长、体球尺寸/初态/间隙。观测导出存在不等于检查已绑定。
2. **实现者先调查和校准：**在独立开发实例中延长观察至发生目标交互，核定采样窗口、阈值含义、误差和存储/时间成本。当前短测采用既有开发参数，不给 15 个未冻结科学参数或 4 个预算偷偷填正式默认值。
3. **提交来源和建议后请作者冻结：**形成新 T 及预算，然后实跑正常零修复、合法修复、证据不足、运行失败四条路径。保留所有失败、修复总账、候选版本和最终引用链。
4. **仍由实现者承担：**原生 NaN/Inf 分类导出、时变约束更多边界、完整依赖和资产许可审计、制作 provider/ledger、跨库共同任务和评测导入等原交接剩余工作。没有把它们归为“等你确认”。

上轮 147 项表的 39 PASS / 70 PARTIAL / 38 NOT_RUN 是当时的不可变记录，本次不覆盖。当前原生增量证据在本文件和 `native_audit.json` 单独登记；不能把新增测试数量直接加到验收通过数，也不能凭短步结果将 X17/X18/X26 的全部细则自动标为 PASS。
