# MSC 三次独立自主复跑

## 本阶段范围

执行此前约定的第一阶段：冻结同一工程 MSC、同一模型及物理条件，三次从零自主构建。不是故障注入阶段，不在本批运行中修改生产、构建或检查逻辑。

协议与数据位于 `output/msc_autonomous_replications_20261104`；该目录被 Git 忽略。桌面软链接 `MSC_三次自主复跑_20261104` 指向该目录；`index.html` 为图片入口，`结果说明.md` 为完整结果与问题记录。

运行前写入 `protocol.json`、`authorization.json`，固定 r01/r02/r03 和分母 3，开发基线不计入。Skill off，token observe_only，保留其余预算与安全保护，禁止候选接管或使用旧资产／答案／原生输出。

## 实际结果

| 轮次 | 状态 | 素材配方 token | 初建 token | 合计 token | 修复次数 |
| --- | --- | ---: | ---: | ---: | ---: |
| r01 | ACCEPTED | 16,071 | 79,323 | 95,394 | 0 |
| r02 | ACCEPTED | 15,578 | 83,464 | 99,042 | 0 |
| r03 | ACCEPTED | 15,594 | 116,011 | 131,605 | 0 |

总计 326,041，均值 108,680.33，中位数 99,042，样本标准差 19,936.96。六次调用完整用量与共享总账一致；缓存与 reasoning 均为输入／输出的子集，不重复计数，不含外层编程会话。

每轮七件新资产，三次原生执行（loaded/probe/formal），最终 60 步／61 帧／1.2 秒。最终必需项 51 PASS，初建准入拒绝和素材配方拒绝均为零。来源审计通过，实际配置及入口驱动与本轮模型回答逐字节相同；代码、检查器、物理参数无协议漂移。模型 thread、生成进程和正式 run_id 均独立。

## 新增实现

- `tools/report_msc_replications.py`：读取预声明协议，保留所有轮次，审计实际来源，区分精确用量、已报告下界及保守账本。未完成时不生成终稿；缺回执、未知尾部或计数不一致不伪装精确总数。代码／参数漂移不算同条件复跑。
- `tests/test_msc_replication_report.py`：合成报告逻辑测试和 opt-in 真实三轮证据测试。合成测试不计入实验样本；真实测试只读取现有产物，不调用模型或求解器。

运行只读报告：

```bash
/home/gts/anaconda3/bin/python3 -B tools/report_msc_replications.py \
  --root output/msc_autonomous_replications_20261104
```

需要写新的不可变报告时加 `--output` 并使用未占用的文件名；不得覆盖现有结果。测试入口：

```bash
CBA_MSC_REPLICATION_ROOT=/home/gts/ClothBenchAgent/output/msc_autonomous_replications_20261104 \
CBA_FROM_ZERO_ROOT=/home/gts/ClothBenchAgent/output/msc_autonomous_replications_20261104/r03 \
/home/gts/anaconda3/bin/python3 -B -m pytest -q \
  tests/test_msc_replication_report.py tests/test_msc_replication_authority.py \
  tests/test_msc_from_zero.py --tb=short
```

本次真实证据和报告定向测试 20 passed，76.66 秒，见 batch 内 `report_tests_real.xml`。此前只跑报告／授权逻辑时为 18 passed、1 skipped；真实产物测试在全部完成后显式启用。本阶段未重跑框架全量回归。

## 已记录问题，不改写本批证据

1. `SceneProduction._run` 将默认 `TOOL_ERROR` 的临时结果写入启动用 `invocation.json`，容易被当成终态。三轮真正的 `production_result.json` 都是 `PRODUCED`、returncode 0。后续应给启动记录独立 schema／STARTED 状态，并测试终态语义；本批保持核心实现冻结。
2. 第三轮零修复已使用 131,605 token，之前 120,000 只能作为预警参考，不能作为完整流程的硬限额。读取往返由前两轮的两次变成三次，累计输入增加；没有请求原始几何数组。本次不改默认预算。

## 下一阶段

独立预声明故障注入试验，检验“检查发现错误→模型修复→重新运行并验收”，保留失败及全部成本，再设置预算。三次零修复成功不证明错误恢复能力，也不证明 Skill 增益或任意仓库泛化。

新版 2.8 秒 MSC 与论文级验证仍不在本阶段验收范围。本地求解器含 Rayleigh 阻尼，不能宣称与上游论文物理完全相同。渲染和诊断复用只读工具代码，但输入绑定本批各自的真实原生产物；数据不上传 Git。
