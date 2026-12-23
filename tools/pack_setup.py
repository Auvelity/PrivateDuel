"""Embed a clean Private Duel Windows distribution in a per-user setup program."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def build(archive, output):
    archive = archive.resolve(strict=True)
    output = output.resolve()
    if output.suffix.lower() != ".exe":
        raise ValueError("Choose an .exe destination")
    with zipfile.ZipFile(archive) as z:
        names = z.namelist()
        if (len(set(n.lower() for n in names)) != len(names) or z.testzip() is not None or
                any(not n.startswith("PrivateDuel/") or "/preview/" in n or "/packages/" in n or
                    n.lower().endswith((".dpapi", ".ini", ".osr", ".osk", ".realm", ".db", ".key", "osu.game.resources.dll"))
                    for n in names)):
            raise ValueError("Unexpected data in client archive")
        for item in ("Private Duel.cmd", "Import lazer settings.cmd", "launcher/LanGuest.dll", "catalog/Catalog.dll"):
            if "PrivateDuel/" + item not in names:
                raise ValueError("Old or incomplete client package")
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    wpf = csc.parent / "WPF"
    xaml_ref = next((Path(os.environ["WINDIR"]) / "Microsoft.NET/assembly/GAC_MSIL/System.Xaml").glob("v4.*/System.Xaml.dll"))
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="duel-setup-", dir=output.parent) as temp:
        stamp = Path(temp) / "BuildInfo.cs"
        content_hash = hashlib.sha256()
        with archive.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1048576), b""):
                content_hash.update(chunk)
        digest = content_hash.hexdigest()
        stamp.write_text('internal static class BuildInfo { public const string Hash = "' + digest + '"; }', "ascii")
        result = Path(temp) / output.name
        subprocess.run([str(csc), "/nologo", "/utf8output", "/target:winexe", "/platform:x64", "/optimize+", "/codepage:65001",
                        "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
                        "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:Microsoft.CSharp.dll",
                        "/r:" + str(xaml_ref), "/r:" + str(wpf / "WindowsBase.dll"),
                        "/r:" + str(wpf / "PresentationCore.dll"), "/r:" + str(wpf / "PresentationFramework.dll"),
                        "/resource:" + str(ROOT / "tools/Setup/InstallWindow.xaml") + ",InstallWindow.xaml",
                        "/win32manifest:" + str(ROOT / "tools/Setup/app.manifest"), "/resource:" + str(archive) + ",PrivateDuel.zip",
                        "/out:" + str(result), str(stamp), str(ROOT / "tools/LanGuest/LazerLocation.cs"),
                        str(ROOT / "tools/Setup/Program.cs"), str(ROOT / "tools/Setup/InstallWindow.cs")], cwd=ROOT, check=True)
        result.replace(output)
    print(f"{output} ({output.stat().st_size / 1048576:.1f} MiB)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="?", default=ROOT / ".local/PrivateDuel-win-x64.zip")
    parser.add_argument("output", type=Path, nargs="?", default=ROOT / ".local/PrivateDuel-Setup.exe")
    args = parser.parse_args()
    build(args.archive, args.output)
