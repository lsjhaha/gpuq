# GPUQ

**One GPU queue for your lab’s servers.** Submit jobs through the web, the CLI or an AI agent. GPUQ finds free GPUs across the servers you choose. See what’s queued, training or awaiting evaluation in a live matrix, then compare checkpoints in TensorBoard.

**实验室的多台 GPU 服务器，共用一个队列。** 通过网页、命令行或 AI Agent 提交任务，GPUQ 会在你指定的服务器之间自动选卡调度。实验矩阵里一眼就能看出哪些任务还在排队、哪些模型训完了还没评测。点开内嵌的 TensorBoard，就能对比不同 checkpoint 的表现。

**English** · [简体中文](README.zh-CN.md) · [Download GPUQ Web](https://github.com/lsjhaha/gpuq/releases/download/v0.4.1/gpuq-web-v0.4.1.tar.gz) · [Setup guide](gpuq-web/README.md) · [Windows installer](https://github.com/lsjhaha/gpuq/releases/download/v0.4.1/GPUQ-Desktop-0.4.1-x64.exe) · [Standalone CLI](queue_runner/README.md)

You queued **six datasets × four methods** overnight. By morning, 18 of 24 runs have finished. Here’s where the other six stand.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="gpuq-web/docs/images/transfer-dark-en.png">
  <img src="gpuq-web/docs/images/transfer-en.png" alt="Six datasets by four fine-tuning methods. Eighteen runs finished, three are running, two are queued and one failed.">
</picture>

In this [sample sweep](gpuq-web/docs/examples/transfer.json), open **Food-101 × Full fine-tune** to see the error. The two waiting jobs are both on SUN397. You can export the table as CSV.

GPUQ connects to your lab’s Linux servers over SSH using your account. The matrix uses the dataset names and methods from your project. Open a score to trace it back to the checkpoint used for evaluation.

## Try it with a coding agent

Paste this into Codex, Claude Code or another agent with terminal access on Linux or WSL2.

> Deploy https://github.com/lsjhaha/gpuq locally using gpuq-web/DEPLOY.md, verify the sandbox shows 18 of 24 runs complete, and give me the dashboard URL.

The sandbox includes three simulated servers, a CPU training example and an importable sample report matching the table above. [Install manually](gpuq-web/README.md#local-setup) · [Connect your servers](gpuq-web/README.md#connect-your-servers)

## Give your agent the experiment plan

> Run the four fine-tuning methods on all six datasets. Use only atlas-01 and cedar-02. Show me the plan before you submit, then track the sweep in GPUQ.

The [GPUQ skill](gpuq-web/skills/gpuq-experiments/SKILL.md) shows a new agent how to keep your configuration names, build the dataset × method grid, log to TensorBoard and pass the right checkpoint to evaluation.

Agents that read [AGENTS.md](AGENTS.md) can find the skill directly in this checkout. To make it available in other projects, run `./scripts/install-agent` from the **GPUQ Web** directory. The installer links the CLI and skill under your user account. Other clients can read `gpuq-web guide` or discover the running instance at `/.well-known/gpuq.json`. [Agent setup](gpuq-web/README.md#cli-and-agents)

## One queue across the lab

Your usual machine is busy and a second server has room. List both in the job's allowed hosts. GPUQ checks GPU type, memory and card count on each eligible machine and starts the job when one can fit it.

![Overview of three hosts with per-GPU memory, utilization and individual processes](gpuq-web/docs/images/fleet-en.png)

On GPU 0 of `atlas-01`, the green process links to a GPUQ job. The gray process belongs to someone else sharing the card.

**Why is an eight-GPU run still waiting?** This job allows only `atlas-01`, which has three free cards. Queue diagnostics show the constraint and the available capacity on each eligible host.

![Queue diagnostics for train-8gpu with three available GPUs on its only allowed host](gpuq-web/docs/images/queue-en.png)

## Move a Conda environment to a free server

`cedar-02` has room for the next run, but the working `vision` environment lives on `atlas-01`. Open **Conda**, choose the two servers and enter `torch` as an import check. GPUQ packs the environment, transfers the archive through a shared directory, verifies the checksum and imports PyTorch on the destination.

![Moving the vision environment from atlas-01 to cedar-02 with a torch import check](gpuq-web/docs/images/conda-en.png)

For a sweep, set `conda_source_server` to identify the exact environment and `conda_policy` to `auto_migrate`. GPUQ checks the environment fingerprint before reusing an installation on another host. [Shared storage, CLI and manifest settings](gpuq-web/README.md#conda-environments)

## From a sweep to a paper table

Use datasets and methods as the two axes of a matrix. Add seeds as a third dimension and switch between them. A later batch can extend the same grid. Repeated combinations get their own slices, so you can still inspect the earlier runs.

**Before submission**, preview the number of stages, the eligible hosts and the checkpoint each evaluation will read. This example expands two seeds into four stages.

<img src="gpuq-web/docs/images/plan-en.png" width="684" alt="Preview of two training stages and two evaluations linked by train.checkpoint">

**During training**, follow steps, epochs or percentages using an existing TensorBoard scalar. Open a cell for its job and input details. Here the evaluation takes its model from `train.checkpoint`.

![Progress matrix with the evaluation input and the training stage that produced it](gpuq-web/docs/images/matrix-en.png)

**When training finishes**, the evaluation audit shows which checkpoints still need a score. If you held evaluation for later, choose **Run evaluation** on the ready stage. The training run stays intact.

![Evaluation audit with a ready input and a pending manual evaluation](gpuq-web/docs/images/audit-en.png)

[Submit your first sweep](gpuq-web/README.md#experiment-manifests) · [Run a missing evaluation](gpuq-web/README.md#evaluation-audit)

## TensorBoard inside the experiment page

Select a project and an experiment, then open **TensorBoard**. The comparison stays in view while you switch between the progress matrix and the native TensorBoard charts. Compact toolbars leave room for the run list and two pinned charts. **Expand view** gives the charts the whole window.

![GPUQ experiment page with the project selector, run list and pinned TensorBoard charts for training loss and evaluation RMSE](gpuq-web/docs/images/curves-en.png)

The left chart shows training loss. The right shows held-out RMSE at 13 checkpoints. Each color follows one learning rate across both charts. At step 59, the pink run (`lr=0.14`) has the lowest RMSE, **0.0082**.

Use your framework’s TensorBoard writer with `TENSORBOARD_LOG_DIR`. GPUQ reads standard event files and serves TensorBoard in the same tab. [Reproduce this comparison](gpuq-web/README.md#tensorboard)

## Work from the terminal

The web interface, CLI and coding agents use the same experiment records. From the GPUQ Web directory, preview and submit the sandbox example with a stable key. Reusing the key for the same submission returns the original run.

```bash
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

Run `./scripts/gpuq-web progress 42 --watch` to follow changes. Replace 42 with the ID on your receipt. [CLI and agent setup](gpuq-web/README.md#cli-and-agents)

## Downloads and license

- **[GPUQ Web for Linux and WSL2](https://github.com/lsjhaha/gpuq/releases/tag/v0.4.1)** includes the prebuilt interface. It starts in English. Choose **简体中文** below the theme controls to switch languages. [MIT license](gpuq-web/LICENSE)
- **[GPUQ Desktop for Windows x64](https://github.com/lsjhaha/gpuq/releases/download/v0.4.1/GPUQ-Desktop-0.4.1-x64.exe)** bundles the same dashboard, scheduler, TensorBoard and CLI. Open the desktop shortcut for the sandbox or **GPUQ SSH** in the Start menu for lab servers. [Install and upgrade](docs/windows.md)
- **[Standalone gpuq for Linux](https://github.com/lsjhaha/gpuq/releases/download/v0.4.1/gpuq)** keeps a queue on one machine. Log in over SSH to preview commands, watch jobs and find out why a job is waiting. [Single-server guide](queue_runner/README.md)
