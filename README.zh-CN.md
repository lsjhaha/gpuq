# GPUQ

**实验室的多台 GPU 服务器，共用一个队列。** 通过网页、命令行或 AI Agent 提交任务，GPUQ 会在你指定的服务器之间自动选卡调度。实验矩阵里一眼就能看出哪些任务还在排队、哪些模型训完了还没评测。点开内嵌的 TensorBoard，就能对比不同 checkpoint 的表现。

**One GPU queue for your lab’s servers.** Submit jobs through the web, the CLI or an AI agent. GPUQ finds free GPUs across the servers you choose. See what’s queued, training or awaiting evaluation in a live matrix, then compare checkpoints in TensorBoard.

[English](README.md) · **简体中文** · [下载 GPUQ Web](https://github.com/lsjhaha/gpuq/releases/download/v0.4.1/gpuq-web-v0.4.1.tar.gz) · [使用指南](gpuq-web/README.zh-CN.md) · [下载 Windows 版](https://github.com/lsjhaha/gpuq/releases/download/v0.4.1/GPUQ-Desktop-0.4.1-x64.exe) · [单机 CLI](queue_runner/README.zh-CN.md)

昨晚提交了 **6 个数据集 × 4 种微调方法**，早上已有 18 组跑完。剩下 6 组的进度都在这张表里。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="gpuq-web/docs/images/transfer-dark-zh.png">
  <img src="gpuq-web/docs/images/transfer-zh.png" alt="6 个数据集与 4 种微调方法的实验矩阵，18 组完成、3 组运行中、2 组排队、1 组失败">
</picture>

点开[示例矩阵](gpuq-web/docs/examples/transfer.json)里的 **Food-101 × Full fine-tune**，能看到失败原因是显存不足。SUN397 还有两组在排队。前三个数据集已经跑齐，可以导出 CSV 整理结果。

GPUQ 通过你的 SSH 账号连接实验室的 Linux 服务器。实验矩阵沿用项目里的数据集名和方法名，点开评测结果就能追溯到实际使用的 checkpoint。

## 让 Agent 一句话部署

在 Linux 或 WSL2 上，把下面这句话发给能操作终端的 Codex、Claude Code 或其他 agent。

> 请按 https://github.com/lsjhaha/gpuq 仓库里的 gpuq-web/DEPLOY.md 在本机部署 GPUQ Web 沙箱，确认示例矩阵显示已完成 18/24 后，把访问地址发给我。

沙箱内置三台模拟服务器和一个能在 CPU 上跑的训练示例。上图来自一份模拟进度报告，导入时不会占用 GPU。[手动安装](gpuq-web/README.zh-CN.md#本地安装) · [接入自己的服务器](gpuq-web/README.zh-CN.md#接入自己的服务器)

## 把实验安排直接交给 Agent

> 把这四种微调方法在六个数据集上都跑一遍，只用 atlas-01 和 cedar-02。先让我看一下计划，确认后再提交，用 GPUQ 跟踪进度。

换一个新会话，Agent 也能从仓库里的 [AGENTS.md](AGENTS.md) 找到 [GPUQ 实验 Skill](gpuq-web/skills/gpuq-experiments/SKILL.md)。里面写清了怎么沿用工程里的配置名、把数据集和方法排成矩阵、用 TensorBoard 记录指标，以及评测该读哪个训练阶段的 checkpoint。

想让 Agent 在其他科研项目里也能用这套流程，在 **GPUQ Web 目录**运行一次 `./scripts/install-agent`，就能把 CLI 和 Skill 链接到当前用户目录。其他客户端可以执行 `gpuq-web guide` 阅读指南，或通过 `/.well-known/gpuq.json` 查找服务入口。[配置 Agent](gpuq-web/README.zh-CN.md#cli-与-agent)

## 几台服务器，共用一个队列

常用的服务器还排着十几个作业，隔壁机器却空着卡。提交作业时把两台都列入允许范围，GPUQ 会逐台检查卡型、可用显存和卡数，找到符合条件的机器就启动作业。

![三台服务器的 GPU 卡位、显存、利用率和进程](gpuq-web/docs/images/fleet-zh.png)

看 `atlas-01` 的 0 号卡。绿色标签能点进 GPUQ 作业，灰色标签是另一位用户共卡运行的进程。

**集群里明明有空卡，八卡作业怎么还没启动？** 打开「排队诊断」，这次作业只允许在 `atlas-01` 上跑，而这台机器现在只有 3 张空卡。

![八卡作业的排队原因、允许使用的服务器和当前可用卡数](gpuq-web/docs/images/queue-zh.png)

## 跨服务器迁移 Conda 环境

`cedar-02` 刚空出几张卡，调通的 `vision` 环境还在 `atlas-01` 上。打开 **Conda**，选好源服务器和目标服务器，填入要验证的模块 `torch`。GPUQ 会把环境打包到共享目录，在目标机核对校验值、还原环境，再实际导入 PyTorch。

![从 atlas-01 向 cedar-02 迁移 vision 环境，并在目标机验证 torch 导入](gpuq-web/docs/images/conda-zh.png)

批量实验可以在清单里指定 `conda_source_server`，把 `conda_policy` 设为 `auto_migrate`。即使两台机器上都建了名叫 `vision` 的环境，GPUQ 也会先比对环境指纹，再决定能否直接复用。[共享目录、迁移命令与清单示例](gpuq-web/README.zh-CN.md#conda-环境)

## 从实验设计到补评测

用数据集做行、方法做列，多个随机种子可以切换查看。后续追加实验，沿用原来的实验名和矩阵维度，新组合就会出现在同一张表里。重复跑过的组合可以分开查看。

**提交前，先看实验会展开成多少个作业。** 这里有两个 seed，每个各跑一次训练和评测。预演时就能核对候选服务器，以及每次评测要读的模型。

<img src="gpuq-web/docs/images/plan-zh.png" width="684" alt="实验预演显示两个 seed、四个阶段和评测依赖的训练产物">

**训练中，直接看每个格子的进度。** 可以读取 TensorBoard 里已有的 step、epoch 或百分比。点开评测格子，就能看到输入的模型来自 `train.checkpoint`。

![实验矩阵与选中评测格子的 checkpoint 来源](gpuq-web/docs/images/matrix-zh.png)

**训练跑完，检查哪些分数还没出。** 想把评测留到以后做，可以在提交时设为手动。等 checkpoint 就绪，在「评测对账」里选中缺的那一项，单独启动评测，训练结果继续复用。

![评测对账里已就绪的输入和待补跑的评测](gpuq-web/docs/images/audit-zh.png)

[提交第一组实验](gpuq-web/README.zh-CN.md#实验清单) · [补跑评测](gpuq-web/README.zh-CN.md#评测对账)

## 在实验页里看 TensorBoard

选好「比较范围」和「实验」，点 **TensorBoard** 就能看原生曲线。切回实验矩阵时，选中的实验会保留。GPUQ 把常用控件收进紧凑的工具栏，给运行列表和两张并排的图留出空间。点 **展开视图** 可以放大看细节。

![GPUQ 实验页内嵌 TensorBoard，左侧是运行列表，右侧并排展示训练损失与评测 RMSE](gpuq-web/docs/images/curves-zh.png)

左图是训练损失，右图是 13 个 checkpoint 在留出数据上的 RMSE。两张图用同一种颜色跟踪同一个学习率。看第 59 步，粉色曲线对应的 `lr=0.14` 误差最低，RMSE 为 **0.0082**。

训练和评测沿用框架自带的 TensorBoard writer，日志写到 `TENSORBOARD_LOG_DIR`。GPUQ 直接读取标准 event 文件，浏览器里也不用另开一个页面。[复现这组对比](gpuq-web/README.zh-CN.md#tensorboard)

## 在终端里提交和跟踪实验

网页、命令行和 agent 共用同一份实验记录。在 GPUQ Web 目录里运行下面三行，生成清单、预演、提交。用同一个 key 重试相同的提交，会返回原来的实验记录。

```bash
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

提交后，用 `./scripts/gpuq-web progress 42 --watch` 跟踪进度，把 42 换成回执里的运行编号。[配置 CLI 和 agent](gpuq-web/README.zh-CN.md#cli-与-agent)

## 下载与许可

- **[GPUQ Web · Linux / WSL2](https://github.com/lsjhaha/gpuq/releases/tag/v0.4.1)** 内含编译好的网页，首次打开默认英文。点左侧栏日夜模式下方的 **English**，选择 **简体中文**。[MIT 许可证](gpuq-web/LICENSE)
- **[GPUQ Desktop · Windows x64](https://github.com/lsjhaha/gpuq/releases/download/v0.4.1/GPUQ-Desktop-0.4.1-x64.exe)** 内置同一套网页、调度器、TensorBoard 和命令行。双击桌面图标体验沙箱，连接实验室服务器请打开开始菜单里的 **GPUQ SSH**。[安装与升级](docs/windows.zh-CN.md)
- **[单机 gpuq · Linux](https://github.com/lsjhaha/gpuq/releases/download/v0.4.1/gpuq)** 适合只在一台机器上排队的用户。通过 SSH 登录后，直接在终端预览任务、查看队列和诊断等待原因。[单机使用指南](queue_runner/README.zh-CN.md)
