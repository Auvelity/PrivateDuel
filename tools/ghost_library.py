"""One read-only Ghost worker. Never pass official credentials to the game or the host."""
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import lzma
import os
import re
from pathlib import Path
import struct
import subprocess
import time
from types import SimpleNamespace
import zipfile

from .ghost import Reader, read_score, MAX_CANDIDATES, number, PREVIEW_MODS
from .preview import public_reader
from .preview_avatars import cache_avatars, cache_region
from .preview_candidates import balanced, stable_history
from .preview_ghost import make_card, save_deck
from .preview_metadata import cache_sets

RECHECK = 20 * 3600
LIFETIME = 24 * 3600
BATCH = 25
BAD_CARD = (KeyError, AttributeError, TypeError, ValueError, OverflowError, lzma.LZMAError, struct.error)


def status(message):
    print("STATUS", message, flush=True)


def allowance(reader):
    budget = reader.download_budget
    if "x-ratelimit-limit" in budget and "x-ratelimit-remaining" in budget:
        return f"  ·  下载余量 {budget['x-ratelimit-remaining']}/{budget['x-ratelimit-limit']}"
    return ""


@contextmanager
def exclusive(folder):
    """One writer per profile. Closing the file also releases the lock after a crash."""
    with (folder / ".ghost.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("busy") from None
        yield


def read(path):
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf8"))


def destination(folder, uid, keys, pool, mod):
    if (keys, pool, mod) != (4, 1, "NM"):
        return folder / "variants" / f"{uid}-{keys}-{pool}-{mod}.json"
    own = folder / "ghost.json"
    return own if read(own).get("user") == uid else folder / "opponents" / f"{uid}.json"


def choice(card):
    return card.get("keys", 4), card["status"], card.get("mod", "NM")


def mod_group(mod):
    return "NM" if mod == "MR" else mod


def check_group(reader, uid, bid, rows, settings, old):
    # Never reinterpret replay inputs. Check the actual mod's board and keep that
    # mod on the card for the lazer replay reader, even when playing unmirrored.
    keys, pool, group = settings
    variants = ("NM", "MR") if group == "NM" else (group,)
    if old and choice(old)[2] == "MR":
        variants = ("MR", "NM")
    for mod in variants:
        result = check(reader, uid, bid, rows, (keys, pool, mod), old)
        if result:
            return result
    return None


def due(card, now):
    return not 0 <= now - card.get("verified", 0) < RECHECK


def catalog(folder):
    archive = folder / "mania.zip"
    if not archive.exists():
        archive = folder / "library.zip"
    rows = {}
    stable = folder / "stable-index.json"
    if stable.is_file():
        rows.update({r["id"]: r for r in json.loads(stable.read_text("utf-8"))["maps"] if r["status"] in (1, 4)})
    if archive.is_file():
        with zipfile.ZipFile(archive) as z:
            rows.update({r["id"]: r for r in json.loads(z.read("maps.json")) if r["status"] in (1, 4)})
    return rows


def check(reader, uid, bid, rows, settings, old):
    keys, pool, mod = settings
    row = rows.get(bid)
    if not row or (row.get("keys", 4), row["status"]) != (keys, pool):
        return None
    try:
        s, pos = read_score(reader, uid, bid, "mania4", {(bid, row["checksum"].lower())},
                            ranked_only=pool == 1, keys_override=keys, mod=mod)
        if s["beatmap"]["ranked"] != pool or s["beatmap"]["beatmapset_id"] != row["set"]:
            return None
        raw = None
        if old and old["score"]["id"] == s["id"]:
            try:
                cached = base64.b64decode(old["replay"], validate=True)
                if hashlib.sha256(cached).hexdigest() == old["sha256"]:
                    raw = cached
            except (KeyError, ValueError):
                pass
        if raw is None:
            raw = reader(f"scores/{s['id']}/download", replay=True)
        checked = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        return make_card(uid, (s, pos, raw, checked), keys=keys, status=pool, mod=mod)
    except BAD_CARD:
        # A missing position, wrong mode, changed map or unverifiable replay is never playable.
        return None


def publish(path, uid, name, pp, cards):
    if cards:
        save_deck(path, uid, name, list(cards.values()), pp, minimum=1)
    elif path.exists():
        # Allow even the last invalid card to be withdrawn. Leave unrelated decks alone.
        temp = path.with_suffix(".empty")
        temp.write_text(json.dumps(dict(user=uid, name=name, pp=pp, cards=[])), encoding="utf8")
        temp.replace(path)
        path.with_suffix(".ids").write_text("", encoding="ascii")


def ready(folder, card):
    return (0 <= time.time() - card["verified"] < LIFETIME and
            (folder / "replay-scores-v2" / (card["sha256"] + ".json")).is_file())


def index(folder, path, cards, index_replays):
    if cards and any(not ready(folder, c) for c in cards.values() if 0 <= time.time()-c["verified"] < LIFETIME):
        status("正在静音读取回放，生成实时排行榜数据 …")
        try:
            index_replays(path)
        except subprocess.CalledProcessError:
            # Valid timelines from other charts remain usable even when one file failed.
            status("部分回放无法判分，已排除对应谱面")
    return sum(ready(folder, c) for c in cards.values())


def maintain(folder, index_replays, focus=None):
    """Recheck a bounded slice, leaving room for a manual search between slices."""
    now = time.time()
    paths = [folder / "ghost.json", *sorted((folder / "opponents").glob("*.json")),
             *sorted((folder / "variants").glob("*.json"))]
    queue = []
    for path in paths:
        try:
            data = read(path)
            uid = data.get("user")
            if not number(uid, 2**31-1):
                continue
            times = [c["verified"] for c in data["cards"] if due(c, now)]
            if times:
                keys, pool, mod = choice(data["cards"][0])
                selected = (focus is not None and uid == focus.player and keys == focus.keys and
                            pool in (1, 4) and (pool & focus.pool) and mod_group(mod) == mod_group(focus.mod))
                expired = min(times) <= now - LIFETIME
                queue.append((not expired, not selected, min(times), path, len(times)))
        except BAD_CARD:
            continue
    if not queue:
        return
    try:
        reader = Reader()
    except ValueError:
        status("自动复核需要授权，请输入玩家 ID 并点搜索")
        return
    rows = catalog(folder)
    total = sum(item[-1] for item in queue)
    done = 0
    for _, _, _, path, _ in sorted(queue):
        d = read(path)
        uid = d["user"]
        cards = {c["score"]["beatmap_id"]: c for c in d["cards"][:MAX_CANDIDATES]}
        changed = False
        try:
            for bid, old in sorted(cards.items(), key=lambda pair: pair[1]["verified"]):
                if not due(old, now):
                    continue
                keys, pool, mod = choice(old)
                if not (number(keys, 10) and pool in (1, 4) and mod in PREVIEW_MODS):
                    continue
                if done % 5 == 0:
                    status(f"自动复核 {d['name']}    ·    待检查 {total-done} 张")
                current = check(reader, uid, bid, rows, (keys, pool, mod), old)
                if current is None:
                    cards.pop(bid)
                else:
                    cards[bid] = current
                changed = True
                done += 1
                if done % 5 == 0 and done < BATCH:
                    publish(path, uid, d["name"], d.get("pp"), cards)
                    print("UPDATED", flush=True)
                if done == BATCH:
                    break
        finally:
            if changed:
                publish(path, uid, d["name"], d.get("pp"), cards)
                index(folder, path, cards, index_replays)
        if done >= BATCH:
            break
    if 0 < done < total:
        status(f"已复核 {done} 张    ·    还剩 {total-done} 张")
        print("MORE", flush=True)
    else:
        status("榜位和回放已复核    ·    每张牌有效 24 小时")


def hints(reader, folder, uid, rows, exclude, settings, name):
    """Candidate sources are hints only. Every chart must also pass the personal board check."""
    stars = {bid: r["stars"] for bid, r in rows.items() if bid not in exclude and r.get("stars", 0) > 0}
    if not stars:
        return
    if settings == (4, 1, "NM"):
        # A hint only saves discovery work. Every play is still checked against the personal board.
        cached = read(folder / "research" / "shortlist" / f"{uid}.json")
        if 0 <= time.time() - cached.get("ts", 0) < LIFETIME:
            shortlist = set(cached.get("ids", [])) & stars.keys()
            yield from balanced(shortlist, stars)
            for bid in shortlist:
                stars.pop(bid)
            if not stars:
                return
    stable = Path(os.environ.get("DUEL_STABLE_SCORES", "C:/osu!/scores.db"))
    try:
        known, _ = stable_history(stable, name, {rows[i]["checksum"].lower(): i for i in stars},
                                  mod_bits=PREVIEW_MODS[settings[2]])
        if settings[2] == "NM":
            mirrored, _ = stable_history(stable, name, {rows[i]["checksum"].lower(): i for i in stars},
                                         mod_bits=PREVIEW_MODS["MR"])
            known.update(mirrored)
    except (OSError, *BAD_CARD):
        known = set()
    boards = folder / "opponents" / "boards.jsonl"
    if settings == (4, 1, "NM") and boards.exists():
        for line in boards.read_text(encoding="ascii").splitlines():
            try:
                b = json.loads(line)
                if uid in b["users"] and b["id"] in stars:
                    known.add(b["id"])
            except BAD_CARD:
                continue

    def ids(route):
        result = reader(f"users/{uid}/{route}") or []
        return {r.get("beatmap_id") or (r.get("beatmap") or {}).get("id") for r in result if isinstance(r, dict)} & stars.keys()

    recent = ids("scores/recent?mode=mania&limit=100&legacy_only=0")
    if settings == (4, 1, "NM"):
        known.update(ids("scores/firsts?mode=mania&limit=100&legacy_only=0"))
    popular = ids("beatmapsets/most_played?limit=100")
    if len(known | recent | popular) < 60:
        popular |= ids("beatmapsets/most_played?limit=100&offset=100")
    best = ids("scores/best?mode=mania&limit=100&legacy_only=0") if settings[1] == 1 else set()
    # Give the local board sample, recent scores and most-played charts priority. Reserve
    # only a few slots for the top list. Rotate failed checks between successive searches.
    played = {bid for bid in stars if rows[bid].get("played")}
    likely = (known | recent | popular) - best
    random_pool = set(stars) - best - likely
    strong = iter(balanced(likely, stars))
    personal = iter(balanced(played & random_pool, stars))
    other = iter(balanced(random_pool - played, stars))
    elite = iter(balanced(best, stars))
    for i in range(100):
        advanced = False
        for source in (strong, strong, strong, strong, strong, strong, strong, personal, personal, other):
            bid = next(source, None)
            if bid is not None:
                advanced = True
                yield bid
        if i < 6:
            bid = next(elite, None)
            if bid is not None:
                yield bid
        if not advanced and i >= 5:
            break


def search(folder, args, index_replays, *, shared_reader=None, additions=MAX_CANDIDATES, lookups=96):
    uid, settings = args.player, (args.keys, args.pool, mod_group(args.mod))
    if args.pool not in (1, 4):
        raise ValueError("Ghost requires a Ranked or Loved board")
    if not number(uid, 2**31 - 1) or uid == 1:
        status("请填写有效的数字玩家 ID")
        return
    rows = {i: r for i, r in catalog(folder).items() if (r.get("keys", 4), r["status"]) == settings[:2]}
    if not rows:
        status("当前键数和图池没有本机谱面，请更换筛选")
        return
    target = destination(folder, uid, *settings)
    d = read(target)
    cards = {c["score"]["beatmap_id"]: c for c in d.get("cards", [])[:MAX_CANDIDATES]
             if choice(c)[:2] == settings[:2] and mod_group(choice(c)[2]) == settings[2]
             and c["score"]["beatmap_id"] in rows and c["score"]["user_id"] == uid
             and c["checksum"].lower() == rows[c["score"]["beatmap_id"]]["checksum"].lower()}
    status("正在读取玩家资料，授权过期时请完成官网验证 …")
    try:
        reader = shared_reader if shared_reader is not None else public_reader()
    except ValueError:
        status("未完成授权，已保留原有牌库")
        return
    profile = reader(f"users/{uid}/mania?key=id")
    if not profile or profile.get("id") != uid or profile.get("is_bot") or profile.get("is_deleted"):
        status("未找到可用的玩家资料，请核对数字 ID")
        return
    name = profile["username"]
    cache_region(folder, uid, profile.get("country_code"))
    variants = (profile.get("statistics") or {}).get("variants") or []
    pp = next((v["pp"] for v in variants if v.get("variant") == f"{args.keys}k"), None)
    cache_avatars(folder, [uid])
    now = time.time()
    misses = target.with_suffix(".nm-mr.misses" if settings[2] == "NM" else ".misses")
    failed = {int(b): t for b, t in read(misses).items() if 0 <= now - t < LIFETIME}
    count = 0
    try:
        for bid, old in list(cards.items()):
            if not due(old, now):
                continue
            status(f"正在复核 {name}    ·    {count+1} 张")
            current = check_group(reader, uid, bid, rows, settings, old)
            if current is None:
                cards.pop(bid)
                failed[bid] = int(time.time())
            else:
                cards[bid] = current
            count += 1
        goal = min(len(cards) + additions, MAX_CANDIDATES)
        if len(cards) < goal:
            status(f"正在从本机查找 {name} 的有榜回放 …")
            candidates = hints(reader, folder, uid, rows, cards.keys() | failed.keys(), settings, name)
            for i, bid in enumerate(candidates):
                status(f"查榜 {i+1}/{lookups}  ·  已核验 {len(cards)}/50" + allowance(reader))
                card = check_group(reader, uid, bid, rows, settings, None)
                if card is None:
                    failed[bid] = int(time.time())
                else:
                    cards[bid] = card
                    if len(cards) % 5 == 0:
                        publish(target, uid, name, pp, cards)
                        if len(cards) == 5:
                            index(folder, target, cards, index_replays)
                            print("UPDATED", flush=True)
                if reader.download_budget.get("x-ratelimit-remaining") == "0":
                    raise RuntimeError("Replay quota exhausted")
                if i + 1 >= lookups or len(cards) >= goal:
                    break
    finally:
        target.parent.mkdir(exist_ok=True, parents=True)
        publish(target, uid, name, pp, cards)
        pending = misses.with_suffix(".misses-pending")
        pending.write_text(json.dumps(failed), encoding="ascii")
        pending.replace(misses)
        count = index(folder, target, cards, index_replays)
    if count:
        print("UPDATED", flush=True)
        if shared_reader is None:
            status(f"已就绪 {count} 张，正在补全谱面信息 …")
            cache_sets(reader, folder, [rows[i]["set"] for i in cards])
    status(f"{name}  ·  {count} 张可用" + ("  ·  不足 5 张，可再搜索" if count < 5 else "") + allowance(reader))


def expand(folder, index_replays):
    """One user-initiated refill of local 4K opponents, sharing a single request and replay budget."""
    plan = read(folder / "ghost-expansion.json")
    priority = plan.get("priority", [])
    queue = []
    for path in sorted((folder / "opponents").glob("*.json")):
        data = read(path)
        uid = data.get("user")
        if not number(uid, 2**31 - 1) or path.stem != str(uid):
            continue
        usable = sum(ready(folder, card) for card in data.get("cards", []))
        if usable < MAX_CANDIDATES:
            queue.append((priority.index(uid) if uid in priority else len(priority), usable, uid))
    if not queue:
        status("当前本机 4K 对手没有需要补充的牌库")
        return
    try:
        reader = Reader()  # Existing local grant only. Never open an interactive login in a batch.
    except ValueError:
        status("请先在游戏内授权，再继续补牌。原有牌库已保留")
        return
    for _, count, uid in sorted(queue)[:20]:
        args = SimpleNamespace(player=uid, keys=4, pool=1, mod="NM")
        extra = 10 if uid in priority else 5
        status(f"补充 4K 对手 #{uid}    ·    当前可用 {count} 张")
        search(folder, args, index_replays, shared_reader=reader, additions=extra, lookups=32)
        if reader.download_budget.get("x-ratelimit-remaining") == "0":
            break
    status("本轮补牌结束，已保存到本机" + allowance(reader))


def sync(folder: Path, args, index_replays):
    try:
        with exclusive(folder):
            if args.action == "auto-ghost":
                maintain(folder, index_replays, args)
            elif args.action == "expand":
                expand(folder, index_replays)
            elif args.pool == 5:
                # Both boxes share one grant, throttle and replay budget. Preserve
                # separate files so selecting one category never replaces the other.
                reader = public_reader()
                for pool in (1, 4):
                    part = SimpleNamespace(**{**vars(args), "pool": pool})
                    status("正在更新 " + ("Ranked" if pool == 1 else "Loved") + " 回放牌 …")
                    search(folder, part, index_replays, shared_reader=reader, additions=25, lookups=48)
                    if reader.download_budget.get("x-ratelimit-remaining") == "0":
                        break
            else:
                search(folder, args, index_replays)
    except RuntimeError as e:
        msg = str(e)
        if "HTTP 429" in msg or "quota" in msg:
            delay = re.search(r"Retry after (\d+) seconds", msg)
            when = f"{max(1, (int(delay[1])+59)//60)} 分钟后" if delay else "稍后"
            status(f"官网已限流，进度已保存，{when}再继续补牌")
        elif "HTTP 401" in msg or "HTTP 403" in msg:
            status("官网拒绝了本次访问，请检查授权和回放权限")
        elif msg == "busy":
            status("已有回放任务正在运行，请稍后重试")
            if args.action == "auto-ghost":
                print("BUSY", flush=True)
        elif msg == "guest-login":
            status("请先点「授权」连接你的 osu! 账号")
        else:
            status("本次查询中断，已保留核验进度")
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError):
        status("检查官网连接、授权或本地索引后重试")
