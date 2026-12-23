"""Index stable's native mania maps without moving songs or reading login details."""
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import tempfile


def installations():
    if os.name != "nt":
        yield Path.home() / "osu!"
        wine = Path(os.getenv("WINEPREFIX", Path.home() / ".wine")) / "drive_c"
        yield wine / "osu!"
        yield wine / "users" / os.environ.get("USER", "") / "AppData/Local/osu!"
        return
    if os.name == "nt":
        import winreg
        for association in ("osustable.File.osz", "osu!"):
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, association + r"\shell\open\command") as key:
                    command = winreg.QueryValueEx(key, "")[0]
                match = re.match(r'^\s*"?(.+?\\osu!\.exe)(?:"|\s|$)', command, re.I)
                if match:
                    yield Path(match[1]).parent
            except OSError:
                pass
    yield Path.home() / "AppData/Local/osu!"
    yield Path.home() / "osu!"
    for drive in "CDEFG":
        yield Path(f"{drive}:/osu!")
        yield Path(f"{drive}:/Games/osu!")


def locate(folder):
    custom = folder / "stable-path.txt"
    paths = [Path(custom.read_text("utf-8-sig").strip().strip('"')).expanduser()] if custom.is_file() else []
    for root in [*paths, *installations()]:
        if root.name.lower() == "osu!.exe":
            root = root.parent
        db = root / "osu!.db"
        if not root.is_absolute() or not db.is_file():
            continue
        songs = root / "Songs"
        cfg = root / ("osu!." + os.environ.get("USERNAME", os.environ.get("USER", "")) + ".cfg")
        if cfg.is_file():
            with cfg.open(encoding="utf-8-sig", errors="replace") as source:
                for line in source:
                    key, _, val = line.partition("=")
                    if key.strip().lower() == "beatmapdirectory" and val.strip():
                        candidate = root / os.path.expandvars(val.strip().strip('"'))
                        if candidate.is_dir():
                            songs = candidate
                        break
        if songs.is_dir():
            return db, songs.resolve()
    return None


def rows_from_stable(db, songs):
    # https://github.com/ppy/osu/wiki/Legacy-database-file-structure
    if not 0 < db.stat().st_size <= 512 * 1024**2:
        raise ValueError("Invalid stable index size")
    buf = db.read_bytes()
    pos = 0

    def take(n):
        nonlocal pos
        start = pos
        pos += n
        if n < 0 or pos > len(buf):
            raise ValueError("Truncated stable index")
        return start

    def number():
        return struct.unpack_from("<i", buf, take(4))[0]

    def count(limit):
        n = number()
        if not 0 <= n <= limit:
            raise ValueError("Invalid stable entry count")
        return n

    def string(ignore=False):
        marker = buf[take(1)]
        if marker == 0:
            return ""
        if marker != 11:
            raise ValueError("Invalid stable string")
        length = 0
        for shift in range(0, 28, 7):
            byte = buf[take(1)]
            length |= (byte & 127) << shift
            if byte < 128:
                start = take(length)
                return "" if ignore else buf[start:pos].decode("utf-8", "replace")
        raise ValueError("Oversized stable string")

    version = number()
    if version < 20140609:
        raise ValueError("Unsupported stable database")
    take(13)
    string(True)
    for _ in range(count(1_000_000)):
        if version < 20191106:
            take(4)
        artist, artist_unicode, title, title_unicode, author, diff, audio, checksum, filename = (string() for _ in range(9))
        # stable cannot distinguish Graveyard from Pending. Keep unclassified rows
        # separate until the public beatmap record confirms the exact revision.
        status = {4: 1, 7: 4}.get(buf[take(1)], 0)
        take(18)
        keys = struct.unpack_from("<f", buf, take(4))[0]
        take(16)
        stars = 0.0
        width = 10 if version >= 20250107 else 14
        for mode in range(4):
            n = count(100000)
            start = take(n * width)
            if mode == 3:
                for offset in range(start, pos, width):
                    if struct.unpack_from("<i", buf, offset + 1)[0] == 0:
                        stars = struct.unpack_from("<f" if width == 10 else "<d", buf, offset + 6)[0]
                        break
        take(12)
        take(count(1_000_000) * 17)
        ident, sid = number(), number()
        take(14)
        mode = buf[take(1)]
        string(True)
        string(True)
        take(2)
        string(True)
        played = not buf[take(1)]
        take(9)
        directory = string()
        take(18)
        if (mode != 3 or keys not in (4, 6, 7) or min(ident, sid) < 1
                or not re.fullmatch("[a-fA-F0-9]{32}", checksum)
                or any(not s or s in (".", "..") or re.search(r'[\\/:|\x00]', s) for s in (directory, filename))
                or not filename.lower().endswith(".osu")):
            continue
        chart = songs / directory / filename
        if not chart.is_file() or chart.is_symlink() or not chart.resolve().is_relative_to(songs):
            continue
        yield dict(id=ident, set=sid, status=status, stars=round(stars, 4) if math.isfinite(stars) and 0 < stars < 100 else 0,
                   keys=int(keys), title=title_unicode or title, version=diff, artist=artist, artistUnicode=artist_unicode,
                   author=author, played=played, checksum=checksum.lower(), hash="", stableFile=directory + "/" + filename)
    if len(buf) - pos != 4:
        raise ValueError("Unsupported stable index layout")


def refresh(folder, force=False):
    target = folder / "stable-index.json"
    try:
        located = locate(folder)
        if not located:
            target.unlink(missing_ok=True)
            return 0
        db, songs = located
        stamp = [str(db), str(songs), db.stat().st_mtime_ns, db.stat().st_size, 3]
        if not force and target.is_file():
            try:
                old = json.loads(target.read_text("utf-8"))
                if old.get("stamp") == stamp:
                    return len(old["maps"])
            except (OSError, ValueError, TypeError, KeyError):
                pass
        maps = {}
        for row in rows_from_stable(db, songs):
            # A local edit may share its difficulty ID with a ranked revision.
            if row["status"] or row["id"] not in maps:
                maps[row["id"]] = row
        if db.stat().st_mtime_ns != stamp[2]:
            raise ValueError("Stable is updating its database")
        with tempfile.NamedTemporaryFile(dir=folder, delete=False, suffix=".partial", mode="w", encoding="utf-8") as f:
            json.dump(dict(stamp=stamp, songs=str(songs), maps=list(maps.values())), f, ensure_ascii=False, separators=(",", ":"))
        Path(f.name).replace(target)
        return len(maps)
    except (OSError, ValueError, struct.error, OverflowError):
        # stable may be updating its index. Keep the last fully parsed snapshot.
        return -1


if __name__ == "__main__":
    n = refresh(Path(sys.argv[1]), "--reindex" in sys.argv)
    if n > 0:
        print(f"stable  ·  找到 {n:,} 张 4K、6K、7K 难度（含待分类谱面）")
    sys.exit(0 if n > 0 else 1)
