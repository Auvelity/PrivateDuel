# Private Duel

在自己的 osu!mania 曲库里抽五张牌，和朋友轮流选歌，或者挑战一段真实的历史回放。每轮按分差扣血，伤害倍率逐轮提高。

**Windows x64 · v0.1.0-beta.3 · 非官方预发布版 · 4K / 6K / 7K**

[下载安装包](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-Setup.exe) · [下载便携版](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-win-x64.zip) · [更新日志和校验值](https://github.com/Auvelity/PrivateDuel/releases/tag/v0.1.0-beta.3) · [好友联机指南](LAN.md)

本项目基于 [osu!lazer](https://github.com/ppy/osu) 修改，与 ppy 无隶属关系。独立资料目录，手动演奏，不向官网提交成绩，不影响官方 PP 或排位分。双人模式面向受邀好友。

**从旧版升级** 请双方退出旧客户端和房间服务，安装新版或解压到新目录。启动后核对菜单底部的 `v0.1.0-beta.3`，再创建房间。下载补图时，选择浏览器实际使用的文件夹。若已导入仍在等待，点「重新检测」核对当前难度和版本。

## 先开一局

1. 准备好本机 stable 或 lazer 曲库，先退出正式版。在发布附件中选择 `PrivateDuel-Setup.exe`，或完整解压 `PrivateDuel-win-x64.zip` 并运行 `Private Duel.cmd`。源码 ZIP 需要自行编译。
2. 安装器会查找 lazer 数据目录。可直接粘贴路径或点「浏览」。可选导入当前皮肤、音量、偏移、显示偏好、流速及 4K / 6K / 7K 键位。首次缺少运行资源时会从 NuGet 下载并校验约 113 MiB。安装包暂未签名。
3. 在 **外观** 页拖动下落流速滑条，或点击左侧数值输入速度，例如 `26.5`。范围为 1.0–40.0。选牌预览和实际游玩共用这个设置。
4. 打开 **本机挑战**，选至少有 5 张谱面的键数，点 **切到离线**。输入 `925000` 即可挑战 925,000 分，也可以留空使用默认值。开局无需授权。选中手牌可听预览并看下落，每首歌开打前可以单独切换镜像。

| 模式 | 如何开始 | 需要官网授权吗 |
| --- | --- | --- |
| 本机挑战 | 可筛选星数、谱师、曲师。填排行榜名次 1–100，或指定离线分数 | 查官网名次需要，离线开局免授权 |
| 好友对战 | 两人各准备至少 10 张本地谱面，选择相同键数和 Mod 组。创建房间，私发完整房间码 | 免授权，可用临时昵称 |
| Ghost | 输入玩家数字 ID，在本机 Ranked / Loved 曲库中核对榜位和回放。至少 5 张有效牌 | 新建和复核牌库需要 |

## 使用前请了解

- 离线目标按输入的分数直接结算。NM、MR、HD、DT 默认 800,000 分，上限 1,000,000 分。HT 默认 240,000 分，上限 300,000 分。选择排行榜时，混合图池中的 Graveyard 仍使用离线目标。
- 好友各抽自己的牌库，可以按难度 ID 指定最多五张起手牌。双方和房间服务更新后，默认自动互传本轮缺少的难度、音乐和曲绘。可在「真人匹配」取消勾选。遇到旧版、缺图或传输失败时，点官网按钮下载到选定的目录，留在等待页即可自动导入。完整说明见[好友补图](LAN.md#好友补图)。
- 公网房间经 Cloudflare 临时隧道转发匹配、对局、聊天和补图数据。请仅与信任的好友分享房间码及允许分享的谱面。安装包不含用户的谱面、皮肤、回放、令牌和 OAuth 应用密钥。断线结束对局。客户端上报成绩，服务端负责回合和扣血，未提供竞技反作弊或公开天梯。
- **安装版没有预置 Ghost。** 在带有独立授权服务的版本中，点击 **官网授权**，在 `osu.ppy.sh` 核对应用名与权限并确认，回到游戏后即可按玩家 ID 搜索。无需加入房间或安装 Tailscale。服务由维护者手动开启，停服时无法发起新授权，已保存的有效授权可继续使用。
- 已在官网授权过相同权限的玩家，浏览器可能直接回到游戏。游戏内移除授权只删除本机令牌，彻底撤销请前往 [osu! 账户设置](https://osu.ppy.sh/home/account/edit)。
- 授权服务会经手一次性授权码和临时令牌。游戏账号、密码和验证码只在 osu! 官网输入。详见[联机与授权说明](LAN.md)。自行发布客户端时请先阅读[独立授权服务说明](auth/README.md)。
- Ghost 实时榜和扣血按本版 lazer 重算的分数。历史 stable 回放保留 Classic 判定，重算分可能与官网标准分不同。热身页会同时显示两者。暂不接受 ScoreV2 Mod 回放。回放下载有配额，过期牌需要重新核验。

## 反馈问题

请写明下载的版本、Windows 显示缩放、stable 或 lazer 曲库、键数、Mod、模式、复现步骤以及实际表现。涉及谱面时附难度 ID。请先遮挡用户名、个人路径、房间码和授权信息，避免上传完整日志目录、回放或游戏资料库。

## 从源码构建

使用 Windows x64、Python 3.10 以上、Git、curl、.NET 10 SDK 和 .NET Framework 4.8。建议在短路径下操作。`duel.py` 固定了上游源码提交，`prepare` 将其下载到独立工作目录并应用补丁。联机版无需运行完整私服。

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

如需打包，将带有 .NET 10 与 ASP.NET Core 10 同版本运行时的 x64 SDK 放在 `.work\sdk` 下，在项目根目录执行以下命令。打包脚本从 Python 官网取得固定版本的嵌入式运行环境并校验。开发模式启动参数需要 Debug 客户端。项目根目录的 `auth-service.json` 仅包含公开域名和应用 ID。未绑定服务的自建版保留原来的邀请授权。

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

## 上游与资源

保留了 [osu! 客户端许可](patches/osu-LICENCE.txt) 和 [osu-server-spectator 许可](patches/spectator-LICENCE.txt)。上游代码许可与[游戏资源许可](https://github.com/ppy/osu-resources/blob/master/LICENCE.md)适用范围不同，品牌另见 [ppy/osu 的说明](https://github.com/ppy/osu#licence)。安装程序不内嵌 `osu.Game.Resources.dll` 或 Torus 字体。
