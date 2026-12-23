# 从源码构建 Private Duel

如果只想游玩，请参阅[玩家指南](LAN.md)或 [Linux 启动说明](LINUX.md)。本文介绍如何构建 [Linux 便携版](#linux-便携版)和 Windows 安装包。

## Linux 便携版

构建需要 Python 3.10 或更高版本、Git、curl 和 [.NET 10 SDK](https://dotnet.microsoft.com/download/dotnet/10.0)。在 Linux 上，从源码根目录执行以下命令。

```sh
export DUEL_HOME="$PWD/.work"
python3 duel.py prepare
python3 -m unittest discover -s tests
python3 tools/pack_linux.py "$DUEL_HOME"
```

在 Windows 上也可以交叉打包。设置 `$env:DUEL_HOME` 并执行 `python duel.py prepare` 后，运行 `python tools/pack_linux.py $env:DUEL_HOME`。

脚本对照客户端补丁检查上游源码，在工作目录的 `linux/build` 下构建启动器、曲库工具、房间服务及包含 Debug 客户端的回放工具。随后下载并校验 Linux x64 的 ASP.NET Core 运行时，按依赖清单收集托管程序集和 Linux 原生库。已具备这四个项目的可移植构建结果时，使用 `--binaries` 指定它们的父目录即可跳过编译。

默认输出为 `.local/PrivateDuel-linux-x64.tar.gz` 和同名 `.sha256`。将两份文件放在同一目录，在 Linux 终端运行以下命令检查包和运行环境。

```sh
sha256sum -c PrivateDuel-linux-x64.tar.gz.sha256
tar -xzf PrivateDuel-linux-x64.tar.gz
cd PrivateDuel
./PrivateDuel.sh --check
```

若需要一键官网授权，可在打包前放置与 Windows 版相同的公开 `auth-service.json`，详见[授权服务配置](auth/README.md)。本地挑战与双人匹配可以直接使用。第一次运行时客户端会单独获取上游游戏资源。

## Windows 准备环境

使用 Windows x64、Python 3.10 或更高版本、Git、curl、.NET 10 SDK 和 .NET Framework 4.8。建议在短路径下操作。`duel.py` 固定了上游源码提交，`prepare` 将其下载到独立工作目录并应用补丁。联机只需房间服务，客户端会在创建房间时自动启动它。

## Windows 编译与检查

```powershell
$env:DUEL_HOME = Join-Path (Get-Location) '.work'
python duel.py prepare
python duel.py build
python -m unittest discover -s tests
dotnet run --project tools/PreviewCheck -- --settings
dotnet run --project tools/MapCheck
python duel.py index
python duel.py preview
```

`--settings` 检查流速绑定和离线计分。`MapCheck` 用临时文件和本机回环端口检查房间协商、传输与目录识别。两者都不启动游戏。`index` 使用已关闭的正式版 lazer 资料。如果只有 stable 曲库，可以跳过该步，通过启动器自动建立索引。修改过数据目录时可指定 `python duel.py index --realm "D:\osu-data\client.realm"`。

## 打包

本节适用于 Windows x64。

将带有 .NET 10 与 ASP.NET Core 10 同版本运行时的 x64 SDK 放在 `.work\sdk` 下，在项目根目录执行以下命令。打包脚本从 Python 官网取得固定版本的嵌入式运行环境并校验。开发模式启动参数需要 Debug 客户端。

需要在客户端提供官网授权时，请先[配置独立授权服务](auth/README.md)。项目根目录的 `auth-service.json` 只包含公开域名和应用 ID。未绑定服务的自建版可使用已配置 OAuth 的房间邀请。

```powershell
$ErrorActionPreference = 'Stop'
$homeDir = Join-Path (Get-Location) '.work'
$bin = Join-Path $homeDir 'candidate-publish'
$targets = (Resolve-Path 'tools/PortableBuild.targets').Path
foreach ($tool in 'ReplayIndex', 'Catalog', 'LanGuest', 'LanDuel') {
    $mode = if ($tool -eq 'ReplayIndex') { 'Debug' } else { 'Release' }
    & "$homeDir\sdk\dotnet.exe" build "tools/$tool" -c $mode --output "$bin/$tool" -p:DebugType=none -p:DebugSymbols=false "-p:DuelClient=$homeDir\osu" "-p:CustomAfterMicrosoftCommonTargets=$targets"
    if ($LASTEXITCODE) { throw "Failed to build $tool" }
}
python tools/pack_guest.py $homeDir "$bin/ReplayIndex" .local/PrivateDuel-win-x64.zip --binaries $bin
if ($LASTEXITCODE) { throw 'Failed to build portable package' }
python tools/pack_setup.py
python tools/pack_source.py
```

## 手动开服

日常联机只需在游戏里点 **创建房间**。以下脚本位于源码仓库，供已经搭好开发环境的房主使用。

| 连接方式 | 房主运行 | 对方在「手动地址匹配」里填写 |
| --- | --- | --- |
| 公网 | `Host Public.cmd` | 窗口显示的 `https://…trycloudflare.com` 和 16 位匹配码 |
| 局域网或已互通的虚拟局域网 | `Host LAN.cmd` | 房主的内网 IPv4 和 8 位匹配码 |

双方都选 **手动地址匹配**，房主的地址栏留空，填写相同的匹配码后点 **开始匹配**。手动匹配码在停服前一直有效。同一组里先到的两人会配对。

也可以先启动脚本，再用同一 Windows 用户进入游戏创建一次性房间。客户端会复用已有服务。结束后在开服窗口按 Ctrl+C 停服。

局域网模式要选双方能互相访问的网卡，并检查设备隔离和 TCP 43843。局域网使用明文 WebSocket，适用于可信内网。

公网建房失败时，可查看 `preview/room-status.log`。如果电脑上已有 `.cloudflared/config.yml` 或 `config.yaml`，启动器会保留原配置并停止。临时隧道使用 HTTP/2，网络需允许 [Cloudflare Tunnel 的出站连接](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/configure-tunnels/tunnel-with-firewall/)。游戏的系统代理选项不会接管隧道进程到 Cloudflare 的 TCP 7844 连接。

### 房间数据

房间服务在内存中处理昵称、可选的官网 ID、键数、Mod 组、候选谱面 ID、版本校验值以及换牌、聊天、分数与补图数据。聊天正文和传输的谱面包不会写入服务端磁盘。接收方会保留导入的谱面。房间协议不传官网令牌、下载目录、原始按键或个人回放。身份和成绩由客户端提供。

## 上游与资源

保留了 [osu! 客户端许可](patches/osu-LICENCE.txt) 和 [osu-server-spectator 许可](patches/spectator-LICENCE.txt)。上游代码许可与[游戏资源许可](https://github.com/ppy/osu-resources/blob/master/LICENCE.md)适用范围不同，品牌另见 [ppy/osu 的说明](https://github.com/ppy/osu#licence)。`ppy.osu.Game.Resources` 由 ppy Pty Ltd 提供，按上游版本原样下载，采用 [CC BY-NC 4.0](https://github.com/ppy/osu-resources/blob/master/LICENCE.md) 许可。安装程序不内嵌 `osu.Game.Resources.dll` 或 Torus 字体。
