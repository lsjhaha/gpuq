# GPUQ Desktop · Windows 桌面版

[English](windows.md) · **简体中文** · [GPUQ 首页](../README.zh-CN.md)

[下载 GPUQ Desktop 0.4.0 · Windows x64](https://github.com/lsjhaha/gpuq/releases/download/v0.4.0/GPUQ-Desktop-0.4.0-x64.exe)

安装包内置 GPUQ Web 调度器、网页、命令行、Python 和 TensorBoard。双击安装到当前用户目录，在开始菜单找到 **GPUQ** 文件夹。安装包尚未签名，可用 PowerShell 计算 SHA-256，与 [SHA256SUMS](https://github.com/lsjhaha/gpuq/releases/download/v0.4.0/SHA256SUMS) 核对。

```powershell
Get-FileHash .\GPUQ-Desktop-0.4.0-x64.exe -Algorithm SHA256
```

## 先看示例

双击桌面 **GPUQ**，Edge 会用独立窗口打开界面。找不到 Edge 时使用默认浏览器。首次打开默认英文，点左侧栏日夜模式下的 **English**，选择 **简体中文**。

![集群卡位](../gpuq-web/docs/images/fleet-zh.png)

沙箱在 [127.0.0.1:5182](http://127.0.0.1:5182) 模拟三台服务器。从开始菜单打开 **GPUQ Terminal**，在窗口里运行下面三行。

```bat
gpuq free
gpuq import docs\examples\transfer.json --key demo/transfer/v1
gpuq ledger --project "Vision Lab" --protocol transfer-v1 --current
```

进入「实验与结果」，选择 **Vision Lab / transfer-v1**。展开「比较范围」或「实验」，能看到运行和排队中的阶段数。来自外部报告的状态会标出「外部」。

![实验矩阵](../gpuq-web/docs/images/transfer-zh.png)

## 接入实验室服务器

1. 从开始菜单打开 **Edit allowed hosts**，每行写一个允许连接的 SSH 地址，例如 `gpu-a.example.org:22`。跳板机也要列出。这个文件只填主机和端口。
2. 核对主机密钥，加入 Windows 用户的 `%USERPROFILE%\.ssh\known_hosts`。建议使用 SSH 密钥，页面中填写的密码会以可还原的形式保存在本机数据库里。
3. 打开 **GPUQ SSH**，进入 [127.0.0.1:5184](http://127.0.0.1:5184)，在「服务器」中添加主机并测试连接。远端需要 Linux、Bash、GNU screen 和 `nvidia-smi`。工程目录填远端 Linux 路径。
4. 在 **GPUQ Terminal** 中运行 `gpuq --api-url http://127.0.0.1:5184 free` 查询真实空卡。终端默认连接沙箱。若已有 GPUQ 服务，可以指定其地址，或通过 SSH 隧道访问它的本地端口。

沙箱和 SSH 模式分别保存数据。关闭窗口后调度器继续运行，开始菜单里的 **Stop GPUQ** 可以停止两个本地服务。更新允许连接的主机列表后，停止服务再打开 **GPUQ SSH**。电脑休眠或关机期间，新的作业会等调度器恢复后再启动。需要全天排队时，建议把 [GPUQ Web](../gpuq-web/README.zh-CN.md) 部署到常开的 Linux 主机上。

## 升级与数据

升级或卸载前先点 **Stop GPUQ**。程序安装在 `%LOCALAPPDATA%\Programs\GPUQ`，数据和日志保留在 `%LOCALAPPDATA%\GPUQ\sandbox` 和 `%LOCALAPPDATA%\GPUQ\ssh`。启动失败时查看对应目录下的 `desktop.log`。

旧桌面版的 `servers.json`、凭据和单机作业不会自动导入。请等旧队列跑完或停掉原调度器，避免重复提交。[v0.3.1 归档](https://github.com/lsjhaha/gpuq/tree/v0.3.1)保留了之前的代码与文档。

## 构建与许可

准备 Python 3.10 以上版本及 pip、Node.js 20 和 NSIS 3。在仓库根目录执行以下命令，选择新的输出目录构建。

```powershell
cd gpuq-web/web
npm ci
npm run build
cd ../..
python desktop/build.py --output build/windows
```

构建脚本会校验内置 Python 和 Windows 依赖的哈希。GPUQ Desktop 沿用 [GPUQ Web 的 MIT 许可证](../gpuq-web/LICENSE)。安装包附带第三方声明和依赖许可。原桌面版和单机队列脚本尚未声明许可证。
