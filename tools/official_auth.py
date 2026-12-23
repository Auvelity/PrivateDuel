"""User-driven OAuth. Windows uses DPAPI, Linux uses a launcher-scoped memory store."""
import ctypes
from ctypes import wintypes
from base64 import urlsafe_b64encode
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import os
from pathlib import Path
import queue
import re
import secrets
import socket
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
import webbrowser

DIR = Path(__file__).resolve().parents[1] / ".local"
CACHE = DIR / "official-grant.dpapi"
APP = DIR / "official-app.dpapi"
ORIGIN = "https://osu.ppy.sh"
ADDRESS = ("127.0.0.1", 43841)
REDIRECT = "http://127.0.0.1:43841/oauth/callback"
SERVICE_CONFIG = DIR.parent / "auth-service.json"


class LoginError(RuntimeError):
    """Locally authored messages only. Never propagate provider responses to the game."""


def service_config(path=None):
    try:
        path = path or SERVICE_CONFIG
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024:
            raise ValueError()
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or set(data) != {"origin", "client"}:
            raise ValueError()
        origin, client = data["origin"], data["client"]
        if (not isinstance(origin, str) or not re.fullmatch(
                r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", origin)
                or len(origin) > 261 or not isinstance(client, str)
                or not re.fullmatch(r"[1-9][0-9]{0,9}", client)):
            raise ValueError()
        return {"origin": origin, "client": client}
    except (ValueError, OSError, TypeError) as exc:
        raise LoginError("授权服务配置无效，请检查客户端版本。") from exc


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("buffer", ctypes.c_void_p)]


def protect(data, decrypt=False):
    # DPAPI CurrentUser only. App credentials and the expiring grant are stored separately.
    raw = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(raw))
    result = Blob()
    dll = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.buffer, result.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(result.buffer))


def session_request(action, grant=None):
    # Only the launcher and local helpers share this Unix socket. No token in argv or files.
    path = os.environ.get("PRIVATE_DUEL_SESSION")
    if not path:
        if action == "get":
            return None
        raise LoginError("授权会话未启动，请用 PrivateDuel.sh 启动客户端。")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as stream:
            stream.settimeout(3)
            stream.connect(path)
            stream.sendall(json.dumps([action, grant]).encode() + b"\n")
            with stream.makefile("rb") as reader:
                result = json.loads(reader.readline(65537))
            if action != "get" and result is not True:
                raise ValueError()
            return result
    except (OSError, ValueError) as exc:
        if action == "get":
            return None
        raise LoginError("本机授权会话已结束，请重新启动客户端。") from exc


def read_grant():
    if os.name == "posix":
        return session_request("get")
    return json.loads(protect(CACHE.read_bytes(), True)) if CACHE.is_file() else None


def access():
    grant = read_grant()
    return grant["token"] if grant and grant["until"] > time.time() + 60 else ""


def forget():
    if os.name == "posix":
        session_request("clear")
    else:
        CACHE.unlink(missing_ok=True)


def save_private(path, value):
    if os.name == "posix":
        if path != CACHE:
            raise LoginError("Linux 便携版不保存 OAuth 应用密钥。")
        session_request("put", value)
        return
    DIR.mkdir(exist_ok=True)
    tmp = path.with_name(path.name + ".pending")
    tmp.write_bytes(protect(json.dumps(value).encode()))
    tmp.replace(path)


def application():
    if os.name != "nt" or not APP.is_file() or os.environ.get("DUEL_GUEST") == "1":
        return None
    data = json.loads(protect(APP.read_bytes(), True))
    return data["id"], data["secret"]


def save_grant(data):
    token, ttl = data["access_token"], min(int(data["expires_in"]), 86400)
    if not isinstance(token, str) or not token or ttl <= 60 or not token.isascii() or not token.isprintable():
        raise LoginError("官网未返回有效授权。")
    save_private(CACHE, dict(token=token, until=time.time() + ttl))


class DenyRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def public_identity():
    """Read only the signed-in player's public display identity. No interactive login."""
    grant = read_grant()
    if not grant:
        return None
    until = int(grant["until"]) - 60
    if until <= time.time():
        return None
    request = Request(ORIGIN + "/api/v2/me/mania", headers={
        "Accept": "application/json", "x-api-version": "20251201",
        "Authorization": "Bearer " + grant["token"], "User-Agent": "PrivateDuel/0.1",
    })
    with build_opener(DenyRedirect()).open(request, timeout=5) as response:
        me = json.loads(response.read(1024 * 1024))
    uid, name = me.get("id"), me.get("username")
    if (type(uid) is int and 1 < uid < 2**31 and isinstance(name, str)
            and 0 < len(name.strip()) <= 20 and name.isprintable() and not me.get("is_deleted")
            and time.time() < until and access() == grant["token"]):
        return {"id": uid, "name": name.strip(), "until": until}
    return None


def callback_code(path, state):
    if len(path) > 16384 or not path.startswith("/oauth/callback?") or "#" in path:
        return None
    args = parse_qs(urlsplit(path).query, keep_blank_values=True)
    if args.get("state") != [state]:
        return None
    if "error" in args or len(args.get("code", [])) != 1:
        return ""
    return args["code"][0]


def browser_code(cid, state, notify, challenge=None):
    received = []

    class Callback(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass

        def do_GET(self):
            code = callback_code(self.path, state)
            if self.headers.get_all("Host") != [f"{ADDRESS[0]}:{ADDRESS[1]}"] or code is None:
                self.send_error(400)
                return
            received.append(code)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            self.end_headers()
            message = "已收到官网确认，请返回游戏查看授权结果" if code else "你已取消授权，可以返回游戏重试"
            page = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>Private Duel · osu!</title>'
                    '<style>body{background:#21112f;color:#fff;font:18px system-ui;text-align:center;margin:18vh auto}'
                    'h1{color:#ff77ad}small{color:#bdaaca}</style><h1>Private Duel</h1><p>' + message +
                    '</p><small>现在可以关闭此标签页。</small></html>')
            self.wfile.write(page.encode())

    try:
        listener = HTTPServer(ADDRESS, Callback)
    except OSError as exc:
        raise LoginError("本机 43841 端口不可用，请关闭其他授权窗口再试。") from exc
    with listener as server:
        server.timeout = 1
        options = dict(client_id=cid, redirect_uri=REDIRECT, response_type="code", scope="public", state=state)
        if challenge:
            options.update(code_challenge=challenge, code_challenge_method="S256")
        link = ORIGIN + "/oauth/authorize?" + urlencode(options)
        notify("请在浏览器中确认 osu! 的授权请求。")
        if not webbrowser.open(link):
            raise LoginError("浏览器未启动，请检查系统默认浏览器。")
        end = time.monotonic() + 240
        while not received and time.monotonic() < end:
            server.handle_request()
    if not received:
        raise LoginError("官网确认超时，请重新点击授权。")
    if not received[0]:
        raise LoginError("已取消官网授权。")
    return received[0]


def service_opener(origin):
    """MagicDNS returns a Tailscale interface address which a browser proxy cannot route."""
    host = urlsplit(origin).hostname
    if host and host.endswith(".ts.net"):
        try:
            addresses = [ipaddress.ip_address(row[4][0]) for row in
                         socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]
            nets = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))
            if addresses and all(any(ip in network for network in nets) for ip in addresses):
                return build_opener(ProxyHandler({}), DenyRedirect())
        except (OSError, ValueError):
            pass
    return build_opener(DenyRedirect())


def service_request(config, action, fields):
    req = Request(config["origin"] + "/v1/" + action, data=json.dumps(fields).encode(),
                  headers={"Content-Type": "application/json", "Accept": "application/json",
                           "Cache-Control": "no-store", "User-Agent": "PrivateDuel/1"})
    try:
        with service_opener(config["origin"]).open(req, timeout=25) as response:
            if response.status != 200 or response.headers.get_content_type() != "application/json":
                raise LoginError("授权服务响应异常，请稍后重试。")
            data = json.loads(response.read(32769))
            if not isinstance(data, dict):
                raise ValueError()
            return data
    except HTTPError as exc:
        exc.close()
        message = {400: "官网授权码无效或已过期，请重新授权。",
                   403: "本次授权校验失败，请重新授权。",
                   410: "本次授权已过期，请重新授权。",
                   429: "授权请求过多，请稍后再试。",
                   502: "授权服务暂时无法连接官网，请稍后再试。",
                   503: "授权服务正在维护，请稍后再试。"}
        raise LoginError(message.get(exc.code, "授权服务不可用，请稍后再试。")) from None
    except (OSError, ValueError) as exc:
        raise LoginError("授权服务未开启或网络不可达，请稍后再试。") from exc


def service_login(notify):
    config = service_config()
    verifier = secrets.token_urlsafe(48)
    challenge = urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode().rstrip("=")
    notify("正在连接 Private Duel 授权服务 …")
    session = service_request(config, "begin", {"challenge": challenge})
    ticket = session.get("ticket")
    if (session.get("client") != config["client"] or not isinstance(ticket, str)
            or not re.fullmatch("[a-f0-9]{64}", ticket)):
        raise LoginError("授权服务与客户端配置不匹配，请检查版本。")
    code = browser_code(config["client"], secrets.token_urlsafe(32), notify, challenge)
    notify("官网已确认，正在取得你的短期授权 …")
    data = service_request(config, "exchange", {"ticket": ticket, "verifier": verifier, "code": code})
    if set(data) != {"access_token", "expires_in"} or type(data["expires_in"]) is not int:
        raise LoginError("授权服务未能返回有效的短期授权。")
    save_grant(data)


def authorize(cid, secret, notify):
    code = browser_code(cid, secrets.token_urlsafe(32), notify)
    notify("正在通过官网兑换短期访问令牌…")
    post = urlencode(dict(client_id=cid, client_secret=secret, grant_type="authorization_code",
                          code=code, redirect_uri=REDIRECT)).encode()
    req = Request(ORIGIN + "/oauth/token", data=post,
                  headers={"Accept": "application/json", "User-Agent": "PrivateDuel/0.1"})
    with build_opener(DenyRedirect()).open(req, timeout=25) as response:
        data = json.load(response)
    save_grant(data)


def login(notify):
    if os.environ.get("DUEL_GUEST") != "1":
        app = application()
        if app is None:
            main(setup=True)
            if not application() or not access():
                raise RuntimeError("未完成房主配置")
        else:
            authorize(*app, notify)
        return
    # The invitation is supplied by stdin, never in an argument or URL.
    params = json.loads(sys.stdin.readline(512))
    url = params["address"].lower().strip().rstrip("/")
    invite = params["invite"].lower().strip()
    if not re.fullmatch(r"https://[a-z0-9][a-z0-9-]{0,61}[a-z0-9]\.trycloudflare\.com", url) or not re.fullmatch(r"[0-9a-f]{16}", invite):
        raise ValueError("请输入房主的临时公网地址和匹配码")
    def send(action, **fields):
        post = json.dumps(dict(invite=invite, **fields)).encode()
        req = Request(url + "/duel/v2/auth/" + action, data=post, headers={
            "Content-Type": "application/json", "Accept": "application/json", "Cache-Control": "no-store"})
        with build_opener(DenyRedirect()).open(req, timeout=35) as response:
            if response.status != 200:
                raise RuntimeError("授权服务不可用")
            return json.loads(response.read(32768))
    # The browser state and the independent one-time exchange ticket are deliberately separate.
    session = send("begin")
    cid = str(session["client"])
    ticket = session["ticket"]
    if not re.fullmatch(r"[1-9][0-9]{0,9}", cid) or not re.fullmatch(r"[a-f0-9]{64}", ticket):
        raise ValueError("授权服务响应无效")
    code = browser_code(cid, secrets.token_urlsafe(32), notify)
    notify("正在通过受邀服务换取个人授权 …")
    save_grant(send("exchange", ticket=ticket, code=code))


def main(setup=False):
    import tkinter as tk
    from tkinter import ttk
    ui = tk.Tk()
    ui.title("Private Duel  ·  osu! OAuth")
    ui.resizable(False, False)
    box = ttk.Frame(ui, padding=24)
    box.pack(fill="both")
    ttk.Label(box, text="配置房主的 osu! 应用" if setup else "连接 osu! 公开成绩", font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
    ttk.Label(box, text="申请 public 读取权限，官网同时允许读取本人公开资料。\n请使用专用应用，回调地址需完全一致。切勿输入游戏账号密码。", justify="left").pack(anchor="w", pady=(10, 6))
    address = ttk.Entry(box, width=56)
    address.insert(0, REDIRECT)
    address.configure(state="readonly")
    address.pack(fill="x")
    ttk.Label(box, text="Client ID").pack(anchor="w", pady=(14, 3))
    cid = ttk.Entry(box)
    if (DIR / "public-client-id.txt").is_file():
        cid.insert(0, (DIR / "public-client-id.txt").read_text(encoding="ascii").strip())
    cid.pack(fill="x")
    ttk.Label(box, text="Client Secret（仅保存在此 Windows 用户下）" if setup else "Client Secret（仅供本次换取授权使用）").pack(anchor="w", pady=(12, 3))
    key = ttk.Entry(box, show="●")
    key.pack(fill="x")
    msg = tk.StringVar(value="由 Windows 当前用户加密保存。创建公网房间或手动公网开服时可为受邀玩家换取短期授权。"
                      if setup else "短期令牌由 Windows 当前用户加密保管。不会保存应用密钥。")
    status = queue.Queue()

    def work(i, k):
        try:
            authorize(i, k, lambda text: status.put((text, False)))
            if setup:
                save_private(APP, dict(id=i, secret=k))
                (DIR / "public-client-id.txt").write_text(i, encoding="ascii")
            status.put(("已验证并加密保存。下次启动公网服务时生效，可以关闭此窗口。" if setup else "授权成功。可以关闭窗口，继续准备 mania 回放。", True))
        except HTTPError as e:
            status.put((f"官网返回 HTTP {e.code}，请核对应用配置和回调地址。", True))
        except RuntimeError as e:
            status.put((str(e), True))
        except Exception as e:
            status.put((f"未完成授权（{type(e).__name__}）。请检查网络和回调端口。", True))

    def run():
        i, k = cid.get().strip(), key.get().strip()
        if not i.isdecimal() or not k:
            msg.set("请填写数字 Client ID 与该应用的密钥。")
            return
        key.delete(0, "end")
        button.state(["disabled"])
        threading.Thread(target=work, args=(i, k), daemon=True).start()

    def refresh():
        while not status.empty():
            message, done = status.get()
            msg.set(message)
            if done:
                button.state(["!disabled"])
        ui.after(150, refresh)

    button = ttk.Button(box, text="在官网验证并加密保存" if setup else "在默认浏览器打开官网授权页", command=run)
    button.pack(fill="x", pady=(20, 10), ipady=6)
    ttk.Label(box, textvariable=msg, wraplength=460).pack(anchor="w")
    refresh()
    (key if cid.get() else cid).focus_set()
    ui.mainloop()


if __name__ == "__main__":
    main("--setup" in sys.argv)
