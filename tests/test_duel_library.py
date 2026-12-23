"""Data-only checks. No OAuth, network, game, service, play or input required."""
import io
import json
from contextlib import redirect_stdout, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

from tools import ghost_library as ghosts, graveyard, target_board


def row(bid, status=0):
    return dict(id=bid, set=100 + bid, keys=4, status=status, checksum=f"{bid:032x}")


def api_map(bid, status=-2):
    return dict(id=bid, beatmapset_id=100 + bid, mode_int=3, cs=4, ranked=status,
                status={-2: "graveyard", 0: "pending", -1: "wip", 1: "ranked", 4: "loved"}[status],
                checksum=f"{bid:032x}")


class LibraryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.logs = io.StringIO()

    def test_strict_graveyard(self):
        self.assertTrue(graveyard.matches(row(1), api_map(1)))
        for field in [dict(convert=True), dict(deleted_at="yesterday"), dict(cs=7), dict(mode_int=0),
                      dict(id=9), dict(beatmapset_id=3), dict(checksum="c"*32), dict(status="wip")]:
            self.assertFalse(graveyard.matches(row(1), api_map(1) | field))
        for status in [-1, 0, 1, 4]:
            self.assertFalse(graveyard.matches(row(1), api_map(1, status)))

    def test_stable_lazer_union_and_cache(self):
        (self.root/"stable-index.json").write_text(json.dumps(dict(maps=[row(1), row(2,1), row(4), row(6)])))
        with zipfile.ZipFile(self.root/"mania.zip", "w") as z:
            z.writestr("maps.json", json.dumps([row(1,4),row(2),row(3,-2),row(5),row(7)|dict(keys=6)]))
        self.assertEqual(set(ghosts.catalog(self.root)), {1, 2})
        self.assertEqual(set(graveyard.unknown_charts(self.root, 4)), {4, 5, 6})
        reader = Mock(return_value=dict(beatmaps=[api_map(4), api_map(5, -1)]))
        with redirect_stdout(self.logs):
            graveyard.classify(self.root, 4, reader)
            graveyard.classify(self.root, 4, reader)
        reader.assert_called_once()
        cache = ghosts.read(self.root/"graveyard-4.json")
        self.assertEqual({k for k,v in cache.items() if v["graveyard"]}, {"4"})
        self.assertEqual(set(ghosts.catalog(self.root)), {1, 2})

    def test_mixed_ghost_preserves_budget_and_never_requests_graveyard(self):
        args = SimpleNamespace(action="ghost-sync", player=42, keys=4, pool=5, mod="NM")
        reader = SimpleNamespace(download_budget={})
        with patch.object(ghosts, "public_reader", return_value=reader), patch.object(ghosts, "search") as search, \
                patch.object(ghosts, "exclusive", return_value=nullcontext()), redirect_stdout(self.logs):
            ghosts.sync(self.root, args, None)
            self.assertEqual([c.args[1].pool for c in search.call_args_list], [1,4])
            self.assertTrue(all(c.kwargs["shared_reader"] is reader for c in search.call_args_list))
            self.assertEqual(sum(c.kwargs["lookups"] for c in search.call_args_list), 96)
            search.reset_mock()
            reader.download_budget["x-ratelimit-remaining"] = "0"
            ghosts.sync(self.root, args, None)
            self.assertEqual(search.call_count, 1)
        args.pool = -2
        with self.assertRaises(ValueError):
            ghosts.search(self.root, args, None)

    def test_focus_revalidates_expired_deck_before_older_opponent(self):
        (self.root/"opponents").mkdir()
        (self.root/"replay-scores-v2").mkdir()
        now = int(time.time())
        for uid in (2,3):
            cards = [dict(score=dict(beatmap_id=i), sha256=str(i), verified=now-90000+uid, status=1)
                     for i in range(1,8)]
            for card in cards:
                (self.root/"replay-scores-v2"/(card["sha256"]+".json")).touch()
            ghosts.publish(self.root/"opponents"/f"{uid}.json", uid, str(uid), 1, dict(enumerate(cards)))
            self.assertFalse(ghosts.ready(self.root, cards[0]))
        checked = []

        def refresh(reader, uid, bid, rows, settings, old):
            checked.append(uid)
            return old | dict(verified=now)

        focus = SimpleNamespace(player=3, keys=4, mod="NM", pool=5)
        with patch.object(ghosts, "Reader"), patch.object(ghosts, "check", side_effect=refresh), \
                patch.object(ghosts, "BATCH", 6), redirect_stdout(self.logs):
            ghosts.maintain(self.root, self.fail, focus)
        self.assertEqual(checked, [3] * 6)
        self.assertIn("UPDATED", self.logs.getvalue())
        self.assertIn("MORE", self.logs.getvalue())
        saved = ghosts.read(self.root/"opponents/3.json")["cards"]
        self.assertEqual(len(saved), 7)
        self.assertEqual(sum(ghosts.ready(self.root, c) for c in saved), 6)

    def test_mixed_board_uses_each_chart_status_and_never_fabricates_a_rank(self):
        rows = {1: row(1,1), 2: row(2,4), 3: row(3,-2)}
        args = SimpleNamespace(rank=1, mod="NM", same=False, keys=4, maps="1,2", pool=5, details=True, mixed=True)
        def reader(route):
            if route.startswith("beatmaps?"):
                return dict(beatmaps=[api_map(1,1),api_map(2,4)])
            bid = int(route.split("/")[1])
            return dict(scores=[dict(beatmap_id=bid, ruleset_id=3, passed=True, total_score=900000,
                max_combo=10, accuracy=0.98, rank="S", statistics=dict(great=10), maximum_statistics=dict(perfect=10))])
        with patch.object(target_board, "catalog", return_value=rows), \
                patch.object(target_board, "public_reader", return_value=reader), redirect_stdout(self.logs):
            target_board.boards(self.root, args)
            args.maps="1,3"
            with self.assertRaises(ValueError):
                target_board.boards(self.root, args)
        self.assertIn("BOARD ", self.logs.getvalue())
        self.assertEqual({ghosts.read(p)["pool"] for p in (self.root/"targets").glob("*.json")}, {1,4})
