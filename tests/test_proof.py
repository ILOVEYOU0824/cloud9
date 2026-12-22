import unittest

from riot import model as M
from riot import proof
from riot.i18n import using


def draft(gid, started, series="s1", first="blue", event="LCS - Split 1 2026", prefix="", teams=("A", "B")):
    """One game's 20 draft rows; champion names are prefix + step number."""
    team = dict(zip(("blue", "red"), teams))
    rows, n = [], {"blue": 0, "red": 0}
    for i, (slot, act) in enumerate(M.ORDER, 1):
        side = M.state_side(first, slot)
        player = f"{team[side]}{n[side]}" if act == "pick" else ""
        n[side] += act == "pick"
        rows.append({"game_id": gid, "series_id": series, "started_at": started, "event": event, "seq": str(i), "action": act,
                     "side": side, "team_id": team[side], "champion": f"{prefix}{i}", "player": player})
    return rows


class ProofTest(unittest.TestCase):
    def test_only_earlier_games_are_known(self):
        before = draft("g1", "2026-05-01T10", prefix="old", teams=("B", "A"))   # teams swapped sides after game 1
        game = draft("g2", "2026-05-01T12", prefix="now")
        later = draft("g3", "2026-05-02T10", prefix="later")
        other = draft("g0", "2026-04-20T10", series="s0", prefix="other", event="LEC - Spring 2026", teams=("C", "D"))
        k = proof.known_before([later, game, before, other], game, lambda n: n)
        self.assertEqual(len(k["locked"]), 10)
        seen = repr(k)
        self.assertIn("old", seen)
        self.assertFalse(any(w in seen for w in ("later", "now", "other")), "a later game, this game or another league leaked in")
        self.assertEqual(k["series_bans"]["blue"], [[r["champion"] for r in before if r["action"] == "ban" and r["team_id"] == "A"]])
        self.assertEqual(k["meta"]["games"], 1)

    def test_model_without_held_out_games_says_so(self):
        with using("en"), self.assertRaisesRegex(ValueError, "Recalculate"):
            proof.summary({"pro": {}})

    @unittest.skipUnless(M.MODEL.exists() and M.PRO_DRAFTS.exists(), "needs the built model and GRID drafts")
    def test_replay_ends_on_the_published_prediction(self):
        solo, saved = M.load_model()
        h, score = proof.heldout(saved), saved["pro"]["evaluation"]["with_strength"]
        self.assertEqual(len(h["games"]), score["test_games"])
        self.assertAlmostEqual(sum((g["blue_win"] > 0.5) == g["blue_won"] for g in h["games"]) / len(h["games"]), score["accuracy"])
        self.assertTrue(all(g["date"] >= h["trained_until"] for g in h["games"]))
        r = proof.replay(solo, saved, h["games"][-1]["id"])
        self.assertEqual(len(r["steps"]), 20)
        self.assertAlmostEqual(r["steps"][-1]["blue_win"], r["blue_win"])
        # The lanes a team ends up with must not reach the steps before the draft is over.
        g = h["games"][-1]
        ks = list(g["lanes"]["blue"])
        g["lanes"]["blue"] = dict(zip(ks, [g["lanes"]["blue"][k] for k in ks[1:] + ks[:1]]))
        moved = proof.replay(solo, saved, g["id"])
        self.assertEqual([(s["blue_win"], s["top"]) for s in moved["steps"][:-1]], [(s["blue_win"], s["top"]) for s in r["steps"][:-1]])
        self.assertRaises(ValueError, proof.replay, solo, saved, "nope")


if __name__ == "__main__":
    unittest.main()
