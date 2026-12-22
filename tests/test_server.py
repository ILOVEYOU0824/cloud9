import pathlib
import tempfile
import unittest
from unittest import mock

from riot.server import elo_elsewhere, league_of

needs_model = unittest.skipUnless((pathlib.Path(__file__).resolve().parents[1] / "cache" / "model.json").exists(),
                                  "needs a built model (python -m riot.setup --no-serve)")


class LeagueTest(unittest.TestCase):
    def test_league_family(self):
        self.assertEqual(league_of("LTA North"), "LCS")
        self.assertEqual(league_of("LTA South"), "CBLOL")
        self.assertEqual(league_of("LCS 2027"), "LCS")
        self.assertEqual(league_of("LEC - Spring 2026"), "LEC")

    def test_elo_from_another_league(self):
        saved = {"pro": {"teams": {"BNK FEARX": {"league": "LCK 2027"}, "Old": {"league": "LTA North"}},
                         "renamed": {"BNK FearX": "BNK FEARX"}}}
        self.assertEqual(elo_elsewhere(saved, {"teams": {"BNK FearX": {}}}, "LCS 2027"), ["LCK"])   # renamed team
        self.assertIsNone(elo_elsewhere(saved, {"teams": {"Old": {}}}, "LCS 2027"))               # LTA North = LCS
        self.assertIsNone(elo_elsewhere(saved, {}, "LCS 2027"))                                    # no record

    def test_no_pro_games_means_no_duels(self):
        from riot import server
        self.assertEqual(server.lane_duels({}, {"blue": {}, "red": {}}), [])
        self.assertEqual(server.current_teams({}), {})

    def test_bad_content_length_gets_an_answer(self):
        import http.client
        import threading
        from riot import server
        httpd = server.Server(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            for size, status in (("abc", 400), ("-1", 400), ("9" * 5000, 413)):
                c = http.client.HTTPConnection(*httpd.server_address, timeout=5)
                c.putrequest("POST", "/api/draft")
                c.putheader("Content-Length", size)
                c.endheaders()
                self.assertEqual(c.getresponse().status, status)
                c.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_a_closed_tab_is_not_an_error(self):
        import contextlib
        import io
        from riot import server
        for error, printed in ((ConnectionAbortedError(), False), (KeyError("x"), True)):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                try:
                    raise error
                except Exception:
                    server.Server.handle_error(object.__new__(server.Server), None, ("127.0.0.1", 1))
            self.assertEqual(bool(err.getvalue()), printed)

    def test_head_to_heads_show_the_real_record(self):
        from riot import server
        saved = {"pro": {"counts": {"lane": {"A|TOP|B": [4, 2.6]}}, "lane_record": {"A|TOP|B": [4, 1], "A|TOP|C": [2, 2]}}}
        with mock.patch.object(server.State, "saved", saved):
            self.assertEqual([(r["key"], r["games"], r["wins"]) for r in server.pro_lane("A", "TOP")], [("B", 4, 1)])
        self.assertEqual(server.lane_record({"pro": {"counts": {}}}), {})   # an older model.json: nothing rather than adjusted wins

    @needs_model
    def test_head_to_head_follows_renames_and_team_ids(self):
        from unittest import mock
        from riot import server
        series = ([("2026-01-02", "LCS", {"1": 2, "2": 1}), ("2026-03-04", "LCS", {"1": 0, "2": 2}),
                   ("2026-05-06", "LCS", {"1": 2, "3": 0})],
                  {"Old C9": "1", "TL Honda": "2", "TL Alienware": "2", "FLY": "3"})
        saved = {"pro": {"renamed": {"Old C9": "C9"}}}
        with mock.patch.object(server, "series_results", return_value=series):
            h = server.head_to_head(saved, "C9", "TL Alienware")
            self.assertEqual((h["series"], h["games"]), (2, [2, 3]))      # both TL names are one team id
            self.assertEqual(h["last"][0]["date"], "2026-03-04")         # newest first
            self.assertEqual(server.head_to_head(saved, "C9", "C9")["series"], 0)
            self.assertEqual(server.head_to_head(saved, "C9", "New team")["series"], 0)

    @needs_model
    def test_last_meeting_lists_each_games_bans_and_picks(self):
        import csv, os, tempfile
        from unittest import mock
        from riot import server, model as M
        cols = ["series_id", "event", "stage", "game_id", "game_number", "patch", "started_at", "seq", "action",
                "team_id", "team_name", "side", "champion", "player", "won"]
        rows = []
        def game(sid, gid, num, at, a_side, a_won, a_champs, b_champs):
            for i, (a, b) in enumerate(zip(a_champs, b_champs)):
                act = "ban" if i == 0 else "pick"
                rows.append([sid, "LCS", "", gid, num, "", at, 2 * i + 1, act, "1", "C9", a_side, a, "", int(a_won)])
                rows.append([sid, "LCS", "", gid, num, "", at, 2 * i + 2, act, "2", "TL", "red" if a_side == "blue" else "blue", b, "", int(not a_won)])
        game("s1", "g1", 1, "2026-01-01T10:00Z", "blue", True, ["Ahri", "K'Sante"], ["Vi", "Azir"])        # older series
        game("s2", "g3", 2, "2026-03-01T11:00Z", "red", True, ["Jinx", "Rakan"], ["Orianna", "Sion"])
        game("s2", "g2", 1, "2026-03-01T10:00Z", "blue", False, ["Kalista", "Rell"], ["Lee Sin", "Xin Zhao"])
        game("s3", "g4", 1, "2026-04-01T10:00Z", "blue", True, ["Ahri", "Vi"], ["Azir", "Jinx"])           # TL is "2", other is not C9
        rows[-4:] = [[*r[:9], "3" if r[9] == "1" else r[9], *r[10:]] for r in rows[-4:]]
        fd, path = tempfile.mkstemp(suffix=".csv"); os.close(fd)
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f); w.writerow(cols); w.writerows(rows)
            server.grid_keys.cache_clear()
            with mock.patch.object(M, "PRO_DRAFTS", pathlib.Path(path)):
                m = server.last_meeting("1", "2")
            self.assertEqual((m["date"], [g["game"] for g in m["games"]]), ("2026-03-01", [1, 2]))
            g1 = m["games"][0]
            self.assertEqual((g1["a_side"], g1["a_won"], g1["a"], g1["b"]),
                             ("blue", False, {"ban": ["Kalista"], "pick": ["Rell"], "players": [""]},
                              {"ban": ["LeeSin"], "pick": ["XinZhao"], "players": [""]}))
            self.assertIsNone(server.last_meeting("1", "9"))
        finally:
            os.remove(path)

    def test_duel_summary_and_opponents(self):
        from riot.server import duel_summary, opponents_view
        games = [["2026-01-01", "LCS", "MIDDLE", "Azir", "Viktor", 1], ["2026-02-01", "LCS", "MIDDLE", "Azir", "Ryze", 0],
                 ["2026-03-01", "LCS", "MIDDLE", "Orianna", "Viktor", 1]]
        s = duel_summary(games)
        self.assertEqual((s["games"], s["wins"]), (3, 2))
        self.assertEqual(s["mine"][0], {"key": "Azir", "games": 2, "wins": 1})
        self.assertEqual(s["theirs"][0], {"key": "Viktor", "games": 2, "wins": 2})   # wins are ours in those games
        self.assertEqual(s["last"][0]["date"], "2026-03-01")
        self.assertIsNone(s["box"])
        boxed = [games[0] + [[4, 1, 6, 500]], games[1] + [[0, 3, 2, -700]], games[2]]
        s = duel_summary(boxed)
        self.assertEqual(s["box"], {"games": 2, "k": 2.0, "d": 2.0, "a": 4.0, "gold15": -100})   # only games with a box score
        self.assertEqual([g["box"] for g in s["last"]], [None, [0, 3, 2, -700], [4, 1, 6, 500]])
        rec = {"duels": {"Old": games * 3, "Now": games[:1], "Top": [["2026-01-01", "LCS", "TOP", "Gnar", "Jax", 1]]}}
        rows = opponents_view(rec, "MIDDLE", {"Now": "TL"})
        self.assertEqual([r["name"] for r in rows], ["Now", "Old"])     # today's rosters first; other lanes left out
        self.assertEqual(rows[0]["team"], "TL")

    def test_lane_gold_by_opponent_champion(self):
        from riot.server import lane_gold
        g = lambda own, opp, gd, pos="MIDDLE": ["d", "e", pos, own, opp, 1, [1, 1, 1, gd]]
        saved = {"pro": {"players": {"A": {"duels": {"X": [g("Azir", "Viktor", 300), g("Azir", "Viktor", -100), g("Ryze", "Viktor", 900)]}},
                                     "B": {"duels": {"Y": [g("Azir", "Viktor", 400), g("Azir", "Ahri", 50), g("Azir", "Viktor", 999, "TOP")]}}}}}
        self.assertEqual(lane_gold(saved, "Azir", "MIDDLE"), {"Viktor": [3, 200]})   # Ahri has 1 game; other lane and champion left out
        self.assertIsNone(lane_gold(saved, "Azir", "MIDDLE", overall=True))            # 4 games: under 5
        saved["pro"]["players"]["C"] = {"duels": {"Z": [g("Azir", "Ahri", 150)]}}
        self.assertEqual(lane_gold(saved, "Azir", "MIDDLE", overall=True), [5, 160])

    def test_player_view_lists_lane_opponents_champions(self):
        from unittest import mock
        from riot import server
        g = lambda opp_champ, won, gd=None: ["d", "e", "MIDDLE", "Azir", opp_champ, won] + ([[1, 1, 1, gd]] if gd is not None else [])
        rec = {"teams": {"T": {"Azir": [6, 3]}}, "duels": {"Q": [g("Ahri", 0, -300), g("Ahri", 0, -100), g("Ahri", 1)], "R": [g("Viktor", 1), g("Viktor", 1)]}}
        with mock.patch.object(server.State, "solo", {}):
            v = server.player_view("MIDDLE", {"player": "Loki"}, rec, "T")
        self.assertEqual(v["vs_champs"], [{"key": "Ahri", "games": 3, "wins": 1, "gold15": -200}])   # Viktor: 2 games, left out

    def test_pro_box_by_champion(self):
        from riot.server import pro_box
        rec = {"duels": {"A": [["d", "e", "MIDDLE", "Azir", "X", 1, [4, 1, 6, 500]], ["d", "e", "MIDDLE", "Azir", "Y", 0, [0, 2, 1, -300]]],
                         "B": [["d", "e", "MIDDLE", "Ryze", "Z", 1, [2, 0, 3, 100]], ["d", "e", "MIDDLE", "Ryze", "Z", 1]]}}
        b = pro_box(rec)
        self.assertEqual(b["all"], {"games": 3, "k": 2.0, "d": 1.0, "a": 3.3, "gold15": 100})
        self.assertEqual(b["champs"]["Azir"], (2, 3.7, 100))
        self.assertEqual(b["champs"]["Ryze"], (1, 5.0, 100))          # a game without a box score is left out
        self.assertEqual(pro_box({}), {"recent": None, "all": None, "champs": {}})
        self.assertIsNone(b["recent"])                                     # under 10 box games: no lane-gold line
        many = {"duels": {"A": [[f"2026-01-{i:02d}", "e", "MIDDLE", "Azir", "X", 1, [1, 1, 1, 400 + 50 * (i % 3)]] for i in range(1, 13)]}}
        r = pro_box(many)["recent"]
        self.assertEqual((r["games"], r["gold15"]), (12, 450))
        self.assertGreater(r["z"], 1.64)

    def test_champion_page_opens_on_the_main_pro_lane(self):
        from riot.server import default_pos
        solo = {"TOP": [5000, 2500], "JUNGLE": [1300, 650], "MIDDLE": [0, 0]}
        self.assertEqual(default_pos(solo, {"JUNGLE": 274, "TOP": 1}), "JUNGLE")
        self.assertEqual(default_pos(solo, {"JUNGLE": 5}), "TOP")              # too few pro games
        self.assertEqual(default_pos(solo, {"MIDDLE": 50}), "TOP")             # no solo games there to list counters
        self.assertEqual(default_pos(solo, {}), "TOP")

    def test_champion_page_pros_and_partners(self):
        from riot import server, model as M
        saved = {"pro": {"teams": {"C9": {"roster": {"UTILITY": {"player": "CoreJJ"}}}},
                         "players": {"CoreJJ": {"teams": {"TL": {"Rakan": [3, 1]}, "C9": {"Rakan": [2, 2]}}},
                                     "One": {"teams": {"X": {"Rakan": [1, 1]}}}}}}
        rows = server.pro_players(saved, "Rakan")
        self.assertEqual([(r["name"], r["games"], r["wins"], r["team"]) for r in rows], [("CoreJJ", 5, 3, "C9")])  # 1 game: left out
        self.assertIsNone(rows[0]["box"])                                  # no lane duels with a box score
        self.assertNotIn("rec", rows[0])
        pair = lambda c1, p1, c2, p2, g, w: (f"{c1}|{p1}|{c2}|{p2}", [g, w])
        counts = M.count([])
        counts["pair"] = dict([pair("Xayah", "BOTTOM", "Rakan", "UTILITY", 400, 260), pair("Jinx", "BOTTOM", "Rakan", "UTILITY", 400, 180),
                               pair("Ahri", "MIDDLE", "Rakan", "UTILITY", 5, 5)])
        got = server.partners(M.Model(counts), "Rakan", "UTILITY")
        self.assertEqual([r["key"] for r in got], ["Xayah", "Jinx"])       # best first; the 5-game pair is too small
        self.assertGreater(got[0]["edge"], 0)

    def test_vs_lane_counts_the_duel_and_the_champion(self):
        from unittest import mock
        from riot import server
        saved = {"pro": {"players": {"Loki": {"duels": {"Quid": [["d", "e", "MIDDLE", "Azir", "Viktor", 1],
                                                                 ["d", "e", "MIDDLE", "Ryze", "Viktor", 0],
                                                                 ["d", "e", "MIDDLE", "Azir", "Ahri", 0]]}}}}}
        with mock.patch.object(server.State, "saved", saved):
            v = server.vs_lane({"player": "Loki"}, {"player": "Quid"}, "Azir")
            self.assertEqual(v, {"opp": "Quid", "games": 3, "wins": 1, "on": 2, "on_wins": 1})
            self.assertEqual(server.vs_lane({"player": "Loki"}, {"player": "Nobody"}, "Azir")["games"], 0)

    def test_image_path_cannot_leave_the_cache(self):
        from riot.ddragon import champion_image
        self.assertIsNone(champion_image("16.24.1", "..%2F..%2Fx"))
        self.assertIsNone(champion_image("16.24.1", "../x"))
        self.assertIsNone(champion_image("../..", "Ahri"))

    def test_team_logo_comes_from_wikimedia_or_the_cache_only(self):
        from unittest import mock
        from riot import server
        teams = {"A/../B": {"logo": "https://thumb.wikimedia.org/a.png"}, "Evil": {"logo": "https://example.com/a.png"}, "None": {}}
        reply = mock.MagicMock()
        reply.__enter__.return_value.read.side_effect = [b"<html>", b"\x89PNG1"]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(server, "LOGOS", pathlib.Path(tmp) / "logos"), \
                mock.patch.object(server.State, "need_model", return_value=(None, {"pro": {"teams": teams}}, None)), \
                mock.patch("urllib.request.urlopen", return_value=reply) as get:
            for name in ("Evil", "None", "Unknown"):
                self.assertIsNone(server.team_logo(name))
            get.assert_not_called()
            self.assertIsNone(server.team_logo("A/../B"))   # an error page is not kept as a logo
            self.assertEqual(server.team_logo("A/../B"), b"\x89PNG1")
            self.assertEqual(server.team_logo("A/../B"), b"\x89PNG1")   # second time from disk
            self.assertEqual(get.call_count, 2)
            self.assertEqual([f.name for f in (pathlib.Path(tmp) / "logos").iterdir()], ["A-B.png"])

    def test_draft_rejects_a_body_that_is_not_an_object(self):
        from riot.server import draft
        for body in ([], "x", {"teams": ["Cloud9 Kia"]}, {"roles": 3}):
            with self.assertRaises(ValueError):
                draft(body)

    def test_api_error_that_stops_a_rebuild_is_answered(self):
        from riot.server import Handler

        class H(Handler):
            def __init__(self):
                self.sent = None

            def send(self, code, body, ctype=None):
                self.sent = (code, body)

        def stop():
            raise SystemExit("cache/riot.sqlite is missing")
        h = H()
        h.handle_api(stop)
        self.assertEqual(h.sent, (503, {"error": "cache/riot.sqlite is missing"}))

    def test_second_rebuild_waits_for_the_first(self):
        from riot import server
        server.REBUILDING.acquire()
        try:
            with self.assertRaises(ValueError):
                server.rebuild()   # refused at once, without touching the data files
        finally:
            server.REBUILDING.release()

    def test_write_atomic_replaces_the_whole_file(self):
        import tempfile
        from riot import model as M
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "model.json"
            path.write_text("old", encoding="utf-8")
            M.write_atomic(path, '{"new": 1}')
            self.assertEqual(path.read_text(encoding="utf-8"), '{"new": 1}')
            self.assertEqual([x.name for x in pathlib.Path(d).iterdir()], ["model.json"])   # no temp file left

    def test_write_atomic_waits_for_a_reader(self):
        import tempfile
        from unittest import mock
        from riot import model as M
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "plan.json"
            real, calls = pathlib.Path.replace, []
            def flaky(self, target):   # the first two swaps hit a file someone is reading
                calls.append(1)
                if len(calls) < 3:
                    raise PermissionError("in use")
                return real(self, target)
            with mock.patch.object(pathlib.Path, "replace", flaky), mock.patch.object(M.time, "sleep"):
                M.write_atomic(path, "ok")
            self.assertEqual((path.read_text(encoding="utf-8"), len(calls)), ("ok", 3))

    def test_carried_counts_players_from_this_team_or_its_old_name(self):
        from riot.server import carried
        saved = {"pro": {"players": {"A": {"teams": {"Old Name": {}}}, "B": {"teams": {"Other": {}}}},
                         "renamed": {"Old Name": "New Name"}}}
        roster = {"TOP": {"player": "A"}, "MIDDLE": {"player": "x", "pro_name": "B"}, "JUNGLE": {"player": "C"}}
        self.assertEqual(carried(saved, "New Name", roster), 1)   # A played as Old Name; B elsewhere; C no record
        self.assertEqual(carried(saved, "Other", roster), 1)
        self.assertEqual(carried(saved, None, roster), 0)

    def test_before_draft_is_side_plus_strength(self):
        from riot import model as M
        from riot.server import State, team_strength
        old = State.drafter
        try:
            State.drafter = None   # no model: no side edge, no strength weight
            saved = {"pro": {"players": {"A": {"elo": 1600}}, "teams": {"X": {"league": "LCS"}, "Y": {"league": "LCS 2027"}}}}
            roster = {p: {"player": "A", "pro_name": "A"} for p in M.POSITIONS}
            out = team_strength(saved, {"blue": "X", "red": "Y"}, {"blue": roster, "red": roster})
            self.assertTrue(out["used"])
            self.assertAlmostEqual(out["before_draft"], 0.5)
            self.assertEqual(out["side"], 0.0)                              # blue's edge, for the side-choice line
            out = team_strength(saved, {"blue": "X"}, {"blue": roster})   # one team only: no strength
            self.assertAlmostEqual(out["before_draft"], 0.5)
        finally:
            State.drafter = old

    def test_substitute_replaces_one_slot(self):
        from riot.server import with_subs
        record = {"Sub": {"teams": {"A": {"Ahri": [4, 3]}, "B": {"Ahri": [2, 1], "Zed": [1, 0]}}}}
        roster = {"MIDDLE": {"player": "Main", "pro_name": "Main", "champs": {"Syndra": 9}},
                  "TOP": {"player": "Top", "pro_name": "Top", "champs": {}}}
        out = with_subs(roster, {"MIDDLE": "Sub"}, record)
        self.assertEqual(out["MIDDLE"], {"player": "Sub", "pro_name": "Sub", "champs": {"Ahri": 6, "Zed": 1}})
        self.assertIs(out["TOP"], roster["TOP"])
        self.assertEqual(roster["MIDDLE"]["player"], "Main")              # the saved roster is not changed
        self.assertEqual(with_subs(roster, {"MIDDLE": ""}, record), roster)   # "" = back to the roster player
        record["Sub"]["recent"] = {"Zed": 1}   # a rebuilt model also keeps the last POOL_DAYS of picks
        self.assertEqual(with_subs(roster, {"MIDDLE": "Sub"}, record)["MIDDLE"]["recent"], {"Zed": 1})
        record["Sub"]["faced"] = {"Zed": 0.4}   # bans aimed at a player follow them too
        self.assertEqual(with_subs(roster, {"MIDDLE": "Sub"}, record)["MIDDLE"]["faced"], {"Zed": 0.4})
        record["Sub"]["pool"] = {"Zed": 0.5}   # and the age-weighted pool the picks lean to
        self.assertEqual(with_subs(roster, {"MIDDLE": "Sub"}, record)["MIDDLE"]["pool"], {"Zed": 0.5})
        for bad in ({"MID": "Sub"}, {"MIDDLE": "Nobody"}, ["Sub"], {"MIDDLE": ["Sub"]}, {"MIDDLE": None}):
            with self.assertRaises(ValueError):
                with_subs(roster, bad, record)

    @needs_model
    def test_open_roles_aim_at_the_right_team(self):
        from riot.server import State, draft
        acts = ["Vi", "Cassiopeia", "Kalista", "Nocturne", "Orianna", "JarvanIV",
                "Azir", "Rumble", "XinZhao", "Ezreal", "Rakan", "Taliyah"]   # blue: mid, bot, support
        d = draft({"actions": acts})
        self.assertEqual(d["state"]["next"], {"index": 12, "side": "red", "action": "ban"})
        self.assertEqual(set(d["advice"]["open_roles"]), {"TOP", "JUNGLE"})   # red bans aim at blue's open roles
        fit = lambda c: State.drafter.role_share(c, ["TOP", "JUNGLE"])
        self.assertGreater(sum(fit(r["key"]) for r in d["predict"]["rows"]) / len(d["predict"]["rows"]), 0.5)
        d = draft({"actions": acts + ["Ryze", "Caitlyn", "Lucian", "Sylas"]})   # red to pick: needs bot, support
        self.assertEqual(d["state"]["next"]["side"], "red")
        self.assertEqual(set(d["advice"]["open_roles"]), {"BOTTOM", "UTILITY"})
        # this series' earlier bans by the side to ban next are predicted again (bans are not Fearless-locked)
        d = draft({"actions": acts, "series_bans": {"red": [["Smolder"], ["Smolder"], ["Smolder"]]}})
        self.assertIn("Smolder", [r["key"] for r in d["predict"]["rows"]])
        self.assertEqual(d["predict"]["action"], "ban")
        for bad in ({"red": "Smolder"}, ["Smolder"], {"red": ["Smolder"]}, {"red": [["NoSuchChampion"]]}):
            with self.assertRaises(ValueError):
                draft({"actions": acts, "series_bans": bad})

    @needs_model
    def test_simulation_finishes_every_draft_from_the_board(self):
        from riot.server import simulate
        start = ["Vi", "Cassiopeia", "Kalista", "Nocturne", "Orianna", "JarvanIV"]
        r = simulate({"actions": start, "runs": 30, "seed": 7})
        self.assertEqual((r["runs"], r["start"]), (30, 6))
        self.assertLessEqual(r["range"][0], r["blue_win"])
        self.assertLessEqual(r["blue_win"], r["range"][1])
        for side in ("blue", "red"):
            picks, bans = r["sides"][side]["picks"], r["sides"][side]["bans"]
            self.assertFalse({p["key"] for p in picks} & set(start))       # the board's bans stay out
            self.assertLessEqual(sum(p["share"] for p in picks), 5 + 1e-9)  # five picks a run at most
            self.assertLessEqual(sum(b["share"] for b in bans), 2 + 1e-9)   # two bans left per side
            self.assertTrue(all(0 <= p["win"] <= 1 for p in picks))
        self.assertEqual(simulate({"actions": start, "runs": 30, "seed": 7}), r)   # same seed, same runs
        for bad in ({"runs": 5}, {"runs": "many"}, {"first": "green"}):
            with self.assertRaises(ValueError):
                simulate({"actions": start, **bad})

    @unittest.skipUnless(all((pathlib.Path(__file__).resolve().parents[1] / "cache" / f).exists()
                             for f in ("model.json", "flow_games.json")),
                         "needs a built model and fearless.macro's game flows")
    def test_preview_places_the_drafted_champions(self):
        from riot.server import State, preview
        _, saved, _ = State.need_model()
        name = next(n for n, t in saved["pro"]["teams"].items() if t.get("scout"))
        picks = ["Vi", "Cassiopeia", "Kalista", "Nocturne", "Orianna", "JarvanIV", "Rumble", "Azir", "Ashe"]
        r = preview({"actions": picks, "teams": {"blue": name}})
        drafted = {u["key"] for u in r["units"] if u["key"] and not u["guess"]}
        self.assertEqual(drafted, {"Rumble", "Azir", "Ashe"})              # picks 7-9 of the order; bans are not on the map
        guessed = [u["key"] for u in r["units"] if u["guess"]]
        self.assertEqual(len(guessed), 7)                                  # the open slots get each team's likely picks
        self.assertEqual(r["guessed"], 7)
        self.assertEqual(len({u["key"] for u in r["units"]}), 10)          # no champion twice, none banned
        self.assertFalse(set(guessed) & set(picks))
        self.assertEqual(r["teams"]["blue"]["name"], name)
        self.assertGreater(r["teams"]["blue"]["games"], 0)
        self.assertEqual(r["events"][-1]["kind"], "end")
        with self.assertRaises(ValueError):
            preview({"actions": picks, "first": "green"})

    @needs_model
    def test_predicted_picks_name_the_player_who_would_play_them(self):
        from riot.server import State, draft
        _, saved, _ = State.need_model()
        teams = saved["pro"]["teams"]
        name = next(n for n, t in teams.items() if t.get("roster") and sum(bool(r["champs"]) for r in t["roster"].values()) == 5)
        d = draft({"actions": ["Vi", "Cassiopeia", "Kalista", "Nocturne", "Orianna", "JarvanIV"], "teams": {"blue": name}})
        self.assertEqual(d["state"]["next"]["side"], "blue")
        roster = teams[name]["roster"]
        self.assertTrue(any("by" in r for r in d["predict"]["rows"]))
        from riot.server import who_plays
        roster_ = {"TOP": {"player": "A", "champs": {"X": 4}}, "MIDDLE": {"player": "B", "champs": {"X": 9}}}
        self.assertEqual(who_plays(roster_, "X", {}), ("B", 9))
        self.assertEqual(who_plays(roster_, "X", {"MIDDLE": "Y"}), ("A", 4))   # mid is filled: the top laner
        self.assertIsNone(who_plays(roster_, "Z", {}))
        for r in d["predict"]["rows"]:
            if "by" in r:
                self.assertEqual(r["by_games"], max(x["champs"].get(r["key"], 0) for x in roster.values()))
        # a predicted ban names the player of the *other* team it takes a champion from
        d = draft({"actions": [], "teams": {"red": name}})
        self.assertEqual(d["predict"]["action"], "ban")
        for r in d["predict"]["rows"]:
            if "by" in r:
                self.assertIn(r["by"], [x["player"] for x in roster.values()])
                self.assertIn(r["by"], {x["player"] for x in roster.values()})

    def test_moved_player_leaves_a_team_with_no_current_roster(self):
        import json, tempfile
        from unittest import mock
        from riot import server
        saved = {"pro": {"players": {"FBI": {"teams": {"TL": {"Ezreal": [5, 3]}}}, "Neo": {"teams": {}}},
                         "teams": {"Dignitas": {"last": "2025-08-01", "league": "LTA North",
                                                "roster": {"BOTTOM": {"player": "FBI", "champs": {"Ezreal": 5}},
                                                           "TOP": {"player": "Neo", "champs": {}}}}}}}
        roster = {"teams": [{"team": "TL", "season": "LCS 2027", "players": [{"pos": "BOTTOM", "name": "FBI", "pro_name": "FBI"}]}]}
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / "roster.json"
            f.write_text(json.dumps(roster), encoding="utf-8")
            with mock.patch.object(server, "ROSTER", f):
                server.apply_rosters(saved)
        dig = saved["pro"]["teams"]["Dignitas"]["roster"]
        self.assertEqual((dig["BOTTOM"]["player"], dig["BOTTOM"]["champs"]), ("?", {}))   # FBI now plays for TL
        self.assertIn("TL", dig["BOTTOM"]["note"])
        self.assertEqual(dig["TOP"]["player"], "Neo")                                       # not on a current roster
        self.assertEqual(saved["pro"]["teams"]["TL"]["roster"]["BOTTOM"]["champs"], {"Ezreal": 5})

    def test_placeholder_names_are_not_offered(self):
        from riot.server import PLACEHOLDER
        self.assertTrue(PLACEHOLDER.fullmatch("LECTest1"))
        self.assertFalse(PLACEHOLDER.fullmatch("113"))
        self.assertFalse(PLACEHOLDER.fullmatch("Tester"))

    def test_pool_view_lists_recent_champions_first(self):
        from unittest import mock
        from riot.server import State, pool_view
        roster = {"MIDDLE": {"player": "M", "champs": {"Old": 20, "New": 3, "Gone": 9}, "recent": {"New": 3, "Gone": 2}}}
        row = pool_view(roster, taken={"Gone"}, locked={"Gone"})[0]
        self.assertEqual([o["key"] for o in row["open"]], ["New", "Old"])
        self.assertEqual(row["open"][0]["recent"], 3)
        self.assertEqual([o["key"] for o in row["comfort_gone"]], ["Gone"])
        won = pool_view(roster, set(), set(), {"M": {"teams": {"A": {"New": [2, 1]}, "B": {"New": [1, 1]}}}})[0]["open"][0]
        self.assertEqual((won["key"], won["wins"]), ("New", 2))   # wins on every team they played for
        # solo queue champions for a thin pro record: most played first, one-offs and taken champions left out
        with mock.patch.object(State, "solo", {"M": {"champs": {"A": [3, 1, 0, 0, 0], "B": [9, 5, 0, 0, 0], "C": [2, 2, 0, 0, 0], "Gone": [9, 9, 0, 0, 0]}}}):
            self.assertEqual(pool_view(roster, {"Gone"}, set())[0]["solo"], [{"key": "B", "games": 9, "wins": 5}, {"key": "A", "games": 3, "wins": 1}])
        # with the age-weighted pool: a champion played lately ranks above one played more often months ago
        roster["MIDDLE"].update(champs={"Old": 20, "New": 3, "Lately": 2}, recent={"New": 3, "Lately": 2}, pool={"New": 0.4, "Lately": 1.5})
        self.assertEqual([o["key"] for o in pool_view(roster, set(), set())[0]["open"]], ["Lately", "New", "Old"])


if __name__ == "__main__":
    unittest.main()
