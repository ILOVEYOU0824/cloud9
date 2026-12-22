import unittest

from riot import plan
from riot.i18n import using
from riot.model import POSITIONS, Model, count

FILL_B = {"JUNGLE": "J1", "MIDDLE": "M1", "BOTTOM": "B1", "UTILITY": "S1"}
FILL_R = {"JUNGLE": "J2", "MIDDLE": "M2", "BOTTOM": "B2", "UTILITY": "S2"}


def game(blue_top, red_top, blue_wins):
    return {"created": 0, 100: {"TOP": blue_top, **FILL_B}, 200: {"TOP": red_top, **FILL_R},
            "winner": 100 if blue_wins else 200}


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.solo = Model(count([game("Early", "Late", i % 2 == 0) for i in range(400)]), k=(100, 50, 100))
        # "Early" wins 70% of short games and 30% of long ones; "Late" the reverse.
        self.P = {"curve": {"Early|TOP": [[1000, 700], [1000, 500], [1000, 300]],
                            "Late|TOP": [[1000, 300], [1000, 500], [1000, 700]]},
                  "vs": {"J1|Late": [400, 300]},
                  "fight": {"Early|TOP": {"n": 100, "dmg": 0.30, "tank": 0.21, "cc": 10, "bld": 500},
                            "Late|TOP": {"n": 100, "dmg": 0.20, "tank": 0.30, "cc": 30, "bld": 100}}}

    def test_game_length_advice_never_contradicts_the_curve(self):
        say = lambda curve: plan.macro_plan(self.P, curve, {"TOP": "Early"}, {"TOP": "Late"}, {}, lambda k: k)[0]
        self.assertIn("어느 시간대든 우리가 앞서요", say([0.52, 0.58, 0.62]))      # favoured everywhere: no "avoid early"
        self.assertNotIn("초반 교전을 피하고", say([0.52, 0.58, 0.62]))
        self.assertIn("어느 시간대든 불리해요", say([0.40, 0.42, 0.43]))
        self.assertIn("시간대별 차이가 작아요", say([0.49, 0.50, 0.51]))
        self.assertIn("가장 강한 시간대는", say([0.44, 0.50, 0.58]))
        self.assertIn("초반 교전을 피하고", say([0.44, 0.50, 0.58]))
        self.assertNotIn("초반 교전을 피하고", say([0.56, 0.50, 0.57]))    # strong early too: don't tell them to wait
        self.assertNotIn("초반 교전을 피하고", say([0.516, 0.46, 0.53]))   # shown as 52%
        self.assertNotIn("35분이 넘으면 무리한 교전을 줄이세요", say([0.41, 0.56, 0.54]))

    def test_verdict_follows_the_shown_percentage(self):
        self.assertEqual(plan.verdict(0.4704), "불리")   # shown as 47.0%
        self.assertEqual(plan.verdict(0.4706), "팽팽")   # shown as 47.1%
        self.assertEqual(plan.verdict(0.5296), "유리")   # shown as 53.0%

    def test_curve_direction(self):
        self.assertLess(plan.lean(self.P, "Early|TOP"), 0)
        self.assertGreater(plan.lean(self.P, "Late|TOP"), 0)
        c = plan.time_curve(self.P, 0.5, {"TOP": "Early"}, {"TOP": "Late"})
        self.assertGreater(c[0], 0.5)
        self.assertAlmostEqual(c[1], 0.5, delta=0.01)
        self.assertLess(c[2], 0.5)

    def test_vs_uses_lane_table_for_same_role_and_shrinks_cross_role(self):
        p, g = plan.vs_rate(self.P, self.solo, "Early", "TOP", "Late", "TOP")
        self.assertEqual(g, 400)
        self.assertAlmostEqual(p, 0.5, delta=0.03)
        p, g = plan.vs_rate(self.P, self.solo, "J1", "JUNGLE", "Late", "TOP")
        self.assertEqual(g, 400)
        self.assertTrue(0.5 < p < 0.75)   # 75% raw, pulled toward the expected 50%

    def test_roles_need_three_picks_and_a_real_tank_share(self):
        self.assertIsNone(plan.roles_of(self.P, {"TOP": "Early"})["carry"])   # one pick: too early to name
        self.P["fight"].update({"J1|JUNGLE": {"n": 100, "dmg": 0.15, "tank": 0.20, "cc": 10, "bld": 100},
                                "M1|MIDDLE": {"n": 100, "dmg": 0.25, "tank": 0.10, "cc": 10, "bld": 100}})
        r = plan.roles_of(self.P, {"TOP": "Early", "JUNGLE": "J1", "MIDDLE": "M1"})
        self.assertEqual(r["carry"], "Early")
        self.assertIsNone(r["tank"])                     # 21% taken is no real frontline
        self.assertEqual(plan.roles_of(self.P, {"TOP": "Late", "JUNGLE": "J1", "MIDDLE": "M1"})["tank"], "Late")

    def test_fight_plan_never_names_nobody(self):
        for lang, word in (("en", "none"), ("ko", "없음")):
            with using(lang):
                self.assertNotIn(word, " ".join(plan.fight_plan({"fight": {}}, {"TOP": "A"}, {"TOP": "B"}, {}, str)))

    def test_engage_comp_is_not_told_to_avoid_fights(self):
        # Four engage tags beat three poke tags: the teamfight section says "start the fights", so no poke-siege line.
        prof = {"J1": {"tags": {"engage": 2, "poke": 1}}, "M1": {"tags": {"engage": 2, "poke": 1}}, "B1": {"tags": {"poke": 1}}}
        mine = {"TOP": "Early", **FILL_B}
        lines = plan.macro_plan(self.P, [0.5, 0.5, 0.5], mine, {"TOP": "Late"}, prof, lambda k: k)
        self.assertFalse(any("포킹으로" in x for x in lines))
        poke = {"J1": {"tags": {"poke": 2}}, "M1": {"tags": {"poke": 2}}}
        lines = plan.macro_plan(self.P, [0.5, 0.5, 0.5], mine, {"TOP": "Late"}, poke, lambda k: k)
        self.assertTrue(any("포킹으로" in x for x in lines))

    def test_full_plan_has_every_part(self):
        mine = {"TOP": "Early", **FILL_B}
        theirs = {"TOP": "Late", **FILL_R}
        out = plan.plan(self.solo, self.P, {}, 0.5, mine, theirs, str)
        self.assertEqual(len(out["matrix"]), 5)
        self.assertEqual({l["pos"] for l in out["lanes"]}, set(POSITIONS))
        top = next(l for l in out["lanes"] if l["pos"] == "TOP")
        self.assertEqual(top["timing"], "early")
        self.assertTrue(out["fight"] and out["macro"])
        self.assertIn("30분 전", out["macro"][0])

    def test_lane_line_does_not_contradict_the_laning_stat(self):
        mine, theirs = {"TOP": "Early", **FILL_B}, {"TOP": "Late", **FILL_R}
        top = lambda: next(l for l in plan.plan(self.solo, self.P, {}, 0.5, mine, theirs, str)["lanes"] if l["pos"] == "TOP")
        early_line = plan.t(*plan.LANE_TEXT[("팽팽", "early")])
        self.assertIn(early_line, top()["notes"])                       # no laning data: the timing line stays
        n = plan.MIN_LANE
        self.P["lane"] = {"Early|TOP|Late": [n, n // 10, 0], "Late|TOP|Early": [n, n // 4, 0]}   # Late gets ahead more
        notes = top()["notes"]
        self.assertNotIn(early_line, notes)
        self.assertTrue(notes[0].startswith("라인전에서 크게 앞서는 비율"))
        self.assertIn(f"(맞대결 {n}판, 챔피언 전체 성향으로 보정)", notes[0])

    def test_few_matchup_games_lean_on_each_champions_overall_rate(self):
        n = plan.MIN_LANE
        P = {"lane": {"A|MIDDLE|B": [n, 4, 0], "B|MIDDLE|A": [n, 0, 0]},
             "lane_all": {"A|MIDDLE": [1000, 100, 0], "B|MIDDLE": [1000, 60, 0]}}
        lp = plan.lane_phase(P, "A", "B", "MIDDLE")
        w = plan.LANE_PRIOR
        self.assertAlmostEqual(lp["mine"], (4 + w * 0.1) / (n + w))
        self.assertAlmostEqual(lp["theirs"], w * 0.06 / (n + w))          # 0 of 15 is not shown as 0%
        self.assertGreater(lp["theirs"], 0)


if __name__ == "__main__":
    unittest.main()
