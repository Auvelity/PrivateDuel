# Private Duel · Linux x86_64

这是与 Windows v0.1.0-beta.3 使用相同房间协议的 Linux 测试版。压缩包包含客户端、曲库读取工具、房间服务和 .NET 10 运行时。需要 x86_64、glibc 桌面环境和 Python 3.10 或更高版本。ARM64 和 musl 不在本包支持范围内。

[Linux x86_64 测试版](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-linux-x64.tar.gz) · [SHA-256 校验文件](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-linux-x64.tar.gz.sha256) · [Linux 源码包](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-linux-source.zip)

## 如何游玩

在下载目录打开终端，将压缩包解压到可写、允许执行文件的 Linux 目录。下面以主目录为例。

```sh
tar -xzf PrivateDuel-linux-x64.tar.gz -C "$HOME"
cd "$HOME/PrivateDuel"
./PrivateDuel.sh
```

首次建立索引前关闭正式版 lazer。启动器会查找用户数据目录，包括常用的 AppImage 和 Flatpak 路径。首次运行时，如缺少游戏资源，将从 NuGet 获取并校验约 113 MiB 的文件。以后直接运行同一目录的 `./PrivateDuel.sh`。想在桌面应用菜单里直接启动，可在游戏目录中运行一次 `./PrivateDuel.sh --install-shortcut`。移动解压目录后再执行一次即可更新快捷方式。

**和 Windows 玩家联机**　两人进入 **真人匹配**，选择相同的键数和 Mod 组，例如 4K 和 NM/MR。每人至少准备 10 张符合筛选条件的本机图。点击 **1v1** 后，任一方点 **创建房间**，另一方粘贴完整房间码并点击 **加入房间**。可以直接使用临时昵称。

房主第一次创建公网房间时需要下载对应平台的 cloudflared。加入已有房间无需安装该组件。双方图池可以不同。缺图时优先自动互传，也可以选择浏览器的实际下载目录，等待游戏识别官网的 `.osz` 文件。按 Enter 打开房间聊天，按 Tab 切换实时排行榜。

## 曲库与设置

启动器优先使用上次成功索引的目录，再查找 `$XDG_DATA_HOME/osu`、`~/.local/share/osu`、`~/.config/osu`、`~/.var/app/sh.ppy.osu/data/osu` 等位置，并读取 `storage.ini` 中的迁移路径。需要手动指定时，选择含 `client.realm`、`online.db` 和 `files` 的文件夹。只安装了 Flatpak 正式版时，Private Duel 也要在宿主系统的终端运行。

| 操作 | 在解压目录中执行 |
| --- | --- |
| 检查运行环境和找到的曲库路径，不开游戏 | `./PrivateDuel.sh --check` |
| 指定非默认目录并启动 | `./PrivateDuel.sh --lazer-dir "/实际路径/osu"` |
| 仅建立索引和准备运行资源 | `./PrivateDuel.sh --prepare-only` |
| 添加新图后重建索引 | `./PrivateDuel.sh --reindex` |
| 导入设置并启动 | `./PrivateDuel.sh --import-settings` |
| 只导入设置、皮肤和键位 | `./PrivateDuel.sh --settings-only` |
| 在可信局域网开服 | `./PrivateDuel.sh --host-lan` |

路径带空格时请保留引号。例如 `./PrivateDuel.sh --lazer-dir "$HOME/Games/osu data" --import-settings` 会读取指定目录，导入偏好并启动。导入设置还需要该目录有 `game.ini`。使用 Wine 版 stable 时，也可以在 `preview/stable-path.txt` 中填写包含 `osu!.db` 和 `Songs` 的文件夹绝对路径，使用 Linux 路径格式，整个文件只填一个路径。

Private Duel 将自己的配置、导入的谱面和回放存放在解压目录下的 `preview/`，读取正式版 Realm 时使用临时副本。保留当前目录便可继续使用之前的资料。导入设置前先关闭两个客户端。

## 官网授权与 Ghost

离线挑战和双人房间可直接使用。查询官网榜位、个人资料和下载回放时点击 **官网授权**，在当前 Linux 桌面的默认浏览器里确认。独立授权服务由项目维护者开启。Linux 便携版仅在启动器进程内存中保留本次短期授权，关闭后需要重新授权，本机牌库会保留。

## 常见问题

- **没有执行权限**　使用 `tar -xzf` 解压到主目录。如果复制文件后丢失执行权限，运行 `chmod +x PrivateDuel.sh runtime/dotnet`。挂载为 noexec 的目录不能运行本包。
- **找不到曲库**　用 `--check` 查看自动识别的位置。路径不对时用 `--lazer-dir` 指定正式版的游戏数据目录。曲库使用 4K、6K、7K 原生 mania 谱面。
- **提示缺少共享库**　终端中运行 `./PrivateDuel.sh --check`。需要发行版的 glibc、libstdc++、zlib、ICU、OpenSSL 和 Python 标准库，以及可用的桌面显示、音频和显卡驱动。浏览器及文件夹打开功能使用桌面默认程序。Ubuntu 用户可以查阅 [Microsoft 的 Linux 依赖说明](https://learn.microsoft.com/dotnet/core/install/linux-ubuntu-install)。
- **首次下载失败**　可将 [ppy.osu.Game.Resources 2026.1219.0](https://www.nuget.org/packages/ppy.osu.Game.Resources/2026.1219.0) 的原始 NuGet 包放到 `packages/ppy.osu.game.resources.2026.1219.0.nupkg`，再运行启动器。
- **手动局域网匹配**　运行 `--host-lan` 后保持终端开启，按提示选择网卡。房主可另开一个终端启动客户端创建局域网房间。局域网使用明文连接和 TCP 43843。结束时回到服务终端按 Ctrl+C。
- **异常退出**　保留终端最后的错误提示，日志通常位于 `preview/profile/logs`。手动启动的局域网服务需要另行关闭。

更多模式、计分和补图说明见[玩家指南](LAN.md#如何游玩)。其中 Windows 的安装和启动命令以本页对应命令为准。
