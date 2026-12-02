# 短袖短款连衣裙试验（2026-11-08）

## 用户要求与范围

换成连衣裙，裙子稍短一些。上一件半身裙保留原始失败结果，不重跑、不覆盖。
本次是明确参数的服装工程试验：新测量、新纸样、新网格、实际 CIPC 缝合和运动。
没有调用自然语言 agent，不宣称新增款式已注册到自主自然语言全流程。

## 版型

- GarmentCode 固定源码版本下的 `dress = Shirt + StraightWB + Skirt2`，组件间具有真实缝合关系。
- `skirt.length=0.4`（原半身裙为 0.55），`sleeve.length=0.3`。
- `waistband.waist=1.02`、`waistband.width=0.2`；其余来自已记录的目录默认参数。
- 根据本次测量：裙片长 49.8126 cm，比原配置短 11.9297 cm；腰带宽 3.6 cm。
  这是纸样长度，不是承诺运动中的下摆离地高度。
- 名义网格间距 0.01 m，实际生成 12 片、24 组缝边、515 条原生约束、9507 顶点、17790 三角形。
- 左右上身布片使用已有 wm2 初始分离规则；无左右前缀的裙片、腰带不被虚构成左右部件。
  全部布片继续接受精确初始穿插与直线缝合路径检查。

## 未改变的条件

仍为 wm2 去独立头发组件的人体及其严格映射的 Rumba_Dancing 80 帧，dt=0.04 s。
不减小动作、不换动画、不复用旧服装、不修改实际运动帧。
继续使用固定 100 的缝合刚度、原材料和接触参数；静置需连续通过 5 秒，额外等待总限 10 秒。
人体精度使用已批准的 balanced-v2（本人体最大坐标误差上限约 3.036 mm）。
接缝 2 mm、拉伸与穿插等门槛保持不变。80 步完成与否以独立审计为准。

## 可重复运行入口

`tools/run_garment_catalog_trial.py` 将原有工程试验流程参数化，接受目录款式、数值参数和分辨率。
不是任意人体或任意求解器的通用接口；当前仍绑定经过检查的 wm2/CIPC 实验环境。
运行前归档代码与哈希；运行后检查源代码未变。失败也保留原生状态、独立审计和实际帧渲染。
本次运行中不修改被冻结的执行代码。

```bash
/home/gts/anaconda3/bin/python3 -B tools/run_garment_catalog_trial.py \
  --output /media/gts/1A807FBB807F9C47/ClothBenchAgent_runs/20261108_dress_short_balanced_v1 \
  --style dress --spacing-m 0.01 \
  --design-overrides '{"skirt.length":0.4,"sleeve.length":0.3,"waistband.waist":1.02,"waistband.width":0.2}'
```

## 检查记录

新增入口测试及服装库、运动精度、稳定窗口相关回归：88 passed；
扩展到初始化、放置、缝合路径、独立审计和人体映射后：241 passed。
记录：`output/dress_short_20261108/regression_001.xml`、`regression_002.xml`。
真实生成和网格化完成，零步原生载入及初始放置检查通过：无检测到的人体/非相邻布片穿插，缝合直线路径无阻挡。
初始检查不等于已完成穿衣或运动；最终原生结果与独立审计如下。

完整产物目录：
`/media/gts/1A807FBB807F9C47/ClothBenchAgent_runs/20261108_dress_short_balanced_v1/`。

## 最终结果（2026-11-09 完成）

真实连续原生运行，没有复用已穿好的服装，没有修改动作幅度或门槛：

- 初始化 39 步完成；之后不清零速度、不重启求解器。
- 5 步静置资格检查后，连续 125 步即 5 秒静止验证通过；一次窗口，无失效窗口。
- 进入 Rumba 动作，前 64 步全部通过。
- 第 65 个动作步（源帧 64、全局步 234）只在 `body_target_precision` 失败，正常记录并停止。
- 实际最大人体坐标误差 3.057967648 mm，门槛 3.035917798 mm，超出 0.022049850 mm。
  同一步整体相对 L2 误差 0.00840329，低于 0.01 门槛。
- 完成的 65 个动作步内，最大缝口 0.772566 mm，低于 2 mm；最大主拉伸 1.120792，低于 1.13967。
  失败步的最大缝口只有 0.403909 mm。这不是接缝张开导致的停机。
- 已完成的静置/运动步均无检测到的人体表面穿插、非相邻布片穿插。
  原始分片相交计数仍保留；显式已闭合缝边的逻辑邻接按现有规则区分，不把原始计数说成零。
- 动作实际积分 2.60 秒，源姿态覆盖 0..64（2.56 秒跨度）；没有生成或声称后续 15 步。

独立审计 `errors=[]`，来源、哈希、原生绑定和回放一致性检查通过；
`initialization_gate_passed=true`、`static_window_passed=true`，
`dynamics_gate_passed=false`、`physics_accepted=false`、`autonomous_nl=false`。
失败结果不改标签，不因超限幅度很小而事后放宽规则。
审计 SHA256：`b58b9ecc84b5fac4b5854f8db210573d9d8abcf2cef5992140f47aadf8ddbdf2`。

原生执行约 3490.04 秒；独立审计约 218.18 秒；完整批次约 3768.96 秒。
初次缝合第一步约 573.76 秒，是主要开销之一。
无超时、无外部中断，批次 `sources_unchanged=true`；生成、载入、放置、报告和渲染成功。
原生与审计均返回 2，准确表示完整 80 步动态验收未通过。

## 图片与证据

- [重力加载完成的连衣裙](</media/gts/1A807FBB807F9C47/ClothBenchAgent_runs/20261108_dress_short_balanced_v1/preview/step_0039.png>)。
- [第 65 个动作步的真实画面](</media/gts/1A807FBB807F9C47/ClothBenchAgent_runs/20261108_dress_short_balanced_v1/preview/step_0234.png>)。
- [阶段对照页](</media/gts/1A807FBB807F9C47/ClothBenchAgent_runs/20261108_dress_short_balanced_v1/preview/index.html>)。
- [原始批次结果](</media/gts/1A807FBB807F9C47/ClothBenchAgent_runs/20261108_dress_short_balanced_v1/batch_result.json>)。
- [自动审计汇总](</media/gts/1A807FBB807F9C47/ClothBenchAgent_runs/20261108_dress_short_balanced_v1/continuous/RESULTS.md>)。

图像来自真实导出的原生网格，没有插值补帧、后期焊接接缝或美化形变。
本次证明这套短款连衣裙能生成并穿着，且通过此前半身裙失败的第 47 个动作步；
不能据此证明所有服装、全部动作或任意人体都可靠，也不能宣称 80 步完成。
若后续要处理这类轻微人体精度越线，应另行讨论通用的精度判定或原生约束收敛机制，
与服装接缝安全门槛分开处理；本次没有为过关而追加修改。
