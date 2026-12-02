# MSC 本机使用说明

范围：当前配置好的 CIPC + IPC Python + Blender + Codex 环境。不是跨仓库或清洁机器安装包，不需要重新编译已有求解器。

## 一条命令运行

先到 `/home/gts/ClothBenchAgent`。检查环境（不调用模型、不运行仿真）：

```bash
python3 tools/msc_local.py preflight
```

执行一次从零构建，并自动核对结果、渲染真实原生预览：

```bash
python3 tools/msc_local.py run --output output/新的实验目录 --skill on --execute
```

默认保留 token 限额。若明确选择先完成流程、只统计 token：

```bash
python3 tools/msc_local.py run --output output/新的实验目录 --skill on --token-mode observe_only --execute
```

关闭 Skill 用 `--skill off`；不需要预览用 `--no-preview`。输出目录必须全新，不能覆盖旧运行。IPC 原生阶段使用环境内 Python 的绝对路径，当前终端不必先手动 `conda activate IPC`。凭据不复制到交付包、不打印内容；文件存在不等于认证有效。

## 输出在哪里

- `asset_attempt_*/artifacts/`：本次实际生成的七个素材。
- `construction/scene_run/`：原生执行、观测、检查、修复及预算记录。
- `*_ledger/`：模型原始响应、调用回执和实际用量；包含失败，不能只统计成功答案。
- `result.json` 或 `pipeline_error.json`：本次主流程终态。
- `local_report_*.json`：独立核对与用量汇总。
- `preview/index.html`：通过后生成的真实原生网格预览；没有补帧或生成期望轨迹。

原有运行可以只核对或只生成预览，不产生新的模型调用：

```bash
python3 tools/msc_local.py report --output output/已有实验目录
python3 tools/msc_local.py preview --output output/已有成功目录
```

`preview` 目录已存在时拒绝覆盖。渲染失败不改写物理仿真是否通过。

## 中断怎么办

不要删目录重跑，也不要把中间 OBJ 当成求解器完整状态。现有入口包括 `scene-package resume-build`（构建）和 `scene-package resume --reconcile-executions`（已退出原生进程回执）。先核对原实现、输入和进程是否结束；缺回执/状态未知时保留预算并停止，不能假设零费用。具体参数用对应命令 `--help`。

当前验证的恢复是“不重复调用已完成操作、恢复账本和后续检查”，不是从任意仿真帧继续计算。全流程一键自动恢复所有未知崩溃窗口仍未完成。

## 结论边界

本场景工程窗口是 60 步、约 1.2 秒，51 个必选检查。通过不是独立物理真值认证。没有观测时应报告缺证据，不通过补零或改阈值放行。模式字段修复已真实跑通；冻结仿真后退回制作、更广泛源代码补丁等仍有明确边界。

Skill 配对开发实验另用 `tools/msc_completion_study.py`，会按预登记计划产生多次真实模型和仿真调用，不是一次普通运行。完整旧结果保留，原始 147 条义务的部分完成项不因 MSC 成功自动关闭。
