import collections
import unittest

from fearless.macro import rows_for, side_of


class MacroTest(unittest.TestCase):
    def test_side_of_map(self):
        self.assertEqual(side_of({"x": 7621, "y": 2640}), "bot")    # blue side red buff
        self.assertEqual(side_of({"x": 7248, "y": 12240}), "top")   # red side red buff

    def test_rows_pick_the_jungler_and_firsts(self):
        g = {"clock": 0, "teams": {"A": "blue", "B": "red"}, "winner": "A",
             "players": {"a1": ("A", "Jg", "blue"), "a2": ("A", "Mid", "blue"), "b1": ("B", "Jg2", "red")},
             "monsters": collections.Counter({"a1": 5, "a2": 1, "b1": 3}),
             "level2": {"a1": (100, {"x": 7600, "y": 2600}), "a2": (120, {"x": 7000, "y": 7100}), "b1": (200, {"x": 1, "y": 9})},
             "first": {"blood": ("B", 230.4), "dragon": ("A", 400.0)},
             "grubs": collections.Counter({"A": 4, "B": 2}), "herald": collections.Counter({"A": 1})}
        rows = {r["team_id"]: r for r in rows_for("g1", g, {"A": "Team A"})}
        a, b = rows["A"], rows["B"]
        self.assertEqual((a["jungler"], a["jungle_start"], a["won"], a["team_name"]), ("Jg", "bot", 1, "Team A"))
        self.assertEqual(b["jungle_start"], "")             # level 2 too late to be the first camp
        self.assertEqual((a["first_blood"], b["first_blood"], b["first_blood_s"], a["first_blood_s"]), (0, 1, 230, ""))
        self.assertEqual((a["first_dragon"], a["first_dragon_s"], a["grubs"], a["herald"], b["herald"]), (1, 400, 4, 1, 0))
        self.assertEqual(a["length_s"], "")                  # no end event in this game


    def test_team_summary(self):
        from riot.model import macro_summary
        base = {"first_blood": "0", "first_dragon": "0", "first_tower": "0", "herald": "0", "first_scuttle": "0",
                "grubs": "3", "grubs_total": 6, "first_blood_s": "", "first_dragon_s": "", "first_tower_s": "", "jungler": "J"}
        rows = [dict(base, side="blue", jungle_start="top", first_dragon="1", first_dragon_s="400", won="1", length_s="1700"),
                dict(base, side="blue", jungle_start="bot", herald="2", won="0", length_s="2400"),
                dict(base, side="red", jungle_start="", first_dragon="1", first_dragon_s="500", grubs="0", won="1", length_s="")]
        m = macro_summary(rows)
        self.assertEqual((m["games"], m["first_dragon"], m["herald"], m["grubs"], m["grubs_total"]), (3, 2, 1, 6, 18))
        self.assertEqual(m["first_dragon_s"], 500)   # upper median of [400, 500]
        self.assertEqual((m["won_length_s"], m["lost_length_s"]), (1700, 2400))   # a game with no length is skipped
        self.assertEqual(m["jungle"], {"blue": {"top": 1, "bot": 1}, "red": {}})
        self.assertIsNone(macro_summary([]))


    def test_game_time_stops_during_a_pause(self):
        import json, os, tempfile, zstandard
        from fearless.macro import game_rows
        def ev(at, ty, clock=None, actor=None):
            g = {"id": "g1"}
            if clock is not None:
                g["clock"] = clock
            return {"occurredAt": f"2025-01-01T00:{at}Z", "events": [{"type": ty, "actor": actor or {},
                                                                     "seriesStateDelta": {"games": [g]}}]}
        tower = {"type": "team", "id": "A"}
        lines = [ev("00:00", "game-set-gameClock", {"currentSeconds": 0}), ev("00:00", "game-started-gameClock", {}),
                 ev("05:00", "game-stopped-gameClock", {}),           # 300 s played, then a 10-minute pause
                 ev("15:00", "game-started-gameClock", {}), ev("16:00", "team-destroyed-tower", actor=tower),
                 ev("40:00", "team-won-game", actor=tower)]   # 300 + 25 min of play: the length leaves the pause out
        fd, path = tempfile.mkstemp(suffix=".jsonl.zst"); os.close(fd)
        try:
            with zstandard.open(path, "wt", encoding="utf-8") as f:
                f.write("\n".join(json.dumps(x) for x in lines))
            g = game_rows(path)["g1"]
            self.assertEqual(g["first"]["tower"], ("A", 360.0))
            self.assertEqual((g["winner"], g["end"]), ("A", 1800.0))
        finally:
            os.remove(path)


    def test_jungle_starts_follow_the_player(self):
        from riot.model import jungle_starts
        row = lambda gid, team, side, start, jg="Jg ": {"jungler": jg, "jungle_start": start, "side": side, "team_name": team}
        macro = {("g1", "A"): row("g1", "Old", "blue", "top"), ("g2", "B"): row("g2", "New", "blue", "bot"),
                 ("g3", "B"): row("g3", "New", "red", "top"), ("g0", "C"): row("g0", "Older", "red", "bot")}
        started = {"g1": "2025-06-01T00", "g2": "2025-07-01T00", "g3": "2025-08-01T00", "g0": "2023-01-01T00"}
        js = jungle_starts(macro, started)["Jg"]   # padded name stripped; g0 is older than SCOUT_DAYS
        self.assertEqual((js["blue"], js["red"]), ({"top": 1, "bot": 1}, {"top": 1}))
        self.assertEqual(js["teams"], ["New", "Old"])


if __name__ == "__main__":
    unittest.main()


class PlayerStatsTest(unittest.TestCase):
    def test_box_score_takes_gold_at_15_by_game_clock_and_counts_assists(self):
        import json, os, tempfile, zstandard
        from fearless.player_stats import game_stats, rows_for
        def ev(at, ty, clock=None, actor=None, target=None):
            g = {"id": "g1"}
            if clock is not None:
                g["clock"] = clock
            return {"occurredAt": f"2025-01-01T00:{at}Z", "events": [{"type": ty, "actor": actor or {}, "target": target or {},
                                                                     "seriesStateDelta": {"games": [g]}}]}
        def pl(pid, team, money, kills=0, deaths=0, helpers=()):
            return {"type": "player", "state": {"id": pid, "name": pid + " ", "teamId": team, "game": {
                "kills": kills, "deaths": deaths, "totalMoneyEarned": money,
                "killAssistsReceivedFromPlayer": [{"playerId": h, "killAssistsReceived": 1} for h in helpers]}}}
        lines = [ev("00:00", "game-set-gameClock", {"currentSeconds": 0}), ev("00:00", "game-started-gameClock", {}),
                 ev("05:00", "game-stopped-gameClock", {}), ev("10:00", "game-started-gameClock", {}),   # 5-minute pause
                 ev("19:00", "player-killed-player", actor=pl("a", "A", 5000, kills=1, helpers=["b"]), target=pl("x", "X", 4000, deaths=1)),
                 ev("21:00", "player-killed-player", actor=pl("a", "A", 7000, kills=2), target=pl("x", "X", 4500, deaths=2)),
                 ev("22:00", "player-completed-increaseLevel", actor=pl("b", "A", 3000))]
        fd, path = tempfile.mkstemp(suffix=".jsonl.zst"); os.close(fd)
        try:
            with zstandard.open(path, "wt", encoding="utf-8") as f:
                f.write("\n".join(json.dumps(x) for x in lines))
            rows = {r["player"]: r for r in rows_for("g1", game_stats(path)["g1"])}
        finally:
            os.remove(path)
        # 19:00 wall clock is 14:00 of game time (paused 5 min): inside 15 minutes; 21:00 is 16:00, outside.
        self.assertEqual((rows["a"]["kills"], rows["a"]["gold15"], rows["a"]["gold"]), (2, 5000, 7000))
        self.assertEqual((rows["x"]["deaths"], rows["x"]["gold15"]), (2, 4000))
        self.assertEqual(rows["b"]["assists"], 1)       # credited from the killer's assist list; names come stripped
