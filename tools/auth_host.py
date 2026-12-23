"""Foreground-only Windows launcher for the independent OAuth exchange."""
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener
import webbrowser

from . import official_auth as oauth
from .public_host import KillOnClose

ROOT = Path(__file__).resolve().parents[1]
STOP = ROOT / ".local/oauth-stop"
LOCAL = "http://127.0.0.1:43845"


def tailscale():
    path = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tailscale/tailscale.exe"
    if path.is_file():
        return str(path)
    path = shutil.which("tailscale.exe")
    if not path:
        raise RuntimeError("请先安装 Tailscale 并登录。")
    return path


def ts_info(*args):
    result = subprocess.run([tailscale(), *args, "--json"], stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode != 0:
        raise RuntimeError("没有取得 Tailscale 状态，请确认已登录且网络可用。")
    return json.loads(result.stdout)


def domain(info):
    name = info.get("Self", {}).get("DNSName", "").rstrip(".").lower()
    if (info.get("BackendState") != "Running" or not info.get("Self", {}).get("Online")
            or not info.get("CurrentTailnet", {}).get("MagicDNSEnabled")
            or not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+ts\.net", name)):
        raise RuntimeError("请先连接 Tailscale 并启用 MagicDNS。")
    return "https://" + name


def status():
    origin = domain(ts_info("status"))
    if ts_info("serve", "status"):
        raise RuntimeError("此设备已有 Tailscale Serve 或 Funnel 配置，未改动现有服务。")
    return origin


def local_ready(child, client):
    opener = build_opener(ProxyHandler({}), oauth.DenyRedirect())
    for _ in range(30):
        time.sleep(0.15)
        if child.poll() is not None:
            break
        try:
            with opener.open(LOCAL + "/health", timeout=1) as response:
                data = json.loads(response.read(2048))
            if data == {"service": "private-duel", "version": 1, "client": client} and child.poll() is None:
                return
        except (OSError, ValueError):
            pass
    raise RuntimeError("授权服务未启动，请检查 Node.js 版本和本机 43845 端口。")


def check_https(origin, client, finished):
    """Check the URL that the player uses without attempting an actual login."""
    opener = oauth.service_opener(origin)
    expected = {"service": "private-duel", "version": 1, "client": client}
    for _ in range(24):
        if finished.wait(4):
            return
        try:
            with opener.open(origin + "/health", timeout=6) as response:
                if json.loads(response.read(2048)) == expected:
                    if not finished.is_set():
                        print("HTTPS 检查通过。玩家可以点击「官网授权」。", flush=True)
                    return
        except (OSError, ValueError):
            pass
    if not finished.is_set():
        print("本机服务正常，但暂未连通 HTTPS 地址。请检查 Tailscale 和 DNS。", flush=True)


def run(node, app, public=True):
    origin = status() if public else LOCAL
    if public and oauth.SERVICE_CONFIG.exists():
        saved = oauth.service_config()
        if saved != {"client": app["OSU_CLIENT_ID"], "origin": origin}:
            raise RuntimeError("设备域名或 OAuth 应用已变更。请先确认发布版本的授权地址。")
    job = KillOnClose()
    children = []
    messages = queue.Queue()
    finished = threading.Event()

    def launch(command, data=None):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("NODE_", "OSU_", "DUEL_"))}
        child = subprocess.Popen(command, cwd=ROOT / "auth", env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                                 stdin=subprocess.PIPE if data else subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        children.append(child)
        job.add(child)
        if data:
            child.stdin.write(json.dumps(data).encode())
            child.stdin.close()

        def collect():
            for line in child.stdout:
                if not data:
                    messages.put(line.decode("utf-8", "replace").strip())

        threading.Thread(target=collect, daemon=True).start()
        return child

    try:
        previous_stop = STOP.stat().st_mtime_ns if STOP.exists() else None
        service = launch([node, str(ROOT / "auth/standalone.mjs")], app)
        local_ready(service, app["OSU_CLIENT_ID"])
        print("授权服务已在本机就绪。关窗、按 Ctrl+C 或运行 Stop OAuth.cmd 可停止。", flush=True)
        if public:
            launch([tailscale(), "funnel", "--https=443", LOCAL])
            print("正在连接 Tailscale Funnel …", flush=True)
        opened = False
        ready = not public
        while True:
            if STOP.exists() and STOP.stat().st_mtime_ns != previous_stop:
                break
            try:
                line = messages.get(timeout=0.35)
            except queue.Empty:
                line = ""
            match = re.search(r"https://login\.tailscale\.com/\S+", line)
            if match and not opened and urlsplit(match.group()).hostname == "login.tailscale.com":
                opened = True
                print("请在 Tailscale 官网页面确认开启 Funnel，确认后回到此窗口。", flush=True)
                if not webbrowser.open(match.group()):
                    raise RuntimeError("未能打开 Tailscale 页面，请检查 Windows 默认浏览器。")
            if not ready and origin in line:
                ready = True
                print("正在检查  " + origin + "  ·  首次申请证书和 DNS 解析可能需要几分钟。", flush=True)
                threading.Thread(target=check_https, args=(origin, app["OSU_CLIENT_ID"], finished), daemon=True).start()
            if any(child.poll() is not None for child in children) and messages.empty():
                if opened and not ready:
                    raise RuntimeError("请在 Tailscale 官网完成启用，随后重新启动授权服务。")
                raise RuntimeError("授权进程已退出，请检查 Tailscale 状态及端口。")
    finally:
        finished.set()
        job.close()
        for child in reversed(children):
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
        print("本次授权服务已关闭。", flush=True)
