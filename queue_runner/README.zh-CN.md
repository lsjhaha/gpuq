# gpuq 单机队列

[English](README.md) · **简体中文** · [GPUQ 首页](../README.zh-CN.md)

如果你习惯 SSH 登录一台 Linux 服务器，想把几条训练命令放在这台机器上依次执行，可以直接用这个脚本。单机队列一次运行一个任务。跨服务器选卡和实验台账请用 [GPUQ Web](../gpuq-web/README.zh-CN.md)。Windows 开始菜单中的 **GPUQ Terminal** 连接的是 GPUQ Web 的队列。

## 安装

在 GPU 服务器上选一个有写权限的目录。需要 Python 3.10 或更高版本、Bash、GNU Screen 和 `nvidia-smi`。脚本只依赖 Python 标准库。

```bash
mkdir -p ~/tools/gpuq
cd ~/tools/gpuq
release=https://github.com/lsjhaha/gpuq/releases/download/v0.4.0
curl -fsSLo gpuq.new "$release/gpuq"
curl -fsSL "$release/SHA256SUMS" | awk '$2=="gpuq" {print $1 "  gpuq.new"}' | sha256sum -c - &&
  chmod +x gpuq.new && mv -n gpuq.new gpuq
./gpuq doctor
```

升级时，等正在运行的任务结束，停止旧守护进程并备份 `.gpuq/`。用校验后的 `gpuq.new` 替换原目录中的脚本，文件名保留为 `gpuq`。脚本从同级目录读取队列、配置和日志。同一条训练命令只交给一个调度器。

## 从预览到查日志

切到实验工程目录，按 GPU 编号选卡。`--gpus 0,1` 表示同时使用两张卡。省略选卡参数时，默认配置可能会选中整机所有 GPU。

```bash
q=~/tools/gpuq/gpuq
"$q" add --gpus 0 --dry-run -- python train.py --seed 7
"$q" add --gpus 0 -- python train.py --seed 7
"$q" daemon start
"$q" watch --interval 5
```

第一条 `add` 预览命令，第二条才入队。按 Ctrl+C 退出监控后，后台队列继续运行。直接执行 `"$q"` 可以打开交互看板。

下面的 1 换成提交时返回的任务编号。`why` 会检查定时启动、前序任务、守护进程和 GPU 占用。手动刷新不会增加调度器记录的连续空闲次数。

```bash
"$q" why 1
"$q" logs 1 --lines 40
"$q" list --status queued --limit 5 --json
"$q" status --json
"$q" daemon stop
```

需要串联多条 shell 命令时，用 `--command 'python train.py && python evaluate.py'`。`--` 后面的参数按原样传给程序。单机脚本尚未声明许可证。
