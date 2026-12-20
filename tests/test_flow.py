import unittest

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
