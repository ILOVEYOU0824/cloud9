import unittest

from riot.timeline import parse_timeline, team_pos


def frame(events=(), jungle=None):
    jungle = jungle or {2: 12, 7: 10}
    pf = {str(p): {"jungleMinionsKilled": jungle.get(p, 0), "minionsKilled": 5 * p, "totalGold": 1000 + p,
                   "xp": 900 + p} for p in range(1, 11)}
    return {"events": list(events), "participantFrames": pf}


def timeline(events, **kw):
    return {"info": {"frames": [frame(events, **kw)] + [frame(**kw) for _ in range(15)]}}


class TimelineTest(unittest.TestCase):
    def test_roles_follow_participant_order(self):
        self.assertEqual(team_pos(1), (100, "TOP"))
        self.assertEqual(team_pos(7), (200, "JUNGLE"))
        self.assertEqual(team_pos(10), (200, "UTILITY"))

    def test_skills_items_undo_and_kills(self):
        events = [
            {"type": "ITEM_PURCHASED", "participantId": 1, "itemId": 1055, "timestamp": 2000},
            {"type": "ITEM_PURCHASED", "participantId": 1, "itemId": 2003, "timestamp": 2500},   # potion: dropped
            {"type": "SKILL_LEVEL_UP", "participantId": 1, "skillSlot": 1, "levelUpType": "NORMAL", "timestamp": 3000},
            {"type": "SKILL_LEVEL_UP", "participantId": 1, "skillSlot": 3, "levelUpType": "EVOLVE", "timestamp": 3100},
            {"type": "ITEM_PURCHASED", "participantId": 1, "itemId": 3057, "timestamp": 276000},
            {"type": "ITEM_PURCHASED", "participantId": 1, "itemId": 1036, "timestamp": 277000},
            {"type": "ITEM_UNDO", "participantId": 1, "beforeId": 1036, "afterId": 0, "timestamp": 278000},
            {"type": "CHAMPION_KILL", "killerId": 6, "victimId": 1, "assistingParticipantIds": [7],
             "position": {"x": 1800, "y": 11000}, "timestamp": 400000},
            {"type": "CHAMPION_KILL", "killerId": 3, "victimId": 8, "timestamp": 1300000},          # after 20 min
        ]
        players, kills = parse_timeline("KR_1", timeline(events))
        top = players[0]
        self.assertEqual(top[1:5], (1, 100, "TOP", "Q"))
        self.assertEqual(top[5], "1055:2 3057:276")
        self.assertEqual(top[6], 276)                       # first back
        self.assertEqual(top[7:], (1001, 1001, 901, 901, 5, 5))
        self.assertEqual(kills, [("KR_1", 400, 6, 1, "7", 1800, 11000)])

    def test_rejects_games_whose_order_is_not_by_role(self):
        self.assertIsNone(parse_timeline("KR_2", timeline([], jungle={3: 12, 7: 10})))
        self.assertIsNone(parse_timeline("KR_3", {"info": {"frames": [frame()] * 3}}))
