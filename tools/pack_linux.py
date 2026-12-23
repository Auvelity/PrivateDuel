"""Build the portable glibc x86_64 client from .NET build outputs on Linux or Windows."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
VERSION = "10.0.16"
RUNTIME = f"aspnetcore-runtime-{VERSION}-linux-x64.tar.gz"
URL = f"https://builds.dotnet.microsoft.com/dotnet/aspnetcore/Runtime/{VERSION}/{RUNTIME}"
SHA512 = ("83b3fb5c730d118e3dfc23b3ec3bc52b3340bf793a73ed16c1e4d15fc8baf85e"
          "be4b4d52f5ca2dc542dda67a55c060bc8911204ba2f3217d4b644b966cf1aa72")
RIDS = {"linux-x64", "linux", "unix-x64", "unix", "any"}
APPS = {"game": ("ReplayIndex", ("osu!", "ReplayIndex")), "launcher": ("LanGuest", ("LanGuest",)),
        "catalog": ("Catalog", ("Catalog",)), "room": ("LanDuel", ("LanDuel",))}
HELPERS = ("deck", "ghost", "ghost_library", "graveyard", "official_auth", "preview", "preview_avatars",
           "preview_candidates", "preview_ghost", "preview_metadata", "preview_opponents", "target_board",
           "public_host", "stable_library", "linux_launcher")


def runtime_file(directory):
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / RUNTIME
    if not target.is_file():
        with tempfile.TemporaryDirectory(dir=directory) as td:
            pending = Path(td) / RUNTIME
            with urlopen(URL, timeout=120) as response, pending.open("wb") as out:
                shutil.copyfileobj(response, out)
            if hashlib.sha512(pending.read_bytes()).hexdigest() != SHA512:
                raise ValueError("Linux runtime SHA-512 mismatch")
            pending.replace(target)
    if target.is_symlink() or hashlib.sha512(target.read_bytes()).hexdigest() != SHA512:
        raise ValueError("Unexpected .NET runtime archive")
    return target


def compile_tools(home, binaries):
    client = home / "osu"
    if not (client / "osu.Desktop/osu.Desktop.csproj").is_file():
        raise FileNotFoundError("Run python duel.py prepare with DUEL_HOME set to the build directory first.")
    subprocess.run(["git", "apply", "--reverse", "--check", str(ROOT / "patches/client.patch")],
                   cwd=client, check=True)
    sdk = home / "sdk" / ("dotnet.exe" if os.name == "nt" else "dotnet")
    env = dict(os.environ, REALM_DISABLE_ANALYTICS="1", DOTNET_CLI_TELEMETRY_OPTOUT="1")
    if sdk.is_file():
        env.update(DOTNET_ROOT=str(sdk.parent), NUGET_PACKAGES=str(home / "nuget"),
                   PATH=str(sdk.parent) + os.pathsep + env["PATH"])
    for project, _ in APPS.values():
        mode = "Debug" if project == "ReplayIndex" else "Release"
        subprocess.run([str(sdk) if sdk.is_file() else "dotnet", "build", str(ROOT / "tools" / project),
                        "-c", mode, "--output", str(binaries / project), "-p:DebugType=none", "-p:DebugSymbols=false",
                        f"-p:DuelClient={client}", f"-p:CustomAfterMicrosoftCommonTargets={ROOT / 'tools/PortableBuild.targets'}"],
                       cwd=ROOT, env=env, check=True)


def assets(build, app):
    # Read the dependency manifest instead of recursively copying a build or user directory.
    result = {app + ".dll", app + ".deps.json", app + ".runtimeconfig.json"}
    manifest = json.loads((build / (app + ".deps.json")).read_text("utf-8-sig"))
    target = manifest["runtimeTarget"]["name"]
    if "/" in target:
        raise ValueError("Use a portable build without a runtime identifier")
    for lib in manifest["targets"][target].values():
        for group in ("runtime", "native", "resources", "runtimeTargets"):
            for asset, record in lib.get(group, {}).items():
                if group == "runtimeTargets" and record.get("rid") not in RIDS:
                    continue
                path = PurePosixPath(asset)
                if path.name in ("_._", "osu.Game.Resources.dll"):
                    continue
                if path.is_absolute() or ".." in path.parts or "\\" in asset:
                    raise ValueError(asset)
                relative = "/".join(path.parts[-(2 if group == "resources" else 1):])
                result.add(asset if (build / asset).is_file() else relative)
    return result


def package(directory, binaries, output):
    runtime = runtime_file(directory)
    output.parent.mkdir(parents=True, exist_ok=True)
    pending = output.with_suffix(".partial")
    with tarfile.open(pending, "w:gz", compresslevel=4) as tar:
        names = set()

        def put(name, data):
            path = PurePosixPath(name)
            if (path.is_absolute() or ".." in path.parts or name in names or "\\" in name or
                    name.endswith((".exe", ".osz", ".osk", ".osr", ".realm", ".dpapi", ".db", ".key", ".ini",
                                   ".pdb", ".dev.json", "osu.Game.Resources.dll"))):
                raise ValueError(name)
            names.add(name)
            item = tarfile.TarInfo("PrivateDuel/" + name)
            item.mode = 0o755 if name in ("PrivateDuel.sh", "runtime/dotnet", "runtime/shared/Microsoft.NETCore.App/" + VERSION + "/createdump") else 0o644
            item.size = len(data)
            tar.addfile(item, io.BytesIO(data))

        def copy(base, rel, destination):
            path = base / rel
            if path.is_symlink() or not path.resolve(strict=True).is_relative_to(base.resolve()):
                raise ValueError(rel)
            put(destination, path.read_bytes())

        with tarfile.open(runtime, "r:gz") as sdk:
            for item in sdk:
                if item.isfile():
                    put("runtime/" + PurePosixPath(item.name).as_posix(), sdk.extractfile(item).read())
        for folder, (project, apps) in APPS.items():
            source = binaries / project
            for rel in sorted(set().union(*(assets(source, app) for app in apps))):
                copy(source, rel, folder + "/" + rel)
        for name in ("duel_worker.py", "PrivateDuel.sh", "LINUX.md", "LAN.md", "patches/osu-LICENCE.txt"):
            copy(ROOT, name, PurePosixPath(name).name)
        # A system package also called 'tools' must not override the portable helpers.
        put("tools/__init__.py", b"")
        for name in HELPERS:
            rel = "tools/" + name + ".py"
            copy(ROOT, rel, rel)
        if (ROOT / "auth-service.json").is_file():
            if __package__:
                from .official_auth import service_config
            else:
                from official_auth import service_config
            put("auth-service.json", json.dumps(service_config(), sort_keys=True).encode())
        for name in ("patches/client.patch", "tools/PortableBuild.targets", "tools/pack_linux.py"):
            copy(ROOT, name, "source/" + name)
        for project, _ in APPS.values():
            for file in ("Program.cs", project + ".csproj", *{
                    "Catalog": ("Preferences.cs",), "LanGuest": ("LazerLocation.cs",),
                    "LanDuel": ("InviteAuthentication.cs", "LocalRoomHost.cs", "MapRelay.cs")}.get(project, ())):
                rel = f"tools/{project}/{file}"
                copy(ROOT, rel, "source/" + rel)
        for name in ("game/osu!.dll", "game/osu.Game.Rulesets.Mania.dll", "game/ReplayIndex.dll",
                     "room/LanDuel.dll", "runtime/dotnet", "runtime/host/fxr/" + VERSION + "/libhostfxr.so",
                     "runtime/shared/Microsoft.AspNetCore.App/" + VERSION + "/Microsoft.AspNetCore.Server.Kestrel.dll",
                     "launcher/runtimes/linux-x64/native/libe_sqlite3.so",
                     "catalog/runtimes/linux-x64/native/librealm-wrappers.so",
                     "game/runtimes/linux-x64/native/libSDL3.so", "game/runtimes/linux-x64/native/libbass.so"):
            if name not in names:
                raise FileNotFoundError(name)
    with tarfile.open(pending, "r:gz") as verify:
        entries = verify.getmembers()
        if len(entries) != len(names) or not all(e.isfile() for e in entries):
            raise ValueError("Unexpected entries in Linux archive")
    pending.replace(output)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_name(output.name + ".sha256").write_text(f"{digest}  {output.name}\n", encoding="ascii", newline="\n")
    print(f"{len(names)} files, {output.stat().st_size / 1048576:.1f} MiB, {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("home", type=Path)
    parser.add_argument("--binaries", type=Path, help="Use existing portable build outputs")
    parser.add_argument("--output", type=Path, default=ROOT / ".local/PrivateDuel-linux-x64.tar.gz")
    args = parser.parse_args()
    directory = args.home.resolve() / "linux"
    bins = args.binaries.resolve() if args.binaries else directory / "build"
    if not args.binaries:
        compile_tools(args.home.resolve(), bins)
    package(directory, bins, args.output.resolve())
