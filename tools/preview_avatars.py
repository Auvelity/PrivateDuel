"""Local public avatar and region labels, separate from the OAuth client."""
import json
from pathlib import Path
import time
from urllib.request import Request, build_opener

from .ghost import NoRedirect, number


def cache_region(folder, uid, code, alias=None):
    """Save only a region code and an optional locally chosen search alias."""
    if not number(uid, 2**31 - 1) or not (isinstance(code, str) and code.isascii() and code.isalpha() and len(code) == 2):
        return
    directory = Path(folder) / "avatars"
    file = directory / f"duel-{uid}.public.json"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if alias is None and file.exists() and file.stat().st_size <= 1024:
            try:
                existing = json.loads(file.read_text("utf-8"))
                if isinstance(existing, dict) and existing.get("id") == uid:
                    alias = existing.get("alias")
            except ValueError:
                pass
        data = {"id": uid, "country_code": code.upper()}
        if isinstance(alias, str) and 0 < len(alias) <= 20 and alias.isprintable():
            data["alias"] = alias
        temp = file.with_suffix(".pending")
        temp.write_text(json.dumps(data), encoding="ascii")
        temp.replace(file)
    except OSError:
        # Region labels are optional, so never discard a play because of a label.
        pass


def cache_avatars(folder, user_ids):
    directory = Path(folder) / "avatars"
    directory.mkdir(parents=True, exist_ok=True)
    opener = build_opener(NoRedirect())
    saved = 0
    for uid in dict.fromkeys(user_ids):
        if not number(uid, 2**31 - 1):
            continue
        dest = directory / f"duel-{uid}.avatar"
        try:
            if dest.is_file() and 0 <= time.time() - dest.stat().st_mtime < 86400:
                continue
            # Use only the public avatar origin and a numeric ID. No Authorization header.
            req = Request(f"https://a.ppy.sh/{uid}", headers={"User-Agent": "PrivateDuel/0.1", "Accept": "image/*"})
            with opener.open(req, timeout=12) as response:
                if response.status != 200 or response.headers.get_content_maintype() != "image":
                    continue
                data = response.read(2 * 1024 * 1024 + 1)
            if not 32 < len(data) <= 2 * 1024 * 1024:
                continue
            if not (data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")) or
                    (data.startswith(b"RIFF") and data[8:12] == b"WEBP")):
                continue
            temp = dest.with_suffix(".pending")
            temp.write_bytes(data)
            temp.replace(dest)
            saved += 1
            print(f"Cached avatar {uid}, {len(data)} bytes.", flush=True)
        except OSError as e:
            print(f"Avatar unavailable for {uid} ({type(e).__name__}). Keeping the previous image or guest icon.")
        finally:
            time.sleep(0.35)
    return saved
