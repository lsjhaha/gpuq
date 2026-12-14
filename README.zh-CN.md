# GPUQ

**在实验室的多台 GPU 服务器上排队跑实验，跟踪每组训练和评测。**

[English](README.md) · **简体中文** · [下载 GPUQ Web](https://github.com/lsjhaha/gpuq/releases/download/v0.4.0/gpuq-web-v0.4.0.tar.gz) · [使用指南](gpuq-web/README.zh-CN.md) · [下载 Windows 版](https://github.com/lsjhaha/gpuq/releases/download/v0.4.0/GPUQ-Desktop-0.4.0-x64.exe) · [单机 CLI](queue_runner/README.zh-CN.md)

昨晚把 4 种微调方法放到 6 个数据集上跑。早上起来，24 组实验跑完了 18 组。剩下的 6 组里，哪些还在跑，哪些没排到卡，哪些需要你处理？

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="gpuq-web/docs/images/transfer-dark-zh.png">
  <img src="gpuq-web/docs/images/transfer-zh.png" alt="6 个数据集与 4 种微调方法的实验矩阵，18 组完成、3 组运行中、2 组排队、1 组失败">
</picture>

点开[示例矩阵](gpuq-web/docs/examples/transfer.json)里的 **Food-101 × Full fine-tune**，能看到失败原因是显存不足。SUN397 还有两组在排队。前三个数据集已经跑齐，可以导出 CSV 整理结果。

GPUQ Web 通过你的 SSH 账号连接实验室的 Linux 服务器。你可以把一批实验交给同一个队列，按论文里的数据集和方法查看进度，追溯每次评测读了哪个 checkpoint，再打开内嵌的 TensorBoard 比较曲线。

## 让 agent 一句话部署

在 Linux 或 WSL2 上，把下面这句话发给能操作终端的 Codex、Claude Code 或其他 agent。

> 请按 https://github.com/lsjhaha/gpuq 仓库里的 gpuq-web/DEPLOY.md 在本机部署 GPUQ Web 沙箱，确认示例矩阵显示已完成 18/24 后，把访问地址发给我。

沙箱内置三台模拟服务器和一个能在 CPU 上跑的训练示例。上图来自一份模拟进度报告，导入时不会占用 GPU。[手动安装](gpuq-web/README.zh-CN.md#本地安装) · [接入自己的服务器](gpuq-web/README.zh-CN.md#接入自己的服务器)

## 几台服务器，共用一个队列

常用的服务器还排着十几个作业，隔壁机器却空着卡。提交作业时把两台都列入允许范围，GPUQ 会逐台检查卡型、可用显存和卡数，找到符合条件的机器就启动作业。

![三台服务器的 GPU 卡位、显存、利用率和进程](gpuq-web/docs/images/fleet-zh.png)

看 `atlas-01` 的 0 号卡。绿色标签能点进 GPUQ 作业，灰色标签是另一位用户共卡运行的进程。

**集群里明明有空卡，八卡作业怎么还没启动？** 打开「排队诊断」，这次作业只允许在 `atlas-01` 上跑，而这台机器现在只有 3 张空卡。

![八卡作业的排队原因、允许使用的服务器和当前可用卡数](gpuq-web/docs/images/queue-zh.png)

## 从实验设计到补评测

用数据集做行、方法做列，多个随机种子可以切换查看。后续追加实验，沿用原来的实验名和矩阵维度，新组合就会出现在同一张表里。重复跑过的组合可以分开查看。

**提交前，先看实验会展开成多少个作业。** 这里有两个 seed，每个各跑一次训练和评测。预演时就能核对候选服务器，以及每次评测要读的模型。

<img src="gpuq-web/docs/images/plan-zh.png" width="684" alt="实验预演显示两个 seed、四个阶段和评测依赖的训练产物">

**训练中，直接看每个格子的进度。** 可以读取 TensorBoard 里已有的 step、epoch 或百分比。点开评测格子，就能看到输入的模型来自 `train.checkpoint`。

![实验矩阵与选中评测格子的 checkpoint 来源](gpuq-web/docs/images/matrix-zh.png)

**训练跑完，检查哪些分数还没出。** 想把评测留到以后做，可以在提交时设为手动。等 checkpoint 就绪，在「评测对账」里选中缺的那一项，单独启动评测，训练结果继续复用。

![评测对账里已就绪的输入和待补跑的评测](gpuq-web/docs/images/audit-zh.png)

[提交第一组实验](gpuq-web/README.zh-CN.md#实验清单) · [补跑评测](gpuq-web/README.zh-CN.md#评测对账)

## 在 TensorBoard 里比较不同训练步的效果

沙箱用三个学习率训练同一个回归模型。左图是训练损失，右图是 13 个 checkpoint 在留出数据上的 RMSE。两张图共用训练步数作横轴，同一种颜色对应同一个学习率。

![TensorBoard 对照三个学习率的训练损失和评测 RMSE](gpuq-web/docs/images/curves-zh.png)

接入自己的项目时，训练和评测都用框架自带的 TensorBoard writer，日志写到 `TENSORBOARD_LOG_DIR`。在「实验与结果」里就能查看曲线。[复现示例](gpuq-web/README.zh-CN.md#tensorboard)

## 在终端里提交和跟踪实验

网页、命令行和 agent 共用同一份实验记录。在 GPUQ Web 目录里运行下面三行，生成清单、预演、提交。用同一个 key 重试相同的提交，会返回原来的实验记录。

```bash
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

agent 可以用 `./scripts/gpuq-web guide` 读取工程命名、checkpoint 依赖和 TensorBoard 日志约定。[配置 CLI 和 agent](gpuq-web/README.zh-CN.md#cli-与-agent)

<details>
<summary><strong>换了台服务器，训练环境也要搬过去？</strong></summary>

选好源环境和目标服务器，再填入需要验证的模块。GPUQ 会校验传输的环境压缩包，并在目标机上执行导入检查。[Conda 环境迁移](gpuq-web/README.zh-CN.md#conda-环境)

![跨服务器迁移 Conda 环境并验证 torch 导入](gpuq-web/docs/images/conda-zh.png)

</details>

## 下载与许可

- **[GPUQ Web · Linux / WSL2](https://github.com/lsjhaha/gpuq/releases/tag/v0.4.0)** 内含编译好的网页，首次打开默认英文。点左侧栏日夜模式下方的 **English**，选择 **简体中文**。[MIT 许可证](gpuq-web/LICENSE)
- **[GPUQ Desktop · Windows x64](https://github.com/lsjhaha/gpuq/releases/download/v0.4.0/GPUQ-Desktop-0.4.0-x64.exe)** 内置同一套网页、调度器、TensorBoard 和命令行。双击桌面图标体验沙箱，连接实验室服务器请打开开始菜单里的 **GPUQ SSH**。[安装与升级](docs/windows.zh-CN.md)
- **[单机 gpuq · Linux](https://github.com/lsjhaha/gpuq/releases/download/v0.4.0/gpuq)** 适合只在一台机器上排队的用户。通过 SSH 登录后，直接在终端预览任务、查看队列和诊断等待原因。[单机使用指南](queue_runner/README.zh-CN.md)
