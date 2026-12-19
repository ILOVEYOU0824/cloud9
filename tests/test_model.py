import unittest

from riot.model import ORDER, POSITIONS, Model, comfort, count, draft_state, wilson


def game(blue, red, blue_wins):
    return {"created": 0, 100: dict(zip(POSITIONS, blue)), 200: dict(zip(POSITIONS, red)),
            "winner": 100 if blue_wins else 200}


FILL_B = ["J1", "M1", "B1", "S1"]
FILL_R = ["J2", "M2", "B2", "S2"]


class ModelTest(unittest.TestCase):
    def setUp(self):
        # "Strong" top wins 80% against "Weak"; "Counter" beats Strong in lane every time.
        games = []
        for i in range(500):
            games.append(game(["Strong"] + FILL_B, ["Weak"] + FILL_R, i % 5 != 0))
            games.append(game(["Weak"] + FILL_R, ["Strong"] + FILL_B, i % 5 == 0))
        for _ in range(60):
            games.append(game(["Counter"] + FILL_R, ["Strong"] + FILL_B, True))
        self.m = Model(count(games), k=(100, 50, 100))   # small fixture: weak shrinkage so effects show

    def test_strength_and_prediction(self):
        self.assertGreater(self.m.strength("Strong", "TOP"), self.m.strength("Weak", "TOP"))
        self.assertGreater(self.m.blue_win({"TOP": "Strong"}, {"TOP": "Weak"}), 0.65)
        self.assertAlmostEqual(self.m.blue_win({}, {}), 0.5, delta=0.05)

    def test_counters_listed_worst_first(self):
        rows = self.m.matchups("Strong", "TOP")
        self.assertEqual(rows[0][0], "Counter")
        self.assertEqual(rows[-1][0], "Weak")

    def test_pro_layer_starts_from_solo_queue(self):
        empty = Model(count([]), prior=self.m)
        self.assertAlmostEqual(empty.strength("Strong", "TOP"), self.m.strength("Strong", "TOP"))
        self.assertAlmostEqual(empty.lane_edge("Strong", "Counter", "TOP"), self.m.lane_edge("Strong", "Counter", "TOP"))
        # Pro games where Weak always wins pull its strength up, but only part of the way.
        pro = Model(count([game(["Weak"] + FILL_R, ["Strong"] + FILL_B, True) for _ in range(30)]), prior=self.m)
        self.assertGreater(pro.strength("Weak", "TOP"), self.m.strength("Weak", "TOP"))
        self.assertLess(pro.blue_win({"TOP": "Weak"}, {"TOP": "Strong"}), 0.7)
        self.assertEqual(pro.assignments(["J1", "Strong"])[0][1], {"TOP": "Strong", "JUNGLE": "J1"})

    def test_comfort_picks_raise_win_chance(self):
        blue, red = ["Strong"] + FILL_B, ["Weak"] + FILL_R
        base = self.m.draft_win(blue, red)
        practised = {"TOP": {"Strong": 9}, "JUNGLE": {"J1": 3}, "MIDDLE": {"M1": 2}}   # 2 comfort picks
        self.assertEqual(comfort({"TOP": "Strong", "JUNGLE": "J1", "MIDDLE": "M1"}, practised), 2)
        self.m.comfort_w = 0.2
        with_pools = self.m.draft_win(blue, red, pools={"blue": practised, "red": {}})
        self.assertGreater(with_pools, base)
        self.assertAlmostEqual(self.m.draft_win(blue, red, pools={}), base)

    def test_roles_inferred_without_positions(self):
        (p, best), *_ = self.m.assignments(["J1", "Strong"])
        self.assertEqual(best, {"TOP": "Strong", "JUNGLE": "J1"})
        self.assertGreater(p, 0.5)
        self.assertEqual(self.m.assignments(["J1"], {"J1": "MIDDLE"})[0][1], {"MIDDLE": "J1"})

    def test_draft_order(self):
        self.assertEqual(len(ORDER), 20)
        st = draft_state("red", [f"c{i}" for i in range(7)])
        self.assertEqual(st["red_bans"], ["c0", "c2", "c4"])   # red drafts first under first selection
        self.assertEqual(st["red_picks"], ["c6"])
        self.assertEqual(st["next"], {"index": 7, "side": "blue", "action": "pick"})

    def test_advice_respects_counter_pick_risk(self):
        # Blue first pick: Strong is best on its own, but Red can answer with Counter.
        actions = ["x1", "x2", "x3", "x4", "x5", "x6"]
        state, advice = self.m.advise("blue", actions, locked=["Weak"])
        self.assertEqual(advice["action"], "pick")
        keys = [r["key"] for r in advice["rows"]]
        self.assertNotIn("Weak", keys)
        strong = next(r for r in advice["rows"] if r["key"] == "Strong")
        self.assertEqual(strong["reply"], "Counter")
        self.assertLess(strong["after_reply"], strong["win"])

    def test_full_draft_runs_every_step(self):
        # Fill all 20 steps with the top advice, for both first-selection choices.
        pool = ["Strong", "Weak", "Counter"] + FILL_B + FILL_R
        for first in ("blue", "red"):
            actions = []
            extra = iter(f"ban{i}" for i in range(20))
            while len(actions) < 20:
                state, advice = self.m.advise(first, actions)
                rows = [r["key"] for r in advice["rows"] if r["key"] in pool]
                actions.append(rows[0] if rows and advice["action"] == "pick" else next(extra))
            state, advice = self.m.advise(first, actions)
            self.assertIsNone(advice)
            self.assertEqual((len(state["blue_picks"]), len(state["red_picks"])), (5, 5))

    def test_wilson(self):
        lo, hi = wilson(60, 100)
        self.assertTrue(lo < 0.6 < hi)
        self.assertEqual(wilson(0, 0), (None, None))


if __name__ == "__main__":
    unittest.main()
