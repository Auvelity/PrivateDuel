"""Offline 4K file index and bounded, read-only challenge refresh for Private Duel."""
from contextlib import closing
from itertools import islice
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import zipfile

from . import ghost
from .preview_avatars import cache_avatars
from .preview_candidates import local_order
from .preview_ghost import write_challenge
from .preview_metadata import cache_sets
from .preview_opponents import profile


def read_catalog(path, *, all_keys=False):
    with path.open(encoding="utf-8-sig") as stream:
        return {r["id"]: r for r in map(json.loads, stream) if r["mode"] == 3 and
                (r["cs"] == 4 or (all_keys and 1 <= r["cs"] <= 10 and int(r["cs"]) == r["cs"]))}


def catalogue_entries(rows, online):
    with closing(sqlite3.connect(online.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        tables = {t[0] for t in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for bid, row in rows.items():
            hit = db.execute("""SELECT approved FROM osu_beatmaps
                WHERE beatmap_id=? AND beatmapset_id=? AND lower(checksum)=?""",
                             (bid, row["set"], row["checksum"].lower())).fetchone()
            dates = None
            owners = []
            if hit and "osu_beatmapsets" in tables:
                dates = db.execute("SELECT submit_date, approved_date FROM osu_beatmapsets WHERE beatmapset_id=?",
                                   (row["set"],)).fetchone()
            if hit and {"beatmap_owners", "users"} <= tables:
                owners = [u[0] for u in db.execute("""SELECT username FROM beatmap_owners
                     JOIN users USING(user_id) WHERE beatmap_id=?""", (bid,)) if u[0]]
            state = hit[0] if hit else (-2 if row.get("localStatus") == -2 else 0)
            yield dict(id=bid, set=row["set"], checksum=row["checksum"], hash=row["hash"], status=state, keys=int(row.get("cs", 4)),
                       stars=row.get("stars", 0), author=row.get("author"), artist=row.get("artist"),
                       artistUnicode=row.get("artistUnicode"), owners=owners, played=row.get("played", False),
                       submitted=dates[0] if dates else None, rankedDate=dates[1] if dates else None)


def index(base, root, realm, run, dotnet):
    catalog = root / "tools" / "Catalog" / "bin" / "Release" / "net10.0" / "Catalog.dll"
    if not realm.is_file() or not (realm.parent / "files").is_dir() or not catalog.is_file():
        raise ValueError("Provide the closed lazer client.realm and build tools/Catalog first.")
    folder = base / "preview"
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        temp = Path(tmp)
        full, selected, ids = temp / "maps.jsonl", temp / "indexed.jsonl", temp / "4k.txt"
        library = temp / "library.zip"
        run(dotnet, catalog, realm, full)
        rows = read_catalog(full, all_keys=True)
        if len(rows) < 5:
            raise ValueError("Not enough native mania maps.")
        ids.write_text("\n".join(map(str, rows)), encoding="ascii")
        run(dotnet, catalog, realm, selected, ids, library, "--index")
        entries = list(catalogue_entries(read_catalog(selected, all_keys=True), realm.parent / "online.db"))
        with zipfile.ZipFile(library, "a", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("maps.json", json.dumps(entries, separators=(",", ":")))
        with zipfile.ZipFile(library) as archive:
            if archive.testzip() is not None:
                raise ValueError("Failed checks on the new index.")
        # Keep legacy readers on their original 4K catalogue. Both files contain
        # only hash references and metadata. The file store stays untouched.
        with zipfile.ZipFile(library) as source, zipfile.ZipFile(temp/"four.zip", "w", compression=zipfile.ZIP_DEFLATED) as four:
            four_rows = [m for m in entries if m["keys"] == 4]
            for sid in {m["set"] for m in four_rows}:
                four.writestr(f"{sid}.json", source.read(f"{sid}.json"))
            four.writestr("maps.json", json.dumps(four_rows, separators=(",", ":")))
        library.replace(folder / "mania.zip")
        (temp/"four.zip").replace(folder / "library.zip")
        (folder / "files-location.txt").write_text(str(realm.parent.resolve() / "files"), encoding="utf8")
        print("Indexed", len(entries), "mania charts, including", sum(e["status"] == 1 for e in entries), "Ranked.")


def select_candidates(rows, stable, name, existing=()):
    if not rows or "stars" not in rows[0]:
        raise ValueError("Run python duel.py index to update the old library.")
    return list(islice(local_order(rows, stable, name, existing), ghost.MAX_CANDIDATES))


def public_reader():
    if (os.name == "nt" or os.environ.get("DUEL_GUEST") == "1") and not os.getenv("OSU_PUBLIC_TOKEN"):
        from . import official_auth
        if not official_auth.access():
            if os.environ.get("DUEL_GUEST") == "1":
                raise RuntimeError("guest-login")
            if official_auth.application():
                official_auth.login(lambda message: print("STATUS", message, flush=True))
            else:
                official_auth.main()
            if not official_auth.access():
                raise ValueError("No authorization. Kept the previous challenge.")
    return ghost.Reader()


def refresh(base, player, index_replays):
    folder = base / "preview"
    out = folder / "ghost.json"
    prev = json.loads(out.read_text(encoding="utf8")) if out.is_file() else {}
    if player is None:
        player = prev.get("user")
    if not ghost.number(player, 2**32 - 1):
        raise ValueError("Choose a numeric --player ID.")
    if not (folder / "library.zip").is_file():
        raise ValueError("Run python duel.py index first.")
    with zipfile.ZipFile(folder / "library.zip") as archive:
        rows = json.loads(archive.read("maps.json"))
        matching = {(m["id"], m["checksum"].lower()) for m in rows if m["status"] == 1}
    old = [c["score"]["beatmap_id"] for c in prev.get("cards", [])] if prev.get("user") == player else []
    reader = public_reader()
    name, pp = profile(reader, player)
    cache_avatars(folder, [player])
    stable = Path(os.environ.get("DUEL_STABLE_SCORES", "C:/osu!/scores.db"))
    ids = select_candidates(rows, stable, name, old)
    if len(ids) < 20:
        raise ValueError("Not enough matching candidates. Kept the previous challenge.")
    print("Checking up to 50 candidates at a limited rate. This can take several minutes.", flush=True)
    records, skips = ghost.collect(reader, player, "mania4", ids, 50, matching, ranked_only=True)
    print(f"Verified {len(records)}. Skipped {dict(skips)}")
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staged = Path(tmp) / "ghost.json"
        write_challenge(staged, player, records, pp)
        index_replays(staged)
        staged.replace(out)
        staged.with_suffix(".ids").replace(out.with_suffix(".ids"))
    try:
        print("Updated metadata for", cache_sets(reader, folder, [s["beatmap"]["beatmapset_id"] for s, *_ in records]), "sets.")
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f"Using local metadata for any remaining maps ({type(exc).__name__}).")
    print("Challenge ready. Reopen Private Duel to load it.")
