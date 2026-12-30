# GPUQ

**GPUQ gives your lab’s GPU servers one shared job queue.** Pick the machines a run can use and submit it from the web, a terminal or a coding agent. GPUQ finds the cards, tracks training and evaluation in a live matrix, and opens the matching TensorBoard curves right beside the results.

**GPUQ 把实验室的多台 GPU 服务器放进同一个作业池。** 你指定哪些机器能跑，GPUQ 自动选机排卡。通过网页、命令行或 AI Agent 提交实验，在一张矩阵里跟踪训练和评测，点开内嵌的 TensorBoard 就能对比各个检查点的表现。

**English** · [简体中文](README.zh-CN.md) · [Download v0.5.0](https://github.com/lsjhaha/gpuq/releases/tag/v0.5.0) · [Installation](gpuq-web/README.md#local-setup) · [Agent skill](gpuq-web/skills/gpuq-experiments/SKILL.md)

## What finished overnight?

Six datasets, four fine-tuning methods, 24 runs. By morning, **18 are done**. The table shows where to look next. Full fine-tuning failed on Food-101. Two SUN397 runs are still queued. Three more runs are partway through their 30 epochs.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="gpuq-web/docs/images/transfer-dark-en.png">
  <img src="gpuq-web/docs/images/transfer-en.png" alt="Six datasets by four methods. The Food-101 failure is red, three cells show epoch counts and two SUN397 cells are queued.">
</picture>

Open a cell to see the job and its inputs. Add another batch with the same experiment name and axes to extend the table. A combination you never submitted stays blank. Export the matrix to CSV when you’re ready to work on the paper.

## Try it with a coding agent

Paste this into an agent with terminal access on Linux or WSL2.

> Deploy https://github.com/lsjhaha/gpuq locally using gpuq-web/DEPLOY.md, verify the sandbox shows 18 of 24 runs complete, and give me the dashboard URL.

The [sandbox](gpuq-web/DEPLOY.md) runs on a CPU. It includes three simulated servers and a small regression experiment. The table above comes from the [sample transfer report](gpuq-web/docs/examples/transfer.json). The examples and screenshots use simulated machines, jobs and usage history.

[Linux and WSL2](gpuq-web/README.md#local-setup) · [Windows x64](docs/windows.md) · [Connect lab servers over SSH](gpuq-web/README.md#connect-your-servers)

## Where did those four free GPUs go?

A training run needs four GPUs together. An evaluation needs two and can finish in two minutes. In this example GPUQ reserves the four cards for training and lets the short evaluation run in the gap. Select a job to see its eligible hosts and the decision behind the highlighted cards.

![Schedule flow in 3D. Two purple cards on host A backfill a four-GPU reservation.](gpuq-web/docs/images/flow-en.png)

Open **Schedule flow → Demo** to step through the decision. Switch to **2D** for the exact card numbers, or choose **Try 100 hosts** to zoom, rotate and search a larger cluster. **Replay** shows decisions recorded on your own instance.

<details>
<summary>See the same decision in 2D and explore a simulated 100-host fleet</summary>

![Job 107 can use GPUs 4 and 5 on host A while job 106 waits for four cards](gpuq-web/docs/images/schedule-en.png)

![A grid of 100 simulated GPU servers in the interactive scheduler](gpuq-web/docs/images/scale-en.png)

</details>

Choose the hosts each job may use. GPUQ checks GPU type, memory, available card groups, paths and environments. On the overview, the green process on GPU 0 belongs to a GPUQ job. The gray process shares the card.

![Three simulated GPU servers showing per-card memory, activity and individual processes](gpuq-web/docs/images/fleet-en.png)

<details>
<summary>Why is my job waiting? What if the free machine needs my Conda environment?</summary>

This eight-GPU job allows only `atlas-01`. It has three free cards. Open the job to check each host without changing the submission.

![Job queue and the capacity constraint on train-8gpu](gpuq-web/docs/images/queue-en.png)

![Placement checks list matching cards, free indices, the largest contiguous block and the job requirement](gpuq-web/docs/images/compat-en.png)

If a second machine needs the same environment, open **Conda**. GPUQ packs the source environment, transfers it through a shared directory, checks the archive and tests the imports you request on the destination. [Conda setup](gpuq-web/README.md#conda-environments)

![Copy the vision environment from atlas-01 to cedar-02 and check that torch imports](gpuq-web/docs/images/conda-en.png)

</details>

## Which checkpoint did we evaluate?

Keep the experiment names, config paths and TensorBoard tags from your project. Each evaluation declares the training output it reads. The example below shows the producing stage and the file that reached the evaluator.

![The evaluation for seed 1 reads the checkpoint produced by its own training stage](gpuq-web/docs/images/matrix-en.png)

Training finished last week and the evaluation script is ready today? **Evaluation audit** lists checkpoints waiting for a score. Run a single evaluation or release the ready batch.

![One training run has a ready checkpoint and a pending manual evaluation](gpuq-web/docs/images/audit-en.png)

You can also [evaluate a checkpoint while training continues](gpuq-web/skills/gpuq-experiments/AUTOPILOT.md), gate a later stage on a metric, or pause new branches after repeated failures. These policies are opt-in.

## Compare runs in TensorBoard

GPUQ embeds the native TensorBoard interface. The experiment selector stays in view while you pin charts, filter runs and compare steps. The same color identifies a learning rate in both plots.

![Full experiment page with embedded TensorBoard, the run list, training loss and evaluation RMSE](gpuq-web/docs/images/curves-en.png)

The sandbox fits three models with the same seed. At step 59 the validation RMSE is **0.3577**, **0.0735** and **0.0082** for learning rates 0.04, 0.08 and 0.14. [Reproduce the comparison](gpuq-web/README.md#tensorboard)

## Where did the GPU hours go?

**Usage** separates GPUQ allocations, other users’ jobs and idle capacity. Compare median and P95 waits by GPU count. Break down allocated GPU hours by project, experiment or agent.

![Simulated seven-day GPU heatmap with waits by requested card count and scheduler activity](gpuq-web/docs/images/analysis-en.png)

**Recovery** groups failures and lists disconnected machines. Check the remote session, exit record and declared checkpoints before deciding whether to retry. A lost connection can leave training running.

![Recovery groups an out-of-memory failure, a missing input and a missing package](gpuq-web/docs/images/recovery-en.png)

## Work from a terminal or an agent

From the GPUQ Web directory, try the two-seed experiment in a running sandbox.

```bash
export GPUQ_WEB_API_URL=http://127.0.0.1:5182
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

Use the returned ID with `./scripts/gpuq-web progress RUN_ID --watch`. Reuse the same submission key after a network interruption to retrieve the original receipt.

An agent starting from [AGENTS.md](AGENTS.md) can follow the [experiment skill](gpuq-web/skills/gpuq-experiments/SKILL.md) without a previous conversation. Run `./scripts/install-agent` once to link the CLI and skill in your user account. Other clients can run `gpuq-web guide` or discover the API at `/.well-known/gpuq.json`. [Agent setup and event monitoring](gpuq-web/README.md#cli-and-agents)

## Downloads

| Edition | Where to start |
| --- | --- |
| [GPUQ Web · Linux and WSL2](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/gpuq-web-v0.5.0.tar.gz) | Prebuilt web interface, CLI, TensorBoard and an [optional CP-SAT planner](gpuq-web/README.md#batch-planning). [MIT license](gpuq-web/LICENSE) |
| [GPUQ Desktop · Windows x64](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/GPUQ-Desktop-0.5.0-x64.exe) | Includes Python and the built-in scheduler. [Installation and upgrades](docs/windows.md) |
| [Standalone gpuq · Linux](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/gpuq) | A terminal queue for a single machine. [Command reference](queue_runner/README.md) |

[SHA-256 checksums](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/SHA256SUMS) · [Release notes](https://github.com/lsjhaha/gpuq/releases/tag/v0.5.0)

The interface opens in English. Choose **简体中文** under the theme controls to switch the dashboard and TensorBoard.
