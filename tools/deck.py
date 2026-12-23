"""Generate SQL for a new private Ranked Play pool. No network or database access."""
import argparse
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

MODES = {"osu": (0, 0), "taiko": (1, 0), "catch": (2, 0), "mania4": (3, 4), "mania7": (3, 7)}
MINIMUM = 20


def read_ids(text):
    ids = set()
    for n, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.fullmatch(
            r"(?:https://osu\.ppy\.sh/(?:b/|beatmaps/|beatmapsets/\d+#(?:osu|taiko|fruits|mania)/))?([0-9]+)/*", line
        )
        if not match or not 0 < int(match[1]) <= 16777215:
            raise ValueError(f"Line {n} needs one difficulty ID or a link to a specific difficulty.")
        ids.add(int(match[1]))
    if len(ids) < MINIMUM:
        raise ValueError(f"Only {len(ids)} distinct IDs. Both players need opening and redraw hands ({MINIMUM} maps).")
    return sorted(ids)


def stars(value):
    try:
        result = Decimal(value)
        if not result.is_finite() or not 0 <= result <= 9999 or result != result.quantize(Decimal("0.001")):
            raise ValueError()
        return result
    except (ValueError, InvalidOperation) as error:
        raise argparse.ArgumentTypeError("Expected a non-negative star rating with up to three decimals.") from error


def generate(mode, name, ids=None, low=None, high=None, *, ghost=None):
    if not name.strip() or len(name) > 60 or any(not c.isprintable() for c in name):
        raise ValueError("Use a 1–60 character pool name.")
    if low is not None and high is not None and low > high:
        raise ValueError("Minimum star rating exceeds maximum.")
    ruleset, variant = MODES[mode]
    source = "ranked" if ids is None else "list"
    if ghost is not None:
        source = "ghost"
    elif name.startswith("[Ghost] "):
        raise ValueError("The [Ghost] prefix is reserved for verified replay pools.")
    # Hex avoids depending on SQL quoting modes and the shell's character encoding.
    encoded = name.encode("utf8").hex()
    minimum, maximum = ("NULL" if v is None else format(v, "f") for v in (low, high))
    sql = [f"""-- Run once on your private osu-web database. Creates a new, initially inactive pool.
START TRANSACTION;
INSERT INTO matchmaking_pools
    (name, ruleset_id, variant_id, type, active, lobby_size, use_dmr,
     duel_deck, duel_min_stars, duel_max_stars, created_at, updated_at)
VALUES
    (CONVERT(0x{encoded} USING utf8mb4), {ruleset}, {variant}, 'ranked_play', 0, 2, 0,
     '{source}', {minimum}, {maximum}, NOW(), NOW());
SET @duel_pool = LAST_INSERT_ID();"""]
    if ghost is not None:
        sql.extend(ghost)
    if ids is not None:
        for start in range(0, len(ids), 500):
            rows = ",\n".join(f"(@duel_pool, {i:d})" for i in ids[start:start + 500])
            sql.append("INSERT INTO duel_deck_entries (pool_id, beatmap_id) VALUES\n" + rows + ";")
    sql.append(f"""SET @available = (SELECT COUNT(*) FROM duel_eligible_beatmaps WHERE pool_id = @duel_pool);
UPDATE matchmaking_pools SET active = (@available >= {MINIMUM}) WHERE id = @duel_pool;
COMMIT;
SELECT @duel_pool AS pool_id, @available AS eligible, (@available >= {MINIMUM}) AS active;
""")
    return "\n".join(sql)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--ranked", action="store_true", help="All eligible Ranked difficulties")
    sources.add_argument("--ids", type=Path, help="UTF-8 text, one difficulty ID or link per line")
    parser.add_argument("--mode", choices=MODES, default="osu")
    parser.add_argument("--name", required=True)
    parser.add_argument("--min-stars", type=stars)
    parser.add_argument("--max-stars", type=stars)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        ids = read_ids(args.ids.read_text(encoding="utf-8-sig")) if args.ids else None
        sql = generate(args.mode, args.name, ids, args.min_stars, args.max_stars)
        args.out.write_text(sql, encoding="utf-8", newline="\n")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
