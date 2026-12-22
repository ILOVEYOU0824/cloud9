import pathlib
import tempfile
import unittest
from unittest import mock

from riot import flow as F
from riot import pro_solo


def game(blue, red, winner, end, events, started="2026-05-01T10:00:00Z"):
    return {"game": f"{blue}-{red}-{started}", "started": started, "end": end, "teams": {"blue": blue, "red": red},
            "winner": winner, "events": events}


def sample_games():
    """A wins every game as blue or red: first kill bot at 5:00, first dragon at 6:30, a 3-kill fight at 15:00."""
    out = []
    for i in range(8):
        a_blue = i % 2 == 0
        a = "b" if a_blue else "r"
        b = "r" if a_blue else "b"
        dragon = (10000, 4800)
        ev = [[220, "scuttle", a, 5000, 9600], [300, "kill", a, 12000, 1500], [390, "dragon:Infernal", a, *dragon],
              [500, "grub", b, 4700, 10000], [900, "kill", a, 9900, 4700], [905, "kill", a, 10100, 4900],
              [912, "kill", b, 10000, 4850], [1500, "baron", a, 5000, 10300],
              [1200, f"{'red' if a_blue else 'blue'}-turret-bot-1", a, None, None]]
        ev.sort(key=lambda e: e[0])
        blue, red = ("A", "B") if a_blue else ("B", "A")
        out.append(game(blue, red, "blue" if a_blue else "red", 1800 + 10 * i, ev,
                        started=f"2026-05-{i + 1:02d}T10:00:00Z"))
    return out


class FlowTest(unittest.TestCase):
    def test_map_helpers(self):
        self.assertEqual(F.mirror((900, 900)), (13900, 13900))            # blue base -> red base
        self.assertEqual(F.mirror((1500, 12300)), (2500, 13300))          # top lane stays top lane
        self.assertEqual(F.region(800, 800), "own_base")
        self.assertEqual(F.region(1000, 9000), "top")
        self.assertEqual(F.region(7400, 7300), "mid")

    def test_fights_need_three_kills_close_together(self):
        kills = [(100, "b", 1, 1), (110, "r", 1, 1), (120, "b", 1, 1), (500, "b", 1, 1), (530, "r", 1, 1)]
        f = F.fights(kills)
        self.assertEqual(len(f), 1)
        self.assertEqual((f[0]["t"], f[0]["end"], f[0]["kills"]), (100, 120, {"b": 2, "r": 1}))

    def test_team_summary_reads_both_sides(self):
        fl = F.Flow(sample_games())
        a, b = fl.team("A"), fl.team("B")
        self.assertEqual((a["games"], a["wins"], b["wins"]), (8, 8, 0))
        self.assertEqual(a["first"]["dragon"]["us"], 8)
        self.assertEqual(b["first"]["grub"]["us"], 8)
        self.assertEqual(a["first_kill_region"], {"bot": 8})               # mirrored when A plays red
        self.assertEqual((a["fights"]["n"], a["fights"]["won"]), (8, 8))
        self.assertIsNone(fl.team("Nobody"))

    def test_preview_script(self):
        fl = F.Flow(sample_games())
        units = {s: {p: {"key": None, "player": ""} for p in F.POS} for s in ("blue", "red")}
        r = F.preview(fl, {"blue": "A", "red": "B"}, 0.7, units)
        self.assertEqual(r["winner"], "blue")
        ts = [f["t"] for f in r["frames"]]
        self.assertEqual(ts, sorted(set(ts)))                              # keyframes strictly in time order
        self.assertTrue(all(300 <= c <= F.W - 300 for f in r["frames"] for xy in f["p"] for c in xy))
        self.assertTrue(all(len(f["p"]) == 10 for f in r["frames"]))
        self.assertEqual(r["events"][-1]["kind"], "end")
        self.assertEqual(r["events"][-1]["t"], r["length"])
        drag = next(e for e in r["events"] if e["kind"] == "dragon")
        self.assertGreater(drag["p"], 0.5)                                 # A always took it
        grub = next(e for e in r["events"] if e["kind"] == "grub")
        self.assertLess(grub["p"], 0.5)                                    # B always took it
        self.assertTrue(all(0 <= e["p"] <= 1 for e in r["events"]))
        self.assertEqual(len(r["units"]), 10)
        # A team with no games still gets a script, from the league.
        r2 = F.preview(fl, {"blue": "New", "red": ""}, 0.5, units)
        self.assertTrue(r2["events"] and r2["teams"]["blue"]["games"] == 0)


class ProSoloTest(unittest.TestCase):
    def test_summary_counts_first_item_boots_and_skill_order(self):
        kind = {6692: "item", 3047: "boots", 3071: "item"}
        games = [("LeeSin", "QWEQQRQEQ", "1055:10 3047:400 6692:700 3071:900"),
                 ("LeeSin", "QEWQQRQEQ", "6692:600"),
                 ("Vi", "QQ", "")]
        s = pro_solo.summarise(games, kind)
        self.assertEqual(s["LeeSin"]["games"], 2)
        self.assertEqual(s["LeeSin"]["item1"], [(6692, 2)])
        self.assertEqual(s["LeeSin"]["boots"], [(3047, 1)])
        self.assertEqual(s["LeeSin"]["skill_max"], [("QEW", 2)])
        self.assertEqual(s["Vi"], {"games": 1, "item1": [], "boots": [], "skill_max": []})


if __name__ == "__main__":
    unittest.main()


class JoinTest(unittest.TestCase):
    def test_teleport_share_leans_on_the_lane_when_a_champion_has_few_games(self):
        spells = {"Gnar|TOP": [2, 0, 0, 0], "Jax|TOP": [98, 70, 280, 10]}
        share, casts = F.tp_rate(spells, "Gnar", "TOP")
        self.assertAlmostEqual(share, (0 + 10 * 70 / 100) / 12)
        self.assertAlmostEqual(casts, 4.0)
        self.assertIsNone(F.tp_rate(spells, "Gnar", "BOTTOM"))

    def test_ultimate_casts_merge_feed_events_close_together(self):
        g = game("A", "B", "blue", 1800, [[400, "ult:Shen", "b", 1, 1], [410, "ult:Shen", "b", 1, 1],
                                          [900, "ult:Shen", "b", 1, 1], [905, "ult:Shen", "r", 1, 1]])
        self.assertEqual(F.ult_rates([g]), {"Shen": 3.0})

    def test_spell_counts_from_a_match(self):
        from riot import spells
        with tempfile.TemporaryDirectory() as d, mock.patch.object(spells, "ROOT", pathlib.Path(d)):
            self.assertGreater(sum(v[1] for v in spells.load().values()), 1000)   # fresh clone: committed counts
        m = {"info": {"participants": [
            {"teamPosition": "TOP", "championId": 1, "summoner1Id": 4, "summoner2Id": 12, "summoner2Casts": 3,
             "challenges": {"teleportTakedowns": 1}},
            {"teamPosition": "", "championId": 2},
            {"teamPosition": "MIDDLE", "championId": 2, "summoner1Id": 14, "summoner2Id": 4}]}}
        counts = {}
        spells.add(counts, m, {1: "Annie", 2: "Olaf"})
        self.assertEqual(counts, {"Annie|TOP": [1, 1, 3, 1], "Olaf|MIDDLE": [1, 0, 0, 0]})


class SideTest(unittest.TestCase):
    def test_first_dragon_leans_red_by_side_and_a_strong_team_moves_it(self):
        base = {"first": {"dragon": {"blue_us": 37, "blue_n": 100, "us": 100, "n": 200}}}
        self.assertAlmostEqual(F.side_chance(None, None, base, "dragon"), 38 / 102)
        strong = {"first": {"dragon": {"us": 30, "n": 40, "blue_us": 12, "blue_n": 20}}}   # 75% where ~50% is usual
        self.assertGreater(F.side_chance(strong, None, base, "dragon"), 38 / 102)
        self.assertLess(F.side_chance(None, strong, base, "dragon"), 38 / 102)
