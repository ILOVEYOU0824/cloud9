import json
import re
import unittest

from riot import comp, i18n, plan, skills
from riot.model import Model, count
from tests.test_plan import FILL_B, FILL_R, game
from tests.test_skills import spell

HANGUL = re.compile("[가-힣]")


def skill_data():
    a = {"passive": {"name": "P", "name_en": "P", "tags": []},
         "spells": [dict(spell("Q", "돌격", "Dashes forward."), name_en="Charge"),
                    dict(spell("E", "기절", "Stuns the target."), name_en="Stun")],
         "enemytips": ["팁"], "enemytips_en": ["Tip"]}
    b = {"passive": {"name": "회복", "name_en": "Regrowth", "tags": ["heal"]},
         "spells": [dict(spell("E", "매혹", "Charms an enemy.", 12), name_en="Charm"),
                    dict(spell("R", "질주", "Dashes three times.", 140), name_en="Rush")],
         "enemytips": ["팁"], "enemytips_en": ["Tip"]}
    return {"Early": a, "Late": b}


class I18nTest(unittest.TestCase):
    def test_default_is_korean_and_using_resets(self):
        self.assertEqual(i18n.t("가", "a"), "가")
        with i18n.using("en"):
            self.assertEqual(i18n.t("가", "a"), "a")
        with i18n.using("fr"):   # unknown: Korean
            self.assertEqual(i18n.t("가", "a"), "가")
        self.assertEqual(i18n.t("가", "a"), "가")

    def test_lane_advice_in_both_languages(self):
        data = skill_data()
        ko = skills.lane_advice(data, "Early", "Late", lambda k: k)
        self.assertIn("Late E '매혹'(쿨타임 12초)이 빠진 걸 확인한 직후 Early Q '돌격'으로 붙어서", ko[0])
        with i18n.using("en"):
            en = skills.lane_advice(data, "Early", "Late", lambda k: k)
        self.assertEqual(len(en), len(ko))
        self.assertFalse(any(HANGUL.search(line) for line in en), en)
        self.assertIn("Late E 'Charm' (12s cooldown)", en[0])

    def test_full_plan_has_no_hangul_in_english(self):
        solo = Model(count([game("Early", "Late", i % 2 == 0) for i in range(400)]), k=(100, 50, 100))
        P = {"curve": {"Early|TOP": [[1000, 700], [1000, 500], [1000, 300]],
                       "Late|TOP": [[1000, 300], [1000, 500], [1000, 700]]}, "vs": {},
             "fight": {"Early|TOP": {"n": 100, "dmg": 0.30, "tank": 0.21, "cc": 10, "bld": 500}}}
        prof = {"Late": {"ap": 0.9, "tags": {"engage": 2, "split": 2}}, "J2": {"ap": 0.9, "tags": {"split": 2}},
                "M2": {"ap": 0.9, "tags": {"split": 1}}, "Early": {"ap": 0.1, "tags": {"split": 1, "dive": 2}}}
        args = (solo, P, prof, 0.5, {"TOP": "Early", **FILL_B}, {"TOP": "Late", **FILL_R}, str, None, skill_data())
        ko = plan.plan(*args)
        self.assertIn("30분 전", ko["macro"][0])
        with i18n.using("en"):
            en = plan.plan(*args)
        text = json.dumps(en, ensure_ascii=False)
        self.assertIsNone(HANGUL.search(text), HANGUL.findall(text)[:5])
        self.assertIn("before 30 min", en["macro"][0])
        self.assertEqual(len(en["fight"]), len(ko["fight"]))

    def test_gain_codes_do_not_depend_on_language(self):
        prof = {"Tank": {"ap": 0.9, "tags": {"engage": 2, "frontline": 1}}, "Init": {"ap": 0.9, "tags": {"engage": 2}}}
        before, after = comp.team(["Init"], prof), comp.team(["Init", "Tank"], prof)
        self.assertIn("앞라인 보강", comp.gains(before, after))
        with i18n.using("en"):
            self.assertIn("Adds front line", comp.gains(before, after))
            self.assertIn(("frontline", None), comp.gain_codes(before, after))


if __name__ == "__main__":
    unittest.main()
