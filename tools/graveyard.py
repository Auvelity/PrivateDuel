"""Classify only local unlisted charts. Stable's Pending flag is not evidence of Graveyard."""
import json
from pathlib import Path
import time
from urllib.parse import urlencode
import zipfile

from .ghost import Reader
from .ghost_library import read, status


def unknown_charts(folder: Path, keys: int):
    charts = {r["id"]: r for r in read(folder / "stable-index.json").get("maps", [])}
    archive = folder / "mania.zip"
    if not archive.exists():
        archive = folder / "library.zip"
    if archive.is_file():
        with zipfile.ZipFile(archive) as z:
            for row in json.loads(z.read("maps.json")):
                bid = row["id"]
                if row["status"] in (1, 4, -2) or charts.get(bid, {}).get("status") not in (1, 4):
                    charts[bid] = row
    return {bid: row for bid, row in charts.items() if bid > 0 and row["status"] == 0
            and row.get("keys", 4) == keys and row["set"] > 0 and len(row["checksum"]) == 32}


def matches(row, result):
    return (result.get("id") == row["id"] and result.get("beatmapset_id") == row["set"]
            and result.get("mode_int") == 3 and result.get("cs") == row.get("keys", 4)
            and result.get("ranked") == -2 and result.get("status") == "graveyard"
            and not result.get("convert") and not result.get("deleted_at")
            and str(result.get("checksum", "")).lower() == row["checksum"].lower())


def classify(folder: Path, keys: int, reader=None):
    if keys not in (4, 6, 7):
        raise ValueError("Unknown key mode")
    rows = unknown_charts(folder, keys)
    target = folder / f"graveyard-{keys}.json"
    cache = read(target)
    now = time.time()
    todo = []
    for bid, row in rows.items():
        old = cache.get(str(bid), {})
        if (old.get("checksum") != row["checksum"].lower() or old.get("set") != row["set"]
                or not 0 <= now - old.get("checked", 0) < 7 * 86400):
            todo.append(bid)
    if todo and reader is None:
        try:
            reader = Reader()
        except ValueError:
            status("请先授权再补全分类，本机已识别的 Graveyard 仍可用")
            return
    for i in range(0, len(todo), 50):
        batch = todo[i:i + 50]
        result = reader("beatmaps?" + urlencode({"ids[]": batch}, doseq=True))
        if not isinstance(result, dict) or not isinstance(result.get("beatmaps"), list):
            raise ValueError("Beatmap response incomplete")
        found = {b["id"]: b for b in result["beatmaps"] if isinstance(b, dict) and b.get("id") in batch}
        for bid in batch:
            row = rows[bid]
            cache[str(bid)] = dict(checksum=row["checksum"].lower(), set=row["set"], checked=int(time.time()),
                                   graveyard=matches(row, found.get(bid, {})))
        temporary = target.with_suffix(".pending")
        temporary.write_text(json.dumps(cache, separators=(",", ":")), encoding="ascii")
        temporary.replace(target)
        status(f"核对 {keys}K 谱面分类    ·    {i+len(batch)} / {len(todo)}    ·    可取消")
    n = sum(cache[str(bid)]["graveyard"] for bid in rows)
    status(f"{keys}K 分类已核对，额外识别 {n} 张 Graveyard")
