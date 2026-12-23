"""Package the Windows client, opt-in room service and read-only helpers. Never include live player data."""
import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen
import zipfile

root = Path(__file__).resolve().parents[1]
PYTHON = "python-3.14.11-embed-amd64.zip"
PYTHON_HASH = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"


def add_worker(z, home, add, replay):
    package = home / PYTHON
    if not package.is_file():
        with urlopen("https://www.python.org/ftp/python/3.14.11/" + PYTHON, timeout=60) as response:
            data = response.read(16000000)
        if hashlib.sha256(data).hexdigest() != PYTHON_HASH:
            raise ValueError("Invalid Python distribution")
        package.write_bytes(data)
    if hashlib.sha256(package.read_bytes()).hexdigest() != PYTHON_HASH:
        raise ValueError("Unexpected embedded interpreter checksum")
    with zipfile.ZipFile(package) as py:
        for entry in py.namelist():
            if entry == "python314._pth":
                z.writestr("PrivateDuel/python/" + entry, "python314.zip\r\n.\r\n..\r\n")
            elif entry != "pythonw.exe":
                z.writestr("PrivateDuel/python/" + entry, py.read(entry))
    add(root/"duel_worker.py", "duel_worker.py")
    if (root/"auth-service.json").is_file():
        if __package__:
            from .official_auth import service_config
        else:
            from official_auth import service_config
        z.writestr("PrivateDuel/auth-service.json", json.dumps(service_config(), sort_keys=True))
    for name in ("deck", "ghost", "ghost_library", "graveyard", "official_auth", "preview", "preview_avatars",
                 "preview_candidates", "preview_ghost", "preview_metadata", "preview_opponents", "target_board", "public_host", "stable_library"):
        add(root/"tools"/(name+".py"), "tools/"+name+".py")
    for ext in (".dll", ".deps.json", ".runtimeconfig.json"):
        name = "ReplayIndex" + ext
        add(replay/name, "game/"+name)


def package(home, build, output, binaries=None):
    sdk = home / "sdk"
    runtime = max((sdk/"shared/Microsoft.NETCore.App").glob("10.0.*"),
                  key=lambda p: tuple(map(int, p.name.split("."))))
    engine = sdk/"host/fxr"/runtime.name
    aspnet = sdk/"shared/Microsoft.AspNetCore.App"/runtime.name
    if not (build/"osu!.exe").exists() or not engine.is_dir() or not aspnet.is_dir():
        raise FileNotFoundError("Build the Windows client and prepare a .NET 10 x64 runtime.")
    output.parent.mkdir(exist_ok=True, parents=True)
    pending = output.with_suffix(".building")
    replay = binaries/"ReplayIndex" if binaries else root/"tools/ReplayIndex/bin/Debug/net10.0"
    room = binaries/"LanDuel" if binaries else root/"tools/LanDuel/bin/invite-v2"

    with zipfile.ZipFile(pending, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as z:
        def add(src, name):
            if not src.is_file() or src.is_symlink():
                raise FileNotFoundError(src)
            z.write(src, "PrivateDuel/" + name)

        for name in ("dotnet.exe", "LICENSE.txt", "ThirdPartyNotices.txt"):
            add(sdk/name, "runtime/" + name)
        for folder in (runtime, engine, aspnet):
            for f in folder.rglob("*"):
                if f.is_file() and (f.suffix.lower() in (".dll", ".json", ".txt", ".dat") or f.name in ("createdump.exe", ".version")):
                    add(f, "runtime/" + f.relative_to(sdk).as_posix())
        for destination, folder in [
            ("launcher", binaries/"LanGuest" if binaries else root/"tools/LanGuest/bin/Release/net10.0"),
            ("catalog", binaries/"Catalog" if binaries else root/"tools/Catalog/bin/Release/net10.0"),
            ("game", build),
        ]:
            for f in folder.rglob("*"):
                rel = f.relative_to(folder)
                if not f.is_file() or f.is_symlink() or f.name == "osu.Game.Resources.dll":
                    continue
                if destination == "game" and f.name.startswith("ReplayIndex."):
                    continue
                if rel.parts[0] == "runtimes" and rel.parts[1] not in ("win", "win-x64"):
                    continue
                if f.suffix.lower() in (".dll", ".lib") or f.name.endswith((".deps.json", ".runtimeconfig.json")) or f.name == "osu!.exe":
                    add(f, destination + "/" + rel.as_posix())
        add_worker(z, home, add, replay)
        for ext in (".dll", ".deps.json", ".runtimeconfig.json"):
            name = "LanDuel" + ext
            add(room/name, "room/"+name)
        for file in ("Program.cs", "LocalRoomHost.cs", "InviteAuthentication.cs", "MapRelay.cs", "LanDuel.csproj"):
            add(root/"tools/LanDuel"/file, "source/LanDuel/"+file)
        add(root/"patches/osu-LICENCE.txt", "osu-LICENCE.txt")
        add(root/"LAN.md", "LAN.md")
        add(root/"LINUX.md", "LINUX.md")
        add(root/"patches/client.patch", "source/client.patch")
        for name in ("LanGuest", "Catalog", "ReplayIndex"):
            for file in ("Program.cs", name+".csproj"):
                add(root/"tools"/name/file, "source/"+name+"/"+file)
        add(root/"tools/Catalog/Preferences.cs", "source/Catalog/Preferences.cs")
        add(root/"tools/LanGuest/LazerLocation.cs", "source/LanGuest/LazerLocation.cs")
        for title, option in (("Private Duel", ""), ("Reindex", " --reindex"), ("Import lazer settings", " --settings-only")):
            script = ['@echo off', 'setlocal', 'cd /d "%~dp0"', 'set "DOTNET_ROOT=%~dp0runtime"',
                      'set "DOTNET_ROOT_X64=%~dp0runtime"', '"%~dp0runtime\\dotnet.exe" "%~dp0launcher\\LanGuest.dll"' + option,
                      'pause' if option == " --settings-only" else 'if errorlevel 1 pause', '']
            z.writestr("PrivateDuel/" + title + ".cmd", "\r\n".join(script))
        names = set(z.namelist())
        for required in ["game/osu!.exe", "game/osu.Game.dll", "runtime/dotnet.exe", "catalog/Catalog.dll",
                         "room/LanDuel.dll", "tools/public_host.py", "tools/stable_library.py",
                         f"runtime/shared/Microsoft.AspNetCore.App/{runtime.name}/Microsoft.AspNetCore.Server.Kestrel.dll",
                         "python/python.exe", "python/python314._pth", "duel_worker.py", "game/ReplayIndex.dll",
                         "catalog/runtimes/win-x64/native/realm-wrappers.dll", "launcher/LanGuest.dll",
                         "launcher/runtimes/win-x64/native/e_sqlite3.dll", "game/runtimes/win-x64/native/SDL3.dll"]:
            if "PrivateDuel/" + required not in names:
                raise FileNotFoundError(required)
        if any(p.endswith((".osz", ".osr", ".osk", ".ini", ".realm", ".db", ".dpapi", ".key", "osu.Game.Resources.dll"))
               or "/preview/" in p or "/.local/" in p for p in names):
            raise ValueError("Unexpected local data in package")
    # Additional probing paths enable strict manifest checking, even for diagnostic
    # binaries such as createdump.exe. Inspect all Windows runtime entries at packaging time.
    with zipfile.ZipFile(pending) as z:
        for manifest in (n for n in names if n.endswith(".deps.json")):
            directory = manifest.rsplit("/", 1)[0] + "/"
            data = json.loads(z.read(manifest).decode("utf-8-sig"))
            for library in data["targets"][data["runtimeTarget"]["name"]].values():
                for group in ("native", "runtime", "runtimeTargets", "resources"):
                    for item, entry in library.get(group, {}).items():
                        if group == "runtimeTargets" and entry.get("rid") not in ("win", "win-x64", "win7-x64", "win8-x64", "win81-x64", "win10-x64", "any"):
                            continue
                        if item.endswith(("_._", "/osu.Game.Resources.dll")):
                            continue
                        deployed = "/".join(item.split("/")[-(2 if group == "resources" else 1):])
                        if directory + item not in names and directory + deployed not in names:
                            raise FileNotFoundError(f"{manifest} needs {item}")
    pending.replace(output)
    print(f"{len(names)} files, {output.stat().st_size/1048576:.1f} MiB, {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("home",type=Path)
    parser.add_argument("build",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--binaries", type=Path, help="Clean build folders for Catalog, LanGuest, LanDuel and ReplayIndex.")
    o = parser.parse_args()
    package(o.home,o.build,o.output,o.binaries)
