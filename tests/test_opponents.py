"""In-memory API fixtures only. No replay playback, network or credentials."""
from collections import Counter
import json
from pathlib import Path
import tempfile
import time
import unittest
import zipfile

from tools.preview_opponents import sample, roster, read_board, four_k_pp, current_cards, read_matches
from tools.preview_ghost import make_card, save_deck
from test_ghost import board, envelope


class OpponentsTests(unittest.TestCase):
    def test_sample_respects_bands_sets_and_scope(self):
        rows = {i: dict(stars=i%5+2.5, set=i//2) for i in range(1, 200)}
        rows[200] = dict(stars=10.1, set=200)
        ids = list(sample(rows, 35, 101))
        self.assertEqual(len(ids), 35)
        self.assertEqual(len({rows[i]["set"] for i in ids}), 35)
        self.assertNotIn(200, ids)
        self.assertEqual(sorted(Counter(int(rows[i]["stars"]) for i in ids).values()), [7]*5)

    def test_pp_uses_4k_variant(self):
        self.assertIsNone(four_k_pp({"pp": 18000, "variants": [{"variant": "7k", "pp": 12000}]}))
        self.assertEqual(four_k_pp({"pp": 18000, "variants": [{"variant": "4k", "pp": 7000.25}]}), 7000.25)

    def test_board_excludes_ineligible_records(self):
        s = board(1)["score"]
        response = dict(scores=[s, s, dict(s, user_id=1, has_replay=False),
                                dict(s, user_id=2, beatmap_id=13), dict(s, user_id=3, ruleset_id=0),
                                dict(s, user_id=4, passed=False), dict(s, user_id=5, mods=[{"acronym":"DT"}]),
                                dict(s, user_id=6, user={"is_bot":True}), dict(s, user_id=7, mods=[{"acronym":"CL"}])])
        self.assertEqual(read_board(lambda url: response, 1), [44, 7])

    def test_quota_preserves_checked_cards_and_resumes_without_repeating(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            rows = [dict(id=i, set=i, status=1, stars=2+i%4, checksum=f"{i:032x}") for i in range(1,17)]
            catalog = {(r["id"],r["checksum"]) for r in rows}
            with zipfile.ZipFile(folder/"library.zip","w") as z:
                z.writestr("maps.json",json.dumps(rows))
            cache = folder/"boards.jsonl"
            cache.write_text("".join(json.dumps(dict(id=i,users=[44],ts=int(time.time())))+"\n" for i in range(1,17)))
            called = set()
            def read(route, replay=False):
                if route.startswith("users/44/mania"):
                    return dict(id=44, username="Fixture", statistics=dict(variants=[dict(variant="4k",pp=7555)]))
                if replay:
                    if len(called)==11 and quota:
                        raise RuntimeError("HTTP 429")
                    bid = int(route.split("/")[1])-50000000
                    self.assertNotIn(bid, called)
                    called.add(bid)
                    return envelope(board(bid)["score"])
                self.assertIn("/scores/users/44?",route)
                return board(int(route.split("/")[1]))
            quota = True
            with self.assertRaisesRegex(RuntimeError, "429"):
                roster(read,folder,cache,[44],target=15,board_limit=16)
            path = folder/"opponents"/"44.json"
            old = current_cards(path,44,catalog,time.time())
            self.assertEqual(len(old),11)
            self.assertFalse(current_cards(path,43,catalog,time.time()))
            self.assertFalse(current_cards(path,44,catalog,time.time()+86500))
            quota = False
            roster(read,folder,cache,[44],target=15,board_limit=16)
            self.assertEqual(len(called),15)
            data = json.loads(path.read_text())
            self.assertEqual(data["pp"],7555)
            self.assertTrue(all("timeline" not in c for c in data["cards"]))
            self.assertTrue(all(c["score"]["user_id"]==44 for c in data["cards"]))
            data["cards"][0]["sha256"] = "0"*64
            path.write_text(json.dumps(data))
            self.assertEqual(len(current_cards(path,44,catalog,time.time())),14)

    def test_expired_cards_need_fresh_board_and_matching_recording(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            rows = [dict(id=i, set=i, status=1, stars=2.6, checksum=f"{i:032x}") for i in range(1, 16)]
            catalog = {(r["id"],r["checksum"]) for r in rows}
            with zipfile.ZipFile(folder/"library.zip","w") as z:
                z.writestr("maps.json", json.dumps(rows))
            old = []
            for r in rows:
                score = board(r["id"])["score"]
                card = make_card(44, (score, 99, envelope(score), time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())))
                card["verified"] -= 86405
                old.append(card)
            old[0]["sha256"] = "0"*64
            path = folder/"opponents"/"44.json"
            save_deck(path,44,"Fixture",old,7000,minimum=10)
            self.assertFalse(current_cards(path,44,catalog,time.time()))
            downloads = []
            checked = set()

            def read(route, replay=False):
                if route.startswith("users/44/mania"):
                    return dict(id=44, username="Fixture", statistics=dict(variants=[dict(variant="4k",pp=7500)]))
                if replay:
                    self.assertEqual(route, "scores/77000004/download")
                    downloads.append(route)
                    return envelope(dict(board(4)["score"], id=77000004))
                if "most_played" in route:
                    return []
                self.assertIn("/scores/users/44?",route)
                bid = int(route.split("/")[1])
                checked.add(bid)
                data = board(bid)
                if bid == 2:
                    data["score"]["has_replay"] = False
                if bid == 3:
                    data["position"] = None
                if bid == 4:
                    data["score"]["id"] = 77000004
                if bid == 5:
                    data["score"]["beatmap"]["checksum"] = "f"*32
                return data

            roster(read, folder, folder/"boards.jsonl", [44], target=15, board_limit=0)
            fresh = current_cards(path,44,catalog,time.time())
            self.assertEqual(checked, set(range(2,16)))
            self.assertEqual(set(fresh), {4, *range(6,16)})
            self.assertEqual(len(downloads),1)
            self.assertEqual(fresh[4]["score"]["id"],77000004)
            self.assertEqual(fresh[6]["replay"],old[5]["replay"])
            self.assertEqual(fresh[6]["position"],14)

    def test_only_recent_selected_players_are_kept(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/"sample"
            path.write_text('{"id": 1,"users":[1,2],"ts":0}\n'+json.dumps(dict(id=2,users=[1,2],ts=int(time.time()))))
            by, ids = read_matches(path, [1])
            self.assertEqual(ids,{2})
            self.assertEqual(dict(by),{1:{2}})
