# 内存硬限制：旧版控制器兼容与权限边界

## 本次解决什么

框架已有的硬限制入口，只能核对 cgroup v2。现在新增显式 cgroup v1 后端；素材制作、共享提案调用、求解器执行原有的 `resource_envelope` 入口都能使用。

它们都是“核对操作系统已经设置好的限额”，不是自行获得管理员权限、创建控制组或修改正在运行的用户会话。程序先通过检查，再启动相应工作；无法核实时直接停止，不退回普通内存轮询。

## 两种配置不能混为一谈

v2（保持原有配置名称；末尾 `v1` 是本框架协议版本，不是内核版本）：

```json
{
  "backend": "inherited-cgroup-v2-v1",
  "max_memory_bytes": 8589934592,
  "max_swap_bytes": 0,
  "max_tasks": 128
}
```

v1 新增配置示例：

```json
{
  "backend": "inherited-cgroup-v1-v1",
  "max_memory_bytes": 8589934592,
  "max_memory_plus_swap_bytes": 8589934592,
  "max_tasks": 128
}
```

两个示例都是内存上限 8 GiB，但第二个要求的是“内存与交换空间合计不超过 8 GiB”，**不是**“交换空间为零”。v1 的 `memory.memsw.limit_in_bytes` 是合计限额；不能把它减去内存限额就宣称得到了独立 swap 上限，也不能靠 `memory.swappiness=0` 声称完全禁用交换。

v1 配置携带 `max_swap_bytes` 会直接报错；v2 不可用时不会自动选 v1。现有实验配置没有被替换：是否采用不同资源协议，必须由实验负责人明确选择。`max_tasks` 是内核任务数（包括线程），不是仅统计 Python 子进程。

## 检查顺序

1. 验证配置字段、正整数限额与协议版本，拒绝无限额、未知字段和自动降级。
2. 读取当前进程 `/proc/self/cgroup` 和 `/proc/self/mountinfo`，解析实际控制器、挂载点与子目录；不把 `/sys/fs/cgroup/memory` 这样的常见路径写死。兼容合并挂载、不同控制器分属不同组、挂载子树、标准转义路径；不可见路径、歧义、根控制组等不作猜测。
3. v2 检查 `memory.max`、`memory.swap.max`、`pids.max`。
4. v1 检查 `memory.limit_in_bytes`、`memory.memsw.limit_in_bytes`、`pids.max`，要求 `memory.use_hierarchy=1`（子组一起记账），且 `oom_kill_disable=0`（避免超额后因禁用 OOM 处理而挂住）。
5. 每项都必须存在、可读、数值不宽于要求；缺失、无权限、无限额或配置过宽即停止。报告区分“控制器存在”与“要求的限额已生效”。

当前验证的是所在组的直接配置；不会仅凭祖先目录或 systemd 配置字符串推断直接配置已满足。祖先限额可能进一步收紧实际可用额度。包含其他任务的组会共享额度，不能声称每个任务都有同等独占配额。控制组迁移、外部修改限额、恶意同用户进程绕过，不在该只读检查器的安全承诺内。

## 不启动任务即可诊断

```sh
python3 -m clothbenchagent scene-package resource-envelope \
  --authority /绝对路径/资源要求.json \
  --output /新的输出路径/诊断结果.json
```

退出码 0 表示读取到的限额满足要求，报告状态为 `VERIFIED`；退出码 2 表示不可用或配置错误。`VERIFIED` 不表示已做过真实内存分配/OOM 实验，更不是场景的物理检查 PASS。

这个入口不启动模型、Blender 或求解器，不修改内核配置；可选输出文件保留为不可变证据。报告包含实际组路径、各接口原始值、当前用户的写权限、目录所有者及具体失败原因。v1 的超大“无限额”数值以字符串保存，避免超过 JSON 精确整数范围。

## 本机检查结论

内核为 Linux 5.15.0-139-generic，systemd 245，混合控制组布局。沙箱外的只读检查确认：

- 内存、内存与交换空间合计接口存在；当前两个限额读数均为 `9223372036854771712`，不是配置好的 8 GiB 限额。
- `pids.max=max`，当前也没有要求的任务数上限。
- `memory.use_hierarchy=1`，`oom_kill_disable=0`。
- 当前 memory/pids 组目录由 uid 0 管理，uid 1000 对限额文件及成员迁移文件没有写权限。
- 系统服务 `user@1000.service` 虽显示 `Delegate=yes`，也不能据此认定旧版 memory/pids 已经委派给当前用户。systemd 245 文档明确说明：旧版层级下用户级管理器不提供这种资源控制。仅设置 `systemd-run --user` 的属性不能作为限制实际生效的证据。

因此，准确结论是：**本机有硬限制能力；当前任务没有符合要求的限额，当前用户也不能直接设置这个组。**不是整台机器缺少内存控制器，更不是必须更换机器或重装 IPC 虚拟环境。

## 下一步需要的权限与安全步骤

尚未实施：为真实实验创建独立受控组，以及在该组中进行超限终止测试。需要管理员授权或管理员提供已经配置好的独立启动环境。

建议只为本实验建立独立、可清理的系统级临时任务环境。不得修改整个 `user@1000.service` 的限额、全局关闭 swap、改启动参数或影响已有实验；仿真本身仍以普通用户身份运行。必须将框架及其子进程放入 memory 和 pids 对应受控组，并在目标进程内部用上述入口回读核验。不能仅凭管理员命令返回成功或服务属性存在判定配置完成。

授权后先做一个小额度的独立测试：正常分配能结束，超过额度会被拒绝或触发组内 OOM，记录控制器计数、子进程退出与组内清理证据；确认不会杀死组外任务后，再接入 MSC。不要直接用整机剩余内存做压力试验。

这项兼容不涉及物理检查阈值、资产、模型调用或 IPC 依赖变化。磁盘硬配额、自动特权配置、强制独占、OOM 后自动修复以及真实超限归因仍不是本轮已完成能力。

## 依据

- [Linux 5.15 旧版内存控制器文档](https://raw.githubusercontent.com/torvalds/linux/v5.15/Documentation/admin-guide/cgroup-v1/memory.rst)：内存/合计限额、层级记账、交换空间语义、设置后必须回读。
- [Linux cgroup v2 文档](https://docs.kernel.org/admin-guide/cgroup-v2.html)：独立内存与交换上限。
- [Linux pids 控制器文档](https://docs.kernel.org/admin-guide/cgroup-v1/pids.html)：内核任务计数、继承与 fork/clone 限制。
- [systemd 245 对应文档源码](https://raw.githubusercontent.com/systemd/systemd/v245/man/systemd.resource-control.xml)：旧版层级的用户级资源控制限制。

旧版内核文档自带陈旧提示，本次使用与本机主版本对应的 5.15 文档和实际接口读数；没有据此声称其他内核的所有差异已被验证。

## 本轮验证记录

输出目录：`output/cgroup_compat_20260929_OmQzkQ`。定向测试 59 项通过；完整回归 920 项通过、0 失败、0 跳过（59 项包含在其中）。测试源码锁共 287 个文件，回核一致。真实主机 v1/v2 探测均按实际配置得到 `UNAVAILABLE`，没有伪造成功配置；本轮没有真实内存超限终止实验。

新生成的 MSC 七资产素材回归成功，原始动态证据保持不变。详细文件索引见 [本轮结果说明](../../output/cgroup_compat_20260929_OmQzkQ/结果说明.md)。
