# Private Duel v0.1.0-beta.3

[Windows 安装包](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-Setup.exe) · [便携版](https://github.com/Auvelity/PrivateDuel/releases/download/v0.1.0-beta.3/PrivateDuel-win-x64.zip) · [玩家指南](https://github.com/Auvelity/PrivateDuel/blob/main/LAN.md)

这次主要修复了双人房里「谱面已经导入，游戏还在等下载」的问题。

- 在 Private Duel 里导入谱面后，只要难度和版本相符，房间就会自动把你标为已就绪。
- 等待页会显示正在检查的下载目录。导入上一份图集时下好的文件，也会接着检查。
- 文件已经在电脑上了？点 **已下载或已导入 / 重新检测**，游戏会重新检查本机曲库和下载目录。
- 互传失败时，可以看到更具体的原因，比如对方关闭了互传、房间服务版本太旧，或谱面缺少音乐。

**从官网下载时**，先在游戏里把 **下载目录** 选成浏览器保存文件的位置。**下完直接回游戏，不用双击 `.osz`。** 如果还在等，可以按[补图指南](https://github.com/Auvelity/PrivateDuel/blob/main/LAN.md#好友补图)检查双方的提示。

## 安装和升级

需要 Windows x64 和本机的 stable 或 lazer 曲库。安装版运行 `PrivateDuel-Setup.exe`，便携版完整解压后双击 `Private Duel.cmd`。安装包尚未签名，首次启动可能需要下载约 113 MiB 的游戏资源。

从旧版升级时，双方先退出游戏和旧的开服窗口。便携版请解压到新目录。重新打开后，看一下主菜单底部是否显示 **v0.1.0-beta.3**，再创建房间。
