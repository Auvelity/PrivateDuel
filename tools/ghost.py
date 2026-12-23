"""Build one temporary private Ghost deck from a selected user's public scores and available replays."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import lzma
import math
import os
from pathlib import Path
import re
import struct
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

if __package__:
    from .deck import MINIMUM, MODES, generate, read_ids
else:
    from deck import MINIMUM, MODES, generate, read_ids


RULESETS = ("osu", "taiko", "fruits", "mania")
MAX_SIZE = 4 * 1024 * 1024
MAX_CANDIDATES = 50
PREVIEW_MODS = {"NM": 0, "HD": 8, "DT": 64, "HT": 256, "MR": 1 << 30}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def number(value, maximum=2**63 - 1):
    return type(value) is int and 0 < value <= maximum


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward an upstream bearer token to a redirect destination.
        return None


class Reader:
    def __init__(self):
        token = os.environ.get("OSU_PUBLIC_TOKEN", "").strip()
        if not token and (os.name == "nt" or os.environ.get("DUEL_GUEST") == "1"):
            if __package__:
                from .official_auth import access
            else:
                from official_auth import access
            token = access()
        require(token and token.isascii() and token.isprintable(), "Set OSU_PUBLIC_TOKEN for this process. Use your own public OAuth grant.")
        self.headers = {"Authorization": "Bearer " + token, "x-api-version": "20251201",
                        "User-Agent": "PrivateDuel/0.1 (personal replay challenge)"}
        self.opener = build_opener(NoRedirect())
        self.next_request = self.next_download = 0
        self.download_budget = {}

    def __call__(self, route, replay=False):
        if replay and self.download_budget.get("x-ratelimit-remaining") == "0":
            raise RuntimeError("Official replay quota exhausted. Stopped before another request.")
        time.sleep(max(0, max(self.next_request, self.next_download if replay else 0) - time.monotonic()))
        self.next_request = time.monotonic() + 1.2
        if replay:
            self.next_download = time.monotonic() + 7
        request = Request("https://osu.ppy.sh/api/v2/" + route, headers={
            **self.headers, "Accept": "application/x-osu-replay" if replay else "application/json"
        })
        try:
            with self.opener.open(request, timeout=25) as response:
                require(response.status == 200, "incomplete response")
                if replay:
                    self.download_budget = {k.lower(): v for k, v in response.headers.items()
                                            if k.lower() in ("x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset")
                                            and v.isdecimal()}
                raw = response.read(MAX_SIZE + 1)
                require(0 < len(raw) <= MAX_SIZE, "empty or oversized response")
                return raw if replay else json.loads(raw)
        except HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code == 429:
                delay = exc.headers.get("Retry-After", "").strip()
                if delay and not delay.isdecimal():
                    from email.utils import parsedate_to_datetime
                    try:
                        delay = str(max(1, math.ceil(parsedate_to_datetime(delay).timestamp() - time.time())))
                    except (ValueError, TypeError, OverflowError):
                        delay = ""
                hint = f" Retry after {int(delay)} seconds." if delay.isdecimal() else ""
                raise RuntimeError("Official API HTTP 429. Download batch stopped." + hint) from None
            # Includes unauthorised, forbidden and rate limited. Stop instead of retrying.
            raise RuntimeError(f"Official API HTTP {exc.code}. Stopped. Check access or rate limits.") from None


def validate_board(data, player, bid, mode, *, keys_override=None, mod="NM"):
    require(isinstance(data, dict) and number(data.get("position"), 2**32 - 1), "no board position")
    s = data["score"]
    b, u = s["beatmap"], s["user"]
    ruleset, keys = MODES[mode]
    if keys_override is not None:
        require(ruleset == 3 and number(keys_override, 10), "invalid key count")
        keys = keys_override
    require(number(s["id"]) and s["user_id"] == u["id"] == player, "wrong player")
    require(isinstance(u["username"], str) and 0 < len(u["username"]) <= 30 and u["username"].isprintable(), "invalid name")
    require(s["beatmap_id"] == b["id"] == bid and b["mode_int"] == s["ruleset_id"] == ruleset, "wrong difficulty or mode")
    require(not b.get("convert") and not b.get("deleted_at") and (not keys or b["cs"] == keys), "conversion, deleted or wrong keys")
    require((b["status"], b["ranked"]) in {("ranked", 1), ("loved", 4)}, "not Ranked or Loved")
    require(re.fullmatch(r"[0-9a-fA-F]{32}", b["checksum"]), "bad beatmap checksum")
    require(s["passed"] is True and s["has_replay"] is True and s.get("processed", True) is True, "failed or missing replay")
    require(number(s["total_score"], 1000000) and number(s["max_combo"], 65535), "invalid normalised score or combo")
    require(type(s["accuracy"]) in (int, float) and 0 <= s["accuracy"] <= 1 and s["rank"] in ("D", "C", "B", "A", "S", "X"), "invalid result")
    for key in ("statistics", "maximum_statistics"):
        require(isinstance(s[key], dict) and all(re.fullmatch("[a-z0-9_]+", k) and type(v) is int and 0 <= v < 2**31
                                                for k, v in s[key].items()), "invalid score statistics")
    legacy = s.get("legacy_score_id") is not None
    mods = [m["acronym"] for m in s["mods"]]
    require(mod in PREVIEW_MODS, "unrecognised mod")
    actual = [m for m in mods if not (legacy and m == "CL")]
    require(actual == ([] if mod == "NM" else [mod]), "different mod")
    require(all(not m.get("settings") for m in s["mods"] if m["acronym"] != "CL"), "custom mod settings")
    if legacy:
        require(number(s["legacy_score_id"]) and number(s["legacy_total_score"], 2**31 - 1), "bad classic reference")
    return s


class Osr:
    """Read only the replay container. Never dispatch frames to an input device or game."""
    def __init__(self, raw):
        self.stream = io.BytesIO(raw)

    def take(self, n):
        require(0 <= n <= MAX_SIZE, "invalid field size")
        raw = self.stream.read(n)
        require(len(raw) == n, "truncated replay")
        return raw

    def unpack(self, fmt):
        return struct.unpack("<" + fmt, self.take(struct.calcsize("<" + fmt)))[0]

    def string(self):
        marker = self.unpack("B")
        if marker == 0:
            return ""
        require(marker == 11, "invalid string marker")
        size = 0
        for shift in range(0, 35, 7):
            part = self.unpack("B")
            size |= (part & 127) << shift
            if part < 128:
                return self.take(size).decode("utf8")
        raise ValueError("invalid string length")

    def compressed(self, limit):
        payload = self.take(self.unpack("i"))
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_ALONE, memlimit=64 * 1024**2)
        content = decoder.decompress(payload, max_length=limit + 1)
        require(decoder.eof and not decoder.unused_data and 0 < len(content) <= limit, "invalid compressed section")
        return content.decode("utf-8-sig")


def validate_replay(raw, s, *, mod="NM"):
    require(isinstance(raw, bytes) and 48 < len(raw) <= MAX_SIZE, "no replay file")
    r = Osr(raw)
    require(r.unpack("B") == s["ruleset_id"], "replay ruleset mismatch")
    version = r.unpack("i")
    legacy = s.get("legacy_score_id") is not None
    require(version > 0 and (version < 30000001) == legacy, "wrong replay version")
    require(r.string().lower() == s["beatmap"]["checksum"].lower(), "replay map mismatch")
    require(r.string().casefold() == s["user"]["username"].casefold(), "replay player mismatch")
    r.string()
    r.take(12)
    total = r.unpack("i")
    require(total == s["legacy_total_score" if legacy else "total_score"], "replay score mismatch")
    require(r.unpack("H") == s["max_combo"], "replay combo mismatch")
    r.take(1)
    bits = r.unpack("i")
    require(mod in PREVIEW_MODS and (bits == PREVIEW_MODS[mod] or (not legacy and bits == 0)), "wrong replay mods")
    r.string()
    r.take(8)
    body = r.compressed(16 * 1024**2)
    # Reject truncated streams, empty recordings and seed-only records.
    valid = 0
    for match in re.finditer(r"[^,]+", body):
        parts = match[0].split("|")
        require(len(parts) == 4 and all(math.isfinite(float(p)) for p in parts[1:3]), "invalid replay frame")
        if int(parts[0]) != -12345:
            int(parts[3])
            valid += 1
    require(valid >= 2, "no replay frames")
    legacy_id = r.unpack("q")
    if legacy:
        require(legacy_id == s["legacy_score_id"], "wrong legacy score ID")
    else:
        footer = json.loads(r.compressed(1024**2))
        # Earlier lazer files can omit user_id. Require a matching score ID in that case.
        uid, sid = footer.get("user_id", -1), footer.get("online_id", -1)
        mods = footer.get("mods")
        require(isinstance(mods, list) and [m["acronym"] for m in mods] == ([] if mod == "NM" else [mod]) and
                all(not m.get("settings") for m in mods) and (uid == s["user_id"] or (uid in (-1, 0) and sid == s["id"])),
                "invalid lazer metadata")
        # A replay uploaded before ID assignment may have online_id -1.
        require(sid in (-1, 0, s["id"]), "wrong lazer score ID")
    require(r.stream.read(1) == b"", "unexpected trailing data")


def candidates(reader, player, mode):
    ruleset, keys = MODES[mode]
    best = reader(f"users/{player}/scores/best?mode={RULESETS[ruleset]}&limit={MAX_CANDIDATES}&legacy_only=0")
    require(isinstance(best, list), "No accessible best-score list for this user.")
    ids = []
    for s in best:
        b = s.get("beatmap") or {}
        bid = b.get("id")
        if number(bid, 16777215) and bid not in ids and (not keys or b.get("cs") == keys):
            ids.append(bid)
    return ids[:MAX_CANDIDATES]


def local_catalog(path, mode):
    ruleset, keys = MODES[mode]
    charts = set()
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            item = json.loads(line)
            if item["mode"] == ruleset and (not keys or item["cs"] == keys):
                charts.add((item["id"], item["checksum"].lower()))
    return charts


def read_score(reader, player, bid, mode, catalog, *, ranked_only, keys_override=None, mod="NM"):
    ruleset = RULESETS[MODES[mode][0]]
    require(mod in PREVIEW_MODS, "unsupported mod")
    data = reader(f"beatmaps/{bid}/scores/users/{player}?mode={ruleset}&mods%5B%5D={mod}&legacy_only=0")
    score = validate_board(data, player, bid, mode, keys_override=keys_override, mod=mod)
    require(not ranked_only or score["beatmap"]["ranked"] == 1, "not Ranked")
    require(catalog is None or (bid, score["beatmap"]["checksum"].lower()) in catalog, "local revision mismatch")
    return score, data["position"]


def collect(reader, player, mode, ids, target, catalog=None, *, ranked_only=False):
    require(number(player, 2**32 - 1), "invalid user ID")
    require(len(ids) <= MAX_CANDIDATES and MINIMUM <= target <= MAX_CANDIDATES, "Use 20 to 50 targeted difficulties per challenge.")
    require(all(number(i, 16777215) for i in ids), "invalid difficulty ID")
    accepted, skipped = [], Counter()
    installed = {bid for bid, _ in catalog} if catalog is not None else None
    for bid in dict.fromkeys(ids):
        try:
            require(installed is None or bid in installed, "not installed")
            s, pos = read_score(reader, player, bid, mode, catalog, ranked_only=ranked_only)
            raw = reader(f"scores/{s['id']}/download", replay=True)
            validate_replay(raw, s)
            accepted.append((s, pos, raw, datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")))
        except (KeyError, TypeError, ValueError, AttributeError, lzma.LZMAError, OverflowError) as exc:
            reason = str(exc) if type(exc) is ValueError else "unreadable score or replay"
            skipped[reason[:80]] += 1
        if len(accepted) == target:
            break
    return accepted, skipped


def ghost_sql(mode, player, accepted):
    require(len(accepted) >= MINIMUM, f"Only {len(accepted)} verified. At least {MINIMUM} required. No fallback cards.")
    name = "[Ghost] " + accepted[0][0]["user"]["username"]
    rows = [f"UPDATE matchmaking_pools SET duel_ghost_user={player:d} WHERE id=@duel_pool;"]
    for score, pos, raw, checked in accepted:
        b = score["beatmap"]
        result = {k: score[k] for k in ("beatmap_id", "ruleset_id", "passed", "total_score", "max_combo",
                                         "accuracy", "rank", "statistics", "maximum_statistics")}
        payload = json.dumps(result, separators=(",", ":"), allow_nan=False).encode("utf8").hex()
        rows.append(f"""INSERT INTO duel_ghost_scores
(pool_id,beatmap_id,source_user_id,score_id,checksum,ruleset_id,status_id,board_position,
 total_score,score_json,replay_sha256,replay_data,checked_at)
VALUES (@duel_pool,{b['id']:d},{player:d},{score['id']:d},'{b['checksum'].lower()}',{score['ruleset_id']:d},{b['ranked']:d},
 {pos:d},{score['total_score']:d},CONVERT(0x{payload} USING utf8mb4),'{hashlib.sha256(raw).hexdigest()}',0x{raw.hex()},'{checked}');""")
    return generate(mode, name, ghost=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--player", type=int, required=True, help="Numeric public user ID")
    parser.add_argument("--mode", choices=MODES, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--ids", type=Path, help="One difficulty or URL per line. Up to 50.")
    source.add_argument("--best", action="store_true", help="Use up to 50 of the player's best plays as candidates")
    parser.add_argument("--target", type=int, default=20)
    parser.add_argument("--catalog", type=Path, help="Only include matching local difficulty IDs and checksums from Catalog")
    parser.add_argument("--out", type=Path, required=True, help="Private, temporary *.ghost.sql. Never commit or publish.")
    args = parser.parse_args()
    try:
        require(number(args.player, 2**32 - 1), "Invalid user ID.")
        require(args.out.name.endswith(".ghost.sql") and not args.out.exists(), "Choose an unused *.ghost.sql file.")
        reader = Reader()
        ids = read_ids(args.ids.read_text(encoding="utf-8-sig")) if args.ids else candidates(reader, args.player, args.mode)
        require(len(ids) >= MINIMUM, f"Only {len(ids)} candidates. Pick a player with more plays or supply --ids.")
        catalog = local_catalog(args.catalog, args.mode) if args.catalog else None
        records, skipped = collect(reader, args.player, args.mode, ids, args.target, catalog)
        print(f"Verified {len(records)}. Exclusions: {dict(skipped)}")
        sql = ghost_sql(args.mode, args.player, records)
        with args.out.open("x", encoding="utf8", newline="\n") as output:
            output.write(sql)
        print("Temporary private challenge ready. Import once and remove the SQL copy. Checks expire in 24h.")
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, str(exc) + "\n")


if __name__ == "__main__":
    main()
