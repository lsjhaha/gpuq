# GPUQ Desktop for Windows

**English** · [简体中文](windows.zh-CN.md) · [GPUQ home](../README.md)

[Download GPUQ Desktop 0.5.0 for Windows x64](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/GPUQ-Desktop-0.5.0-x64.exe)

The installer includes the GPUQ Web scheduler, dashboard, CLI, Python runtime and TensorBoard. It installs for your Windows account and adds a **GPUQ** folder to the Start menu. The installer is unsigned. Check its SHA-256 against [SHA256SUMS](https://github.com/lsjhaha/gpuq/releases/download/v0.5.0/SHA256SUMS).

```powershell
Get-FileHash .\GPUQ-Desktop-0.5.0-x64.exe -Algorithm SHA256
```

## Start with the sandbox

Open **GPUQ** on your desktop. Edge opens the dashboard in its own window. If Edge is unavailable, GPUQ opens your default browser. The dashboard starts in English. Use the language menu under the theme buttons to switch to Chinese.

![GPUQ fleet overview](../gpuq-web/docs/images/fleet-en.png)

The sandbox at [127.0.0.1:5182](http://127.0.0.1:5182) simulates three servers. Open **GPUQ Terminal** from the Start menu and run these commands in that window.

```bat
gpuq free
gpuq import docs\examples\transfer.json --key demo/transfer/v1
gpuq ledger --project "Vision Lab" --protocol transfer-v1 --current
```

Open **Experiments** and choose **Vision Lab / transfer-v1** to see the report. The menus show activity for each comparison and experiment. The stage counts come from GPUQ. Imported activity is marked as external.

![Example experiment progress](../gpuq-web/docs/images/transfer-en.png)

## Follow a queued job

Open **Schedule flow** and select a queued job to see its eligible hosts and reservations. The heatmap under **Usage** collects a sample every minute. Open **Recovery** to check lost jobs and their logs.

Run `gpuq usage --days 7` in **GPUQ Terminal** for a weekly summary. Run `gpuq changes` once to get a cursor, then use `gpuq changes --since N` with the last revision to see only the new events. For a local guide to checkpoint evaluation and failure limits, run `gpuq guide --topic autopilot --local`.

The local Windows scheduler uses best-fit placement. To use the optional CP-SAT batch planner, connect to a Linux GPUQ instance with the planner dependencies installed.

## Connect your lab servers

1. Open **Edit allowed hosts** in the Start menu. List each permitted SSH endpoint on its own line, including jump hosts. For example, enter `gpu-a.example.org:22`. Keep passwords and keys out of the file.
2. Verify each server's host key and add it to your Windows account's `%USERPROFILE%\.ssh\known_hosts`. Prefer SSH keys. The service stores passwords entered in the UI reversibly in its local database.
3. Open **GPUQ SSH**. At [127.0.0.1:5184](http://127.0.0.1:5184), open **Servers**, add a host and test it. Remote GPU jobs need Linux, Bash, GNU screen and `nvidia-smi`. Use Linux paths for project workspaces.
4. In **GPUQ Terminal**, use `gpuq --api-url http://127.0.0.1:5184 free` to inspect the real servers. The default terminal target is the sandbox. For a different GPUQ service, pass its URL or use an SSH tunnel to its loopback port.

The sandbox and SSH scheduler use separate databases. Closing a dashboard window leaves the scheduler running. **Stop GPUQ** stops both local services. Stop and reopen the SSH service to reload the allowlist. When your PC sleeps or shuts down, new jobs wait until the scheduler is running again. For continuous scheduling, run [GPUQ Web](../gpuq-web/README.md) on an always-on Linux host and connect to that instance.

## Upgrade and data

Stop GPUQ before installing an update or uninstalling. The installation lives in `%LOCALAPPDATA%\Programs\GPUQ`. State and logs remain under `%LOCALAPPDATA%\GPUQ\sandbox` and `%LOCALAPPDATA%\GPUQ\ssh`. Check `desktop.log` if a service fails to start.

The older Windows client and its local queues are separate. Existing `servers.json`, credentials and standalone jobs are not imported automatically. Let the original queue finish or stop it before resubmitting work. The [v0.3.1 archive](https://github.com/lsjhaha/gpuq/tree/v0.3.1) preserves the previous code and documentation.

## Build and license

Use Python 3.10+ with pip, Node.js 20 and NSIS 3. From the repository root, build the interface, then run the packaging script in a fresh output directory.

```powershell
cd gpuq-web/web
npm ci
npm run build
cd ../..
python desktop/build.py --output build/windows
```

The build checks the embedded Python archive and the Windows dependency hashes. GPUQ Desktop uses the [GPUQ Web MIT license](../gpuq-web/LICENSE). The installer includes third-party notices and dependency licenses. The previous desktop and standalone queue runner have no declared license.
