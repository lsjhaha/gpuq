# gpuq on a single Linux server

**English** · [简体中文](README.zh-CN.md) · [GPUQ home](../README.md)

Use this script when you log in to one GPU server and want to queue shell commands there. It keeps a local queue and runs one job at a time. For a shared experiment ledger and scheduling across servers, use [GPUQ Web](../gpuq-web/README.md). The Windows **GPUQ Terminal** connects to GPUQ Web and uses its queue.

## Install

Use a writable directory on the GPU server. You need Python 3.10+, Bash, GNU Screen and `nvidia-smi`. The script uses the Python standard library.

```bash
mkdir -p ~/tools/gpuq
cd ~/tools/gpuq
release=https://github.com/lsjhaha/gpuq/releases/download/v0.4.1
curl -fsSLo gpuq.new "$release/gpuq"
curl -fsSL "$release/SHA256SUMS" | awk '$2=="gpuq" {print $1 "  gpuq.new"}' | sha256sum -c - &&
  chmod +x gpuq.new && mv -n gpuq.new gpuq
./gpuq doctor
```

For an upgrade, let running jobs finish, stop the old daemon and back up `.gpuq/`. Replace the script in its original directory with the verified `gpuq.new`. Keep the filename `gpuq`. The script finds its state, config and logs beside it. Keep only one scheduler responsible for each command.

## From preview to logs

Run the following from your project directory. Pick a GPU by index. `--gpus 0,1` requests both cards. With no selection the default can include every card on the machine.

```bash
q=~/tools/gpuq/gpuq
"$q" add --gpus 0 --dry-run -- python train.py --seed 7
"$q" add --gpus 0 -- python train.py --seed 7
"$q" daemon start
"$q" watch --interval 5
```

The first line after the assignment previews the command. The second adds it to the queue. Ctrl+C closes the watch display and leaves the daemon running. Run `"$q"` by itself for the interactive dashboard.

Use the ID printed by `add` in place of 1. The `why` command checks the scheduled time, jobs ahead, the daemon and GPU utilization. The monitor never counts a refresh toward the scheduler's idle checks.

```bash
"$q" why 1
"$q" logs 1 --lines 40
"$q" list --status queued --limit 5 --json
"$q" status --json
"$q" daemon stop
```

For shell pipelines use `--command 'python train.py && python evaluate.py'`. Arguments after `--` are passed literally. The standalone script has no declared license.
