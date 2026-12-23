"""Private Duel UI helper shared by the host and portable clients."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from urllib.error import HTTPError

from tools.ghost_library import status, sync
from tools import official_auth

ROOT = Path(__file__).resolve().parent


def guest_replay(path):
    game = ROOT / "game"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DUEL_", "OSU_"))}
    env["DOTNET_PROCESSOR_COUNT"] = "2"
    runtime = ROOT / "runtime" / ("dotnet.exe" if os.name == "nt" else "dotnet")
    subprocess.run([runtime, game / "ReplayIndex.dll", ROOT / "preview", path],
                   check=True, cwd=game, env=env)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["ghost-sync", "auto-ghost", "board", "classify", "avatar", "profile", "login", "service-login", "forget", "host-room"])
    parser.add_argument("--player", type=int)
    parser.add_argument("--mod", choices=["NM", "MR", "HD", "DT", "HT"], default="NM")
    parser.add_argument("--keys", type=int, choices=range(1,11), default=4)
    parser.add_argument("--pool", type=int, choices=(1,4,5), default=1)
    parser.add_argument("--maps")
    parser.add_argument("--rank", type=int)
    parser.add_argument("--same", action="store_true")
    parser.add_argument("--details", action="store_true")
    parser.add_argument("--mixed", action="store_true")
    args = parser.parse_args()
    if args.action == "host-room":
        from tools.public_host import client_host
        try:
            client_host(ROOT)
        except Exception:
            print("ROOM failed", flush=True)
        return
    if os.environ.get("DUEL_GUEST") == "1":
        folder = ROOT / "preview"
        index_replays = guest_replay
    else:
        from duel import BASE, index_replays
        folder = BASE / "preview"
    if args.action == "profile":
        try:
            profile = official_auth.public_identity()
        except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
            profile = None
        print(json.dumps(profile, ensure_ascii=True), flush=True)
        return
    if args.action == "avatar":
        from tools.preview_avatars import cache_avatars
        cache_avatars(folder, [args.player])
        return
    try:
        if args.action in ("login", "service-login"):
            if args.action == "service-login":
                official_auth.service_login(status)
            else:
                official_auth.login(status)
            status("授权成功，回放下载受官网限额约束")
        elif args.action == "forget":
            official_auth.forget()
            status("已删除本机的短期授权")
        elif args.action == "board":
            from tools.target_board import boards
            boards(folder, args)
        elif args.action == "classify":
            from tools.graveyard import classify
            from tools.ghost_library import exclusive
            with exclusive(folder):
                classify(folder, args.keys)
        else:
            sync(folder, args, index_replays)
    except official_auth.LoginError as e:
        status(str(e))
    except HTTPError as e:
        status({403: "房间码已失效、匹配码错误或授权超时", 404: "房主未启用授权，请联系房主",
                429: "请求受限，请稍后再试"}.get(e.code, "授权失败，请检查房主服务和官网授权"))
    except RuntimeError as e:
        if str(e) == "busy":
            status("正在维护回放，请稍后再补全分类")
        elif "HTTP 429" in str(e):
            status("官网限流，请稍后再试")
        elif str(e) == "guest-login" or "HTTP 401" in str(e):
            status("请先点「授权」连接你的 osu! 账号")
        else:
            status("未能完成请求，请检查官网授权和网络")
    except (KeyError, OSError, ValueError, TypeError, subprocess.CalledProcessError):
        status("请检查授权、网络和本地谱面索引")
    finally:
        try:
            print("AUTH", int(bool(official_auth.access())), flush=True)
        except (OSError, ValueError):
            print("AUTH 0", flush=True)


if __name__ == "__main__":
    main()
