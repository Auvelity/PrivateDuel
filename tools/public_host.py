"""Cloudflare Quick Tunnel for a manual window or a single client-owned room."""
import ctypes
from ctypes import wintypes
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener, getproxies, proxy_bypass

VERSION = "2026.12.2"
DIGEST = "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264"
BINARY = "cloudflared-windows-amd64.exe"
if sys.platform == "linux":
    BINARY = "cloudflared-linux-amd64"
    DIGEST = "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2"


def provisioning_channel(events, done):
    """Use the configured HTTPS route for the single anonymous Quick Tunnel request.

    cloudflared's provisioning client uses a custom HTTP transport with no system proxy.
    Its quick-service flag accepts a base URL. Never forward arbitrary paths, bodies or credentials.
    """
    from .official_auth import DenyRedirect
    if not getproxies().get("https") or proxy_bypass("api.trycloudflare.com"):
        return []
    route = "/" + secrets.token_urlsafe(24)

    class Provision(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if (self.path != route + "/tunnel" or self.headers.get("Host") != authority
                    or "Origin" in self.headers or "Transfer-Encoding" in self.headers
                    or self.headers.get("Content-Length", "0") != "0" or done.is_set()):
                self.send_error(403)
                return
            done.set()
            request = Request("https://api.trycloudflare.com/tunnel", data=b"", method="POST",
                              headers={"Content-Type": "application/json", "User-Agent": "cloudflared/" + VERSION})
            try:
                with build_opener(DenyRedirect()).open(request, timeout=13) as response:
                    status = response.status
                    data = response.read(1048577)
                    if len(data) > 1048576 or not data.lstrip().startswith(b"{"):
                        status, data = 502, b"{}"
                        events.put(("reason", "response"))
            except HTTPError as ex:
                status, data = ex.code, b"{}"
                ex.close()
                events.put(("reason", f"http-{status}"))
            except OSError as ex:
                status, data = 502, b"{}"
                events.put(("reason", "tls" if "CERTIFICATE" in str(ex) else "system-route"))
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    class OneShot(HTTPServer):
        def get_request(self):
            conn, address = super().get_request()
            conn.settimeout(3)
            return conn, address

        def handle_error(self, *args):
            events.put(("reason", "system-route"))

    server = OneShot(("127.0.0.1", 0), Provision)
    authority = f"127.0.0.1:{server.server_port}"
    server.timeout = 0.25

    def listen():
        with server:
            until = time.monotonic() + 25
            while not done.is_set() and time.monotonic() < until:
                server.handle_request()
    threading.Thread(target=listen, daemon=True).start()
    return ["--quick-service", f"http://{authority}{route}"]


def tunnel_error(line):
    # Whitelist diagnostic categories only. Tunnel output contains private IDs and temporary URLs.
    lower = line.lower()
    match = re.search(r"quick tunnel provisioning failed with status ([345]\d\d)\b", lower)
    if match:
        return "http-" + match.group(1)
    if "no such host" in lower or "failed to resolve" in lower or "srv record" in lower or "server misbehaving" in lower:
        return "dns"
    if "x509:" in lower or "certificate verify" in lower:
        return "tls"
    if "flag provided but not defined" in lower or "incorrect usage" in lower:
        return "arguments"
    if "failed to request quick tunnel" in lower:
        return "api"
    if "failed to unmarshal quick tunnel" in lower:
        return "response"
    if "7844" in lower and any(word in lower for word in ("timeout", "refused", "unreachable", "failed")):
        return "edge"
    return None


class KillOnClose:
    """Tie the host and the tunnel to the launcher, including when the window is closed."""
    def __init__(self):
        k = self.k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on Windows x64. BasicLimitInformation.LimitFlags
        # follows the first two LARGE_INTEGER time limits.
        class Basic(ctypes.Structure):
            _fields_ = [("processTime",ctypes.c_int64),("jobTime",ctypes.c_int64),("flags",wintypes.DWORD),
                        ("minWS",ctypes.c_size_t),("maxWS",ctypes.c_size_t),("active",wintypes.DWORD),
                        ("affinity",ctypes.c_size_t),("priority",wintypes.DWORD),("schedule",wintypes.DWORD)]
        class Extended(ctypes.Structure):
            _fields_ = [("basic", Basic),("io",ctypes.c_uint64*6),("limits",ctypes.c_size_t*4)]
        info = Extended()
        info.basic.flags = 0x2000
        if not k.SetInformationJobObject(self.handle,9,ctypes.byref(info),ctypes.sizeof(info)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def add(self, child):
        if not self.k.AssignProcessToJobObject(self.handle, wintypes.HANDLE(int(child._handle))):
            error = ctypes.WinError(ctypes.get_last_error())
            child.terminate()
            raise error

    def close(self):
        self.k.CloseHandle(self.handle)


def cloudflared(home, stop=None):
    path = home / BINARY
    if not path.is_file():
        from urllib.request import urlopen
        url = f"https://github.com/cloudflare/cloudflared/releases/download/{VERSION}/{BINARY}"
        print("ROOM download" if stop else "正在从官方发布页下载 cloudflared …",flush=True)
        with tempfile.TemporaryDirectory(dir=home) as stage:
            pending = Path(stage)/"download.part"
            with urlopen(url, timeout=30) as src, pending.open("wb") as dst:
                while chunk := src.read(128 * 1024):
                    if stop and stop.is_set():
                        return None
                    dst.write(chunk)
                    if dst.tell() > 100 * 1024 * 1024:
                        raise RuntimeError("cloudflared 下载大小异常。")
            if hashlib.sha256(pending.read_bytes()).hexdigest() != DIGEST:
                raise RuntimeError("cloudflared 下载校验未通过，未启动。")
            pending.replace(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST:
        raise RuntimeError("cloudflared 与指定发行版不匹配，未启动。")
    if sys.platform == "linux":
        path.chmod(0o700)
    if any((Path.home()/".cloudflared"/name).exists() for name in ("config.yml","config.yaml")):
        raise RuntimeError("检测到已有 cloudflared 配置，未改动它。请使用局域网入口或独立系统用户。")
    return path


def client_host(root):
    """A private stdin pipe ties this launcher to its creating connection, even if the game exits."""
    stop = threading.Event()
    def monitor():
        try:
            # Only EOF signals shutdown. An encoding preamble must not end the room.
            while os.read(sys.stdin.fileno(), 4096):
                pass
        except OSError:
            pass
        finally:
            stop.set()
    threading.Thread(target=monitor, daemon=True).start()
    if os.environ.get("DUEL_GUEST") == "1":
        home = root / "room"
        server = home / "LanDuel.dll"
        dotnet, env = root / "runtime" / ("dotnet.exe" if os.name == "nt" else "dotnet"), os.environ.copy()
    else:
        from duel import BASE, DOTNET, ENV, invite_server
        home, server, dotnet, env = BASE, invite_server(), DOTNET, ENV
    if not stop.is_set():
        host(home, server, dotnet, env, stop)


def host(home, server, dotnet, env, stop=None):
    from .official_auth import application
    if os.name != "nt" and sys.platform != "linux":
        raise RuntimeError("此临时开服入口支持 Windows 和 Linux。")
    try:
        binary = cloudflared(home, stop)
    except (RuntimeError, OSError):
        if stop:
            print("ROOM dependency", flush=True)
        raise
    if stop and stop.is_set():
        return
    app = application()
    code = secrets.token_hex(8)
    events = queue.Queue()
    provision_done = threading.Event()
    diagnostic = (home.parent if os.environ.get("DUEL_GUEST") == "1" else home) / "preview" / "room-status.log"
    reason = None
    def record(stage):
        try:
            diagnostic.parent.mkdir(parents=True, exist_ok=True)
            with diagnostic.open("a", encoding="utf8") as log:
                log.write(time.strftime("%Y-%m-%d %H:%M:%S ") + stage + "\n")
        except OSError:
            pass
    def fail_tunnel():
        detail = reason or ("edge" if url else "api")
        record("failed " + detail)
        if stop:
            print("ROOM error " + detail, flush=True)
        raise RuntimeError(f"临时公网连接失败（{detail}）。详情见 preview/room-status.log。")
    job = KillOnClose() if os.name == "nt" else None
    processes = []
    safe = {k:v for k,v in env.items() if not k.upper().startswith(("DUEL_", "PRIVATE_DUEL_", "TUNNEL_", "CLOUDFLARE_", "CF_", "ASPNETCORE_", "KESTREL__", "OSU_", "OAUTH_"))}
    def start(label, args, cwd, variables, config=None):
        child = subprocess.Popen(args, cwd=cwd, env=variables, stdin=subprocess.PIPE if label == "service" else subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf8", errors="replace",
                                 creationflags=subprocess.CREATE_NO_WINDOW if job else 0)
        processes.append(child)
        if job:
            job.add(child)
        if config:
            child.stdin.write(json.dumps(config) + "\n")
            child.stdin.flush()
        def output():
            for line in child.stdout:
                events.put((label, line.strip()))
            events.put((label, None))
        threading.Thread(target=output,daemon=True).start()

    try:
        record("start")
        print("ROOM starting" if stop else "正在启动本机匹配服务，公网仅转发匹配端口 …", flush=True)
        start("service", [dotnet, server], server.parent, dict(safe, DUEL_LOOPBACK="1", DUEL_PUBLIC_CODE=code,
              DUEL_APP_CONFIG="1" if app else "0"), dict(client=app[0], secret=app[1]) if app else None)
        url = None
        connected = False
        shared = False
        started = False
        limit = time.monotonic()+95
        while True:
            if stop and stop.is_set():
                break
            if not shared and time.monotonic()>limit:
                if not started:
                    record("failed service-timeout")
                    raise RuntimeError("本机服务启动超时。")
                fail_tunnel()
            try:
                source,line = events.get(timeout=0.1 if stop else 0.5)
            except queue.Empty:
                continue
            if line is None:
                if not started:
                    record("failed service-start")
                    if stop:
                        print("ROOM busy", flush=True)
                    raise RuntimeError("本机匹配服务未启动。请关闭其他新版开服窗口并检查 TCP 43843。")
                if source == "service":
                    reason = "service"
                fail_tunnel()
            if source == "reason":
                reason = line
                continue
            if source=="service":
                if line=="DUEL_LOOPBACK_READY" and not started:
                    started = True
                    print("ROOM tunnel" if stop else "正在申请临时公网地址 …", flush=True)
                    system_route = stop is not None and os.environ.get("DUEL_ROOM_SYSTEM_ROUTE") == "1"
                    options = provisioning_channel(events, provision_done) if system_route else []
                    record("request via " + ("system-proxy" if options else "direct"))
                    start("tunnel", [binary, "tunnel", "--no-autoupdate", "--protocol", "http2", *options,
                                     "--url", "http://127.0.0.1:43843"], home, safe)
                elif not stop and line.startswith(("已配对","第 ","排队人数")):
                    print(line,flush=True)
                continue
            if not reason:
                reason = tunnel_error(line)
            match = re.search(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com\b",line)
            if match and not url:
                url = match.group()
                reason = None
                record("allocated")
                if stop:
                    print("ROOM edge", flush=True)
            if "registered tunnel connection" in line.lower(): connected=True
            if url and connected and not shared:
                processes[0].stdin.write(url + "\n")
                processes[0].stdin.close()
                shared=True
                reason = None
                record("connected")
                if stop:
                    print("ROOM ready", flush=True)
                    continue
                print("\nPrivate Duel    ·    公网服务已就绪\n打开真人匹配 → 创建房间 → 复制房间码，只发给受邀的朋友。",flush=True)
                print("客人选相同键数和 Mod 组，粘贴房间码，点「加入房间」。",flush=True)
                print(f"\n旧版手动匹配    房主地址留空\n客人地址    {url}\n匹配码      {code}\n",flush=True)
                print("已启用受邀玩家的 osu! 授权。每人使用自己的令牌，下载受官网限额约束。" if app else
                      "未配置官网授权，真人匹配仍可用。如需为客人授权，请运行 Configure OAuth.cmd 后重新开服。", flush=True)
                print("保持此窗口打开。按 Ctrl+C 或关闭窗口停止服务，重开会更换地址与匹配码。",flush=True)
    except KeyboardInterrupt:
        print("\n正在关闭临时房间 …")
    finally:
        provision_done.set()
        if job:
            job.close()
        else:
            for child in reversed(processes):
                if child.poll() is None:
                    child.terminate()
        for child in reversed(processes):
            try: child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
