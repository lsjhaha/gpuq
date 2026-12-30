# GPUQ Web

**English** · [简体中文](README.zh-CN.md)

Queue a training run on a set of Linux servers and let GPUQ pick the host. The dashboard shows which GPUs meet the scheduling rules, which process owns each allocation, and where the job ran.

![GPUQ Overview showing available GPUs and the processes sharing GPU 0](docs/images/fleet-en.png)

On `atlas-01`, GPU 0 has two processes. The green chip links to the GPUQ job. The gray chip shows the other user's PID and memory use.

## Local setup

Paste this into an agent with terminal access to try the [sandbox deployment](DEPLOY.md).

> Deploy https://github.com/lsjhaha/gpuq locally using gpuq-web/DEPLOY.md, verify the sandbox shows 18 of 24 runs complete, and give me the dashboard URL.


The sandbox includes three simulated servers and a regression example that trains on the CPU. On Linux or WSL2, install Python 3.10 or 3.11 with venv support. The release archive includes the built web interface.

```bash
curl -fLO https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/gpuq-web-v0.5.0.tar.gz
tar -xzf gpuq-web-v0.5.0.tar.gz
cd gpuq-web-v0.5.0
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
./start.sh
```

For a Git checkout, start in the repository’s `gpuq-web/` directory. Set up the Python environment as above, then run `(cd web && npm ci && npm run build)` using Node.js 20 and npm before starting the server.

Open [localhost:5182](http://127.0.0.1:5182). GPUQ opens in English on your first visit. To switch to Simplified Chinese, choose **简体中文** below the light and dark controls in the sidebar. The setting also applies to TensorBoard and persists in this browser.

GPUQ creates the sample runs on the first launch of a sandbox. To try a fresh set after upgrading, run

```bash
GPUQ_V2_STATE="$(mktemp -d)" GPUQ_V2_PORT=5183 ./start.sh
```

Open port 5183 and use the same port for the CLI commands below.

## Job queue

Expand **Queue diagnostics** in **Job queue**. Here `train-8gpu` is restricted to `atlas-01`. It asks for eight cards on one machine and three are available. A job can allow several hosts. GPUQ checks GPU type, count and availability on each. You can also read the reason from the terminal with `./scripts/gpuq-web queue`.

![Queue diagnostics with eligible host, available cards and the reason the job is waiting](docs/images/queue-en.png)

The queue refreshes every ten seconds while the tab is visible. It includes every matching active job and the latest 50 historical records. CPU jobs show **CPU only**. The percentage is the highest utilization across the assigned cards, including other processes sharing those cards. **No sample yet** is distinct from a measured `0%`.

## Batch planning

Open **Schedule flow**. In **Demo**, pause at frame 3 and select job 107. A four-GPU job has a reservation on host A. The shorter job can use two of those GPUs until then. Drag the timeline to follow the handoff. Switch to **Live** to see your queue or **Replay** for saved decisions.

![Two-dimensional planning view with four reserved cards and two used for backfill](docs/images/schedule-en.png)

The scheduler considers the eligible machines, GPU count, memory, contiguous-card requests, queue limits and shared I/O limits. It checks the assignment again before launch. For backfill, set `--runtime-bound-s` only when an external limit guarantees the job will finish in time. GPUQ does not kill an overrun.

The built-in best-fit scheduler works with the standard installation. On Linux or WSL2, install the optional OR-Tools worker to compare several jobs in one CP-SAT solve. Keep its dependencies in a separate directory so they do not change the TensorBoard environment. Run this in the activated environment before starting GPUQ.

```bash
export GPUQ_V2_STATE="${GPUQ_V2_STATE:-$HOME/.local/state/gpuq-v2}"
python -m pip install --target "$GPUQ_V2_STATE/planner-packages" -r backend/requirements-planner.txt
```

Use `./scripts/gpuq-web schedule` to see the current engine and proposed placements. Windows Desktop uses best fit. Linux falls back to best fit when the worker is unavailable or a batch exceeds its limits. The `normal` and `aggressive` modes control polling and handoff timing separately.

Open a queued job and choose **Check paths and environments**. The check covers the declared inputs, workspace, output location and relevant Conda fingerprint. Use `./scripts/gpuq-web compat --job JOB_ID --cached` for a hardware-only check.

![The requested host passes path checks and lacks five of the eight GPUs needed](docs/images/compat-en.png)

## Usage and recovery

**Usage** shows allocated GPU hours, queue waits by request size and samples for each host. GPU hours count the cards assigned to a job times its runtime within the selected window. Concurrent jobs on the same card each accrue time. This example uses simulated history.

![One week of simulated utilization and wait times](docs/images/analysis-en.png)

Host samples start when the service runs. The separate `operations.sqlite3` keeps up to 31 days of samples and about 20,000 distinct scheduling frames. To compare best fit and batch planning offline, run `python scripts/replay-schedule.py BACKUP.db --days 7` with the optional worker. The simulation uses recorded durations and configured capacity. It omits external load and migration delays.

In **Recovery**, inspect the session, exit receipt and declared checkpoints before retrying. If an SSH connection drops, leave its work in place until you can account for the process. The example below uses synthetic failures.

![Failures grouped by cause, with actions for inspecting sessions and checkpoints](docs/images/recovery-en.png)

## Experiment manifests

In a second terminal, open the directory containing `start.sh` and run

```bash
export GPUQ_WEB_API_URL=http://127.0.0.1:5182
./scripts/gpuq-web example > experiment.json
./scripts/gpuq-web plan experiment.json
./scripts/gpuq-web run experiment.json --key demo/learning-rate/v1
```

The preview lists **two seeds and four stages**. Each seed trains a model and passes its checkpoint to `evaluate`. The submission returns a run `id`. Repeating the same submission with the same key returns the existing run.

In the web submission form, **Preview** also lists the eligible hosts for each stage. Here the `model` input to `evaluate` comes from `train.checkpoint`.

<img src="docs/images/plan-en.png" width="680" alt="Manifest preview with two seeds, four stages, eligible hosts and the evaluation model input">

## Progress matrix

Open **Experiments**, select **vision / toy-v1**, then **Progress matrix**. Each row is a seed. Select an evaluation cell to see which training output it reads. The number in a training cell comes from the step written with `train/loss`. A check mark appears when the stage completes.

![Two seeds in the learning-rate experiment with their train and evaluate stages and checkpoint input](docs/images/matrix-en.png)

### A six-dataset sweep

Import this [sample report](docs/examples/transfer.json) into the sandbox. It records 24 combinations without scheduling jobs.

```bash
./scripts/gpuq-web import docs/examples/transfer.json --key demo/transfer/v1
```

Select **Vision Lab / transfer-v1**. Open the failed cell on Food-101 to see the error. For a report from your own scheduler, keep the source name stable and update the timestamp and cells on each import. Use a new key for each revision.

![Six datasets, four methods and 18 completed runs](docs/images/transfer-en.png)

## Evaluation audit

To hold evaluations for later, set `stages.evaluate.when` to `manual` before submitting under a new key. In **Evaluation audit**, select **Run evaluation** beside a ready stage. The CLI exposes the same operations. Replace the IDs below with the ones from your run and audit.

```bash
./scripts/gpuq-web progress RUN_ID
./scripts/gpuq-web audit RUN_ID
./scripts/gpuq-web evaluate RUN_ID --stage STAGE_ID
```

In this separate sandbox run, `lr-0.09-manual-eval` has finished training. The evaluation input `train.metrics` is ready. **Run evaluation** submits that stage. Select **Show all** to inspect the other checks.

![Evaluation audit showing a completed training stage, its ready input and the action for its outstanding evaluation](docs/images/audit-en.png)

## Experiment automation

The [automation guide](skills/gpuq-experiments/AUTOPILOT.md) includes a complete training, evaluation and review example. Existing manifests keep their original behavior. Add `autopilot` to opt in.

- Publish an immutable checkpoint and then its `.ready` marker. An evaluation with `when: checkpoint` can start while training continues.
- A `condition` can gate the next stage on a metric. Use `max_in_flight` to limit concurrent work and `pause_after_failures` to stop releasing new branches after repeated failures.
- Retries require an explicit list of exit codes and a limit. GPUQ leaves lost jobs alone. Review the cause before running `./scripts/gpuq-web resume-run RUN_ID`.

## TensorBoard

Select **Vision Lab / regression-v1** in **Experiments** and open **TensorBoard**. The sandbox includes three completed runs at learning rates 0.04, 0.08 and 0.14, all using seed 7. Training logs loss over 60 updates. Evaluation loads the saved weights at 13 steps and measures RMSE on a separate grid of inputs.

![Native TensorBoard comparing training loss and evaluation RMSE over training steps for the demo learning rates](docs/images/curves-en.png)

The embedded view keeps the experiment selectors and both charts on screen. Pin `train/loss` and `eval/RMSE` to compare them side by side. Choose **Expand view** for more space. For the comparison shown here, filter runs with `^lr=`, set smoothing to zero, and choose `^(lr=[0-9.]+)` in the run color menu’s regex editor. This gives each learning rate the same color in both charts. The horizontal axis is the training step. Compare how quickly each curve falls, then hover at step 59 to read the final values.

At step 59 the raw RMSE is **0.3577** for learning rate 0.04, **0.0735** for 0.08 and **0.0082** for 0.14. The **Value** column shows the unsmoothed metric.

For your own project, use the standard TensorBoard writer in both training and evaluation. Write to `TENSORBOARD_LOG_DIR` and close the writer when the stage ends. Use your project's setting names, metric tags and checkpoint paths in the manifest.

## Connect your servers

> Set up a separate GPUQ Web SSH instance using only the hosts I list, test the connections, and show me the available GPUs before submitting any jobs.


GPUQ Web runs on loopback for one operator. The API uses that operator's SSH credentials and has no application login. Use an SSH tunnel to view a remote instance.

1. Verify the SSH host keys and add them to `~/.ssh/known_hosts`. Configure SSH keys or an SSH agent. Passwords entered in the UI are stored reversibly in the state database.
2. In the activated Python environment, start SSH mode on its own port. Replace these example hosts with yours. Include any jump hosts in the allowlist.

   ```bash
   GPUQ_V2_MODE=ssh GPUQ_V2_PORT=5184 \
     GPUQ_V2_SSH_HOSTS=gpu-a.example.org:22,gpu-b.example.org:22 ./start.sh
   ```

3. Open **Servers**, add a host and select **Test**. GPU jobs require Bash, GNU screen and `nvidia-smi` on the remote host. Environment migration also needs Conda and a shared archive directory.
4. Set `GPUQ_WEB_API_URL=http://127.0.0.1:5184` in the client shell. Set the manifest's workspace, eligible servers, commands and checkpoint outputs, then preview it with `plan`. Use `./scripts/gpuq-web queue` to inspect a waiting job.

Sandbox and SSH state live under `~/.local/state/gpuq-v2/{sandbox,ssh}`. Set `GPUQ_V2_STATE` to use another private directory on local disk.

## Conda environments

Open the migration page. This form is set up to copy the `vision` environment from `atlas-01` to `cedar-02` and import `torch` on the target. When you start the migration, GPUQ transfers an archive through shared storage, verifies its checksum and checks the restored environment. For jobs that request a Conda environment, specify its source host so the scheduler can match the environment fingerprint.

![Conda migration form with source and target hosts, the vision environment and a torch import check](docs/images/conda-en.png)

In SSH mode, configure a shared archive directory that both servers can read and write. Run the same transfer from a terminal and replace 17 with the migration ID returned by the first command.

```bash
./scripts/gpuq-web migrate-conda --source atlas-01 --target cedar-02 --env vision --verify-imports torch
./scripts/gpuq-web migration 17
```

For on-demand migration, add these fields to the top level of your experiment manifest. The default `existing` policy uses an environment already present on the host. With `auto_migrate`, GPUQ can prepare and verify it before launch. Make the project code and dataset available on the target separately.

```json
{
  "environment": "vision",
  "conda_source_server": "atlas-01",
  "conda_policy": "auto_migrate",
  "verify_imports": "torch"
}
```

## CLI and agents

List the latest activity for a project and protocol. GPUQ runs show matrix axes and batch counts. Imported reports show the source and its latest publication time. Replace 42 with the run ID from your submission to print a line whenever progress changes.

```bash
./scripts/gpuq-web ledger --project "Vision Lab" --protocol transfer-v1 --current
./scripts/gpuq-web progress 42 --watch
```

The watcher checks every five seconds and exits on completion. Ctrl+C stops the watcher and leaves the jobs running. Use `--follow` for successive publications of an external report, or add `--json` for one JSON object per update.

The [experiment skill](skills/gpuq-experiments/SKILL.md) walks a new agent through naming, matrix axes, TensorBoard writers, checkpoint dependencies and submission receipts. Clients that read [AGENTS.md](AGENTS.md) can find it in this directory.

On Linux or WSL2, run `./scripts/install-agent` once. It links the CLI to `~/.local/bin/gpuq-web` and the skill to both `~/.codex/skills/gpuq-experiments` and `~/.agents/skills/gpuq-experiments`. A custom `CODEX_HOME` overrides the first skill location. Keep the GPUQ directory in place and add `~/.local/bin` to `PATH`.

Other clients can discover the service at `/.well-known/gpuq.json`. Check the instance mode with `gpuq-web capabilities`, read the live instructions with `gpuq-web quickstart` or open the bundled guide with `gpuq-web guide --local`. For repeated checks, pass the previous revision to `gpuq-web progress RUN_ID --since REV` for a short response when nothing has changed.

Use `submit --key KEY --queue PROJECT --agent NAME` for single commands. After a timeout, run `job-lookup KEY` before submitting again. For a sweep, use `run FILE --key KEY` and `lookup KEY`. Keep one submitter per cell when another scheduler owns a campaign.

`changes` returns a fleet cursor. Replace `N` with that revision to follow only matching events. Run-level progress uses its own revision.

```bash
./scripts/gpuq-web changes
./scripts/gpuq-web watch --since N --project vision --events failed,lost,completed
./scripts/gpuq-web usage --days 7
./scripts/gpuq-web recovery
./scripts/gpuq-web guide --topic autopilot
```

To export older external snapshots, run `python scripts/archive-snapshots.py BACKUP.db history.jsonl.gz` on a consistent database backup. Verify with `python scripts/archive-snapshots.py --verify history.jsonl.gz`. The export keeps all database rows in place. Back up TensorBoard files separately.

## Tests and license

Run the Python suite from the directory containing `start.sh` with the virtual environment active.

```bash
GPUQ_V2_MODE=sandbox GPUQ_V2_STATE="$(mktemp -d)" python -m unittest discover -s tests -v
```

GPUQ Web is released under the [MIT license](LICENSE).
