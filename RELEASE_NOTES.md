# Private Duel v0.1.0-beta.3

[Windows 安装包](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-Setup.exe) · [Windows 便携版](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-win-x64.zip) · [Linux x86_64 测试版](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-linux-x64.tar.gz) · [玩家指南](https://github.com/Auvelity/PrivateDuel/blob/main/LAN.md)

Private Duel 基于 osu!lazer 的 Ranked Play，支持使用本机 stable 和 lazer 曲库进行 osu!mania 4K、6K、7K 对战。玩家轮流从手牌中选歌，每轮按分差和伤害倍率扣血。支持单人挑战、Ghost 回放对战和双人房间。

## Linux x86_64 测试版

Windows beta.3 和 Linux 玩家可以互相创建和加入房间。双方选择相同的键数和 Mod 组，各自从本机曲库抽牌。已经安装 Windows beta.3 的玩家可以继续使用当前版本。

Linux 便携包自带 .NET 10 运行时，需要 glibc 桌面环境和 Python 3.10 或更高版本。先关闭正式版 lazer，再在下载目录打开终端运行以下命令。

```sh
tar -xzf PrivateDuel-linux-x64.tar.gz
cd PrivateDuel
./PrivateDuel.sh
```

启动器自动查找 AppImage 和 Flatpak 版 lazer 的曲库。想沿用正式版的皮肤、流速和键位，可以将最后一行换成 `./PrivateDuel.sh --import-settings`。Linux 版的官网授权只在本次运行期间有效。更多选项见 [Linux 使用说明](https://github.com/Auvelity/PrivateDuel/blob/main/LINUX.md)。

已在隔离环境中验证 Windows 与 Linux 双向建房、加入、发牌和聊天。实际桌面显示、音频延迟和公网真人对战仍待验证。

## beta.3 更新内容

这个版本修复了双人对战中谱面已经导入，房间仍停留在下载页的问题。

- 在 Private Duel 内导入谱面后，等待页会检查对应的难度 ID 和版本。匹配成功后，客户端自动向房间报告就绪。
- 等待页显示实际检测的下载目录。点击 **已下载或已导入 / 重新检测**，可以重新检查本机曲库和所选文件夹里的已有图集。
- 导入一个图集期间下载完成的其他文件会继续等待检测。
- 补图提示会区分对方未开启互传、房间服务版本过旧、谱面版本不同、键数不符和缺少音乐等情况。

## 下载和安装

首次运行需要本机有可用的 stable 或 lazer 曲库。Windows 安装包暂未签名。缺少对应版本的游戏资源时，启动器会从 NuGet 下载并校验约 113 MiB 的文件。

| 发布文件 | 使用方法 |
| --- | --- |
| `PrivateDuel-Setup.exe` | 运行安装器，选择安装位置和正式版 lazer 数据目录。可导入当前皮肤、键位和常用游戏设置。 |
| `PrivateDuel-win-x64.zip` | 完整解压到新目录，双击 `Private Duel.cmd` 启动。 |
| `PrivateDuel-source.zip` | Windows beta.3 发布时的源码，编译方法见[构建文档](https://github.com/Auvelity/PrivateDuel/blob/main/BUILD.md)。 |
| `SHA256SUMS.txt` | 上述三个 Windows 发布文件的校验值。 |
| [Linux x86_64 测试版](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-linux-x64.tar.gz) | 解压后运行 `./PrivateDuel.sh`。可另行下载 [SHA-256 校验文件](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-linux-x64.tar.gz.sha256)。 |
| [Linux 源码包](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-linux-source.zip) | 对应[提交 26b476e](https://github.com/Auvelity/PrivateDuel/tree/26b476e1e0ac15dcfdf0287540f49fd2cfac744a)，包含 Linux 启动器、打包脚本和跨平台适配。 |

GitHub 自动生成的 Source code 压缩包对应原始 beta.3 标签。编译 Linux 版请使用上表的 Linux 源码包或仓库主分支。

**从旧版升级**　退出旧客户端，关闭手动开启的房间服务。安装版运行新版安装器，便携版解压到新目录。两人都在主菜单底部确认版本为 `v0.1.0-beta.3` 后，再重新创建房间。

## 如何游玩

进入 **外观** 可以设置皮肤和流速。下落流速支持拖动滑条或直接输入数值，例如 `26.5`。选牌预览和实际游玩使用相同设置。每首歌开始前，可以单独切换本曲镜像。

- **本机挑战**　选好键数和图池，至少准备 5 张谱面。点击 **切到离线**，输入目标分或留空使用当前 Mod 满分的 80%。授权后也可以挑战全球榜或同 Mod 组第 1–100 名，默认第 50 名。Graveyard 谱面按离线分数结算。
- **Ghost**　点击 **官网授权**，输入玩家数字 ID 并点击 **搜索牌库**。游戏会在本机 Ranked 和 Loved 谱面中查找有榜位且回放可用的成绩。满 5 张可开局，安装包不预装回放。
- **真人匹配**　双方选择相同的键数和 Mod 组，每人准备至少 10 张符合筛选条件的本机谱面。可分别指定最多五张起手牌，也可以随机抽取。房主创建房间并复制房间码，另一人粘贴完整房间码后点击 **加入房间**。

## 双人房间补图

1. 双方都开着 **自动互传本轮谱面** 时，有图的一方会向缺图的一方发送本轮难度、音乐和可用的曲绘。每轮最多一次，上限 64 MiB。接收方可以在等待页查看进度。
2. 双方都缺图或传输失败时，点击 **下载目录**，选择浏览器实际保存下载文件的位置，再点击 **打开 osu! 官网谱面页**。
3. 浏览器下载完成后回到等待页，保留原始 `.osz` 文件，不用双击。游戏会自动核对并导入符合本轮条件的副本。双方都缺图且互传可用时，一人先下载即可。
4. 如果正式版已经导入了图集，回到 Private Duel 选择原始 `.osz` 文件。遇到仍在等待的情况，按[补图指南](https://github.com/Auvelity/PrivateDuel/blob/main/LAN.md#好友补图)核对两边的状态。

互传不包括视频、故事板、独立音效和其他难度，需要这些内容时可以从官网下载完整图集。公网房间通过 Cloudflare 转发对局、聊天和补图数据。

## 授权和回放计分

离线挑战和双人房间无需官网授权。授权服务由维护者手动开启，服务离线期间，已取得的授权在到期前仍可使用。官网对回放下载有单独的额度限制，额度恢复后可再次搜索同一玩家 ID 继续补牌。

Ghost 使用当前版本 lazer 重算的回放分数参与实时排名和扣血。热身页同时列出官网标准分和回放结算分。旧版 stable 回放保留 Classic 判定，暂不支持带 ScoreV2 Mod 的回放。

[完整玩家指南](https://github.com/Auvelity/PrivateDuel/blob/main/LAN.md) · [反馈问题](https://github.com/Auvelity/PrivateDuel/issues/new/choose)
