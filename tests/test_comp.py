import unittest

from riot import comp

PROF = {
    "Tank": {"ap": 0.9, "tags": {"engage": 2, "frontline": 1}},
    "Init": {"ap": 0.9, "tags": {"engage": 2}},
    "Mage": {"ap": 0.9, "tags": {"poke": 2, "scaling": 1}},
    "Adc": {"ap": 0.1, "tags": {"scaling": 2}},
    "Bruiser": {"ap": 0.1, "tags": {"split": 2, "frontline": 1, "early": 1}},
}


class CompTest(unittest.TestCase):
    def test_labels_parse(self):
        labels = comp.parse_labels("Ornn AP engage+ frontline+ | Ezreal AD poke+")
        self.assertEqual(labels["Ornn"], {"dmg": "AP", "tags": {"engage": 2, "frontline": 2}})
        self.assertEqual(labels["Ezreal"]["tags"], {"poke": 2})

    def test_identity_and_warnings(self):
        t = comp.team(["Tank", "Init", "Mage", "Mage"], PROF)
        self.assertEqual(t["identity"], "engage")
        self.assertEqual(t["frontline"], 1)
        no_front = comp.team(["Init", "Mage", "Mage", "Mage"], PROF)
        notes = comp.warnings(no_front, comp.team(["Adc"], PROF))
        self.assertTrue(any("앞라인" in n for n in notes))
        self.assertTrue(any("마법" in n for n in notes))   # 90% magic damage

    def test_gains_name_what_a_pick_adds(self):
        before = comp.team(["Init", "Mage"], PROF)
        self.assertIn("앞라인 보강", comp.gains(before, comp.team(["Init", "Mage", "Tank"], PROF)))
        self.assertIn("돌격+2", comp.gains(before, comp.team(["Init", "Mage", "Tank"], PROF)))
        self.assertIn("피해 유형 균형", comp.gains(before, comp.team(["Init", "Mage", "Adc"], PROF)))

    def test_features_are_antisymmetric(self):
        a, b = comp.team(["Tank", "Mage"], PROF), comp.team(["Bruiser", "Adc"], PROF)
        self.assertEqual(comp.features(a, b), [-x for x in comp.features(b, a)])
        self.assertEqual(len(comp.features(a, b)), len(comp.FEATURE_NAMES))


if __name__ == "__main__":
    unittest.main()
