import unittest

from riot.model import ORDER, POSITIONS, Model, comfort, count, draft_state, likely, scout, wilson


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

    def test_role_guesses_remember_how_many_were_asked_for(self):
        m = Model(count([]))
        self.assertEqual(len(m.assignments(["A"], top=1)), 1)
        self.assertEqual(len(m.assignments(["A"], top=3)), 3)

    def test_advice_with_one_champion_left_has_no_reply(self):
        m = Model(count([]))
        m.c["base"] = {"A|TOP": [30, 15]}
        row = m.advise("blue", [f"ban{i}" for i in range(6)])[1]["rows"][0]
        self.assertEqual((row["key"], row["reply"]), ("A", None))

    def test_strength_and_prediction(self):
        self.assertGreater(self.m.strength("Strong", "TOP"), self.m.strength("Weak", "TOP"))
        self.assertGreater(self.m.blue_win({"TOP": "Strong"}, {"TOP": "Weak"}), 0.65)
        self.assertAlmostEqual(self.m.blue_win({}, {}), 0.5, delta=0.05)

    def test_fit_terms_learns_elo_and_leaves_comfort_out_by_default(self):
        from riot import model as M
        empty = M.Model(M.count([]))
        # Blue wins whenever it is the stronger side; comfort is pure noise here.
        games = [{100: {}, 200: {}, "elo": e, "comfort": (i % 3) - 1, "winner": 100 if (e > 0) == (i % 5 != 0) else 200}
                 for i, e in enumerate([0.5, -0.5] * 100)]
        cw, ew = M.fit_terms(empty, games)
        self.assertEqual(cw, 0.0)
        self.assertGreater(ew, 1.0)
        self.assertNotEqual(M.fit_terms(empty, games, comfort=True)[0], 0.0)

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
        # Pro games where Strong is a jungle pick outweigh its solo queue role.
        pro.role_pro = {"Strong": {"JUNGLE": 20}}
        self.assertEqual(pro.assignments(["Strong"])[0][1], {"JUNGLE": "Strong"})
        self.assertGreater(pro.role_share("Strong", ["JUNGLE"]), 0.8)
        self.assertLess(self.m.role_share("Strong", ["JUNGLE"]), 0.2)
        self.assertEqual(Model(count([]), prior=self.m).assignments(["Strong"])[0][1], {"TOP": "Strong"})

    def test_comfort_picks_raise_win_chance(self):
        blue, red = ["Strong"] + FILL_B, ["Weak"] + FILL_R
        base = self.m.draft_win(blue, red)
        practised = {"TOP": {"Strong": 9}, "JUNGLE": {"J1": 3}, "MIDDLE": {"M1": 2}}   # 2 comfort picks
        self.assertEqual(comfort({"TOP": "Strong", "JUNGLE": "J1", "MIDDLE": "M1"}, practised), 2)
        self.m.comfort_w = 0.2
        with_pools = self.m.draft_win(blue, red, pools={"blue": practised, "red": {}})
        self.assertGreater(with_pools, base)
        self.assertAlmostEqual(self.m.draft_win(blue, red, pools={}), base)

    def test_team_strength_term(self):
        from riot.model import elo_logit, sigmoid
        blue, red = ["Strong"] + FILL_B, ["Weak"] + FILL_R
        base = self.m.draft_win(blue, red)
        self.m.elo_w = 1.0
        self.assertAlmostEqual(self.m.draft_win(blue, red, elo=0.0), base)
        self.assertGreater(self.m.draft_win(blue, red, elo=elo_logit(100)), base)
        self.assertAlmostEqual(sigmoid(elo_logit(400)), 10 / 11)   # 400 Elo points = 10:1 odds

    def test_unknown_player_counts_average_comfort(self):
        assign = {"TOP": "A", "MIDDLE": "B"}
        self.assertEqual(comfort(assign, {"TOP": {"A": 9}, "MIDDLE": {}}, 0.5), 1)    # known, one comfort pick
        self.assertEqual(comfort(assign, {"TOP": {"A": 9}}, 0.5), 1.5)               # MIDDLE unknown: average
        self.assertEqual(comfort(assign, None, 0.5), 1.0)                            # no team chosen

    def test_scout_counts_phases_and_predicts(self):
        def rows(at, team_a_picks_first, a_won):
            out = []
            for seq, champ in enumerate(["X1", "Y1", "X2", "Y2", "X3", "Y3"], 1):   # first ban phase
                out.append({"started_at": at, "game_number": "1", "seq": str(seq), "action": "ban",
                            "team_name": "A" if (seq % 2 == 1) == team_a_picks_first else "B", "champion": champ,
                            "won": str(int(a_won == ((seq % 2 == 1) == team_a_picks_first)))})
            out.append({"started_at": at, "game_number": "1", "seq": "7", "action": "pick", "team_name": "A",
                        "champion": "Ace", "won": str(int(a_won))})
            for r in out:
                r["side"] = "blue" if r["team_name"] == "A" else "red"
            return out
        sc = scout([rows("2025-01-01T00", True, True), rows("2025-02-01T00", True, False)], lambda n: n)
        self.assertEqual(sc["A"]["games"], 2)
        self.assertEqual(sc["A"]["wins"], 1)
        self.assertEqual(sc["A"]["by_side"], {"blue": [2, 1], "red": [0, 0]})
        self.assertEqual(sc["B"]["by_side"], {"blue": [0, 0], "red": [2, 1]})
        self.assertEqual(sc["A"]["phase"]["ban1"], {"X1": 2, "X2": 2, "X3": 2})
        self.assertEqual(sc["A"]["phase"]["pick1"], {"Ace": 2})
        self.assertEqual(sc["A"]["banned_against"], {"Y1": 2, "Y2": 2, "Y3": 2})
        # prediction weighs games by age: the January game counts about 0.7 of the February one (31 days, half-life 60)
        self.assertAlmostEqual(sc["A"]["recent"]["pick1"]["Ace"], 1 + 0.5 ** (31 / 60), places=3)
        top = likely(sc["A"], 7, {"Ace", "Other"})
        self.assertEqual(top[0][:2], ("Ace", 1.0))
        self.assertEqual(likely(sc["A"], 7, {"Other"}), [])   # nothing it has played is left
        meta = {"pick1": {"Other": 3, "Ace": 1}}
        self.assertEqual(likely(None, 7, {"Ace", "Other"}, meta=meta)[0][0], "Other")   # no team games: meta alone
        # Ace: team share 1 + 2 * 1/4 = 1.5; Other: 2 * 3/4 = 1.5. With Other alone in the meta, 2 > 1.
        self.assertEqual(likely(sc["A"], 7, {"Ace", "Other"}, meta={"pick1": {"Other": 4}})[0][0], "Other")
        self.assertEqual(likely(None, 7, {"Ace"}), [])
        # Bans stay open in Fearless: this series' earlier bans lift a champion in ban predictions only.
        bans = {"ban1": {"A": 3, "B": 2}}
        self.assertEqual(likely(None, 1, {"A", "B"}, meta=bans)[0][0], "A")
        self.assertEqual(likely(None, 1, {"A", "B"}, meta=bans, series_bans=[["B"], ["B"]])[0][0], "B")
        # the same earlier game (A banned in phase 1, B in phase 2) lifts A for phase 1 and B for phase 2
        game = [["A", "y", "z", "B"]]
        self.assertEqual(likely(None, 1, {"A", "B"}, meta={"ban1": {"A": 2, "B": 3}}, series_bans=game)[0][0], "A")
        self.assertEqual(likely(None, 13, {"A", "B"}, meta={"ban2": {"A": 3, "B": 2}}, series_bans=game)[0][0], "B")
        self.assertEqual(likely(None, 7, {"Ace", "Other"}, meta=meta, series_bans=[["Ace"]])[0][0], "Other")   # a pick step: no effect
        # the players' pro picks lift a champion: a ban (other team's players) more than a pick (own players)
        self.assertEqual(likely(None, 1, {"A", "B"}, meta=bans, pool={"B": 40})[0][0], "B")
        picks = {"pick1": {"A": 4, "B": 1}}
        self.assertEqual(likely(None, 7, {"A", "B"}, meta=picks, pool={"B": 40})[0][0], "A")
        self.assertGreater(dict((c, s) for c, s, _ in likely(None, 7, {"A", "B"}, meta=picks, pool={"B": 40}))["B"],
                           dict((c, s) for c, s, _ in likely(None, 7, {"A", "B"}, meta=picks))["B"])

    def test_scout_stages_track_comfort_by_game_number(self):
        def game(at, n, champ):
            return [{"started_at": at, "game_number": str(n), "seq": "7", "action": "pick", "team_name": "A",
                     "champion": champ, "player": "P", "won": "1"}]
        gs = [game(f"2025-01-0{i}T00", 1, "Ace") for i in range(1, 5)] + [game("2025-01-05T00", 3, "Ace"),
                                                                           game("2025-01-06T00", 3, "New")]
        st = scout(gs, lambda n: n)["A"]["stages"]
        self.assertEqual(st["1"]["games"], 4)
        self.assertEqual((st["1"]["comfort"], st["1"]["new"]), (1, 1))   # P had 0,1,2,3 Ace games before each: 3 counts
        self.assertEqual((st["3+"]["comfort"], st["3+"]["new"], st["3+"]["known"]), (1, 1, 2))
        self.assertEqual(st["3+"]["picks"], {"Ace": 1, "New": 1})
        self.assertNotIn("2", st)
        bo1 = [dict(game("2025-02-01T00", 1, "Solo")[0], series_id="s9")]   # a Bo1: no Fearless context
        self.assertEqual(scout(gs + [bo1], lambda n: n)["A"]["stages"]["1"]["games"], 4)

    def test_scout_records_wins_when_the_signature_champion_is_banned(self):
        def g(at, a_picks, b_bans, a_won):
            r = lambda seq, act, team, champ, won: {"started_at": at, "game_number": "1", "seq": str(seq), "action": act,
                                                    "team_name": team, "champion": champ, "player": "P", "won": str(int(won))}
            return [r(7, "pick", "A", a_picks, a_won), r(2, "ban", "B", b_bans, not a_won)]
        gs = [g(f"2025-01-0{i}T00", "Ace", "X", True) for i in range(1, 4)] + [g("2025-01-05T00", "Other", "Ace", False),
                                                                             g("2025-01-06T00", "Other", "Ace", True)]
        sc = scout(gs, lambda n: n)["A"]
        self.assertEqual(sc["with_champ"]["Ace"], [3, 3])
        self.assertEqual(sc["banned_wl"]["Ace"], [2, 1])

    def test_side_edge_keeps_its_own_shrinkage(self):
        from riot import model as M
        c = {"base": {}, "lane": {}, "pair": {}, "side": [1000, 550]}
        loose, strict = Model(c, k=(1, 1, 1)), Model(c, k=(10 ** 9, 1, 1))   # champion K must not move the side
        self.assertAlmostEqual(loose.side(), strict.side())
        self.assertAlmostEqual(strict.side(), M.logit(M.shrunk(1000, 550, M.K_SIDE)))

    def test_wilson_survives_adjusted_win_counts(self):
        from riot.model import wilson
        lo, hi = wilson(-1.5, 6)
        self.assertEqual(lo, 0.0)
        self.assertLess(hi, 0.5)
        self.assertEqual(wilson(21, 20)[1], 1.0)

    def test_flex_needs_real_games_in_a_second_position(self):
        from riot.model import flex, pro_roles
        players = {"A": {"role": "MIDDLE", "teams": {"T": {"Corki": [20, 10]}}},
                   "B": {"role": "BOTTOM", "teams": {"T": {"Corki": [8, 4], "Jinx": [30, 15]}, "U": {"Corki": [2, 1]}}},
                   "C": {"role": "TOP", "teams": {"T": {"Jinx": [3, 1]}}}}
        roles = pro_roles(players)
        self.assertEqual(roles["Corki"], {"MIDDLE": 20, "BOTTOM": 10})
        self.assertEqual(flex(roles["Corki"]), ["MIDDLE", "BOTTOM"])
        self.assertEqual(flex(roles["Jinx"]), [])   # 3 top games: under min_games
        self.assertEqual(pro_roles({"D": {"role": None, "teams": {"T": {"Jinx": [9, 4]}}}}), {})
        self.assertEqual(flex({"null": 40, "TOP": 40}), [])   # a role-less key after a JSON round trip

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

    def test_bans_weigh_recent_presence(self):
        # Strong is the bigger threat, but if pros never pick it and pick Counter every game, Counter is the ban.
        _, plain = self.m.advise("blue", [])
        _, weighted = self.m.advise("blue", [], presence={"Counter": 1.0})
        self.assertEqual(plain["action"], "ban")
        self.assertLess([r["key"] for r in plain["rows"]].index("Strong"), [r["key"] for r in plain["rows"]].index("Counter"))
        self.assertEqual(weighted["rows"][0]["key"], "Counter")
        self.assertEqual(weighted["rows"][0]["presence"], 1.0)
        self.assertIsNone(plain["open_roles"])   # nobody has picked yet: every role is open

    def test_picks_lean_to_roles_still_open(self):
        bans = [f"x{i}" for i in range(6)]
        state, adv = self.m.advise("blue", bans + ["Strong", "J2", "M2"])
        self.assertEqual(state["next"], {"side": "blue", "action": "pick", "index": 9})
        self.assertEqual(adv["open_roles"], ["JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"])
        fit = {r["key"]: r["open_role"] for r in adv["rows"]}
        self.assertEqual((fit["Counter"], fit["J1"]), (0.0, 1.0))   # a second top laner fits no open role

    def test_pool_weights_favour_recent_games(self):
        from riot.model import pool_weights
        w = pool_weights([("2026-06-01", "Old"), ("2026-06-01", "Old"), ("2026-08-30", "New"), ("2025-01-01", "Gone")])
        self.assertEqual(w["New"], 1.0)                                    # the player's latest game
        self.assertAlmostEqual(w["Old"], 2 * 0.5 ** (90 / 30), places=3)   # two games 90 days earlier: 0.25
        self.assertNotIn("Gone", w)                                         # outside the last POOL_DAYS
        self.assertEqual(pool_weights([]), {})
        every = pool_weights([("2026-08-30", "New"), ("2025-01-01", "Gone")], 365, None)   # prediction pools keep all
        self.assertAlmostEqual(every["Gone"], 0.5 ** (606 / 365), places=3)

    def test_bans_lean_to_our_bans_earlier_in_the_series(self):
        _, plain = self.m.advise("blue", [], top=50)
        order = [r["key"] for r in plain["rows"]]
        last = order[-1]
        _, again = self.m.advise("blue", [], top=50, series_bans={"blue": [[last], [last], [last]]})
        self.assertLess([r["key"] for r in again["rows"]].index(last), order.index(last))
        # banned in phase 2 of earlier games: a smaller lift for a phase-1 ban
        _, p2 = self.m.advise("blue", [], top=50, series_bans={"blue": [["x", "y", "z", last]] * 3})
        p2_rank = [r["key"] for r in p2["rows"]].index(last)
        self.assertLessEqual(p2_rank, order.index(last))
        self.assertGreater(p2_rank, [r["key"] for r in again["rows"]].index(last))
        self.assertEqual(next(r["again"] for r in p2["rows"] if r["key"] == last), 3)   # cards count every earlier ban
        _, other = self.m.advise("blue", [], top=50, series_bans={"red": [[last]] * 3})   # the other side's bans: no effect
        self.assertEqual([r["key"] for r in other["rows"]], order)

    def test_bans_aim_at_what_these_players_get_banned(self):
        from riot.model import faced_rates
        rates = faced_rates([("2026-08-30", ["M2"]), ("2026-08-30", ["M2", "J1"]), ("2026-07-01", ["Old"])])   # 60 days older: half
        self.assertAlmostEqual(rates["M2"], 2 / 5.5, places=3)
        self.assertAlmostEqual(rates["Old"], 0.5 / 5.5, places=3)
        self.assertEqual(faced_rates([]), {})
        _, plain = self.m.advise("blue", [], top=50)
        order = [r["key"] for r in plain["rows"]]
        _, aimed = self.m.advise("blue", [], top=50, faced={"red": {"MIDDLE": {order[-1]: 1.0}, "TOP": {order[-1]: 1.0}, "JUNGLE": {order[-1]: 1.0},
                                                                    "BOTTOM": {order[-1]: 1.0}, "UTILITY": {order[-1]: 1.0}}})
        self.assertLess([r["key"] for r in aimed["rows"]].index(order[-1]), order.index(order[-1]))
        self.assertIsNotNone(next(r for r in aimed["rows"] if r["key"] == order[-1])["faced_pos"])
        _, ours = self.m.advise("blue", [], top=50, faced={"blue": {"MIDDLE": {order[-1]: 1.0}}})   # bans against our own players: no effect
        self.assertEqual([r["key"] for r in ours["rows"]], order)

    def test_picks_lean_to_our_players_pools(self):
        # Blue's mid laner has played M1 a lot and M2 never: with the pool, M1 ranks above M2 for blue's pick.
        bans = [f"x{i}" for i in range(6)]
        _, plain = self.m.advise("blue", bans)
        _, pooled = self.m.advise("blue", bans, pools={"blue": {"MIDDLE": {"M1": 20}}})
        self.assertIn("M1", [r["key"] for r in pooled["rows"]][:3])
        # The pool only shapes the order: the win chance shown is the same.
        win = lambda adv: next(r["win"] for r in adv["rows"] if r["key"] == "M1")
        self.assertAlmostEqual(win(pooled), win(plain), places=9)

    def test_role_share_and_open_role_prediction(self):
        from riot.model import likely, POSITIONS
        self.assertEqual(self.m.role_share("NoSuchChampion", ["TOP"]), 1.0)
        some = next(iter(self.m.ref.c["base"])).split("|")[0]
        self.assertAlmostEqual(self.m.role_share(some, POSITIONS), 1.0)
        self.assertEqual(self.m.role_share(some, []), 0.0)
        meta = {"pick2": {"A": 5, "B": 4}}
        self.assertEqual(likely(None, 17, {"A", "B"}, meta=meta)[0][0], "A")
        self.assertEqual(likely(None, 17, {"A", "B"}, meta=meta, fits={"A": 0.0, "B": 1.0})[0][0], "B")
        bans = {"ban2": {"A": 5, "B": 4}}
        soft = likely(None, 13, {"A", "B"}, meta=bans, fits={"A": 0.5, "B": 1.0}, power=0.5)
        hard = likely(None, 13, {"A", "B"}, meta=bans, fits={"A": 0.5, "B": 1.0})
        self.assertGreater(dict((c, sh) for c, sh, _ in soft)["A"], dict((c, sh) for c, sh, _ in hard)["A"])

    def test_presence_share(self):
        from riot.model import presence
        meta = {"ban1": {"A": 3}, "pick1": {"A": 1, "B": 2}, "ban2": {}, "pick2": {}, "games": 4}
        self.assertEqual(presence(meta), {"A": 1.0, "B": 0.5})
        self.assertEqual(presence({"ban1": {"A": 1}}), {})   # old model.json without a game count

    def test_wilson(self):
        lo, hi = wilson(60, 100)
        self.assertTrue(lo < 0.6 < hi)
        self.assertEqual(wilson(0, 0), (None, None))


if __name__ == "__main__":
    unittest.main()


class BoxScoreTest(unittest.TestCase):
    def test_padded_names_from_the_event_feed_still_match(self):
        import tempfile, pathlib
        from unittest import mock
        from riot import model
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / "pg.csv"
            f.write_text("game_id,player,team_id,kills,deaths,assists,gold15,gold\ng1,Loki ,1,3,1,4,5000,9000\n", encoding="utf-8")
            with mock.patch.object(model, "PLAYER_GAMES", f):
                self.assertEqual(model.load_box(), {("g1", "Loki"): (3, 1, 4, 5000)})


class LaneDuelTest(unittest.TestCase):
    def test_players_meet_in_their_usual_lane_even_after_a_role_swap(self):
        from riot.model import lane_duels, POSITIONS
        blue = {pos: (f"B{i}", f"cb{i}") for i, pos in enumerate(POSITIONS)}
        red = {pos: (f"R{i}", f"cr{i}") for i, pos in enumerate(POSITIONS)}
        # Game 2: the champions put blue's bot and support players in each other's slots.
        swapped = dict(blue, BOTTOM=blue["UTILITY"], UTILITY=blue["BOTTOM"])
        usual = {f"B{i}": pos for i, pos in enumerate(POSITIONS)}
        bot = POSITIONS.index("BOTTOM")
        box = {("g1", f"B{bot}"): (5, 1, 7, 6100), ("g1", f"R{bot}"): (1, 4, 2, 5300)}
        d = lane_duels([("2026-01-01", "LCS", "g1", {"blue": blue, "red": red}, True),
                        ("2026-01-02", "LCS", "g2", {"blue": swapped, "red": red}, False)], usual, box)
        self.assertEqual(d[f"B{bot}"][f"R{bot}"][0][6], [5, 1, 7, 800])            # box score, gold ahead at 15
        self.assertEqual(d[f"R{bot}"][f"B{bot}"][0][6], [1, 4, 2, -800])
        self.assertEqual(len(d[f"B{bot}"][f"R{bot}"][1]), 6)                         # no box score: left out
        bot = POSITIONS.index("BOTTOM")
        self.assertEqual([g[5] for g in d[f"B{bot}"][f"R{bot}"]], [1, 0])          # still faced the red bot laner
        self.assertEqual(d[f"R{bot}"][f"B{bot}"][1][3:], [f"cr{bot}", f"cb{bot}", 1])  # mirrored for the other side



class SnapshotTest(unittest.TestCase):
    def test_committed_solo_snapshot_has_no_pro_or_player_data(self):
        from riot import model as M
        snap = M.read_snapshot()
        self.assertEqual(set(snap), {"patches", "counts", "bans", "evaluation", "plan", "magic", "builds", "spells"})
        builds = __import__("json").dumps([snap["builds"], snap["spells"]])
        self.assertNotRegex(builds, r"(KR|NA1|EUW1)_\d{6,}")                      # timeline and spell summaries: no match ids
        self.assertGreater(snap["counts"]["matches"], 100000)
        self.assertNotIn("pro", snap)
        self.assertNotIn("riot_id", __import__("json").dumps(snap))
