"""Prepare a private development catalogue from installed charts. Never writes to lazer or MySQL."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3

from deck import MODES


def load_catalog(path):
    with path.open(encoding="utf8") as stream:
        for line in stream:
            row = json.loads(line)
            if type(row["id"]) is not int or not 0 < row["id"] < 2**24:
                raise ValueError("Invalid beatmap ID")
            if type(row["set"]) is not int or not 0 < row["set"] < 2**24:
                raise ValueError("Invalid set ID")
            if type(row["mode"]) is not int or row["mode"] not in range(4):
                raise ValueError("Invalid ruleset")
            if not re.fullmatch("[0-9a-fA-F]{64}", row["hash"]):
                raise ValueError("Invalid local file reference")
            if not re.fullmatch("[0-9a-fA-F]{32}", row["checksum"]):
                raise ValueError("Invalid checksum")
            for key in ("stars", "length", "bpm", "cs", "ar", "od", "hp"):
                if type(row[key]) not in (int, float) or not math.isfinite(row[key]):
                    raise ValueError(f"Invalid {key}")
            yield row


def inspect_file(root, row):
    key = row["hash"]
    path = root / key[0] / key[:2] / key
    if not path.is_file():
        return None
    raw = path.read_bytes()
    if hashlib.md5(raw, usedforsecurity=False).hexdigest() != row["checksum"].lower():
        return None
    header, sep, objects = raw.partition(b"[HitObjects]")
    version = re.search(rb"osu file format v(\d+)", header)
    if not sep or not version:
        return None
    circles = sliders = spinners = 0
    for line in objects.splitlines():
        if line.startswith(b"["):
            break
        parts = line.split(b",", 4)
        if len(parts) < 5 or not parts[3].strip().isdigit():
            continue
        kind = int(parts[3])
        if kind & 1:
            circles += 1
        elif kind & (2 | 128):
            sliders += 1
        elif kind & 8:
            spinners += 1
    return int(version[1]), circles, sliders, spinners


def sql_value(value):
    if value is None:
        return "NULL"
    if type(value) in (int, float):
        return str(value)
    if not value:
        return "''"
    return f"CONVERT(0x{value.encode('utf8').hex()} USING utf8mb4)"


def insert_batches(stream, table, fields, rows):
    # A collision aborts the import instead of changing any existing chart metadata.
    for start in range(0, len(rows), 200):
        stream.write(f"INSERT INTO {table} ({fields}) VALUES\n")
        stream.write(",\n".join("(" + ",".join(map(sql_value, values)) + ")" for values in rows[start:start + 200]))
        stream.write(";\n")


def build(args):
    shared = None
    if args.shared:
        shared = {(r["id"], r["checksum"].lower()) for r in load_catalog(args.shared)}
    sets = defaultdict(list)
    maps, difficulties = [], []
    modes = Counter()
    missing = 0
    with sqlite3.connect(args.online.resolve().as_uri() + "?mode=ro&immutable=1", uri=True) as db:
        for row in load_catalog(args.catalog):
            mode, cs = row["mode"], row["cs"]
            if not any(mode == m and (k == 0 or cs == k) for m, k in map(MODES.get, args.mode)):
                continue
            bid, sid, checksum = row["id"], row["set"], row["checksum"].lower()
            if shared is not None and (bid, checksum) not in shared:
                continue
            if row["stars"] < 0 or row["length"] <= 0:
                continue
            meta = db.execute("""
                SELECT b.filename, substr(b.last_update,1,19), substr(s.approved_date,1,19), substr(s.submit_date,1,19), b.approved
                FROM osu_beatmaps b JOIN osu_beatmapsets s USING (beatmapset_id)
                WHERE b.beatmap_id=? AND b.beatmapset_id=? AND b.approved IN (1,?) AND lower(b.checksum)=?
            """, (bid, sid, 4 if args.include_loved else 1, checksum)).fetchone()
            if not meta:
                continue
            info = inspect_file(args.files, row)
            if info is None:
                missing += 1
                continue
            version, circles, sliders, spinners = info
            filename, updated, ranked, submitted, status = meta
            seconds = round(row["length"] / 1000)
            stars = round(row["stars"], 6)
            maps.append((bid, sid, args.owner, (filename or "")[:150], checksum, row["version"][:80],
                         seconds, seconds, row["bpm"], mode, status, stars, row["hp"], cs, row["od"], row["ar"],
                         version, circles, sliders, spinners, circles + sliders + spinners, updated))
            difficulties.append((bid, mode, 0, stars))
            sets[sid].append((row, ranked, submitted, status))
            modes[f"mania {int(cs)}K" if mode == 3 else ["osu", "taiko", "catch"][mode]] += 1
    if not maps:
        raise ValueError("No installed difficulties matched the metadata, checksum and mode constraints.")
    set_rows = []
    for sid, members in sets.items():
        row, ranked, submitted, status = members[0]
        names = ",".join(f"{r['version']}@{r['mode']}" for r, *_ in members)
        set_rows.append((sid, args.owner, row["artist"][:80], row["title"][:80], row["author"][:80],
                         row["title"][:200], row["bpm"], status, ranked, submitted, len(members), names[:2048]))
    with args.out.open("w", encoding="utf8", newline="\n") as output:
        output.write("-- Private test metadata only. Import once into an empty catalogue. Stop on any SQL error.\n")
        output.write("START TRANSACTION;\n")
        insert_batches(output, "osu_beatmapsets", "beatmapset_id,user_id,artist,title,creator,displaytitle,bpm,approved,"
                       "approved_date,submit_date,versions_available,difficulty_names", set_rows)
        insert_batches(output, "osu_beatmaps", "beatmap_id,beatmapset_id,user_id,filename,checksum,version,total_length,"
                       "hit_length,bpm,playmode,approved,difficultyrating,diff_drain,diff_size,diff_overall,diff_approach,"
                       "osu_file_version,countNormal,countSlider,countSpinner,countTotal,last_update", maps)
        insert_batches(output, "osu_beatmap_difficulty", "beatmap_id,mode,mods,diff_unified", difficulties)
        output.write("COMMIT;\n")
    print(f"Eligible={len(maps)}, sets={len(sets)}, unavailable files={missing}, by mode={dict(modes)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--shared", type=Path, help="Optional second player's catalogue. Keep matching IDs and checksums only.")
    parser.add_argument("--files", type=Path, required=True, help="The first player's lazer files directory")
    parser.add_argument("--online", type=Path, required=True, help="online.db metadata snapshot")
    parser.add_argument("--include-loved", action="store_true", help="Include Loved for lists and replay decks")
    parser.add_argument("--owner", type=int, default=3, help="Existing private placeholder owner ID")
    parser.add_argument("--mode", choices=MODES, nargs="+", default=list(MODES))
    parser.add_argument("--out", type=Path, required=True)
    opts = parser.parse_args()
    try:
        build(opts)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
