"""Build, verify and launch a private native lazer duel installation."""
import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
import zipfile


ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / ".local"
PIN = {
    "osu-server-spectator": ("69129ddb2fc035730e394430f2c4e1e6f13c5be6", "server.patch"),
    "osu": ("2684b57ed98aa6b1439caf72923d07753188566e", "client.patch"),
    "osu-web": ("6775bf17636a5268f0658c67d5908105563d3953", None),
}


def work():
    default = ROOT / ".work"
    location = LOCAL / "work.txt"
    if location.exists():
        default = Path(location.read_text(encoding="utf-8-sig").strip())
    return Path(os.getenv("DUEL_HOME", default)).resolve()


BASE = work()
SERVER = BASE / "osu-server-spectator"
CLIENT = BASE / "osu"
WEB = BASE / "osu-web"
SERVER_BIN = SERVER / "osu.Server.Spectator/bin/Release/net10.0/osu.Server.Spectator.dll"
CLIENT_BIN = CLIENT / "osu.Desktop/bin/Debug/net10.0/osu!.dll"
PROBE = ROOT / "tools/Probe/bin/Release/net10.0/Probe.dll"
ENV = os.environ.copy()
# Only the optional read-only ghost importer ever receives the upstream token.
ENV.pop("OSU_PUBLIC_TOKEN", None)
ENV.pop("DUEL_PREVIEW", None)
ENV.update(DOTNET_CLI_TELEMETRY_OPTOUT="1", REALM_DISABLE_ANALYTICS="1", DOTNET_NOLOGO="1")
if (BASE / "sdk" / ("dotnet.exe" if os.name == "nt" else "dotnet")).is_file():
    ENV["DOTNET_ROOT"] = str(BASE / "sdk")
    ENV["PATH"] = str(BASE / "sdk") + os.pathsep + ENV["PATH"]
    ENV["NUGET_PACKAGES"] = str(BASE / "nuget")
    ENV["DOTNET_CLI_HOME"] = str(BASE / "cli-home")
    (BASE / "tmp").mkdir(exist_ok=True)
    ENV["TEMP"] = ENV["TMP"] = str(BASE / "tmp")
DOTNET = shutil.which("dotnet", path=ENV["PATH"]) or "dotnet"


def run(*args, cwd=ROOT, env=ENV):
    subprocess.run(list(map(str, args)), cwd=cwd, env=env, check=True)


def patched(folder, patch):
    result = subprocess.run(["git", "apply", "--check", "--reverse", str(patch)],
                            cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return result.returncode == 0


def prepare():
    """Use a temporary directory so a failed download never replaces an existing checkout."""
    BASE.mkdir(parents=True, exist_ok=True)
    for name, (revision, patch_name) in PIN.items():
        destination = BASE / name
        patch = ROOT / "patches" / patch_name if patch_name else None
        if destination.exists():
            if patch and not patched(destination, patch):
                raise ValueError(f"Existing tree at {destination} differs. Choose a fresh DUEL_HOME.")
            print("Keeping", destination)
            continue
        with tempfile.TemporaryDirectory(dir=BASE) as tmp:
            archive = Path(tmp) / "source.zip"
            print("Fetching", name, revision, flush=True)
            run("curl.exe" if os.name == "nt" else "curl", "-fLsS", "--retry", "2", "--connect-timeout", "20",
                f"https://codeload.github.com/ppy/{name}/zip/{revision}", "-o", archive)
            with zipfile.ZipFile(archive) as z:
                if z.comment != revision.encode("ascii"):
                    raise ValueError("Unexpected GitHub archive revision")
                z.extractall(tmp)
                if os.name != "nt":
                    for item in z.infolist():
                        if not item.is_dir() and item.external_attr >> 16 & 0o111:
                            (Path(tmp) / item.filename).chmod(0o755)
            checkout = Path(tmp) / f"{name}-{revision}"
            if patch:
                # Avoid accidentally invoking git apply in the parent workspace.
                run("git", "init", "--quiet", cwd=checkout)
                run("git", "apply", "--check", patch, cwd=checkout)
                run("git", "apply", patch, cwd=checkout)
                if not patched(checkout, patch):
                    raise ValueError(f"Failed to verify {patch}")
            checkout.rename(destination)


def build():
    for folder, target, config in [(SERVER, "osu.Server.Spectator.Tests", "Release"),
                                   (CLIENT, "osu.Desktop", "Debug"),
                                   (ROOT, "tools/Probe", "Release"), (ROOT, "tools/Catalog", "Release"),
                                   (ROOT, "tools/LanDuel", "Release"), (ROOT, "tools/LanGuest", "Release"),
                                   (ROOT, "tools/ReplayIndex", "Debug")]:
        extra = [f"-p:SpectatorRoot={SERVER}"] if target == "tools/Probe" else []
        if target == "tools/ReplayIndex":
            extra = [f"-p:DuelClient={CLIENT}"]
        if target == "tools/LanDuel":
            extra = ["--output", ROOT / "tools/LanDuel/bin/invite-v2"]
        run(DOTNET, "build", target, "-c", config, *extra, cwd=folder)


def test():
    run(sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v")
    run(DOTNET, "test", "osu.Server.Spectator.Tests", "-c", "Release", "--no-build",
        "--filter", "FullyQualifiedName~RankedPlay|FullyQualifiedName~Matchmaking", cwd=SERVER)


def settings(role):
    keys = json.loads((ROOT / f"{role}.example.json").read_text(encoding="utf8"))
    path = LOCAL / f"{role}.json"
    overrides = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    if not isinstance(overrides, dict) or set(overrides) - set(keys):
        raise ValueError(f"Unknown field in {path}. See {role}.example.json.")
    return {k: str(ENV.get(k, overrides.get(k, default))) for k, default in keys.items()}


def new_private_file(path, content):
    with path.open("x", encoding="utf-8", newline="\n") as output:
        if os.name != "nt":
            path.chmod(0o600)
        output.write(content)


def init():
    """Create a separate development setup without changing an existing .env or starting services."""
    LOCAL.mkdir(exist_ok=True)
    env_path = WEB / ".env"
    server_path = LOCAL / "server.json"
    client_path = LOCAL / "client.json"
    if any(path.exists() for path in (env_path, server_path, client_path)):
        raise ValueError("Already configured in part or in full. No settings changed.")
    template = (WEB / ".env.example").read_text(encoding="utf8")
    server = json.loads((ROOT / "server.example.json").read_text(encoding="utf8"))
    client = (ROOT / "client.example.json").read_text(encoding="utf8")
    secret = server["SHARED_INTEROP_SECRET"] = secrets.token_hex(32)
    template = template.replace("APP_URL=http://localhost:8080", "APP_URL=http://127.0.0.1:8080")
    template += (f"\nCOMPOSE_PROJECT_NAME=osu-duel-{secrets.token_hex(4)}\n"
                 f"NGINX_PORT=127.0.0.1:8080\nSHARED_INTEROP_SECRET={secret}\n")
    new_private_file(env_path, template)
    new_private_file(server_path, json.dumps(server, indent=2) + "\n")
    new_private_file(client_path, client)
    print(f"Created private settings and {env_path}. No services started. Set up osu-web before configure.")


def configure():
    """Pair the two profiles with a new local password-grant client. Never send credentials upstream."""
    server_path, client_path = LOCAL / "server.json", LOCAL / "client.json"
    server = json.loads(server_path.read_text(encoding="utf-8-sig"))
    client = json.loads(client_path.read_text(encoding="utf-8-sig"))
    if server["DUEL_CLIENT_ID"] or client["DUEL_CLIENT_ID"] or client["DUEL_CLIENT_SECRET"]:
        raise ValueError("Credentials already present. No settings changed.")
    for origin in (server["SHARED_INTEROP_DOMAIN"], client["DUEL_WEB"], client["DUEL_HUB"]):
        validate_origin(origin)
    if not public_key(server).is_file():
        raise ValueError("Set up the private osu-web instance and its OAuth public key first.")
    client_id = input("Private osu-web password client ID: ").strip()
    secret = getpass.getpass("Private osu-web password client secret: ").strip()
    if not client_id or not secret:
        raise ValueError("Both private client settings are required.")
    client["DUEL_CLIENT_ID"] = server["DUEL_CLIENT_ID"] = client_id
    client["DUEL_CLIENT_SECRET"] = secret
    for path, cfg in [(server_path, server), (client_path, client)]:
        path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf8")
    print("Private client configured.")


def validate_origin(raw):
    uri = urlsplit(raw)
    host = (uri.hostname or "").rstrip(".")
    if not host or host == "ppy.sh" or host.endswith(".ppy.sh") or uri.username is not None:
        raise ValueError("Specify your private server origin.")
    if uri.path not in ("", "/") or uri.query or uri.fragment:
        raise ValueError("Specify the origin without a path, query or fragment.")
    if uri.scheme != "https" and not (uri.scheme == "http" and host in {"localhost", "127.0.0.1", "::1"}):
        raise ValueError("Only loopback HTTP or private HTTPS origins are allowed.")


def public_key(config):
    key = config["DUEL_PUBLIC_KEY"]
    return Path(key).resolve() if key else WEB / "storage/oauth-public.key"


def doctor():
    print(f"Work directory: {BASE}")
    print(f"dotnet: {DOTNET}")
    run(DOTNET, "--version")
    for name, (_, filename) in PIN.items():
        path = BASE / name
        ok = patched(path, ROOT / "patches" / filename) if filename and path.is_dir() else (path / "artisan").is_file()
        print(f"{name}: {'ready' if ok else 'missing or different'}")
    for name, path in [("Client", CLIENT_BIN), ("Spectator", SERVER_BIN), ("Pool probe", PROBE),
                       ("osu-web .env", WEB / ".env"), ("Private OAuth public key", public_key(settings("server")))]:
        print(f"{name}: {'present' if path.is_file() else 'missing'}")
    print("Docker CLI:", shutil.which("docker") or "not found (only needed for local Compose deployment)")
    for role, required in [("client", ("DUEL_CLIENT_ID", "DUEL_CLIENT_SECRET")),
                           ("server", ("DUEL_CLIENT_ID", "SHARED_INTEROP_SECRET"))]:
        cfg = settings(role)
        missing = [key for key in required if not cfg[key]]
        print(f"{role}: " + ("missing " + ", ".join(missing) if missing else "settings present"))


def index_replays(challenge):
    """Read previous scores only. Use a muted, headless process with a separate profile."""
    binary = ROOT / "tools/ReplayIndex/bin/Debug/net10.0/ReplayIndex.dll"
    if not binary.is_file():
        run(DOTNET, "build", "tools/ReplayIndex", f"-p:DuelClient={CLIENT}", "-c", "Debug")
    env = {k: v for k, v in ENV.items() if not k.startswith("DUEL_")}
    env["DOTNET_PROCESSOR_COUNT"] = "2"
    run(DOTNET, binary, BASE / "preview", challenge, cwd=binary.parent, env=env)


def score_replays():
    folder = BASE / "preview"
    for path in [folder/"ghost.json", *sorted((folder/"opponents").glob("*.json")), *sorted((folder/"variants").glob("*.json"))]:
        if path.is_file():
            index_replays(path)


def invite_server():
    # A previous LAN window can remain running while installing a protocol update.
    project = ROOT / "tools/LanDuel"
    path = project / "bin/invite-v2/LanDuel.dll"
    if not path.is_file() or any((project/name).stat().st_mtime > path.stat().st_mtime for name in ("Program.cs", "InviteAuthentication.cs", "LocalRoomHost.cs", "MapRelay.cs", "LanDuel.csproj")):
        run(DOTNET, "build", project, "-c", "Release", "--output", path.parent)
    return path


def host():
    """The host is opt-in. The client itself never listens on a network port."""
    path = invite_server()
    plain = {k: v for k, v in ENV.items() if not k.upper().startswith(("DUEL_", "ASPNETCORE_", "KESTREL__", "OSU_", "OAUTH_"))}
    run(DOTNET, path, cwd=path.parent, env=plain)


def public():
    from tools.public_host import host as invite
    invite(BASE, invite_server(), DOTNET, ENV)


def import_settings(realm):
    folder = BASE / "preview"
    default = Path(os.environ.get("APPDATA", ".")) / "osu"
    source = realm if realm.is_dir() else realm.parent
    pointer = folder / "files-location.txt"
    if source == default:
        candidates = []
        if pointer.is_file():
            files = Path(pointer.read_text(encoding="utf-8-sig").strip())
            if files.name.lower() == "files":
                candidates.append(files.parent)
        config = default / "storage.ini"
        if config.is_file():
            for line in config.read_text(encoding="utf-8-sig").splitlines():
                key, sep, value = line.partition("=")
                if sep and key.strip().lower() == "fullpath":
                    candidates.append(Path(value.strip().strip('"')))
        source = next((p for p in candidates if p.is_absolute() and (p / "client.realm").is_file()), default)
    tool = ROOT / "tools/Catalog/bin/Release/net10.0/Catalog.dll"
    if not tool.is_file():
        run(DOTNET, "build", ROOT / "tools/Catalog", "-c", "Release")
    run(DOTNET, tool, "--settings", source, folder)


def preview(frames=False, fullscreen=False):
    """Launch only the offline preview. No web server, private client ID or user credentials."""
    binary = CLIENT_BIN
    # A Windows update may have been built to a separate folder while the old client was running.
    for slot in ("duel-update", "duel-next", "duel-lan", "duel-lan-update", "duel-v2", "duel-v2-next"):
        staged = BASE / slot / "osu!.dll"
        if (staged.parent / ".building").exists():
            continue
        if staged.is_file() and (not binary.is_file() or staged.stat().st_mtime > binary.stat().st_mtime):
            binary = staged
    if not binary.is_file():
        raise ValueError("Missing desktop build. Run python duel.py build first.")
    folder = BASE / "preview"
    (folder / "import").mkdir(exist_ok=True, parents=True)
    from tools.stable_library import refresh
    refresh(folder)
    env = {k: v for k, v in ENV.items() if not k.startswith("DUEL_")}
    env["DUEL_PREVIEW"] = str(folder)
    env["DUEL_GHOST_TOOL"] = str(ROOT / "duel_worker.py")
    env["DUEL_GHOST_PYTHON"] = sys.executable
    env["DUEL_HOME"] = str(BASE)
    if frames or fullscreen:
        env["DUEL_FRAME_LOG"] = "1"
    if fullscreen:
        env["DUEL_FRAME_FULLSCREEN"] = "1"
    args = ["--debug-client-id=4"]
    exe = binary.with_suffix(".exe")
    if os.name == "nt" and exe.is_file():
        subprocess.Popen([str(exe), *args], cwd=binary.parent, env=env, close_fds=True)
    else:
        run(DOTNET, binary, *args, cwd=binary.parent, env=env)


def launch(action, slot):
    role = "client" if action == "client" else "server"
    cfg = settings(role)
    env = ENV.copy()
    if action == "client":
        for key in ("DUEL_WEB", "DUEL_HUB"):
            validate_origin(cfg[key])
        if not cfg["DUEL_CLIENT_ID"] or not cfg["DUEL_CLIENT_SECRET"]:
            raise ValueError("Set the private OAuth client in .local/client.json.")
        if any(cfg[key].startswith("http://") for key in ("DUEL_WEB", "DUEL_HUB")):
            env["OSU_INSECURE_REQUESTS"] = "1"
        else:
            env.pop("OSU_INSECURE_REQUESTS", None)
        env.update(cfg)
        run(DOTNET, CLIENT_BIN, f"--debug-client-id={slot}", cwd=CLIENT_BIN.parent, env=env)
        return
    env.update(cfg)
    # The metadata polling dependency uses DB_PASS, while the patched hub uses DUEL_DB_PASSWORD.
    env.update(DB_NAME="osu", DB_PASS=cfg["DUEL_DB_PASSWORD"], SAVE_REPLAYS="false")
    env.pop("DB_CONNECTION_STRING", None)
    if action == "probe":
        run(DOTNET, PROBE, env=env)
        return
    validate_origin(cfg["SHARED_INTEROP_DOMAIN"])
    env["SHARED_INTEROP_DOMAIN"] = cfg["SHARED_INTEROP_DOMAIN"].rstrip("/")
    key = public_key(cfg)
    if not key.is_file() or not cfg["DUEL_CLIENT_ID"] or not cfg["SHARED_INTEROP_SECRET"]:
        raise ValueError("Configure private osu-web public key, client ID and shared interop secret in .local/server.json.")
    env["DUEL_PUBLIC_KEY"] = str(key)
    run(DOTNET, SERVER_BIN, cwd=SERVER_BIN.parent, env=env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = {"prepare": prepare, "init": init, "configure": configure, "build": build, "test": test,
               "doctor": doctor, "preview": preview, "replays": score_replays, "host": host, "public": public}
    parser.add_argument("action", choices=[*actions, "probe", "client", "server", "index", "import-settings", "refresh", "opponents", "auto-ghost", "ghost-sync", "expand"])
    parser.add_argument("--realm", type=Path, default=Path(os.environ.get("APPDATA", ".")) / "osu" / "client.realm")
    parser.add_argument("--player", type=int)
    parser.add_argument("--frames", action="store_true")
    parser.add_argument("--frames-fullscreen", action="store_true")
    parser.add_argument("--keys", type=int, choices=range(1, 11), default=4)
    parser.add_argument("--pool", type=int, choices=[1, 4, 5], default=1)
    parser.add_argument("--mod", choices=["NM", "MR", "HD", "DT", "HT"], default="NM")
    parser.add_argument("--slot", type=int, choices=[1, 2], default=1)
    args = parser.parse_args()
    try:
        if args.action == "preview":
            preview(args.frames, args.frames_fullscreen)
        elif args.action == "import-settings":
            import_settings(args.realm)
        elif args.action == "index":
            from tools.preview import index
            index(BASE, ROOT, args.realm, run, DOTNET)
        elif args.action == "refresh":
            from tools.preview import refresh
            refresh(BASE, args.player, index_replays)
        elif args.action == "opponents":
            from tools.preview import public_reader
            from tools.preview_opponents import refresh_opponents
            refresh_opponents(BASE / "preview", public_reader(), index_replays)
        elif args.action in ("ghost-sync", "auto-ghost", "expand"):
            from tools.ghost_library import sync
            sync(BASE / "preview", args, index_replays)
        elif args.action in ("client", "server", "probe"):
            launch(args.action, args.slot)
        else:
            actions[args.action]()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
