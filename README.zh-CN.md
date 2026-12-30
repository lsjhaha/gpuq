# GPUQ

**GPUQ 把实验室的多台 GPU 服务器放进同一个作业池。** 你指定哪些机器能跑，GPUQ 自动选机排卡。通过网页、命令行或 AI Agent 提交实验，在一张矩阵里跟踪训练和评测，点开内嵌的 TensorBoard 就能对比各个检查点的表现。

**GPUQ gives your lab’s GPU servers one shared job queue.** Pick the machines a run can use and submit it from the web, a terminal or a coding agent. GPUQ finds the cards, tracks training and evaluation in a live matrix, and opens the matching TensorBoard curves right beside the results.

[English](README.md) · **简体中文** · [下载 v0.5.0](https://github.com/lsjhaha/gpuq/releases/tag/v0.5.0) · [安装指南](gpuq-web/README.zh-CN.md#本地安装) · [Agent 技能](gpuq-web/skills/gpuq-experiments/SKILL.md)

## 昨晚挂的实验，跑到哪儿了？

6 个数据集，4 种微调方法，一共 24 组实验。早上打开 GPUQ，**18 组已经跑完**。剩下 6 组也能一眼看清。Food-101 的全量微调报错了，SUN397 还有两组在排队，另外三组分别跑到了第 23、17、8 个 epoch。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="gpuq-web/docs/images/transfer-dark-zh.png">
  <img src="gpuq-web/docs/images/transfer-zh.png" alt="六个数据集与四种微调方法组成的实验矩阵，标出了已完成、运行中、排队和失败的分支">
</picture>

点一个格子就能看对应的作业和输入。下午补交一批新设置，沿用实验名和矩阵维度，表格会自动扩展。没安排过的组合留空。写论文时，整张表可以直接导出 CSV。

## 让 Agent 一句话部署

在 Linux 或 WSL2 上，把这句话交给能使用终端的 Agent。

> 请按照 https://github.com/lsjhaha/gpuq 的 gpuq-web/DEPLOY.md 在本机部署 GPUQ 沙箱，确认实验矩阵显示 24 组中已完成 18 组，然后把访问地址给我。

[沙箱](gpuq-web/DEPLOY.md)只需要 CPU，内置三台模拟服务器和一个可以实际训练的小型回归实验。上面的表格来自[迁移学习示例](gpuq-web/docs/examples/transfer.json)。文中的服务器、作业和资源使用记录均为演示数据。

[Linux 和 WSL2 安装](gpuq-web/README.zh-CN.md#本地安装) · [Windows x64 安装](docs/windows.zh-CN.md) · [通过 SSH 接入实验室服务器](gpuq-web/README.zh-CN.md#接入自己的服务器)

## 还剩四张卡，先跑哪个任务？

一项训练要在同一台机器上凑齐四张卡，一项短评测只要两张卡，两分钟就能结束。下图中，GPUQ 为训练预留四张卡，先把短评测放进这段空当。选中作业，就能看到它能去哪台机器、会用哪几张卡，以及这次安排的依据。

![三维调度流图。A 服务器上两张紫色卡正在预留窗口内回填短评测](gpuq-web/docs/images/flow-zh.png)

打开 **调度流图 → 演示**，拖动时间轴逐步查看这次分配。切到「二维」看具体卡号，点「体验 100 台」试试缩放、旋转和搜索。切到「回放」就能查看自己集群的历史调度记录。

<details>
<summary>展开查看二维分配图和百机集群演示</summary>

![二维视图中，107 号作业使用 A 服务器的 4、5 号卡，106 号作业等待四卡同时可用](gpuq-web/docs/images/schedule-zh.png)

![包含一百台模拟服务器的三维调度流图](gpuq-web/docs/images/scale-zh.png)

</details>

提交时可以限定允许使用的服务器。GPUQ 在候选机器里检查卡型、显存、可用卡组、路径和环境。总览里，0 号卡上绿色的进程属于 GPUQ 作业，灰色的是同卡运行的其他进程。

![三台模拟服务器的卡位、显存、利用率和同卡进程](gpuq-web/docs/images/fleet-zh.png)

<details>
<summary>明明有空卡，作业为什么还在等？空闲的机器缺 Conda 环境怎么办？</summary>

这个八卡作业只允许在 `atlas-01` 上运行。机器上有三张空卡，还得等。打开作业详情就能逐台核验，原来的选机范围保持不变。

![作业池列出运行、等待、暂停和历史作业，并解释八卡作业的等待原因](gpuq-web/docs/images/queue-zh.png)

![调度诊断逐台列出匹配数、空闲卡号、最长连续卡组和检查结果](gpuq-web/docs/images/compat-zh.png)

如果另一台服务器缺少同样的环境，打开 **Conda**，选择来源和目标机器。GPUQ 打包原环境，经共享目录传输，核对校验和，再在目标机器上测试导入指定的包。[跨服务器迁移 Conda 环境](gpuq-web/README.zh-CN.md#conda-环境)

![把 vision 环境从 atlas-01 迁到 cedar-02，并在目标机器上验证 torch](gpuq-web/docs/images/conda-zh.png)

</details>

## 这次评测读的是哪个检查点？

沿用项目里的实验名、配置路径和 TensorBoard 标签。评测清单写明要读哪个训练阶段的产物。点开下面第一个 seed 的评测格子，可以看到对应的训练阶段和实际传给评测脚本的文件。

![评测输入来自同一 seed 的训练阶段，格子下方显示输入来源与产物路径](gpuq-web/docs/images/matrix-zh.png)

上周训练跑完了，今天才写好评测脚本？打开 **评测对账**，找出已经有检查点、还没有分数的分支。可以单独补一项，也可以一次放行所有已就绪的评测。

![评测对账列出一个输入已就绪、等待手动评测的分支](gpuq-web/docs/images/audit-zh.png)

也可以[配置实验自动化](gpuq-web/README.zh-CN.md#实验自动化)，让训练一写完指定的检查点就启动评测，分数达标再跑下一阶段，或者在同类错误累计到阈值时暂缓后续分支。这些规则都由实验清单显式开启。

## 在实验页里对比 TensorBoard 曲线

GPUQ 内嵌原生 TensorBoard。选好实验范围，把训练损失和评测 RMSE 固定在一起，就能对照同一步的读数。左右两张图里，同一种颜色代表同一个学习率。

![完整的 GPUQ 实验页和内嵌 TensorBoard，包含实验选择器、运行列表、训练损失和评测 RMSE 两张图](gpuq-web/docs/images/curves-zh.png)

示例固定了随机种子，分别用 0.04、0.08、0.14 三个学习率训练。第 59 步的验证集 RMSE 分别是 **0.3577、0.0735、0.0082**。[复现这组对比](gpuq-web/README.zh-CN.md#tensorboard)

## GPU 时间花在哪儿了？

**资源分析**把 GPUQ 占用、外部作业和空闲卡位分开统计。按申请卡数看等待时间的中位数和 P95，按项目、实验或 Agent 汇总 GPU 小时。

![模拟集群七天的 GPU 利用率热力图、不同卡数的等待时间与调度统计](gpuq-web/docs/images/analysis-zh.png)

**恢复中心**把故障按原因归类，也会列出断线的服务器。SSH 断开后训练可能仍在继续。重试前可以先核查远端会话、退出记录和已声明的检查点。

![恢复中心分别展示显存不足、输入文件缺失、环境缺包等错误](gpuq-web/docs/images/recovery-zh.png)

## 在终端里操作，或交给 Agent

沙箱启动后，在 GPUQ Web 目录里用下面的命令预演并提交双种子实验。

```bash
export GPUQ_WEB_API_URL=http://127.0.0.1:5182
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

把返回的编号代入 `./scripts/gpuq-web progress RUN_ID --watch`，终端只在进度变化时输出。碰到网络中断，沿用原来的提交键和参数，就能取回之前的回执。

第一次接触 GPUQ 的 Agent 可以从 [AGENTS.md](AGENTS.md) 找到[实验技能](gpuq-web/skills/gpuq-experiments/SKILL.md)，按项目命名、组织矩阵、记录 TensorBoard 指标并关联检查点。在 GPUQ Web 目录运行一次 `./scripts/install-agent`，便可在其他项目里复用 CLI 和技能。其他客户端也能执行 `gpuq-web guide`，或从 `/.well-known/gpuq.json` 发现接口。[Agent 接入与增量监控](gpuq-web/README.zh-CN.md#cli-与-agent)

## 下载

| 版本 | 使用方式 |
| --- | --- |
| [GPUQ Web · Linux 和 WSL2](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/gpuq-web-v0.5.0.tar.gz) | 已编译的网页、CLI、TensorBoard 和[可选的 CP-SAT 调度器](gpuq-web/README.zh-CN.md#批量调度)。[MIT 许可证](gpuq-web/LICENSE) |
| [GPUQ Desktop · Windows x64](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/GPUQ-Desktop-0.5.0-x64.exe) | 安装包内置 Python 和基础调度器。[安装与升级](docs/windows.zh-CN.md) |
| [单机 gpuq · Linux](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/gpuq) | 在一台机器上直接用终端排队。[命令说明](queue_runner/README.zh-CN.md) |

[SHA-256 校验文件](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/SHA256SUMS) · [发布说明](https://github.com/lsjhaha/gpuq/releases/tag/v0.5.0)

界面默认英文。在侧栏日夜模式按钮下方选择 **简体中文**，GPUQ 和内嵌的 TensorBoard 会一起切换。
