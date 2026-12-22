"""Replay held-out pro games step by step: what the model said without having seen them, next to what happened.

`riot.model build` keeps the model behind the published test accuracy (trained on the older 85% of pro games) and its
prediction for every newer game in model.json ("heldout"). A replay adds that model's top five at each ban and pick,
from what was known that day: player pools, bans faced and league meta count only games played before this one.
"""
import collections
import csv

from riot import model as M
from riot.i18n import t

TOP = 5


def heldout(saved):
    h = (saved.get("pro") or {}).get("heldout")
    if not h:
        raise ValueError(t("이 모델에는 확인용 기록이 없어요. '최신 데이터로 다시 계산'을 눌러 주세요.",
                           "This model has no held-out record yet. Press 'Recalculate with latest data'."))
    return h


def summary(saved):
    return {"games": heldout(saved)["games"]}


def known_before(rows, game, key_of):
    """What was known before `game` (its draft rows): locked champions, each team's bans earlier in the series,
    per player their pro picks and the bans they faced, and the league's meta."""
    start, series = game[0]["started_at"], game[0]["series_id"]
    side_of = {r["team_id"]: r["side"] for r in game}
    players = {r["player"] for r in game if r["action"] == "pick"}
    family = M.league_family(game[0]["event"])
    locked, series_bans = [], {"blue": [], "red": []}
    dated, faced, league = collections.defaultdict(list), collections.defaultdict(list), []
    for g in sorted(rows, key=lambda g: g[0]["started_at"]):
        if g[0]["started_at"] >= start:
            break
        day = g[0]["started_at"][:10]
        bans = {s: [key_of(r["champion"]) for r in g if r["action"] == "ban" and r["side"] == s and key_of(r["champion"])]
                for s in ("blue", "red")}
        for r in g:
            if r["action"] == "pick" and r["player"] in players and key_of(r["champion"]):
                dated[r["player"]].append((day, key_of(r["champion"])))
                faced[r["player"]].append((day, bans[M.other(r["side"])]))
        if g[0]["series_id"] == series:
            locked += [key_of(r["champion"]) for r in g if r["action"] == "pick" and key_of(r["champion"])]
            for team, s in {(r["team_id"], r["side"]) for r in g}:
                if team in side_of:
                    series_bans[side_of[team]].append(bans[s])
        if M.league_family(g[0]["event"]) == family:
            league.append(g)
    return {"locked": locked, "series_bans": series_bans, "dated": dated, "faced": faced,
            "meta": M.meta_phases(league, key_of) if league else {}}


def replay(solo, saved, game_id, rows=None):
    """The held-out game with, per step, the real choice, the model's top five before it and the win chance after it."""
    h = heldout(saved)
    info = next((g for g in h["games"] if g["id"] == game_id), None)
    if not info:
        raise ValueError("unknown game")
    key_of = M.pro_key_of()
    rows = rows or M.pro_draft_rows()
    game = sorted(next(g for g in rows if g[0]["game_id"] == game_id), key=lambda r: int(r["seq"]))
    first, keys = game[0]["side"], [key_of(r["champion"]) for r in game]
    if None in keys or [(r["side"], r["action"]) for r in game] != [(M.state_side(first, s), a) for s, a in M.ORDER]:
        return {**info, "steps": None}   # a ban was skipped or the feed is incomplete: only the final prediction
    model = M.Model(h["counts"], prior=solo)
    model.prior_scale, model.elo_w, model.role_pro = h["prior_scale"], h["elo_w"], h["roles"]
    past = known_before(rows, game, key_of)
    lane = info["lanes"]
    # Who plays where is public before the draft: the player's usual position, never the lane this game's picks ended in.
    usual = lambda n: (saved["pro"]["players"].get(n) or {}).get("role")
    who = {s: {usual(r["player"]): r["player"] for r in game if r["action"] == "pick" and r["side"] == s and usual(r["player"])}
           for s in lane}
    pools = {s: {p: M.pool_weights(past["dated"][n]) for p, n in ps.items()} for s, ps in who.items()}
    faced = {s: {p: M.faced_rates(past["faced"][n]) for p, n in ps.items()} for s, ps in who.items()}
    steps = []
    for i, (k, r) in enumerate(zip(keys, game)):
        # Lanes are known only once the draft is over; until then the model infers them from the picks, as in a live draft.
        roles = lambda n: lane if n == len(keys) else {"blue": {}, "red": {}}
        _, advice = model.advise(first, keys[:i], past["locked"], roles(i), top=TOP, pools=pools, elo=info["elo"],
                                 presence=M.presence(past["meta"]), series_bans=past["series_bans"], faced=faced)
        top = [x["key"] for x in advice["rows"]]
        st = M.draft_state(first, keys[:i + 1])
        steps.append({"side": r["side"], "action": r["action"], "key": k, "top": top, "hit": k in top,
                      "player": r["player"] if r["action"] == "pick" else None,
                      "blue_win": model.draft_win(st["blue_picks"], st["red_picks"], roles(i + 1), elo=info["elo"])})
    return {**info, "steps": steps, "locked": past["locked"]}
