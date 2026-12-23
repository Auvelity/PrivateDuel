import unittest
from decimal import Decimal
from pathlib import Path

from tools.deck import generate, read_ids


class DeckInputTests(unittest.TestCase):
    def test_links_comments_duplicates(self):
        lines = [str(i) for i in range(1, 18)] + [
            "https://osu.ppy.sh/beatmapsets/1#osu/18", "https://osu.ppy.sh/b/19",
            "https://osu.ppy.sh/beatmaps/20", "18", "", "# extra notes"
        ]
        self.assertEqual(read_ids("\n".join(lines)), list(range(1, 21)))

    def test_set_and_unsafe_inputs_rejected(self):
        enough = "\n".join(str(i) for i in range(1, 21))
        for line in ["https://osu.ppy.sh/beatmapsets/34", "0", "123, 345", "8); DROP TABLE t", "16777216"]:
            with self.assertRaises(ValueError):
                read_ids(enough + "\n" + line)
        with self.assertRaises(ValueError):
            read_ids("1\n" * 21)

    def test_bounds_and_name(self):
        with self.assertRaises(ValueError):
            generate("osu", "Stars", low=Decimal("4"), high=Decimal("2"))
        sql = generate("mania4", "4K 好友'\\", [*range(1, 21)])
        self.assertIn("3, 4, 'ranked_play'", sql)
        self.assertNotIn("好友", sql)

    def test_example_is_current(self):
        sample = Path(__file__).resolve().parents[1] / "decks" / "all-ranked.sql"
        self.assertEqual(generate("osu", "All Ranked"), sample.read_text(encoding="utf-8"))
