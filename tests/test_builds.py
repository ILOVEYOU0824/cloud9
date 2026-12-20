import json
import pathlib
import sqlite3
import tempfile
import unittest
from unittest import mock

from riot import builds, collect, timeline

POS = timeline.POS
TOP_A, TOP_B = "Gnar", "Rumble"


def make_db(path, games=60):
    """Synthetic games: Gnar (blue top) vs Rumble (red top). Rumble solo-kills Gnar at 7 min in every game,
    the red jungler ganks blue mid at 4 min. Gnar buys item 3078 then 3047 (boots) in even games, 6631 otherwise."""
    db = sqlite3.connect(path)
    db.executescript(collect.SCHEMA)
    db.executescript(timeline.SCHEMA)
    names = {100: [TOP_A, "Vi", "Ahri", "Jinx", "Nami"], 200: [TOP_B, "LeeSin", "Syndra", "Ezreal", "Rell"]}
    for g in range(games):
        mid = f"KR_{g}"
        win = g % 2
        db.execute("insert into matches values (?,?,?,?)", (mid, "16.24", 1000 + g, 1800))
        for team in (100, 200):
            for i, pos in enumerate(POS):
                pid = i + 1 + (0 if team == 100 else 5)
                db.execute("insert into picks values (?,?,?,?,?,?)",
                           (mid, team, pos, 0, names[team][i], win if team == 100 else 1 - win))
                db.execute("insert into stats values (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (mid, team, pos, 100, 300 if names[team][i] in ("Ahri", "Syndra", TOP_B) else 0, 0,
                            5000 if pos == "TOP" else 1000, 0, 0, 0, 0, 0, 0))
                items = ("1055:2 3078:600 3047:700" if g % 2 == 0 else "1055:2 6631:600") if pid == 1 else ""
                db.execute("insert into tl_player values (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (mid, pid, team, pos, "QWEQQRQEQEREEWWRWW", items, 300, 3000 + (200 if pid == 6 else 0),
                            5000, 0, 0, 0, 0))
        db.execute("insert into tl_kills values (?,?,?,?,?,?,?)", (mid, 420, 6, 1, "", 0, 0))      # Rumble solo kill
        db.execute("insert into tl_kills values (?,?,?,?,?,?,?)", (mid, 240, 8, 3, "7", 0, 0))     # Lee Sin gank mid
        db.execute("insert into tl_done values (?,1)", (mid,))
    db.commit()
    db.close()


class BuildsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        make_db(self.dir / "riot.sqlite")
        items = {"3078": {"tags": [], "depth": 3, "into": [], "gold": 3333},
                 "6631": {"tags": [], "depth": 3, "into": [], "gold": 3100},
                 "3047": {"tags": ["Boots"], "depth": 2, "into": [], "gold": 1200},
                 "1055": {"tags": [], "depth": 1, "into": [], "gold": 450}}
        (self.dir / "items.json").write_text(json.dumps({"items": items}), encoding="utf-8")
        for name, value in (("OUT", self.dir / "builds.json"), ("MIN_CHAMP_GAMES", 20), ("MIN_MATCHUP_GAMES", 10),
                            ("MIN_JUNGLE_GAMES", 10), ("MIN_GAMES", 5)):
            patch = mock.patch.object(builds, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.out = builds.build(self.dir / "riot.sqlite", self.dir / "items.json", by_id={})

    def test_skill_and_items(self):
        self.assertEqual(builds.skill_max("QWEQQRQEQEREEWWRWW"), "QEW")
        self.assertIsNone(builds.skill_max("QWE"))
        kind = {3078: "item", 3157: "item", 3047: "boots"}
        self.assertEqual(builds.core("1055:2 3078:612 3047:700 3157:900 3078:1200", kind), (3078, 3157, 3047))

    def test_lane_kills_by_window_and_ganks(self):
        self.assertEqual(self.out["games"], 60)
        top = self.out["matchups"]["TOP|Gnar"]["Rumble"]
        self.assertEqual(top["died"], [0, 0, 100.0, 0, 0, 0])              # 7 min -> 6-9 window, every game
        self.assertEqual(self.out["matchups"]["TOP|Rumble"]["Gnar"]["killed"], [0, 0, 100.0, 0, 0, 0])
        mid = self.out["matchups"]["MIDDLE|Ahri"]["Syndra"]
        self.assertEqual(mid["died"], [0] * 6)                             # helped by the jungler: not a lane kill
        self.assertEqual(mid["ganked"], [0, 100.0, 0, 0, 0, 0])
        self.assertEqual(top["gold10"], -200)
        lee = self.out["junglers"]["LeeSin"]
        self.assertEqual((lee["first_gank"], lee["lanes"]), (240, {"MIDDLE": 1.0}))

    def test_builds_and_held_out_split(self):
        gnar = self.out["champions"]["Gnar"]["TOP"]
        self.assertEqual(gnar["games"], 48)                                # newest 20% held out
        self.assertEqual({d["key"] for d in gnar["item1"]}, {3078, 6631})
        self.assertEqual(gnar["boots"][0]["key"], 3047)
        self.assertEqual(gnar["skill_max"][0]["key"], "QEW")
        self.assertIn("rec", self.out["evaluation"])

    def test_lane_card_lines(self):
        enemies = ["Rumble", "LeeSin", "Syndra", "Ezreal", "Rell"]
        top = builds.lane_lines(self.out, {}, "Gnar", "Rumble", "TOP", enemies, "LeeSin", str)
        self.assertTrue(any("6–9" in x for x in top), top)
        self.assertFalse(any("LeeSin" in x and "gank" in x.lower() or "첫 갱" in x for x in top))  # Lee Sin goes mid
        mid = builds.lane_lines(self.out, {}, "Ahri", "Syndra", "MIDDLE", enemies, "LeeSin", str)
        self.assertTrue(any("4:00" in x for x in mid), mid)
        self.assertEqual(builds.lane_lines({}, {}, "Gnar", "Rumble", "TOP", enemies, "LeeSin", str), [])

    def test_check_compares_within_lane_state(self):
        # Followers were mostly ahead at 10 min (state 2), where everyone wins 70%; within each state the item does
        # nothing. The raw gap is large, the same-lane-state gap is zero.
        cells = [[[30, 100], [3, 10]], [[50, 100], [5, 10]], [[7, 10], [70, 100]]]
        r = builds.stratified(cells)
        self.assertGreater(r["followed_win"] - r["other_win"], 0.2)
        self.assertAlmostEqual(r["same_lane_state_gap"], 0.0, places=6)
