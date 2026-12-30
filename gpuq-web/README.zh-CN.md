# GPUQ Web

[English](README.md) · **简体中文**

提交训练时，选好允许使用的服务器，GPUQ 会在其中寻找符合条件的卡位。打开调度总览，就能看到哪些卡可以接作业、每张卡上有哪些进程，以及任务最终分到了哪台机器。

![调度总览显示各台服务器的可用卡位，以及共享 GPU 0 的两个进程](docs/images/fleet-zh.png)

图中 `atlas-01` 的 0 号卡上有两个进程。绿色标签可以点进 GPUQ 作业。旁边的灰色标签显示另一位用户的 PID 和显存用量。

## 本地安装

把下面这句话发给能操作终端的 agent，即可按[部署步骤](DEPLOY.md)试用沙箱。

> 请按 https://github.com/lsjhaha/gpuq 仓库里的 gpuq-web/DEPLOY.md 在本机部署 GPUQ Web 沙箱，确认示例矩阵显示已完成 18/24 后，把访问地址发给我。


沙箱自带三台模拟服务器和一个在 CPU 上训练的回归示例。准备 Linux 或 WSL2，以及支持 venv 的 Python 3.10 或 3.11。发布包已编译好网页。

```bash
curl -fLO https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/gpuq-web-v0.5.0.tar.gz
tar -xzf gpuq-web-v0.5.0.tar.gz
cd gpuq-web-v0.5.0
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
./start.sh
```

从 Git 源码运行时，先进入仓库的 `gpuq-web/` 目录。按上面的命令准备 Python 环境，另用 Node.js 20 和 npm 执行 `(cd web && npm ci && npm run build)`，然后启动。

打开 [localhost:5182](http://127.0.0.1:5182)。首次打开默认显示英文。在左侧栏日夜模式下方，点 **English**，选 **简体中文**。内嵌的 TensorBoard 也会切换语言，浏览器会记住你的选择。

样例数据在沙箱首次启动时生成。已经用过旧版沙箱的话，可另开一个带新版样例的实例。

```bash
GPUQ_V2_STATE="$(mktemp -d)" GPUQ_V2_PORT=5183 ./start.sh
```

浏览器打开 5183 端口，下面 CLI 命令里的端口也换成 5183。

## 作业池

在「作业池」展开「排队诊断」。图中 `train-8gpu` 限定在 `atlas-01`，要求单机 8 卡，目前只有 3 张可用。提交时可列出多个允许主机，GPUQ 会逐台检查 GPU 型号、数量和可用资源。终端里用 `./scripts/gpuq-web queue` 也能查等待原因。

![八卡作业的允许主机、单机可用卡数和排队原因](docs/images/queue-zh.png)

作业池在前台时每 10 秒刷新一次。页面列出当前筛选条件下的全部运行中、排队中作业，以及最近 50 条历史。纯 CPU 任务显示「仅 CPU」。多卡任务显示分配到的卡中最高的整卡利用率，共卡进程的负载也会计入。没有读数时显示「暂无采样」，实际测到零时显示 `0%`。

## 批量调度

打开「调度流图」，选择「演示」，暂停在第 3 帧并点选 107 号作业。A 服务器给一项训练预留了四张卡。短评测能赶在训练启动前结束，就先用其中两张。拖动时间轴看卡位交接，切到「实时」查看当前队列，切到「回放」查看历史决策。

![二维调度图展示四卡预留和两卡回填](docs/images/schedule-zh.png)

调度器综合考虑机器范围、卡数、显存、连续卡组、队列和共享 I/O 并发限制，启动前复核分配结果。只有外部机制能保证任务在限时内退出时，才用 `--runtime-bound-s` 声明回填时长上限。GPUQ 不会强杀超时作业。

标准安装自带 best-fit 调度器。Linux 和 WSL2 用户还可以安装 OR-Tools，让 CP-SAT 一次比较多个作业的分配方案。下面的命令把依赖放进独立目录，保留原有 TensorBoard 环境。激活虚拟环境后，在启动 GPUQ 前执行。

```bash
export GPUQ_V2_STATE="${GPUQ_V2_STATE:-$HOME/.local/state/gpuq-v2}"
python -m pip install --target "$GPUQ_V2_STATE/planner-packages" -r backend/requirements-planner.txt
```

运行 `./scripts/gpuq-web schedule` 查看当前调度引擎和拟分配方案。Windows 桌面版使用 best-fit。Linux 端在求解器不可用或批次超出预算时自动回退到 best-fit。`normal` 和 `aggressive` 模式独立控制轮询与接卡时机。

打开排队作业，点「核验范围内的路径和环境」，检查工作目录、声明的输入、输出位置和 Conda 环境指纹。只查看缓存里的硬件快照可以用 `./scripts/gpuq-web compat --job JOB_ID --cached`。

![作业需要八张卡，候选机器通过路径核验，当前有三张空卡](docs/images/compat-zh.png)

## 资源分析与恢复

「资源分析」按申请卡数列出等待时间，并显示各台服务器的实测数据。GPU 小时按统计窗口内实际分配的卡数乘以运行时长计算，同卡并发作业分别累计。下图使用模拟历史记录。

![模拟集群一周的利用率、等待时间和调度活动](docs/images/analysis-zh.png)

服务器从服务运行时开始采样。独立的 `operations.sqlite3` 保留 31 天采样和约两万帧调度变化。安装可选求解器后，运行 `python scripts/replay-schedule.py BACKUP.db --days 7` 可以在数据库备份上离线比较 best-fit 和批量规划。回放采用历史作业时长和配置容量，未计入外部负载和迁移耗时。

SSH 断线时，远端实验可能仍在运行。打开「恢复中心」，核实会话、退出记录和已声明的检查点，再决定是否重试。下图展示了几种模拟故障。

![按原因归类的故障记录，可核查会话与检查点](docs/images/recovery-zh.png)

## 实验清单

再开一个终端，进入刚才启动服务的目录，运行

```bash
export GPUQ_WEB_API_URL=http://127.0.0.1:5182
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

预演会列出 **2 个 seed、4 个阶段**。每个 seed 各训练一次，评测读取同一行训练产出的 checkpoint。提交后会收到本次运行的 `id`。用同一把 key 再次提交相同清单，可以取回原来的运行记录。

在网页提交页点「预演」，还可以核对允许使用的机器。图中 `evaluate` 的输入 `model` 来自上游的 `train.checkpoint`。

<img src="docs/images/plan-zh.png" width="680" alt="预演列出两个 seed、四个阶段、每个阶段允许的服务器，以及评测模型的来源">

## 实验矩阵

打开 **实验与结果**，在比较范围选 **vision / toy-v1**，查看 **实验矩阵**。每行对应一个 seed。点开评测格子，可以看到它读取的训练产物。训练格子的步数来自写入 `train/loss` 时的 step，阶段完成后会出现勾号。

![学习率实验的两个 seed，各自对应训练和评测，选中的评测格子展示 checkpoint 来源](docs/images/matrix-zh.png)

### 六个数据集的对照实验

在沙箱中导入[模拟报告](docs/examples/transfer.json)，查看 24 组实验的进度。导入报告不会启动训练。

```bash
./scripts/gpuq-web import docs/examples/transfer.json --key demo/transfer/v1
```

在比较范围选择 **Vision Lab / transfer-v1**，点开 Food-101 行的失败格子可见报错。接入自己的调度器时，保持来源名称不变，每次导入更新数据时间和各格子状态，每个新版本使用新的提交 key。

![六个数据集与四种方法的对照实验，已完成 18 组](docs/images/transfer-zh.png)

## 评测对账

想先训练、过几天再补评测，可以在提交前把 `stages.evaluate.when` 改成 `manual`，换一个 key 提交。训练产物就绪后，到 **评测对账** 点 **补此评测**。也可以用 CLI 操作，将下面的运行编号和阶段编号换成提交回执、对账结果里的值。

```bash
./scripts/gpuq-web progress RUN_ID
./scripts/gpuq-web audit RUN_ID
./scripts/gpuq-web evaluate RUN_ID --stage STAGE_ID
```

下面是沙箱中另一个设置 `lr-0.09-manual-eval`。训练已完成，评测要读取的 `train.metrics` 已就绪。「补此评测」只提交这一项。展开「显示全部」也可以查看其余核对项。

![评测对账中一项待补的手动评测，以及它实际读取的训练产物](docs/images/audit-zh.png)

## 实验自动化

[完整清单示例](skills/gpuq-experiments/AUTOPILOT.md)展示了训练、评测和复核的关联。已有清单保留原行为，新实验用顶层 `autopilot` 显式开启规则。

- 先写完检查点，原子重命名，再创建同名的 `.ready` 标记。发布后保持文件不变。设为 `when: checkpoint` 的评测可以在训练期间启动。
- `condition` 让后续阶段按指标决定是否运行。`max_in_flight` 限制并发，`pause_after_failures` 在同类失败累计达到阈值后暂停放行新分支。
- 有限重试要写明退出码和次数。失联作业不会自动重跑。排除故障后用 `./scripts/gpuq-web resume-run RUN_ID` 恢复放行。

## TensorBoard

在 **实验与结果** 中选择 **Vision Lab / regression-v1**，打开 **TensorBoard**。沙箱预置了三组已完成的对照实验，seed 都是 7，学习率分别为 0.04、0.08 和 0.14。训练记录 60 次参数更新的 loss。评测读取其中 13 个步骤保存的权重，在另一组输入点上计算 RMSE。

![TensorBoard 并排展示不同学习率的训练损失和评测 RMSE，横轴为训练步数](docs/images/curves-zh.png)

固定 `train/loss` 和 `eval/RMSE` 两张图，就能像上图一样在实验页并排查看。GPUQ 的筛选器和 TensorBoard 的运行列表都保留在屏幕上。点 **展开视图** 可以放大图表。要复现图中的配色，在运行列表里用 `^lr=` 筛选，把平滑系数调到 0，再点运行列表旁的调色盘，用正则 `^(lr=[0-9.]+)` 按学习率分配颜色。同一种颜色在左右两张图里对应同一组实验。沿横轴看曲线下降的速度，再把鼠标移到 step 59，读取每组实验最后一次的损失和误差。

以最后一个 step 为例，学习率 0.04、0.08、0.14 对应的 RMSE 分别是 **0.3577、0.0735、0.0082**。看图下方的 **原始值** 一列，可以核对这些读数。

接入自己的项目时，训练和评测都用标准 TensorBoard writer，日志写到 `TENSORBOARD_LOG_DIR`，阶段结束时关闭 writer。清单里沿用工程自己的设置名、指标 tag 和 checkpoint 路径。

## 接入自己的服务器

> 请按 GPUQ Web 的 SSH 接入指南单独部署一个实例，只接入我指定的服务器，测试连接并列出可用 GPU，先不要提交作业。


GPUQ Web 供单人使用，监听本机回环地址。API 以当前用户的 SSH 身份操作服务器，没有独立的网页登录。远程访问可以通过 SSH 端口转发。

1. 核对服务器的 SSH 主机密钥，把它加入 `~/.ssh/known_hosts`。配置 SSH 私钥或 SSH agent。若在页面填写 SSH 密码，状态数据库会以可还原的形式保存密码。
2. 在已激活的 Python 环境中，另选端口启动 SSH 模式。将下例的主机换成自己的服务器，使用跳板机时也把跳板机加入名单。

   ```bash
   GPUQ_V2_MODE=ssh GPUQ_V2_PORT=5184 \
     GPUQ_V2_SSH_HOSTS=gpu-a.example.org:22,gpu-b.example.org:22 ./start.sh
   ```

3. 打开 **服务器**，添加主机后点 **测试**。运行 GPU 作业的远端主机需要 Bash、GNU screen 和 `nvidia-smi`。迁移环境还需要 Conda 和两端都能访问的归档目录。
4. 在客户端终端设置 `GPUQ_WEB_API_URL=http://127.0.0.1:5184`。填好清单的工作目录、允许主机、阶段命令和 checkpoint 输出，先用 `plan` 预演。作业排队时，可以用 `./scripts/gpuq-web queue` 查看等待原因。

沙箱与 SSH 实例的数据分别放在 `~/.local/state/gpuq-v2/{sandbox,ssh}` 下。需要换位置时，将 `GPUQ_V2_STATE` 指向本地磁盘上自己的私有目录。

## Conda 环境

打开环境迁移页。下图准备把 `atlas-01` 上的 `vision` 环境迁移到 `cedar-02`，并在目标端导入 `torch`。开始迁移后，GPUQ 通过共享目录传送归档，核对校验值，再检查恢复出的环境。作业需要指定 Conda 环境时，填上环境的来源服务器，调度器就能按来源核对环境指纹。

![Conda 迁移表单已选定源端、目标端、环境 vision 和验证模块 torch](docs/images/conda-zh.png)

在 SSH 实例中，先给两台服务器配置可读写的共享归档目录。可以在终端发起同样的迁移，把第二行的 17 换成第一行返回的迁移编号。

```bash
./scripts/gpuq-web migrate-conda --source atlas-01 --target cedar-02 --env vision --verify-imports torch
./scripts/gpuq-web migration 17
```

要让调度器按需迁移，在实验清单顶层加入以下字段。默认策略 `existing` 只使用已就绪的环境。`auto_migrate` 允许 GPUQ 在需要时迁移并验证环境。项目代码和数据集需要在目标机上另行准备。

```json
{
  "environment": "vision",
  "conda_source_server": "atlas-01",
  "conda_policy": "auto_migrate",
  "verify_imports": "torch"
}
```

## CLI 与 agent

用项目名和评测协议查看各组实验的最新状态。GPUQ 调度的实验会显示矩阵维度和批次数，导入的报告会显示来源和最近一次发布时间。把第二行的 42 换成提交回执里的编号，终端只在进度变化时输出一行。

```bash
./scripts/gpuq-web ledger --project "Vision Lab" --protocol transfer-v1 --current
./scripts/gpuq-web progress 42 --watch
```

默认每 5 秒检查一次，全部完成后退出。按 Ctrl+C 停止查看，任务继续运行。外部报告持续发布时，可加 `--follow` 跟随新版本。加 `--json` 后每次更新输出一行 JSON。

[实验 Skill](skills/gpuq-experiments/SKILL.md) 给第一次接触 GPUQ 的 Agent 提供项目命名、实验矩阵、TensorBoard writer、checkpoint 依赖和提交回执的操作约定。支持 [AGENTS.md](AGENTS.md) 的客户端可以直接从当前目录找到它。

在 Linux 或 WSL2 中运行一次 `./scripts/install-agent`。安装脚本把 CLI 链接到 `~/.local/bin/gpuq-web`，把 Skill 链接到 `~/.codex/skills/gpuq-experiments` 和 `~/.agents/skills/gpuq-experiments`。自定义了 `CODEX_HOME` 时，第一份 Skill 会跟随该目录。将 `~/.local/bin` 加入 `PATH`，保留安装目录供这些链接使用。

其他客户端可从 `/.well-known/gpuq.json` 发现服务。执行 `gpuq-web capabilities` 确认沙箱或 SSH 模式，`gpuq-web quickstart` 查看当前实例的用法，`gpuq-web guide --local` 离线阅读指南。Agent 频繁轮询时，传入上次返回的版本号 `gpuq-web progress RUN_ID --since REV`，进度未变时只返回简短提示。

提交单个作业可加 `submit --key KEY --queue PROJECT --agent NAME`，网络超时后先用 `job-lookup KEY` 查回执。成组实验用 `run FILE --key KEY` 和 `lookup KEY`。已有独立调度器的实验，每个格子保留一个提交方。

`changes` 返回集群事件游标。把下面的 `N` 换成返回的 revision，就能按项目和状态增量跟踪。单次实验进度使用独立的 revision。

```bash
./scripts/gpuq-web changes
./scripts/gpuq-web watch --since N --project vision --events failed,lost,completed
./scripts/gpuq-web usage --days 7
./scripts/gpuq-web recovery
./scripts/gpuq-web guide --topic autopilot
```

外部结果的旧快照可以从数据库一致性备份中导出。执行 `python scripts/archive-snapshots.py BACKUP.db history.jsonl.gz`，再用 `python scripts/archive-snapshots.py --verify history.jsonl.gz` 核验。导出保留全部数据库记录，TensorBoard 文件需要单独备份。

## 测试与许可证

激活虚拟环境，在 `start.sh` 所在目录运行 Python 测试。

```bash
GPUQ_V2_MODE=sandbox GPUQ_V2_STATE="$(mktemp -d)" python -m unittest discover -s tests -v
```

GPUQ Web 使用 [MIT 许可证](LICENSE)。
