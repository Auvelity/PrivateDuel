# Private Duel 独立授权服务

这份文档介绍如何为自己发布的 Windows 客户端配置授权服务。使用发布版的玩家只需在游戏里点 **官网授权**，具体步骤见[玩家指南](../LAN.md#官网授权)。

授权服务由维护者手动开启。关服或电脑休眠期间，玩家暂时无法发起新授权。已授权的客户端仍可使用有效期内的短期令牌。

## 日常开关

1. 用保存过 OAuth 应用配置的 Windows 用户登录，确认 Tailscale 在线。
2. 双击项目根目录的 **Host OAuth.cmd**。只会启动授权服务和前台 Funnel，不会打开游戏、创建房间或修改开机启动项。
3. 保持这个窗口打开。首次签发证书和 DNS 解析可能需要几分钟。若提示开启 Funnel，请检查 Tailscale 官方页面中的设备名和权限范围。域名公开后不应频繁改名。
4. 双击 **Stop OAuth.cmd**、在服务窗口按 **Ctrl+C** 或直接关窗。前台隧道和授权进程会一起退出。`tailscale funnel status` 可核对状态。停止本次服务会保留 Tailscale 账户中已启用的 HTTPS 和 Funnel 权限。

## 首次自建与分发

- 需要 Windows x64、Python 3.10+、Node.js 24 LTS 和已登录的 Tailscale。服务使用 Node 内置模块，无需安装 npm 依赖。请先阅读 [Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel) 的网络权限说明。该功能需要 MagicDNS、HTTPS 和相应的 Funnel 权限。设备的完整 DNS 名称会公开。
- 在 [osu! 账户设置](https://osu.ppy.sh/home/account/edit) 创建自己的 OAuth 应用，回调地址请逐字填写 `http://127.0.0.1:43841/oauth/callback`。回调发生在玩家电脑上，公开域名用于兑换授权码。已按此配置的应用可直接复用。
- 首次运行 **Configure OAuth.cmd** 保存应用。应用密钥只由当前 Windows 用户以 DPAPI 加密保存，启动时通过匿名管道传给本机进程。不要把 `.local`、日志、应用密钥、授权回调地址栏截图或个人游戏资料发到仓库。
- 启动 **Host OAuth.cmd** 后，在项目根目录执行 `python -m tools.auth_service connect`。工具会核对服务和公开的应用 ID，并试取一张空票据。检查通过后生成 `auth-service.json`。
- 如果已有当前版本的 `.local/PrivateDuel-win-x64.zip`，上述命令会更新压缩包、`PrivateDuel-Setup.exe` 和校验值。首次发布请按[打包步骤](../BUILD.md#打包)生成安装包。域名与应用 ID 会随客户端公开。源码包不包含 `auth-service.json` 或应用密钥。
- 更换设备域名或 OAuth 应用后，需要重新绑定并分发新版。不要把临时隧道地址写进公开客户端。自有域名可用 `python -m tools.auth_service local` 仅监听本机，并通过自己的 HTTPS 反向代理接入 `127.0.0.1:43845`。用 `python -m tools.auth_service connect --origin https://auth.example.org` 绑定对应的实际域名。

## 授权与隐私

客户端按照 [osu! 授权码流程](https://osu.ppy.sh/docs/index.html#authorization-code-grant) 请求 `public`，官网还会附带身份读取权限。每次启动都会生成本机随机 state 和 [S256 校验参数](https://datatracker.ietf.org/doc/html/rfc7636)。浏览器只前往官网，回调监听只绑定 `127.0.0.1`，等待 4 分钟。客户端仅向发行版绑定的 HTTPS 地址发送短期票据、授权码和校验参数。

服务仅提供 `GET /health`、`POST /v1/begin` 和 `POST /v1/exchange`。5 分钟有效的票据绑定本次校验参数，只能使用一次。服务将请求发往固定的官网令牌地址，拒绝重定向，校验授权范围，丢弃刷新令牌。运行时仅在内存中保留短期票据摘要、校验值及限流计数。授权码、应用密钥和用户令牌会在处理期间经过本机内存。服务程序不记录请求正文。使用自有反向代理时也请关闭正文记录。

## 离线检查

在项目根目录运行以下命令。授权测试使用模拟数据，无需登录玩家账号。

```powershell
node --test auth/service.test.mjs
python -m unittest discover -s tests
```
