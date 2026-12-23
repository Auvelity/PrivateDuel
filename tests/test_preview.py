import base64
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random
import sqlite3
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import duel
from tools.official_auth import callback_code
from tools.preview import catalogue_entries, select_candidates
from tools import ghost
from tools.preview_candidates import balanced, stable_history
from tools.preview_metadata import cache_sets
from tools.preview_ghost import write_challenge
from test_ghost import board, envelope


def cards(count, age=0):
    checked = datetime.now(timezone.utc) - timedelta(seconds=age)
    result = []
    for bid in range(1, count + 1):
        s = board(bid=bid, legacy=bid % 2 == 0)["score"]
        result.append((s, 14, envelope(s), checked.strftime("%Y-%m-%d %H:%M:%S")))
    return result


class PreviewTests(unittest.TestCase):
    def test_state_and_authorization_response_binding(self):
        self.assertEqual(callback_code("/oauth/callback?state=s&code=test", "s"), "test")
        self.assertIsNone(callback_code("/other?state=s&code=test", "s"))
        self.assertIsNone(callback_code("/oauth/callback?state=other&code=test", "s"))
        self.assertIsNone(callback_code("/oauth/callback?state=s&state=s&code=test", "s"))
        self.assertEqual(callback_code("/oauth/callback?state=s&code=x&code=y", "s"), "")
        self.assertEqual(callback_code("/oauth/callback?state=s&error=access_denied", "s"), "")

    def test_ghost_minimum_expiration_and_atomicity(self):
        with TemporaryDirectory() as root:
            out = Path(root) / "ghost.json"
            accepted = cards(20)
            write_challenge(out, 44, accepted)
            original = out.read_bytes()
            content = json.loads(original)
            self.assertEqual({c["status"] for c in content["cards"]}, {1})
            self.assertEqual(len(content["cards"]), 20)
            self.assertEqual(base64.b64decode(content["cards"][1]["replay"]), accepted[1][2])
            for bad in (cards(20, 86401), cards(20, -1000), accepted[:19], [accepted[0]] * 20):
                with self.assertRaises(ValueError):
                    write_challenge(out, 44, bad)
                self.assertEqual(out.read_bytes(), original)
            with self.assertRaises(ValueError):
                write_challenge(out, 45, accepted)
            self.assertEqual(out.read_bytes(), original)

    def test_no_partial_refresh_on_corrupt_replay(self):
        with TemporaryDirectory() as root:
            out = Path(root) / "ghost.json"
            accepted = cards(21)
            s, pos, raw, checked = accepted[-1]
            accepted[-1] = (s, pos, raw[:20], checked)
            with self.assertRaises(ValueError):
                write_challenge(out, 44, accepted)
            self.assertFalse(out.exists())

    def test_targeted_candidates_filter_and_cap(self):
        rows = [dict(id=i, checksum=f"{i:032x}", stars=3+i%4, status=1 if i>5 else 4, played=i==19)
                for i in range(1, 130)]
        result = select_candidates(rows, None, "Fixture", [10])
        self.assertEqual(result[0], 19)
        self.assertEqual(len(set(result)), 50)
        self.assertFalse(set(range(1, 6)) & set(result))
        self.assertNotIn(10, result)
        self.assertEqual({i%4 for i in result[1:5]}, {0, 1, 2, 3})
        with self.assertRaises(ValueError):
            select_candidates([{}], None, "Fixture")

    def test_rotate_previous_and_skip_missing_stars(self):
        stars = {1: 2.1, 2: 4.3, 3: 9.5, 4: 2.2, 5: 0, 6: 4.8}
        ids = list(balanced(stars, stars, [1, 2], random.Random(8)))
        self.assertEqual(set(ids[:3]), {3, 4, 6})
        self.assertEqual(set(ids[3:]), {1, 2})

    def test_lazer_only_records_can_appear_with_stable_history(self):
        rows = [dict(id=i, checksum=f"{i:032x}", stars=4.2, status=1, played=i>70) for i in range(1, 101)]
        with patch("tools.preview_candidates.stable_history", return_value=(set(range(1, 71)), set())):
            ids = select_candidates(rows, None, "Fixture")
        self.assertEqual(len(set(ids)), 50)
        self.assertEqual(sum(i>70 for i in ids), 12)

    def test_stable_history_reads_only_eligible_local_plays(self):
        def string(s):
            return bytes([11, len(s)]) + s.encode()
        def entry(i, name, mods, online):
            checksum = string(f"{i:032x}")
            return (checksum + struct.pack("<iBi", 1, 3, 20250101) + checksum + string(name) +
                    bytes(20) + struct.pack("<iBqiq", mods, 0, 0, -1, online))
        data = struct.pack("<ii", 20250101, 4) + entry(1, "me", 0, 47) + entry(2, "Me", 0, 0)
        data += entry(3, "Me", 64, 7) + entry(4, "Other", 0, 9)
        with TemporaryDirectory() as root:
            path = Path(root) / "scores.db"
            path.write_bytes(data)
            hashes = {f"{i:032x}": i for i in range(1, 5)}
            self.assertEqual(stable_history(path, "ME", hashes), ({1}, {1, 2, 4}))
            self.assertEqual(path.read_bytes(), data)

    def test_ranked_preview_never_downloads_loved(self):
        def read(url, replay=False):
            self.assertFalse(replay)
            return board(2, status=4)
        verified, skips = ghost.collect(read, 44, "mania4", [2], 36, ranked_only=True)
        self.assertFalse(verified)
        self.assertEqual(skips["not Ranked"], 1)

    def test_metadata_cache_limits_fields_and_skips_repeat_requests(self):
        with TemporaryDirectory() as root:
            path = Path(root)
            data = dict(id=10, source="Game", favourite_count=57, recent_favourites=["not included"],
                        beatmaps=[dict(id=11, beatmapset_id=10, mode_int=3, cs=4, checksum="abc", playcount=99,
                                       current_user_playcount=12), dict(id=12, beatmapset_id=10, mode_int=3, cs=7)])
            self.assertEqual(cache_sets(lambda url: data, path, [10, 10]), 1)
            cached = json.loads((path / "metadata/10.json").read_text())
            self.assertEqual(cached["fields"], {"source": "Game", "favourite_count": 57})
            self.assertEqual(cached["maps"], {"11": {"checksum": "abc", "stats": {"playcount": 99}}})
            self.assertEqual(cache_sets(lambda url: self.fail("duplicate request"), path, [10]), 0)

    def test_local_ranked_intersection(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "online.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE osu_beatmaps(beatmap_id, beatmapset_id, checksum, approved)")
            db.executemany("INSERT INTO osu_beatmaps VALUES(?,?,?,?)",
                           [(1, 1, "aa", 1), (2, 2, "bb", 1), (3, 3, "aa", 4), (4, 5, "aa", 1)])
            db.commit()
            db.close()
            rows = {i: dict(set=i, checksum="aa", hash="fake") for i in range(1, 6)}
            self.assertEqual([c["status"] for c in catalogue_entries(rows, path)], [1, 0, 4, 0, 0])

    def test_preview_process_has_no_private_service_settings(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            exe = root / "osu!.dll"
            exe.touch()
            extra = dict(DUEL_CLIENT_SECRET="fixture", DUEL_WEB="fixture")
            with patch.object(duel, "BASE", root), patch.object(duel, "CLIENT_BIN", exe), \
                    patch.dict(duel.ENV, extra), patch.object(duel, "run") as run:
                duel.preview()
                env = run.call_args.kwargs["env"]
                self.assertNotIn("OSU_PUBLIC_TOKEN", env)
                self.assertNotIn("DUEL_CLIENT_SECRET", env)
                self.assertNotIn("DUEL_WEB", env)
                self.assertEqual(env["DUEL_PREVIEW"], str(root / "preview"))
                self.assertIn("--debug-client-id=4", run.call_args.args)
