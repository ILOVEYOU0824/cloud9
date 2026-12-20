import unittest

from riot import skills


def spell(slot, name, en, cd=10):
    return {"slot": slot, "name": name, "en": en, "cd": [cd], "tags": skills.tags_of(en)}


class SkillsTest(unittest.TestCase):
    def test_tags(self):
        self.assertEqual(skills.tags_of("Ahri sends out and pulls back her orb, dealing damage."), [])
        self.assertIn("hard_cc", skills.tags_of("Morgana binds an enemy in place."))
        self.assertIn("dash", skills.tags_of("Fizz dashes through his target."))
        self.assertNotIn("heal", skills.tags_of("deals damage based on missing health"))
        self.assertIn("spell_shield", skills.tags_of("Creates a magical barrier that blocks a single enemy ability."))

    def test_josa(self):
        self.assertEqual(skills.josa("매혹", "으로/로"), "매혹으로")
        self.assertEqual(skills.josa("질풍검'(쿨타임 0.5초)", "으로/로"), "질풍검'(쿨타임 0.5초)으로")   # particle follows the name
        self.assertEqual(skills.josa("'강탈'(쿨타임 80초)[강한 CC]", "을/를"), "'강탈'(쿨타임 80초)[강한 CC]을")
        self.assertEqual(skills.josa("'대지의 파동'(쿨타임 14초)", "이/가"), "'대지의 파동'(쿨타임 14초)이")
        self.assertEqual(skills.josa("나르!", "은/는"), "나르!는")
        self.assertEqual(skills.josa("궁(R) '바람 장막'", "을/를"), "궁(R) '바람 장막'을")
        self.assertEqual(skills.josa("발", "으로/로"), "발로")

    def test_advice_names_the_skills(self):
        data = {"A": {"passive": {"name": "P", "tags": []}, "spells": [spell("Q", "돌격", "Dashes forward."),
                                                                     spell("E", "기절", "Stuns the target.")]},
                "B": {"passive": {"name": "P", "tags": []}, "spells": [spell("E", "매혹", "Charms an enemy.", 12),
                                                                     spell("R", "질주", "Dashes three times.", 140)]}}
        out = skills.lane_advice(data, "A", "B", lambda k: k)
        self.assertIn("B E '매혹'(쿨타임 12초)이 빠진 걸 확인한 직후 A Q '돌격'으로 붙어서", out[0])
        self.assertTrue(any("A E '기절'로 끊으세요" in line for line in out))
        self.assertTrue(any("궁(R) '질주'" in line for line in out))

    def test_no_wait_for_cc_that_is_back_in_seconds(self):
        data = {"A": {"passive": {"name": "P", "tags": []}, "spells": [spell("Q", "돌격", "Dashes forward.")]},
                "B": {"passive": {"name": "P", "tags": []}, "spells": [spell("E", "서리", "Stuns the target.", 1.5),
                                                                     spell("Q", "맹습", "Knocks up enemies.", 18)]}}
        out = skills.lane_advice(data, "A", "B", lambda k: k)
        self.assertFalse(any("서리" in line and "빠진 걸" in line for line in out))
        self.assertIn("'맹습'(쿨타임 18초)이 빠진 걸 확인한 직후", out[0])

    def test_no_wait_for_an_ultimate_that_is_back_in_seconds(self):
        quick = {"passive": {"name": "P", "tags": []}, "spells": [spell("R", "균열", "Teleports and dashes to a location.", 5)]}
        slow = {"passive": {"name": "P", "tags": []}, "spells": [spell("R", "벽", "Stuns enemies hit.", 120)]}
        data = {"A": {"passive": {"name": "P", "tags": []}, "spells": []}, "Q": quick, "S": slow}
        self.assertFalse(any("균열" in line for line in skills.lane_advice(data, "A", "Q", lambda k: k)))
        self.assertTrue(any("6레벨부터" in line and "벽" in line for line in skills.lane_advice(data, "A", "S", lambda k: k)))
        fight = " ".join(skills.fight_keys(data, ["A"], ["Q", "S"], lambda k: k))
        self.assertIn("벽", fight)
        self.assertNotIn("균열", fight)


if __name__ == "__main__":
    unittest.main()
