"""Operator tools. Only public, validated configuration goes into Windows releases."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import hashlib
import shutil
import subprocess
import tempfile
import time
from urllib.request import Request
import zipfile

from . import official_auth as oauth
from .pack_setup import build
from . import auth_host

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".local"


def node_path():
    node = shutil.which("node.exe") or shutil.which("node")
    if not node and os.name == "nt":
        # Windows may provide Node only via the user's Codex runtime.
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
            "Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*' | Sort-Object Version -Descending | "
            "ForEach-Object { Join-Path $_.InstallLocation 'dependencies/node/bin/node.exe' }"],
            capture_output=True, text=True)
        node = next((p for p in result.stdout.splitlines() if Path(p).is_file()), None)
    if not node:
        raise RuntimeError("请先安装 Node.js 24 LTS。")
    version = subprocess.check_output([node, "-p", "process.versions.node"], text=True)
    if int(version.split(".")[0]) < 24:
        raise RuntimeError("授权服务需要 Node.js 24 或更新版本。")
    return node


def credentials():
    app = oauth.application()
    if not app or not re.fullmatch(r"[1-9][0-9]{0,9}", str(app[0])) or not app[1]:
        raise RuntimeError("请先用当前 Windows 用户运行 Configure OAuth.cmd 配置应用。")
    return {"OSU_CLIENT_ID": str(app[0]), "OSU_CLIENT_SECRET": app[1]}


def wait_ready(config):
    opener = oauth.service_opener(config["origin"])
    for attempt in range(10):
        if attempt:
            time.sleep(3)
        try:
            request = Request(config["origin"] + "/health", headers={"Accept": "application/json"})
            with opener.open(request, timeout=5) as response:
                data = json.loads(response.read(2048))
            if data != {"service": "private-duel", "version": 1, "client": config["client"]}:
                continue
            # A real begin verifies the backing store without requesting a user's grant.
            request = Request(config["origin"] + "/v1/begin",
                data=json.dumps({"challenge": secrets.token_urlsafe(32)}).encode(),
                headers={"Content-Type": "application/json", "Accept": "application/json"})
            with opener.open(request, timeout=5) as response:
                data = json.loads(response.read(2048))
            if (data.get("client") == config["client"] and
                    re.fullmatch("[0-9a-f]{64}", data.get("ticket", ""))):
                return
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    raise RuntimeError("授权服务暂未通过连通性检查，未切换客户端。请检查域名和网络后重试。")


def patch_release(archive, output, config):
    manifest = "PrivateDuel/auth-service.json"
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED, compresslevel=3) as dst:
        for expected in ["duel_worker.py", "tools/official_auth.py"]:
            if src.read("PrivateDuel/" + expected) != (ROOT / expected).read_bytes():
                raise RuntimeError("客户端版本过旧或帮助程序有变更，请使用新版源码重新打包。")
        if "service-login".encode("utf-16-le") not in src.read("PrivateDuel/game/osu.Game.dll"):
            raise RuntimeError("客户端尚未接入一键授权，请使用新版本重新打包。")
        for item in src.infolist():
            if item.filename != manifest:
                dst.writestr(item, src.read(item))
        dst.writestr(manifest, json.dumps(config, sort_keys=True))


def update_checksums():
    checksums = []
    for name in ["PrivateDuel-Setup.exe", "PrivateDuel-win-x64.zip", "PrivateDuel-source.zip"]:
        path = PRIVATE / name
        if not path.is_file():
            continue
        digest = hashlib.sha256()
        with path.open("rb") as file:
            while chunk := file.read(1024 * 1024):
                digest.update(chunk)
        checksums.append(digest.hexdigest() + "  " + name)
    (PRIVATE / "SHA256SUMS.txt").write_text("\n".join(checksums) + "\n", encoding="ascii")


def connect(origin, client):
    PRIVATE.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=PRIVATE, prefix="oauth-release-") as temp:
        pending = Path(temp) / "auth-service.json"
        pending.write_text(json.dumps({"client": client, "origin": origin}), encoding="utf-8")
        config = oauth.service_config(pending)
        print("正在检查授权服务与一次性票据 …")
        wait_ready(config)
        archive = PRIVATE / "PrivateDuel-win-x64.zip"
        installer = PRIVATE / "PrivateDuel-Setup.exe"
        if archive.is_file():
            updated = Path(temp) / archive.name
            setup = Path(temp) / installer.name
            patch_release(archive, updated, config)
            build(updated, setup)
            setup.replace(installer)
            updated.replace(archive)
            update_checksums()
            print("已更新 .local 中的 PrivateDuel-Setup.exe 和 PrivateDuel-win-x64.zip。")
        else:
            print("下一次构建 Windows 包时将自动加入服务地址。")
        pending.replace(oauth.SERVICE_CONFIG)
        print("官网授权入口已就绪，服务地址为 " + config["origin"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["host", "stop", "local", "connect"])
    parser.add_argument("--origin", help="Optional custom HTTPS origin served by your own reverse proxy")
    args = parser.parse_args()
    if args.action == "stop":
        PRIVATE.mkdir(exist_ok=True)
        auth_host.STOP.touch()
        print("已发送关闭指令。")
    elif args.action == "connect":
        origin = args.origin.rstrip("/") if args.origin else auth_host.domain(auth_host.ts_info("status"))
        connect(origin, credentials()["OSU_CLIENT_ID"])
    else:
        auth_host.run(node_path(), credentials(), public=args.action == "host")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已停止。")
    except RuntimeError as exc:
        print(str(exc))
        raise SystemExit(1)
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        print("未完成操作，请检查网络、授权配置和文件占用。错误类型为 " + type(exc).__name__)
        raise SystemExit(1)
