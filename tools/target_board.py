"""Select real standings from the official single-chart board. No replay download."""
import json
from pathlib import Path
import time
from urllib.parse import urlencode

from .ghost import number
from .ghost_library import catalog, status
from .preview import public_reader


def extract(score, bid):
    if not isinstance(score, dict) or not (
        score.get("ruleset_id") == 3 and score.get("beatmap_id") == bid and score.get("passed") is True
        and number(score.get("total_score"), 1_000_000) and number(score.get("max_combo"), 1_000_000)
        and type(score.get("accuracy")) in (int, float) and 0 <= score["accuracy"] <= 1
        and score.get("rank") in ("X", "S", "A", "B", "C", "D")
    ):
        return None
    if not all(isinstance(score.get(k), dict) and score[k] and
               all(type(n) is int and 0 <= n <= 1_000_000 for n in score[k].values())
               for k in ("statistics", "maximum_statistics")):
        return None
    # Retain only the selected row. A public ID and display name are sufficient for the results screen.
    entry = {key: score[key] for key in ("ruleset_id", "beatmap_id", "passed", "total_score", "rank",
            "accuracy", "max_combo", "statistics", "maximum_statistics", "total_score_without_mods") if key in score}
    player = score.get("user")
    if isinstance(player, dict):
        uid, name = player.get("id"), player.get("username")
        if (number(uid, 2**31-1) and uid > 1 and score.get("user_id", uid) == uid and
                isinstance(name, str) and name.isprintable() and 0 < len(name.strip()) <= 30):
            entry.update(user_id=uid, user=dict(id=uid, username=name))
    return entry


def standings(reader, route, mode):
    if mode != "NM-MR":
        suffix = "" if mode == "ALL" else f"&mods%5B%5D={mode}"
        return (reader(route + suffix) or {}).get("scores")
    # Independent single-mod boards. Either one alone cannot establish the group's rank.
    best = {}
    for mod in ("NM", "MR"):
        scores = (reader(route + f"&mods%5B%5D={mod}") or {}).get("scores")
        if not isinstance(scores, list):
            return None
        for score in scores:
            uid = score.get("user_id")
            if not number(uid, 2**31-1) or not number(score.get("total_score"), 1_000_000):
                return None
            if uid not in best or score["total_score"] > best[uid]["total_score"]:
                best[uid] = score
    # Prefer earlier records in a tie, then the public score ID for determinism.
    return sorted(best.values(), key=lambda s: (-s["total_score"], s.get("ended_at") or "", s.get("id") or 0))


def boards(folder: Path, args):
    if args.rank not in range(1, 101):
        raise ValueError("Invalid board rank")
    rows = catalog(folder)
    ids = list(dict.fromkeys(int(i) for i in args.maps.split(",")))
    if not 1 <= len(ids) <= 75 or any(i not in rows or not number(i, 2**31-1) or
            rows[i].get("keys", 4) != args.keys or rows[i]["status"] not in (1, 4)
            or not (rows[i]["status"] & args.pool) for i in ids):
        raise ValueError("Invalid local candidate list")
    mode = ("NM-MR" if args.mod in ("NM", "MR") else args.mod) if args.same else "ALL"
    directory = folder / "targets"
    directory.mkdir(exist_ok=True)
    targets = {}
    unknown = []
    checked = 0
    goal = min(50, len(ids))

    def output():
        print("PROGRESS", checked, len(ids), len(targets), goal, flush=True)

    def cache(bid):
        return directory / f"{bid}-{mode}-rank{args.rank}.json"

    for bid in ids:
        path = cache(bid)
        if path.is_file():
            try:
                old = json.loads(path.read_text("utf8"))
                if (old["checksum"] == rows[bid]["checksum"] and 0 <= time.time()-old["checked"] < 3600
                        and old["pool"] == rows[bid]["status"] and old["keys"] == args.keys and old["mode"] == mode and old["rank"] == args.rank):
                    valid = extract(old["score"], bid)
                    if valid and old.get("format") != 2:
                        valid = None  # Refresh pre-profile cache entries on first use.
                    if valid:
                        targets[bid] = valid
                    if valid or old["score"] is None:
                        checked += 1
                        if len(targets) == goal:
                            break
                        continue
            except (OSError, KeyError, ValueError, TypeError):
                pass
        unknown.append(bid)
    output()
    if len(targets) < goal and unknown:
        status(f"正在核对本机谱面    ·    目标 #{args.rank}")
        reader = public_reader()
        for first in range(0, len(unknown), 50):
            batch = unknown[first:first+50]
            response = reader("beatmaps?" + urlencode({"ids[]": batch}, doseq=True)) or {}
            allowed = {b.get("id") for b in response.get("beatmaps", []) if b.get("id") in rows and
                       b.get("beatmapset_id") == rows[b["id"]]["set"] and b.get("ranked") == rows[b["id"]]["status"] and
                       b.get("mode_int") == 3 and b.get("cs") == args.keys and not b.get("convert") and
                       not b.get("deleted_at") and str(b.get("checksum", "")).lower() == rows[b["id"]]["checksum"].lower()}
            for bid in batch:
                if bid in allowed:
                    route = f"beatmaps/{bid}/scores?mode=mania&legacy_only=0&type=global&limit={args.rank}"
                    board = standings(reader, route, mode)
                    if isinstance(board, list):
                        # Never compact, re-sort or substitute the last result on a short leaderboard.
                        entry = extract(board[args.rank-1], bid) if len(board) >= args.rank else None
                        data = dict(format=2, score=entry, rank=args.rank, checked=int(time.time()), checksum=rows[bid]["checksum"],
                                    keys=args.keys, pool=rows[bid]["status"], mode=mode)
                        path = cache(bid)
                        temp = path.with_suffix(".pending")
                        temp.write_text(json.dumps(data), encoding="ascii")
                        temp.replace(path)
                        if entry:
                            targets[bid] = entry
                checked += 1
                output()
                if len(targets) == goal:
                    break
            if len(targets) == goal:
                break
    if len(targets) < 5 and not getattr(args, "mixed", False):
        status(f"仅 {len(targets)} 张有 #{args.rank} 成绩，请减小名次数字或换全榜")
    else:
        payload = targets if args.details else {bid: item["total_score"] for bid, item in targets.items()}
        print("BOARD", json.dumps(payload, separators=(",", ":")), flush=True)
