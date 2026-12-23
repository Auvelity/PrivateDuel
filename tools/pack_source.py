"""Build a GitHub source tree from named inputs only. Never walk an active installation."""
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def inputs():
    public = ROOT / "README.github.md"
    yield public if public.is_file() else ROOT / "README.md", "README.md"
    for path in (
        ".gitignore", ".gitattributes", ".github/ISSUE_TEMPLATE/bug_report.md", "RELEASE_NOTES.md",
        "LAN.md", "BUILD.md", "LINUX.md", "PrivateDuel.sh", "duel.py", "duel_worker.py", "client.example.json", "server.example.json",
        "Host OAuth.cmd", "Stop OAuth.cmd", "auth/README.md", "auth/service.mjs",
        "auth/standalone.mjs", "auth/service.test.mjs", "tests/test_auth_service.py",
        "Private Duel.cmd", "Import lazer settings.cmd", "Configure OAuth.cmd", "Expand Ghost.cmd",
        "Frame Pacing.cmd", "Frame Pacing Fullscreen.cmd", "Host LAN.cmd", "Host Public.cmd",
        "Refresh Ghost.cmd", "Refresh Opponents.cmd", "patches/client.patch", "patches/server.patch",
        "patches/osu-LICENCE.txt", "patches/spectator-LICENCE.txt",
        "decks/all-ranked.sql", "decks/check.sql", "decks/expire-ghosts.sql", "decks/five-pools.sql", "decks/schema.sql",
        "tests/catalog-fixture.sql", "tests/fixture.sql", "tests/test_config.py", "tests/test_deck.py",
        "tests/test_duel_library.py", "tests/test_ghost.py", "tests/test_opponents.py", "tests/test_preview.py",
        "tests/test_linux.py",
        "tools/PortableBuild.targets", "tools/Setup/Program.cs", "tools/Setup/InstallWindow.cs",
        "tools/Setup/InstallWindow.xaml", "tools/Setup/app.manifest", "tools/Catalog/Preferences.cs",
        "tools/LanGuest/LazerLocation.cs", "tools/LanDuel/InviteAuthentication.cs", "tools/LanDuel/LocalRoomHost.cs",
        "tools/LanDuel/MapRelay.cs",
    ):
        yield ROOT / path, path
    for name in ("auth_host", "auth_service", "deck", "ghost", "ghost_library", "graveyard", "official_auth", "pack_guest", "pack_setup",
                 "pack_source", "pack_linux", "linux_launcher", "preview", "preview_avatars", "preview_candidates", "preview_ghost",
                 "preview_metadata", "preview_opponents", "preview_scout", "public_host", "seed",
                 "stable_library", "target_board"):
        path = "tools/" + name + ".py"
        yield ROOT / path, path
    for name in ("Catalog", "LanDuel", "LanGuest", "MapCheck", "PreviewCheck", "Probe", "ReplayIndex"):
        for file in ("Program.cs", name + ".csproj"):
            path = "tools/" + name + "/" + file
            yield ROOT / path, path


def package(output):
    if output.suffix.lower() != ".zip":
        raise ValueError("Choose a .zip output")
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".partial")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for file, name in inputs():
            if file.is_symlink() or not file.resolve(strict=True).is_relative_to(ROOT):
                raise ValueError(name)
            if name == "PrivateDuel.sh":
                entry = zipfile.ZipInfo("PrivateDuel/" + name)
                entry.create_system = 3
                entry.external_attr = 0o100755 << 16
                z.writestr(entry, file.read_bytes())
            else:
                z.write(file, "PrivateDuel/" + name)
    with zipfile.ZipFile(tmp) as z:
        if len(set(z.namelist())) != len(z.namelist()) or z.testzip() is not None:
            raise ValueError("Invalid source package")
        print(f"{len(z.namelist())} source files, {output}")
    tmp.replace(output)


if __name__ == "__main__":
    package(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / ".local/PrivateDuel-source.zip")
