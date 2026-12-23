"""Portable .NET entry point for the Linux desktop. No daemon or installation required."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import socketserver
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


class Session(socketserver.StreamRequestHandler):
    """Expose one in-memory grant to this user's local workers for this launch only."""

    def handle(self):
        self.connection.settimeout(2)
        try:
            _, uid, _ = struct.unpack("3i", self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid != os.getuid():
                return
            action, data = json.loads(self.rfile.readline(65537))
            if action == "clear":
                self.server.grant = None
            elif action == "put":
                if (not isinstance(data, dict) or set(data) != {"token", "until"} or
                        not isinstance(data["token"], str) or not 0 < len(data["token"]) <= 32768 or
                        not data["token"].isascii() or not data["token"].isprintable() or
                        not time.time() < data["until"] <= time.time() + 86400):
                    return
                self.server.grant = data
            elif action != "get":
                return
            if self.server.grant and self.server.grant["until"] <= time.time() + 60:
                self.server.grant = None
            result = self.server.grant if action == "get" else True
            self.wfile.write(json.dumps(result).encode() + b"\n")
        except (ValueError, TypeError, OSError):
            return


def runtime_dir():
    # Keep .NET's local named pipe names short and identical across the launcher and manual LAN host.
    base = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp")
    if not base.is_absolute() or not base.is_dir() or len(os.fsencode(base)) > 40:
        base = Path("/tmp")
    folder = base / ("private-duel-" + str(os.getuid()))
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if info.st_uid != os.getuid() or not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077:
        raise RuntimeError("无法创建当前用户独立的临时目录。请检查 XDG_RUNTIME_DIR。")
    return folder


def environment(root):
    dotnet = root / "runtime" / "dotnet"
    if not dotnet.is_file() or not os.access(dotnet, os.X_OK):
        raise RuntimeError("运行时不可执行。请在可执行的 Linux 文件系统上用 tar -xzf 重新解压。")
    if not os.access(root / "game", os.W_OK) or not os.access(root, os.W_OK):
        raise RuntimeError("程序目录需要写入权限，请解压到自己的主目录。")
    env = {k: v for k, v in os.environ.items() if not k.startswith(
        ("DUEL_", "PRIVATE_DUEL_", "OSU_", "PYTHON", "DOTNET_", "ASPNETCORE_", "KESTREL__"))}
    env.update(DOTNET_ROOT=str(dotnet.parent), DOTNET_ROOT_X64=str(dotnet.parent),
               DOTNET_MULTILEVEL_LOOKUP="0", DOTNET_CLI_TELEMETRY_OPTOUT="1",
               DOTNET_NOLOGO="1", REALM_DISABLE_ANALYTICS="1",
               PRIVATE_DUEL_PYTHON=sys.executable, PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONUTF8="1", TMPDIR=str(runtime_dir()))
    xdg = shutil.which("xdg-user-dir")
    if xdg:
        try:
            result = subprocess.run([xdg, "DOWNLOAD"], timeout=3, capture_output=True, text=True, check=True)
            folder = Path(result.stdout.strip())
            if folder.is_absolute() and folder.is_dir() and folder != Path.home():
                env["PRIVATE_DUEL_DOWNLOADS"] = str(folder)
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return env


def add_shortcut(root):
    """Create a per-user menu entry only when explicitly requested."""
    base = Path(os.environ.get("XDG_DATA_HOME") or "")
    if not base.is_absolute():
        base = Path.home() / ".local/share"
    target = base / "applications" / "PrivateDuel.desktop"
    script = str(root / "PrivateDuel.sh")
    if not script.isprintable():
        raise RuntimeError("请将游戏放在路径中不含换行或控制字符的目录。")
    # Quote a single executable for the desktop entry parser, never pass it to a shell.
    command = "".join("\\" + c if c in ('\\', '"', '$', chr(96)) else c for c in script)
    command = command.replace("\\", "\\\\").replace("%", "%%")
    content = ("[Desktop Entry]\nType=Application\nName=Private Duel\n"
               "Comment=osu!mania 1v1\nCategories=Game;\nIcon=applications-games\n"
               f'Terminal=true\nExec="{command}"\n')
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not target.read_text("utf8").startswith("[Desktop Entry]\nType=Application\nName=Private Duel\n"):
        raise RuntimeError(f"已有同名菜单文件，请检查 {target}")
    with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
        entry = Path(scratch) / target.name
        entry.write_text(content, encoding="utf8")
        entry.replace(target)
    print(f"已添加到应用菜单。快捷方式保存在 {target}")


def run(args):
    if sys.platform != "linux" or platform.machine().lower() not in ("x86_64", "amd64"):
        raise RuntimeError("当前压缩包面向 Linux x86_64 桌面。")
    if sys.version_info < (3, 10):
        raise RuntimeError("需要 Python 3.10 或更高版本。")
    parser = argparse.ArgumentParser(prog="./PrivateDuel.sh", description="Private Duel · Linux x86_64")
    parser.add_argument("--lazer-dir", type=Path, help="指定含 client.realm、online.db 和 files 的 lazer 数据目录")
    parser.add_argument("--import-settings", action="store_true", help="从正式版导入设置后启动")
    parser.add_argument("--reindex", action="store_true", help="重新读取曲库")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--settings-only", action="store_true", help="仅导入正式版设置和皮肤")
    group.add_argument("--prepare-only", action="store_true", help="准备资源与曲库后退出")
    group.add_argument("--check", action="store_true", help="检查运行环境和曲库位置，不启动游戏")
    group.add_argument("--install-shortcut", action="store_true", help="将当前目录的启动器添加到应用菜单")
    group.add_argument("--host-lan", action="store_true", help="手动开启局域网房间服务，Ctrl+C 关闭")
    opts = parser.parse_args(args)
    if opts.install_shortcut:
        add_shortcut(ROOT)
        return 0
    env = environment(ROOT)
    dotnet = ROOT / "runtime/dotnet"
    if opts.host_lan:
        return subprocess.call([dotnet, ROOT / "room/LanDuel.dll"], cwd=ROOT, env=env)
    command = [dotnet, ROOT / "launcher/LanGuest.dll"]
    if opts.lazer_dir:
        command.extend(["--lazer-dir", opts.lazer_dir.expanduser().resolve()])
    for name in ("check", "settings_only", "reindex", "prepare_only", "import_settings"):
        if getattr(opts, name):
            command.append("--" + name.replace("_", "-"))
    if opts.check:
        # Check imports and the complete managed host before accessing player data.
        import ctypes
        import lzma
        import sqlite3
        import ssl
        print("Linux x86_64 · Python", platform.python_version(), flush=True)
        subprocess.run([dotnet, "--list-runtimes"], check=True, env=env)
        for target, library in (("catalog", "librealm-wrappers.so"), ("launcher", "libe_sqlite3.so"),
                                ("game", "libSDL3.so"), ("game", "libbass.so")):
            ctypes.CDLL(str(ROOT / target / "runtimes/linux-x64/native" / library))
        print("Realm / SQLite / SDL3 / BASS 加载成功", flush=True)
    # The .NET launcher stays alive until the game exits. Never persist a plaintext OAuth file.
    with tempfile.TemporaryDirectory(dir=env["TMPDIR"]) as scratch:
        address = str(Path(scratch) / "auth")
        with socketserver.UnixStreamServer(address, Session) as server:
            server.grant = None
            env["PRIVATE_DUEL_SESSION"] = address
            thread = threading.Thread(target=server.serve_forever, args=(0.15,), daemon=True)
            thread.start()
            try:
                return subprocess.call(command, cwd=ROOT, env=env)
            finally:
                server.shutdown()
                thread.join()
                server.grant = None


if __name__ == "__main__":
    try:
        raise SystemExit(run(sys.argv[1:]))
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (ImportError, OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print("Private Duel 启动失败。", error, file=sys.stderr)
        raise SystemExit(1)
