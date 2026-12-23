"""Offline parser, admission and isolation checks. No game or HTTP connection."""
import hashlib
import json
import lzma
from pathlib import Path
import struct
import unittest

import duel
from tools.ghost import Osr, candidates, collect, ghost_sql, validate_board, validate_replay


def board(bid=11, status=1, legacy=False, checksum=None):
    return {"position": 14, "score": {
        "id": 50000000 + bid, "beatmap_id": bid, "user_id": 44, "ruleset_id": 3,
        "beatmap": {"id": bid, "mode_int": 3, "cs": 4, "checksum": checksum or f"{bid:032x}",
                    "status": "ranked" if status == 1 else "loved", "ranked": status},
        "user": {"id": 44, "username": "Fixture"}, "rank": "A", "accuracy": 0.956,
        "total_score": 812345, "passed": True, "has_replay": True, "max_combo": 123,
        "statistics": {"great": 100}, "maximum_statistics": {"perfect": 100},
        "legacy_score_id": 285 if legacy else None, "legacy_total_score": 751000 if legacy else None,
        "mods": [{"acronym": "CL"}] if legacy else []
    }}


def envelope(s, *, footer=None, data=b"0|0|0|0,0|0|0|0,-12345|0|0|0"):
    # Minimal binary parser fixture. Zero input and zero elapsed time.
    def string(value):
        return bytes((11, len(value))) + value.encode("ascii")

    def compressed(payload):
        buf = lzma.compress(payload, format=lzma.FORMAT_ALONE, preset=0)
        return struct.pack("<i", len(buf)) + buf

    legacy = s["legacy_score_id"] is not None
    result = (struct.pack("<Bi", 3, 20151228 if legacy else 30000003)
              + string(s["beatmap"]["checksum"]) + string(s["user"]["username"]) + b"\0" * 13
              + struct.pack("<iHBi", s["legacy_total_score"] if legacy else s["total_score"], s["max_combo"], 0, 0)
              + b"\0" * 9 + compressed(data) + struct.pack("<q", s["legacy_score_id"] or -1))
    if not legacy:
        result += compressed(json.dumps(footer or {"user_id": 44, "mods": [], "online_id": s["id"]}).encode())
    return result


class GhostTests(unittest.TestCase):
    def test_public_board_and_replay(self):
        for status in (1, 4):
            for legacy in (True, False):
                s = validate_board(board(status=status, legacy=legacy), 44, 11, "mania4")
                validate_replay(envelope(s), s)

    def test_wrong_mode_user_status_or_mods(self):
        for changes in [{"user_id": 77}, {"beatmap_id": 12}, {"ruleset_id": 2}, {"has_replay": False},
                        {"passed": False}, {"mods": [{"acronym": "AT"}]}, {"max_combo": -1}, {"total_score": 1000001}]:
            data = board()
            data["score"].update(changes)
            with self.assertRaises(ValueError):
                validate_board(data, 44, 11, "mania4")
        for changes in [{"status": "approved"}, {"ranked": 2}, {"cs": 7}, {"convert": True}]:
            data = board()
            data["score"]["beatmap"].update(changes)
            with self.assertRaises(ValueError):
                validate_board(data, 44, 11, "mania4")
        with self.assertRaises(ValueError):
            validate_board({**board(), "position": None}, 44, 11, "mania4")

    def test_missing_truncated_empty_or_wrong_replay(self):
        s = board()["score"]
        raw = envelope(s)
        for invalid in (None, b"", raw[:-1], b"<!DOCTYPE html>" * 50, envelope(board(12)["score"]),
                        envelope(s, footer={"online_id": 999, "mods": [], "user_id": 44}),
                        envelope(s, footer={"user_id": 77, "mods": []}), envelope(s, data=b"-12345|0|0|0")):
            with self.assertRaises((ValueError, lzma.LZMAError)):
                validate_replay(invalid, s)
        for field in ["max_combo", "total_score"]:
            with self.assertRaises(ValueError):
                validate_replay(raw, {**s, field: s[field] + 1})

    def test_uses_player_specific_candidates(self):
        def best(route):
            self.assertEqual("users/44/scores/best?mode=mania&limit=50&legacy_only=0", route)
            return [board(4)["score"], board(4)["score"], board(5)["score"], {"beatmap": {"id": 2, "cs": 7}}]
        self.assertEqual(candidates(best, 44, "mania4"), [4, 5])

    def test_no_fallback_when_file_missing(self):
        def mock(route, replay=False):
            if replay:
                bid = int(route.split("/")[1]) - 50000000
                return None if bid == 5 else envelope(board(bid)["score"])
            self.assertIn("scores/users/44?", route)
            return board(int(route.split("/")[1]))

        records, skipped = collect(mock, 44, "mania4", list(range(1, 21)), 20)
        self.assertEqual(len(records), 19)
        self.assertEqual(skipped["no replay file"], 1)
        with self.assertRaises(ValueError):
            ghost_sql("mania4", 44, records)
        records, _ = collect(mock, 44, "mania4", list(range(1, 23)), 20)
        self.assertEqual([s["beatmap_id"] for s, *_ in records], [i for i in range(1, 22) if i != 5])
        sql = ghost_sql("mania4", 44, records)
        self.assertEqual(20, sql.count("INSERT INTO duel_ghost_scores"))
        self.assertIn(hashlib.sha256(records[0][2]).hexdigest(), sql)
        self.assertIn("duel_ghost_user=44", sql)
        self.assertNotIn("INSERT INTO scores", sql)

    def test_local_filter_avoids_unusable_downloads(self):
        def mock(route, replay=False):
            self.assertFalse(replay)
            self.assertIn("beatmaps/12/", route)
            return board(12)

        records, reasons = collect(mock, 44, "mania4", [11, 12], 20, {(12, "bad-checksum")})
        self.assertFalse(records)
        self.assertEqual({"not installed": 1, "local revision mismatch": 1}, reasons)

    def test_upstream_format_sample_when_prepared(self):
        path = duel.CLIENT / "osu.Game.Tests/Resources/Replays/taiko-replay-with-new-online-id.osr"
        if not path.is_file():
            self.skipTest("Run duel.py prepare for the upstream replay format sample")
        raw = path.read_bytes()
        r = Osr(raw)
        mode, version, checksum, name = r.unpack("B"), r.unpack("i"), r.string(), r.string()
        self.assertGreaterEqual(version, 30000001)
        r.string()
        r.take(12)
        total, combo = r.unpack("i"), r.unpack("H")
        r.take(5)
        r.string()
        r.take(8)
        r.compressed(16 * 1024**2)
        r.take(8)
        meta = json.loads(r.compressed(1024**2))
        s = board()["score"]
        s.update(id=meta["online_id"], ruleset_id=mode, total_score=total, max_combo=combo)
        s["beatmap"]["checksum"], s["user"]["username"] = checksum, name
        validate_replay(raw, s)

    def test_private_origin_guard(self):
        for url in ("https://osu.ppy.sh", "https://lazer.ppy.sh.", "https://x@osu.ppy.sh",
                    "http://192.168.1.1", "https://example.org/login"):
            with self.assertRaises(ValueError):
                duel.validate_origin(url)
        duel.validate_origin("http://127.0.0.1:8080")
        duel.validate_origin("https://duel.example.org")
