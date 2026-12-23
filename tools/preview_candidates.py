"""Choose local, native Ranked 4K candidates. Only the official API can admit a card."""
from collections import defaultdict
from pathlib import Path
import random
if __package__:
    from .ghost import Osr, require
else:
    from ghost import Osr, require


def stable_history(path, username, by_hash, *, mod_bits=0):
    """Read an in-memory copy of stable's scores.db. Do not read logins or play any replay."""
    if not path or not Path(path).is_file():
        return set(), set()
    src = Path(path)
    require(src.stat().st_size < 256 * 1024**2, "Oversized local score database.")
    db = Osr(src.read_bytes())
    version = db.unpack("i")
    count = db.unpack("i")
    require(20140721 <= version <= 20991231 and 0 <= count <= 1_000_000, "Unsupported stable database.")
    same_user, played = set(), set()
    for _ in range(count):
        group = db.string().lower()
        n = db.unpack("i")
        require(0 <= n <= 1_000_000, "Invalid score group.")
        for _ in range(n):
            mode = db.unpack("B")
            db.take(4)
            checksum, name = db.string().lower(), db.string()
            db.string()
            db.take(12 + 4 + 2 + 1)
            mods = db.unpack("i")
            db.string()
            db.take(8)
            length = db.unpack("i")
            if length > 0:
                db.take(length)
            score_id = db.unpack("q")
            if mods & (1 << 23):
                db.take(8)
            if mode == 3 and mods == mod_bits and checksum == group and checksum in by_hash:
                bid = by_hash[checksum]
                played.add(bid)
                if username and username.casefold() == name.casefold() and score_id > 0:
                    same_user.add(bid)
    return same_user, played


def balanced(ids, stars, previous=(), rng=None):
    """Shuffle within one-star bands and visit each band in turn. Rotate recent cards out first."""
    rng = rng or random.SystemRandom()
    prev = set(previous)
    groups = defaultdict(list)
    for bid in set(ids):
        value = stars.get(bid, 0)
        if value > 0:
            groups[min(7, max(2, int(value)))].append(bid)
    for group in groups.values():
        rng.shuffle(group)
        group.sort(key=lambda i: i not in prev)
    bands = list(groups)
    rng.shuffle(bands)
    while any(groups.values()):
        for band in bands:
            if groups[band]:
                yield groups[band].pop()


def local_order(rows, path, username, previous, rng=None):
    ranked = [r for r in rows if r["status"] == 1]
    by_hash = {r["checksum"].lower(): r["id"] for r in ranked}
    stars = {r["id"]: r["stars"] for r in ranked}
    try:
        mine, played = stable_history(path, username, by_hash)
    except (OSError, ValueError):
        # stable is optional and may be writing its database. Keep the lazer index usable.
        mine, played = set(), set()
    private = set(r["id"] for r in ranked if r.get("played"))
    seen = set()
    # Keep most slots for exact local account matches. Leave room for lazer-only
    # plays, which may never have been written to stable's score history.
    if mine and private - mine:
        known = iter(balanced(mine, stars, previous, rng))
        extra = iter(balanced(private - mine, stars, previous, rng))
        while True:
            before = len(seen)
            for source in (known, known, known, extra):
                bid = next(source, None)
                if bid is not None:
                    seen.add(bid)
                    yield bid
            if len(seen) == before:
                break
    for pool in (mine, private, played, set(stars)):
        for bid in balanced(pool - seen, stars, previous, rng):
            seen.add(bid)
            yield bid
