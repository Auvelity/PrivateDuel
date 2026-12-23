"""Create a private, time-limited 4K challenge for the Windows preview."""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from itertools import islice
import zipfile

if __package__:
    from .ghost import Reader, collect, local_catalog, validate_board, validate_replay, MINIMUM, MAX_CANDIDATES
    from .preview_candidates import local_order
    from .preview_metadata import cache_sets
else:
    from ghost import Reader, collect, local_catalog, validate_board, validate_replay, MINIMUM, MAX_CANDIDATES
    from preview_candidates import local_order
    from preview_metadata import cache_sets


def make_card(player, record, *, keys=4, status=1, mod="NM"):
    s, pos, raw, checked = record
    validate_board({"position": pos, "score": s}, player, s["beatmap_id"], "mania4", keys_override=keys, mod=mod)
    if status not in (1,4) or s["beatmap"]["ranked"] != status:
        return None
    validate_replay(raw, s, mod=mod)
    stamp = datetime.strptime(checked, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    if not 0 <= datetime.now(timezone.utc).timestamp() - stamp < 86400:
        return None
    payload = {k: s[k] for k in ("id", "user_id", "beatmap_id", "total_score", "max_combo", "accuracy",
                                  "ruleset_id", "rank", "passed", "statistics", "maximum_statistics")}
    return dict(score=payload, position=pos, checksum=s["beatmap"]["checksum"], status=status, keys=keys, mod=mod,
                verified=int(stamp), sha256=hashlib.sha256(raw).hexdigest(), replay=base64.b64encode(raw).decode("ascii"))


def save_deck(out, player, name, cards, pp=None, *, minimum=MINIMUM):
    if (not 1 <= minimum <= MAX_CANDIDATES or len(cards) > MAX_CANDIDATES or
            len({c["score"]["beatmap_id"] for c in cards}) < minimum):
        raise ValueError("Too few replay-backed cards for a challenge.")
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_name(out.name+".pending")
    temp.write_text(json.dumps(dict(user=player, name=name, pp=pp, cards=cards)), encoding="utf8")
    temp.replace(out)
    if out.suffix == ".json":
        out.with_suffix(".ids").write_text("\n".join(str(c["score"]["beatmap_id"]) for c in cards), encoding="ascii")


def write_challenge(out, player, records, pp=None, *, minimum=MINIMUM):
    cards = [c for record in records if (c := make_card(player, record)) is not None]
    save_deck(out, player, records[0][0]["user"]["username"] if records else "", cards, pp, minimum=minimum)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--player", type=int, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--catalog", type=Path, required=True)
    p.add_argument("--target", type=int, default=36)
    p.add_argument("--ids", type=Path)
    args = p.parse_args()
    reader = Reader()
    if args.ids:
        ids = list(map(int, args.ids.read_text().splitlines()))
    else:
        with zipfile.ZipFile(args.out.parent / "library.zip") as z:
            rows = json.loads(z.read("maps.json"))
        profile = reader(f"users/{args.player}/mania?key=id")
        stable = Path(os.environ.get("DUEL_STABLE_SCORES", "C:/osu!/scores.db"))
        ids = list(islice(local_order(rows, stable, (profile or {}).get("username"), []), MAX_CANDIDATES))
    records, skips = collect(reader, args.player, "mania4", ids, args.target, local_catalog(args.catalog, "mania4"), ranked_only=True)
    print("Verified", len(records), "Skipped", dict(skips))
    write_challenge(args.out, args.player, records)
    cache_sets(reader, args.out.parent, [s["beatmap"]["beatmapset_id"] for s, *_ in records])
