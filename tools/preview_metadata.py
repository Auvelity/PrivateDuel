"""Minimise public set responses to the fields used in the native warmup."""
import json
from pathlib import Path
import time

SET_FIELDS = ("submitted_date", "ranked_date", "last_updated", "genre", "language", "ratings",
              "source", "tags", "favourite_count", "play_count", "related_tags")
MAP_FIELDS = ("count_circles", "count_sliders", "count_spinners", "playcount", "passcount",
              "failtimes", "top_tag_ids", "owners", "bpm", "hit_length")


def cache_sets(reader, folder, set_ids):
    directory = Path(folder) / "metadata"
    directory.mkdir(parents=True, exist_ok=True)
    saved = 0
    for sid in dict.fromkeys(set_ids):
        if type(sid) is not int or sid <= 0:
            continue
        dest = directory / f"{sid}.json"
        if dest.exists() and 0 <= time.time() - dest.stat().st_mtime < 86400:
            continue
        result = reader(f"beatmapsets/{sid}")
        if not result or result.get("id") != sid or result.get("deleted_at"):
            continue
        fields = {k: result[k] for k in SET_FIELDS if result.get(k) is not None}
        maps = {str(b["id"]): {"checksum": b["checksum"], "stats": {
                    k: b[k] for k in MAP_FIELDS if b.get(k) is not None}}
                for b in result.get("beatmaps", []) if b.get("mode_int") == 3 and 1 <= (b.get("cs") or 0) <= 10
                and b.get("beatmapset_id") == sid and b.get("checksum") and not b.get("convert")}
        if not maps:
            continue
        temp = dest.with_suffix(".pending")
        temp.write_text(json.dumps(dict(id=sid, fields=fields, maps=maps), separators=(",", ":")), encoding="utf8")
        temp.replace(dest)
        saved += 1
    return saved
