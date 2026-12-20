import unittest

from riot.collect import parse_match

POSITIONS = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]


def match(queue=420, duration=1800, positions=POSITIONS):
    parts = [{"teamId": team, "teamPosition": pos, "championId": i, "championName": f"C{i}", "win": team == 100,
              "challenges": {"laningPhaseGoldExpAdvantage": int(team == 100), "soloKills": 2}}
             for i, (team, pos) in enumerate([(t, p) for t in (100, 200) for p in positions])]
    return {"metadata": {"matchId": "KR_1"},
            "info": {"queueId": queue, "gameDuration": duration, "gameVersion": "15.24.123.4567",
                     "gameCreation": 1, "participants": parts,
                     "teams": [{"teamId": 100, "bans": [{"pickTurn": 1, "championId": 99},
                                                        {"pickTurn": 2, "championId": -1}],
                                "objectives": {"dragon": {"first": True, "kills": 3}}},
                               {"teamId": 200, "bans": []}]}}


class ParseMatch(unittest.TestCase):
    def test_solo_game(self):
        m, picks, bans, stats, lane, objectives = parse_match(match())
        self.assertEqual(m, ("KR_1", "15.24", 1, 1800))
        self.assertEqual(len(picks), 10)
        self.assertEqual(sum(p[5] for p in picks), 5)
        self.assertEqual(bans, [("KR_1", 100, 1, 99)])  # -1 means no ban
        self.assertEqual(len(stats), 10)
        self.assertEqual(len(stats[0]), 13)
        self.assertEqual(len(lane[0]), 12)
        self.assertEqual(sum(r[4] for r in lane), 5)   # blue won every lane
        self.assertEqual(objectives[0], ("KR_1", 100, 0, 1, 0, 0, 0, 3, 0, 0, 0))
        self.assertEqual(objectives[1][3], 0)          # red: no first dragon, missing objectives tolerated

    def test_rejects_other_queue_remake_and_missing_position(self):
        self.assertIsNone(parse_match(match(queue=450)))
        self.assertIsNone(parse_match(match(duration=200)))
        self.assertIsNone(parse_match(match(positions=["TOP", "", "MIDDLE", "BOTTOM", "UTILITY"])))


if __name__ == "__main__":
    unittest.main()
