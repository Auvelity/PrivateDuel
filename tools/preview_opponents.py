"""Find and maintain a small, local 4K roster from a sample of installed Ranked boards."""
import base64
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import lzma
import random
import time
import zipfile

from .ghost import Reader, collect, read_score, MINIMUM, MAX_CANDIDATES, number
from .preview_avatars import cache_avatars
from .preview_candidates import balanced
from .preview_ghost import make_card, save_deck
from .preview_metadata import cache_sets


MIN_DECK = 10


def ranked(folder):
    with zipfile.ZipFile(folder / "library.zip") as z:
        return {c["id"]: c for c in json.loads(z.read("maps.json")) if c["status"] == 1 and c.get("stars", 0) > 0}


def sample(rows, limit=100, seed=None):
    """One difficulty per set, round-robin over low, medium and high star bands."""
    rng = random.Random(seed)
    groups = defaultdict(list)
    for bid, r in rows.items():
        if 1.7 <= r["stars"] <= 7.8:
            groups[min(6, max(2, int(r["stars"])))].append(bid)
    for group in groups.values():
        rng.shuffle(group)
    seen = set()
    while len(seen) < limit and any(groups.values()):
        for band in (3, 5, 4, 2, 6):
            while groups[band]:
                bid = groups[band].pop()
                sid = rows[bid]["set"]
                if sid not in seen:
                    yield bid
                    seen.add(sid)
                    break
            if len(seen) >= limit:
                return


def read_board(reader, bid):
    response = reader(f"beatmaps/{bid}/scores?mode=mania&mods%5B%5D=NM&legacy_only=0")
    if not response:
        return []
    return list(dict.fromkeys(s["user_id"] for s in response["scores"]
                if s.get("has_replay") and s.get("passed") and s.get("beatmap_id") == bid and s.get("ruleset_id") == 3
                and not (s.get("user") or {}).get("is_bot") and all(m["acronym"] == "CL" for m in s["mods"])))


def four_k_pp(stats):
    return next((float(v["pp"]) for v in (stats or {}).get("variants", []) if v["variant"] == "4k"), None)


def profile(reader, uid):
    p = reader(f"users/{uid}/mania?key=id")
    if not p or p["id"] != uid:
        raise ValueError(f"No mania profile for {uid}.")
    return p["username"], four_k_pp(p["statistics"])


def _stored_cards(file, uid, catalog, now, *, expired):
    if not file.is_file():
        return {}
    previous = json.loads(file.read_text(encoding="utf8"))
    if previous["user"] != uid:
        return {}
    found = {}
    for c in previous["cards"][:MAX_CANDIDATES]:
        s = c["score"]
        age = now - c["verified"]
        if (age < 0 or (age >= 86400) != expired or c["status"] != 1 or c["position"] <= 0 or
                s["user_id"] != uid or s["ruleset_id"] != 3 or not s["passed"] or
                (s["beatmap_id"], c["checksum"].lower()) not in catalog):
            continue
        try:
            raw = base64.b64decode(c["replay"], validate=True)
        except ValueError:
            continue
        if 48 < len(raw) <= 4194304 and raw[0] == 3 and hashlib.sha256(raw).hexdigest() == c["sha256"]:
            found[s["beatmap_id"]] = c
    return found


def current_cards(file, uid, catalog, now):
    return _stored_cards(file, uid, catalog, now, expired=False)


def recheck(reader, uid, bid, catalog, card):
    """An old recording is only a candidate. Always re-read the player's official board."""
    score, pos = read_score(reader, uid, bid, "mania4", catalog, ranked_only=True)
    if score["id"] != card["score"]["id"]:
        return None
    raw = base64.b64decode(card["replay"], validate=True)
    # make_card parses the local .osr again against the current user, map and score.
    checked = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return make_card(uid, (score, pos, raw, checked))


def read_matches(path, players):
    by_user = defaultdict(set)
    sampled = set()
    if path.exists():
        for r in map(json.loads, path.read_text(encoding="ascii").splitlines()):
            if 0 <= time.time()-r["ts"] < 86400:
                sampled.add(r["id"])
                for user in set(r["users"]).intersection(players):
                    by_user[user].add(r["id"])
    return by_user, sampled


def roster(reader, folder, cache, players, target=50, *, board_limit=300):
    """Re-check personal boards, rotating users so a short batch benefits every tier."""
    if not MIN_DECK <= target <= MAX_CANDIDATES or not players or len(players) > 10:
        raise ValueError("Choose 1–10 opponents and 10–50 cards per person.")
    if len(set(players)) != len(players) or any(not number(u, 2**32-1) for u in players):
        raise ValueError("Expected different numeric user IDs.")
    rows = ranked(folder)
    stars = {bid: r["stars"] for bid, r in rows.items()}
    catalog = {(bid, r["checksum"].lower()) for bid, r in rows.items()}
    out = folder / "opponents"
    out.mkdir(exist_ok=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    by_user, sampled = read_matches(cache, players)
    profiles, cards, tried, fallback, expired = {}, {}, {}, {}, {}
    for uid in players:
        now = time.time()
        paths = [out/f"{uid}.json", out/f"{uid}.partial"]
        cards[uid] = {bid: c for path in paths for bid, c in current_cards(path, uid, catalog, now).items()}
        tried[uid] = set(cards[uid])
        if len(cards[uid]) >= target:
            continue
        expired[uid] = {bid: c for path in paths
                        for bid, c in _stored_cards(path, uid, catalog, now, expired=True).items()
                        if bid not in cards[uid]}
        profiles[uid] = profile(reader, uid)
        if profiles[uid][1] is None:
            raise ValueError(f"No 4K pp on this profile: {uid}.")
        print(f"4K {uid} {profiles[uid][1]:.0f}pp / {len(cards[uid])} previously checked", flush=True)

    def publish(uid):
        batch = list(cards[uid].values())
        partial = out / f"{uid}.partial"
        name, pp = profiles[uid]
        if len(batch) < MIN_DECK:
            save_deck(partial, uid, name, batch, pp, minimum=1)
        else:
            save_deck(out/f"{uid}.json", uid, name, batch, pp, minimum=MIN_DECK)
            partial.unlink(missing_ok=True)

    def add_board(bid):
        hits = set(read_board(reader, bid)).intersection(players)
        sampled.add(bid)
        for u in hits:
            by_user[u].add(bid)
        with cache.open("a", encoding="ascii") as f:
            f.write(json.dumps(dict(id=bid, users=sorted(hits), ts=int(time.time())))+"\n")

    # Reuse the exact recording when it is still listed, instead of downloading
    # every opponent's entire deck again. Never publish an unchecked timestamp.
    for uid, old in expired.items():
        before = len(cards[uid])
        for bid, prior in old.items():
            if len(cards[uid]) >= target:
                break
            try:
                card = recheck(reader, uid, bid, catalog, prior)
            except (KeyError, TypeError, ValueError, AttributeError, lzma.LZMAError, OverflowError):
                tried[uid].add(bid)
                continue
            if card is None:
                # An improved score needs its own download and fresh timeline.
                by_user[uid].add(bid)
                continue
            cards[uid][bid] = card
            tried[uid].add(bid)
        if len(cards[uid]) > before:
            publish(uid)
            print(f"4K {uid}: revalidated {len(cards[uid])-before} existing recordings.", flush=True)

    more = iter(b for b in sample(rows, len(rows), 413194) if b not in sampled)
    if not sampled and any(len(cards[u]) + len(by_user[u] - tried[u]) < target for u in players):
        for _ in range(min(50, board_limit)):
            b = next(more, None)
            if b is None:
                break
            add_board(b)

    def band(bid):
        return min(7, max(2, int(stars[bid])))

    skipped = Counter()
    count = Counter()
    for _ in range(100):
        active = False
        for uid in sorted(players, key=lambda u:len(cards[u])):
            if len(cards[uid]) >= target or count[uid] >= 95:
                continue
            if len(sampled) < board_limit and any(
                    len((by_user[u] & stars.keys()) - tried[u]) + len(cards[u]) < target+2 for u in players):
                bid = next(more, None)
                if bid is not None:
                    add_board(bid)
            available = (by_user[uid] & stars.keys()) - tried[uid]
            if not available:
                # Only a fallback when the top 50 on the sampled boards do not supply
                # enough matches. Still require the local chart and official replay.
                if uid not in fallback:
                    popular = reader(f"users/{uid}/beatmapsets/most_played?limit=100") or []
                    fallback[uid] = {x["beatmap_id"] for x in popular if x["beatmap_id"] in rows}
                available = fallback[uid] - tried[uid]
            if not available:
                continue
            active = True
            used = Counter(map(band, cards[uid]))
            bid = min(balanced(available, stars), key=lambda b: used[band(b)])
            tried[uid].add(bid)
            count[uid] += 1
            items, rejected = collect(reader, uid, "mania4", [bid], MINIMUM, catalog, ranked_only=True)
            skipped.update(rejected)
            if not items:
                continue
            card = make_card(uid, items[0])
            if card:
                cards[uid][bid] = card
                publish(uid)
                if sum(map(len, cards.values())) % 10 == 0:
                    print("Verified", {u:len(cards[u]) for u in players}, "sampled", len(sampled), flush=True)
        if not active:
            break
    print("Finished", {u:len(cards[u]) for u in players}, "skipped", dict(skipped), flush=True)
    return cards


def refresh_opponents(folder, reader, index_replays):
    selection = folder / "roster.json"
    if not selection.exists():
        raise ValueError("Missing preview/roster.json. Provide the numeric 4K user IDs as a JSON array.")
    players = json.loads(selection.read_text(encoding="utf8"))
    if not isinstance(players, list) or not 1 <= len(players) <= 10 or any(not number(u, 2**31 - 1) for u in players):
        raise ValueError("Expected 1–10 numeric 4K user IDs.")
    cache_avatars(folder, players)
    cache = folder / "opponents" / "boards.jsonl"
    # On rate limits the request stops immediately. Completed cards remain usable.
    try:
        cards = roster(reader, folder, cache, players)
    finally:
        for file in sorted((folder/"opponents").glob("*.json")):
            index_replays(file)
    rows = ranked(folder)
    cache_sets(reader, folder, [rows[bid]["set"] for deck in cards.values() for bid in deck])
    print("Opponent refresh finished. Re-enter Private Duel to pick a player.")
