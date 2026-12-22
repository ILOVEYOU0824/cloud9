"""Champion stats, counters, and a draft win-rate model built from cache/riot.sqlite.

The model is additive in log-odds, so every number it gives can be traced to
game counts a coach can check:
    blue score = side + sum over lanes of (champion strength + lane matchup)
                 + sum over ally pairs of synergy, minus the same for red
Each term is shrunk toward "no effect" until it has enough games behind it.

Usage:
    python -m riot.model build [--patch 16.24]       fit, evaluate on held-out games, save
    python -m riot.model champ 아리 [--pos MIDDLE]    counters and easy matchups
    python -m riot.model draft --first blue --actions "제드,요네,..." [--locked "리신"]
        tournament draft: champions in the 20-step order so far, then advice for the next step
"""
import argparse
import collections
import csv
import datetime
import gzip
import itertools
import json
import math
import pathlib
import sqlite3
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "cache" / "riot.sqlite"
MODEL = ROOT / "cache" / "model.json"
CHAMPS = ROOT / "cache" / "champions.json"
# Solo queue aggregates only (no GRID data): lets anyone without a Riot API key, such as judges, build the model.
SNAPSHOT = ROOT / "riot" / "solo_snapshot.json.gz"

POSITIONS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
POS_KO = {"TOP": "탑", "JUNGLE": "정글", "MIDDLE": "미드", "BOTTOM": "원딜", "UTILITY": "서포터"}
K_BASE, K_LANE, K_PAIR = 500, 1200, 8000  # games of "no effect" each estimate is blended with; tuned on held-out games
# Re-tuned on 84,953 solo games (70/15/15 time split): 500/300/1000 val 0.68935 → 500/1200/8000 0.68799 (test 0.68797 →
# 0.68682). Larger K only got flat (pairs at ∞ 0.68797); 8000 keeps the few well-sampled duos.
# Pro games on top of solo queue (pair counts there are noise, so pairs keep the solo queue value). Re-tuned with
# the comfort and Elo terms on 4 rolling validation folds before the test cut: (300, 200) 0.6447 → (1500, 100)
# 0.6412, better in every fold (1500-3000 flat). Champion win rates in pro are mostly team strength and noise.
K_PRO = (1500, 100, 10 ** 9)
K_SIDE = 300   # blue/red side: was tied to the strength K (300 then), kept at 300 when that went to 1500
COMFORT_MIN = 3     # pro games a player needs on a champion before it counts as a comfort pick
# Comfort in the win chance: off. With team strength (player Elo) in the model, adding it made the rolling
# validation folds worse at every threshold (none 0.6378 vs 0.6391-0.6515 for 1-10 games; test 0.6040 vs 0.6055
# at 3), 2026-12-20. Comfort picks are still shown on the cards and player tables as information.
COMFORT_TERM = False
MIN_SHOW = 20                           # fewest games before a matchup is listed
MIN_PICK = 30                           # fewest solo games on a champion before it is recommended
MIN_PRO_PICK = 5                        # ...or fewest pro picks
PRO_DRAFTS = ROOT / "cache" / "drafts.csv"   # GRID pro picks and bans, from `python -m fearless.extract`


def logit(p):
    return math.log(p / (1 - p))


def sigmoid(x):
    return 1 / (1 + math.exp(-x))


def shrunk(games, wins, k, prior=0.5):
    return (wins + k * prior) / (games + k)


# ---------- data ----------

def load_matches(patches=None):
    if not DB.exists():   # sqlite3.connect would create an empty file and fail later with "no such table"
        raise SystemExit(f"{DB} is missing: collect solo queue games first (python -m riot.collect, see README)")
    db = sqlite3.connect(DB, timeout=60)
    # Name champions by Data Dragon key: Match-V5 names differ for a few (FiddleSticks vs Fiddlesticks).
    _, _, by_id = champion_index()
    sql = ("select p.match_id, m.created, p.team, p.position, p.champion_id, p.champion, p.win "
           "from picks p join matches m using (match_id)")
    args = ()
    if patches:
        sql += f" where m.patch in ({','.join('?' * len(patches))})"
        args = tuple(patches)
    matches = {}
    for mid, created, team, pos, champ_id, champ, win in db.execute(sql, args):
        m = matches.setdefault(mid, {"created": created, 100: {}, 200: {}, "winner": None})
        m[team][pos] = by_id.get(champ_id, champ)
        if win:
            m["winner"] = team
    full = [m for m in matches.values() if len(m[100]) == 5 and len(m[200]) == 5 and m["winner"]]
    bans = collections.Counter(c for (c,) in db.execute(
        "select champion_id from bans" + (" where match_id in (select match_id from matches where patch in "
                                          f"({','.join('?' * len(patches))}))" if patches else ""), args))
    return sorted(full, key=lambda m: m["created"]), bans


def count(matches, elo_w=0.0):
    """Games and wins per champion, lane matchup and pair. elo_w (pro games): count each result as
    wins above what team strength expected (won - expected + 0.5), so a strong team's picks are not
    credited with the team's strength. Tested on held-out pro games: lower log loss on validation and test."""
    base, lane, pair = collections.defaultdict(lambda: [0, 0]), collections.defaultdict(lambda: [0, 0]), \
        collections.defaultdict(lambda: [0, 0])
    side = [0, 0]
    for m in matches:
        side[0] += 1
        side[1] += m["winner"] == 100
        p_blue = sigmoid(elo_w * m.get("elo", 0.0))
        for team, opp in ((100, 200), (200, 100)):
            won = int(m["winner"] == team)
            if elo_w:
                won += 0.5 - (p_blue if team == 100 else 1 - p_blue)
            for pos in POSITIONS:
                c = m[team][pos]
                for d, key in ((base, f"{c}|{pos}"), (lane, f"{c}|{pos}|{m[opp][pos]}")):
                    d[key][0] += 1
                    d[key][1] += won
            for p1, p2 in itertools.combinations(POSITIONS, 2):
                d = pair[f"{m[team][p1]}|{p1}|{m[team][p2]}|{p2}"]
                d[0] += 1
                d[1] += won
    return {"side": side, "base": dict(base), "lane": dict(lane), "pair": dict(pair), "matches": len(matches)}


# ---------- model ----------

class Model:
    """With `prior` (the solo queue model), every estimate starts from the prior's value and moves
    toward this model's own games only as far as they support: pro play on top of solo queue."""

    def __init__(self, counts, ban_counts=None, prior=None, k=None):
        self.c = counts
        self.k = k or (K_PRO if prior else (K_BASE, K_LANE, K_PAIR))
        self.bans = ban_counts or {}
        self.prior = prior
        self.ref = prior or self   # roles and the candidate pool come from the bigger data set
        self.comfort_w = 0.0       # log-odds per comfort pick of difference, fitted on pro games
        self.elo_w = 0.0           # weight on the team strength (player Elo) term, fitted on pro games
        self.comfort_rate = 0.0    # share of pro picks that are comfort picks: the guess for a player we know nothing about
        self.role_pro = {}         # {champion: {position: pro games}}: pro flex picks (jungle Pantheon) on top of solo roles
        self.prior_scale = 1.0     # how far solo queue effects carry over to pro play, fitted on pro games

    # strength, lane_edge and synergy are pure given the counts and prior_scale: a draft step asks for the same
    # ones thousands of times, so they are memoised; setting prior_scale clears the memo.
    @property
    def prior_scale(self):
        return self._prior_scale

    @prior_scale.setter
    def prior_scale(self, value):
        self._prior_scale = value
        self._memo = {}

    def _remember(self, key, value):
        if len(self._memo) > 500_000:   # shortcut: drop everything rather than track use; a draft refills it in ~1 s
            self._memo.clear()
        self._memo[key] = value
        return value

    def strength(self, champ, pos):
        key = ("s", champ, pos)
        if key in self._memo:
            return self._memo[key]
        g, w = self.c["base"].get(f"{champ}|{pos}", (0, 0))
        start = sigmoid(self.prior_scale * self.prior.strength(champ, pos)) if self.prior else 0.5
        return self._remember(key, logit(shrunk(g, w, self.k[0], start)))

    def lane_edge(self, champ, opp, pos):
        """Log-odds champ gains against this specific opponent beyond the two champions' strengths."""
        key = ("l", champ, opp, pos)
        if key in self._memo:
            return self._memo[key]
        expected = self.strength(champ, pos) - self.strength(opp, pos)
        start = expected + (self.prior_scale * self.prior.lane_edge(champ, opp, pos) if self.prior else 0)
        g, w = self.c["lane"].get(f"{champ}|{pos}|{opp}", (0, 0))
        return self._remember(key, logit(shrunk(g, w, self.k[1], sigmoid(start))) - expected)

    def synergy(self, c1, p1, c2, p2):
        if POSITIONS.index(p1) > POSITIONS.index(p2):
            c1, p1, c2, p2 = c2, p2, c1, p1
        key = ("p", c1, p1, c2, p2)
        if key in self._memo:
            return self._memo[key]
        expected = self.strength(c1, p1) + self.strength(c2, p2)
        start = expected + (self.prior_scale * self.prior.synergy(c1, p1, c2, p2) if self.prior else 0)
        g, w = self.c["pair"].get(f"{c1}|{p1}|{c2}|{p2}", (0, 0))
        return self._remember(key, logit(shrunk(g, w, self.k[2], sigmoid(start))) - expected)

    def team_score(self, team, opp):
        s = sum(self.strength(c, p) for p, c in team.items())
        s += sum(self.lane_edge(c, opp[p], p) / 2 for p, c in team.items() if p in opp)
        s += sum(self.synergy(team[p1], p1, team[p2], p2)
                 for p1, p2 in itertools.combinations([p for p in POSITIONS if p in team], 2))
        return s

    def side(self):
        g, w = self.c["side"]   # one number over every game: its own small K, not the per-champion one
        return logit(shrunk(g, w, K_SIDE, sigmoid(self.prior.side()) if self.prior else 0.5))

    def blue_win(self, blue, red):
        return sigmoid(self.side() + self.team_score(blue, red) - self.team_score(red, blue))

    def matchups(self, champ, pos):
        """[(opponent, games, champ's win rate)] sorted from champ's worst to best, enough games only."""
        rows = []
        for key, (g, w) in self.c["lane"].items():
            c, p, opp = key.split("|")
            if c == champ and p == pos and g >= MIN_SHOW:
                rows.append((opp, g, w / g, self.lane_edge(champ, opp, pos)))
        return sorted(rows, key=lambda r: r[3])

    # ----- tournament draft: picks carry no role, so roles are inferred -----

    def games(self, champ):
        """Games in this model's own data."""
        if not hasattr(self, "_games"):
            self._games = collections.Counter()
            for key, (g, _) in self.c["base"].items():
                self._games[key.split("|")[0]] += g
        return self._games[champ]

    def role_prob(self, champ):
        n = [self.ref.c["base"].get(f"{champ}|{p}", (0, 0))[0] for p in POSITIONS]
        solo = {p: (k + 0.2) / (sum(n) + 1) for p, k in zip(POSITIONS, n)}
        pro = self.role_pro.get(champ, {})
        # Solo shares count as ROLE_PRO_S pro games. Pro games, roles by players' usual positions (2026-12-20):
        # whole team right 83.8% → 95.1% on validation at 3 (1-100 within 1.2 points), picks 93.3% → 98.0%.
        return {p: (solo[p] * ROLE_PRO_S + pro.get(p, 0)) / (ROLE_PRO_S + sum(pro.values())) for p in POSITIONS}

    def role_share(self, champ, positions):
        """Share of the champion's games (bigger data set) played in these positions; 1.0 without data."""
        if not hasattr(self, "_role_g"):
            self._role_g = collections.defaultdict(collections.Counter)
            for key, (g, _) in self.ref.c["base"].items():
                c, pos = key.split("|")[:2]
                self._role_g[c][pos] += g
        rg = self._role_g.get(champ)
        pro = self.role_pro.get(champ, {})
        if not pro:
            return sum(rg[p] for p in positions) / sum(rg.values()) if rg else 1.0
        # With pro lane counts, as in role_prob. Ban ranking, first and second half of held-out ban steps
        # (2026-12-20): top-5 hits 52.7% → 54.4% (second ban phase 41.1% → 45.2%), test 47.6% → 48.1%.
        tot = sum(rg.values()) if rg else 0
        solo = {p: rg[p] / tot if tot else 1 / len(POSITIONS) for p in POSITIONS}
        return sum((solo[p] * ROLE_PRO_S + pro.get(p, 0)) / (ROLE_PRO_S + sum(pro.values())) for p in positions)

    def assignments(self, champs, fixed=None, top=3):
        """Most likely role assignments [(probability, {pos: champ})] for an unordered set of picks."""
        fixed = fixed or {}
        if len(champs) > len(POSITIONS):
            raise ValueError("a team can have at most five picks")
        key = (tuple(champs), tuple(sorted(fixed.items())), top)
        cache = self.__dict__.setdefault("_assign", {})
        if key not in cache:
            if not champs:
                cache[key] = [(1.0, {})]
            else:
                rp = {c: self.role_prob(c) for c in champs}
                out = []
                for perm in itertools.permutations(POSITIONS, len(champs)):
                    if any(fixed.get(c, p) != p for c, p in zip(champs, perm)):
                        continue
                    out.append((math.prod(rp[c][p] for c, p in zip(champs, perm)), dict(zip(perm, champs))))
                if not out:
                    raise ValueError("two picks are fixed to the same role")
                out = sorted(out, key=lambda x: -x[0])[:top]
                s = sum(w for w, _ in out)
                cache[key] = [(w / s, a) for w, a in out]
        return cache[key]

    def draft_win(self, blue, red, roles=None, pools=None, elo=0.0):
        """Blue win probability averaged over the likely role assignments of both teams.

        pools = {"blue": {pos: {champ: pro games}}, "red": ...}: each team's players. Under Fearless
        a team runs out of comfort picks as a series goes on, and that costs games.
        elo: team strength, blue minus red, as elo_logit of the players' mean Elo (0 = unknown or even).
        """
        roles, pools = roles or {}, pools or {}
        a = self.assignments(blue, roles.get("blue"))
        b = self.assignments(red, roles.get("red"))
        w = self.comfort_w
        return sum(wa * wb * sigmoid(logit(self.blue_win(ra, rb)) + self.elo_w * elo
                                     + (w * (comfort(ra, pools.get("blue"), self.comfort_rate)
                                             - comfort(rb, pools.get("red"), self.comfort_rate)) if w else 0.0))
                   for wa, ra in a for wb, rb in b)

    def advise(self, first, actions, locked=(), roles=None, top=10, replies=12, pools=None, elo=0.0, presence=None,
               series_bans=None, faced=None):
        """Recommendation for the next step of a tournament draft.

        Picks are ranked by the win probability left after the opponent's best reply pick,
        so a champion that is easy to counter-pick ranks below a safer one.
        Bans are ranked by how strong the champion would be in the opponent's hands now, weighted by how likely
        they are to pick it at all: presence = {champion: share of recent pro games it was picked or banned in}.
        series_bans = {side: [[that side's bans in one earlier game of the series], ...]} (bans are not Fearless-locked).
        faced = {side: {pos: {champion: how often it was lately banned against that side's player}}}, from faced_rates().
        """
        state = draft_state(first, actions)
        i = len(actions)
        if i >= len(ORDER):
            return state, None
        side, act = state["next"]["side"], state["next"]["action"]
        opp = other(side)
        taken = set(actions) | set(locked)
        pool = [c for c in self._pool() if c not in taken]
        picks = {"blue": state["blue_picks"], "red": state["red_picks"]}

        def p_for(who, extra_blue=(), extra_red=()):
            p = self.draft_win(picks["blue"] + list(extra_blue), picks["red"] + list(extra_red), roles, pools, elo)
            return p if who == "blue" else 1 - p

        def add(who, champ):
            return {"extra_blue": [champ]} if who == "blue" else {"extra_red": [champ]}

        def evidence(c):
            return {"games": self.ref.games(c), "pro_games": self.games(c) if self.prior else None}

        if act == "ban":
            pres = presence or {}
            threat = {c: p_for(opp, **add(opp, c)) for c in pool}
            filled = set(self.assignments(picks[opp], (roles or {}).get(opp))[0][1]) if picks[opp] else set()
            open_ = [p for p in POSITIONS if p not in filled]
            fits = {c: self.role_share(c, open_) for c in pool}
            again, lean = collections.Counter(), collections.Counter()   # times banned before / same-phase weighted
            for bans in (series_bans or {}).get(side) or ():
                for j, c in enumerate(bans):
                    again[c] += 1
                    lean[c] += 1 if (j < BAN1_PER_TEAM) == (i < BAN2_START) else SERIES_BAN_OTHER
            # What teams ban against these very players, counted for the lane each of them plays.
            target = collections.defaultdict(dict)
            for p, rates in ((faced or {}).get(opp) or {}).items():
                for c in rates.keys() & fits.keys():
                    target[c][p] = rates[c] * self.role_share(c, [p])
            ranked = sorted(pool, key=lambda c: -(threat[c] + BAN_FACED_W * sum(target[c].values() if c in target else ())
                                                  + (BAN_META_W * math.log(pres.get(c, 0) + BAN_META_EPS)
                                                                 if pres else 0)
                                                  + BAN_ROLE_W * math.log(fits[c] + BAN_ROLE_EPS)
                                                  + BAN_SERIES_W * math.log(1 + lean[c])))
            rows = [{"key": c, "opp_win": threat[c], "presence": pres.get(c, 0) if pres else None,
                     "open_role": fits[c], "again": again[c],
                     "faced_pos": max(target[c], key=target[c].get) if c in target else None, **evidence(c)} for c in ranked]
            return state, {"action": "ban", "rows": rows[:top], "all": rows, "open_roles": open_ if filled else None}

        filled = set(self.assignments(picks[side], (roles or {}).get(side))[0][1]) if picks[side] else set()
        mine_open = [p for p in POSITIONS if p not in filled]
        fits = {c: self.role_share(c, mine_open) for c in pool}
        own = (pools or {}).get(side) or {}
        played = {c: max((own.get(p, {}).get(c, 0) for p in mine_open), default=0) for c in pool}
        nudge = lambda c: PICK_ROLE_W * math.log(fits[c] + BAN_ROLE_EPS) + PICK_POOL_W * math.log(1 + played[c])
        now = sorted(((p_for(side, **add(side, c)), c) for c in pool), key=lambda pc: -(pc[0] + nudge(pc[1])))
        everyone = [{"key": c, "win": p, **evidence(c)} for p, c in now]   # every open champion, before replies
        opp_picks_left = sum(1 for s, a in ORDER[i + 1:] if (state_side(first, s), a) == (opp, "pick"))
        # The opponent's strongest replies right now: checked against every candidate below.
        opp_filled = set(self.assignments(picks[opp], (roles or {}).get(opp))[0][1]) if picks[opp] else set()
        opp_fit = {c: self.role_share(c, [p for p in POSITIONS if p not in opp_filled]) for c in pool}
        rnudge = lambda c: REPLY_ROLE_W * math.log(opp_fit[c] + BAN_ROLE_EPS)
        reply_pool = [c for _, c in sorted(((p_for(opp, **add(opp, c)) + rnudge(c), c) for c in pool),
                                           reverse=True)[:replies]] if opp_picks_left else []
        rows = []
        for p, c in now[:top * 2]:
            row = {"key": c, "win": p, **evidence(c), "after_reply": None, "reply": None, "open_role": fits[c], "nudge": nudge(c)}
            if opp_picks_left:
                # The reply they would make: their best win chance, nudged toward the roles they still need.
                opts = [(p_for(side, **add(side, c), **add(opp, r)), r) for r in reply_pool if r != c]
                if opts:   # none left when almost every champion is gone
                    row["after_reply"], row["reply"] = max(opts, key=lambda pr: (1 - pr[0]) + rnudge(pr[1]))
            rows.append(row)
        rows.sort(key=lambda r: -((r["after_reply"] if r["after_reply"] is not None else r["win"]) + r["nudge"]))
        return state, {"action": "pick", "rows": rows[:top], "all": everyone, "open_roles": mine_open if filled else None}

    def _pool(self):
        """Champions with enough evidence to recommend: solo queue games, or pro picks on top."""
        if not hasattr(self, "_pool_cache"):
            names = {k.split("|")[0] for k in self.ref.c["base"]} | {k.split("|")[0] for k in self.c["base"]}
            self._pool_cache = sorted(c for c in names if self.ref.games(c) >= MIN_PICK
                                      or (self.prior and self.games(c) >= MIN_PRO_PICK))
        return self._pool_cache


def comfort(assign, pool, rate=0.0):
    """How many picks in {pos: champ} the player in that role has played COMFORT_MIN+ times in pro.
    A role missing from pool (no team chosen, or a player with no pro record) counts `rate`, the average."""
    pool = pool or {}
    return sum(pool[p].get(c, 0) >= COMFORT_MIN if p in pool else rate for p, c in assign.items())


# The 20-step tournament draft. F = team that drafts first (chosen by first selection), S = the other.
ORDER = [("F", "ban"), ("S", "ban"), ("F", "ban"), ("S", "ban"), ("F", "ban"), ("S", "ban"),
         ("F", "pick"), ("S", "pick"), ("S", "pick"), ("F", "pick"), ("F", "pick"), ("S", "pick"),
         ("S", "ban"), ("F", "ban"), ("S", "ban"), ("F", "ban"),
         ("S", "pick"), ("F", "pick"), ("F", "pick"), ("S", "pick")]


def other(side):
    return "red" if side == "blue" else "blue"


def state_side(first, slot):
    return first if slot == "F" else other(first)


def draft_state(first, actions):
    if first not in ("blue", "red") or len(actions) > len(ORDER):
        raise ValueError("bad draft")
    st = {"blue_picks": [], "red_picks": [], "blue_bans": [], "red_bans": [], "next": None}
    for (slot, act), champ in zip(ORDER, actions):
        st[f"{state_side(first, slot)}_{act}s"].append(champ)
    if len(actions) < len(ORDER):
        slot, act = ORDER[len(actions)]
        st["next"] = {"index": len(actions), "side": state_side(first, slot), "action": act}
    return st


def wilson(wins, games, z=1.96):
    """95% interval for a win rate; honest about small samples."""
    if not games:
        return None, None
    p = min(max(wins / games, 0.0), 1.0)   # strength-adjusted win counts can fall just outside [0, games]
    d = 1 + z * z / games
    centre = (p + z * z / (2 * games)) / d
    half = z * math.sqrt(p * (1 - p) / games + z * z / (4 * games * games)) / d
    return centre - half, centre + half


def evaluate(train, test):
    return score(Model(count(train)), test)


def score(m, test, w=0.0, w_elo=0.0):
    """Accuracy, log loss and calibration of model m on held-out games (w: comfort weight, w_elo: team strength)."""
    ll = acc = side_ll = 0.0
    blue_rate = m.blue_win({}, {})  # side-only baseline
    buckets = collections.defaultdict(lambda: [0, 0])
    for x in test:
        p = sigmoid(logit(m.blue_win(x[100], x[200])) + w * x.get("comfort", 0) + w_elo * x.get("elo", 0))
        y = x["winner"] == 100
        ll -= math.log(p if y else 1 - p)
        side_ll -= math.log(blue_rate if y else 1 - blue_rate)
        acc += (p > 0.5) == y
        b = buckets[min(int(p * 10), 9)]
        b[0] += 1
        b[1] += y
    n = len(test)
    return {"test_games": n, "accuracy": acc / n, "log_loss": ll / n, "side_only_log_loss": side_ll / n,
            "calibration": {f"{k / 10:.1f}-{(k + 1) / 10:.1f}": [v[0], round(v[1] / v[0], 3)]
                            for k, v in sorted(buckets.items())}}


# ---------- names ----------

def champion_index():
    data = json.loads(CHAMPS.read_text(encoding="utf-8"))["champions"]
    norm = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())
    index, ko = {}, {}
    for c in data.values():
        for name in (c["key"], c["en"], c["ko"]):
            index[norm(name)] = c["key"]
        ko[c["key"]] = c["ko"]
    return lambda s: index.get(norm(s)) or exit_unknown(s), lambda key: ko.get(key, key), \
        {int(i): c["key"] for i, c in data.items()}


def exit_unknown(name):
    raise SystemExit(f"Unknown champion: {name}")


# ---------- pro games (GRID) ----------

def pro_key_of():
    """GRID champion name -> champion key, or None for a name Data Dragon does not have."""
    data = json.loads(CHAMPS.read_text(encoding="utf-8"))["champions"]
    norm = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())
    by_name = {norm(n): c["key"] for c in data.values() for n in (c["key"], c["en"])}
    return lambda name: by_name.get(norm(name))


def pro_draft_rows():
    """The GRID draft rows, one list per game."""
    games = collections.defaultdict(list)
    with open(PRO_DRAFTS, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            games[r["game_id"]].append(r)
    return list(games.values())


def usual_roles(solo, before=None):
    """{player: usual position} from a first pass over the pro games (only those before the ISO time `before`)."""
    return {n: p["role"] for n, p in load_pro(solo, before=before)[5].items() if p.get("role")}


def load_pro(solo, player_roles=None, before=None):
    """GRID pro games as matches with roles (players' usual positions, else solo queue guesses), plus pro pick/ban counts.

    Returns (matches sorted by time, {champion: [picks, wins, bans, first_phase]}, games, unknown names,
    teams, players, meta). meta = meta_phases(). players = {name: {"team": latest, "role", "teams": {team: {champ: [games, wins]}}}}. Each match carries "comfort": blue's comfort picks minus red's, counting each player's pro games
    on the champion before that game. teams = {name: {"league", "last", "roster": {pos: {"player", "champs"}}}}
    with the roster of the team's latest game and each player's pro games per champion so far.
    player_roles: {player: usual position} from a first pass; a team's picks then take their players' positions
    when the five are distinct (flex picks like jungle Pantheon land in the right lane), else solo queue guesses.
    """
    if not PRO_DRAFTS.exists():
        return [], {}, 0, set(), {}, {}, {}
    key_of = pro_key_of()
    games = {rows[0]["game_id"]: rows for rows in pro_draft_rows() if not before or rows[0]["started_at"] < before}
    if not games:
        return [], {}, 0, set(), {}, {}, {}
    latest = {}
    for r in (r for gs in games.values() for r in gs):
        if r["started_at"] >= latest.get(r["team_id"], ("", ""))[0]:
            latest[r["team_id"]] = (r["started_at"], r["team_name"])
    for r in (r for gs in games.values() for r in gs):
        r["team_name"] = latest[r["team_id"]][1]   # sponsor renames share a GRID team id: one team, its latest name
    stats = collections.defaultdict(lambda: [0, 0, 0, 0])
    played = collections.defaultdict(collections.Counter)   # player -> champion -> pro games so far
    dated = collections.defaultdict(list)                   # player -> [(day, champion)] of their pro picks
    faced = collections.defaultdict(list)                   # player -> [(day, the other team's bans)] per game
    lane = collections.defaultdict(collections.Counter)     # player -> inferred role -> games
    record = collections.defaultdict(lambda: collections.defaultdict(lambda: [0, 0]))  # (player, team) -> champ -> [g, w]
    last_team = {}
    lineups = []  # (day, event, {side: {pos: (player, champion)}}, blue won) per game: lane duels, paired at the end
    rating = {}   # player -> Elo, updated after each game
    newcomers_from = min(r["started_at"] for gs in games.values() for r in gs)[:4] + "-07-01"

    def rating_of(player, when):
        # Everyone starts at ELO_START in the first half year; a player first seen after that is new to
        # these leagues (rookie, or from a league outside GRID) and starts at ELO_START + ELO_NEW.
        if player not in rating:
            rating[player] = ELO_START + (ELO_NEW if when >= newcomers_from else 0.0)
        return rating[player]

    split_of = {}   # player -> event of their last game: a new split pulls ratings part way back to the start

    def new_split(player, event):
        if split_of.get(player, event) != event and player in rating:
            rating[player] = ELO_START + (rating[player] - ELO_START) * ELO_CARRY
        split_of[player] = event
    # Roles come from the champions (solo queue role odds). Tried 2026-12-20: each player's usual role
    # instead, for flex picks; validation log loss got worse (0.6467 vs 0.6461), so not used.
    matches, unknown, teams = [], set(), {}
    for rows in sorted(games.values(), key=lambda g: g[0]["started_at"]):
        picks = {"blue": [], "red": []}
        bans = {"blue": [], "red": []}
        player_of = {}
        winner = None
        for r in rows:
            key = key_of(r["champion"])
            if key is None:
                unknown.add(r["champion"])
                continue
            s = stats[key]
            if r["action"] == "pick":
                picks[r["side"]].append(key)
                player_of[key] = (r["player"], r["team_name"], r["event"])
                s[0] += 1
                s[1] += int(r["won"])
                if r["won"] == "1":
                    winner = 100 if r["side"] == "blue" else 200
            else:
                bans[r["side"]].append(key)
                s[2] += 1
            s[3] += int(r["seq"]) <= 12   # first ban and pick phase: what teams prioritise
        if len(picks["blue"]) == 5 and len(picks["red"]) == 5 and winner:
            def by_player(side):
                pos = [(player_roles or {}).get(player_of[c][0]) for c in picks[side]]
                return dict(zip(pos, picks[side])) if None not in pos and len(set(pos)) == 5 else None
            assign = {side: by_player(side) or solo.assignments(picks[side])[0][1] for side in ("blue", "red")}
            pools = {side: {pos: played[player_of[c][0]] for pos, c in assign[side].items()} for side in assign}
            # Team strength: the mean Elo of the five players, so it follows players across roster changes.
            # Tried 2026-12-20: weighting by position (jungle, mid, bot x1.5-1.6; top or support x0.6).
            # None beat the plain mean on validation (0.6421 vs 0.6421-0.6448), so all five count the same.
            for c in picks["blue"] + picks["red"]:
                new_split(player_of[c][0], player_of[c][2])
            elo = {side: sum(rating_of(player_of[c][0], rows[0]["started_at"]) for c in picks[side]) / 5 for side in picks}
            matches.append({"created": rows[0]["started_at"], "winner": winner, "id": rows[0]["game_id"],
                            "event": rows[0]["event"], "number": int(rows[0]["game_number"] or 0),
                            "teams": {side: player_of[picks[side][0]][1] for side in picks},
                            100: assign["blue"], 200: assign["red"],
                            "comfort": comfort(assign["blue"], pools["blue"]) - comfort(assign["red"], pools["red"]),
                            "comfort_n": comfort(assign["blue"], pools["blue"]) + comfort(assign["red"], pools["red"]),
                            # Tried 2026-12-20 in place of the comfort count: log(1 + games) and the player's
                            # shrunk win rate on the champion. Neither beat the count on validation games.
                            "elo": elo_logit(elo["blue"] - elo["red"])})
            exp_blue = sigmoid(elo_logit(elo["blue"] - elo["red"]))
            for side, sign in (("blue", 1), ("red", -1)):
                delta = ELO_K * sign * ((winner == 100) - exp_blue)
                for c in picks[side]:
                    pl = player_of[c][0]
                    rating[pl] += delta * (ELO_K_NEW_X if sum(lane[pl].values()) < ELO_K_NEW_GAMES else 1.0)
            lineups.append((rows[0]["started_at"][:10], rows[0]["event"], rows[0]["game_id"],
                            {side: {pos: (player_of[c][0], c) for pos, c in assign[side].items()} for side in assign},
                            winner == 100))
            for side in assign:
                for pos, c in assign[side].items():
                    lane[player_of[c][0]][pos] += 1
                c0 = next(iter(assign[side].values()))
                teams[player_of[c0][1]] = {"league": player_of[c0][2].split(" - ")[0], "last": rows[0]["started_at"],
                                           "roster": {player_of[c][0]: pos for pos, c in assign[side].items()}}
        for c, (player, team, _) in player_of.items():
            played[player][c] += 1
            dated[player].append((rows[0]["started_at"][:10], c))
            faced[player].append((rows[0]["started_at"][:10], bans["red" if c in picks["blue"] else "blue"]))
            rec = record[(player, team)][c]
            rec[0] += 1
            rec[1] += next(int(r["won"]) for r in rows if r["player"] == player)
            last_team[player] = team
    def recent(player):
        """{champion: pro games} in the POOL_DAYS before the player's last game: the pool picks lean to.
        Counted from their own last game, as GRID's leagues end at different dates (LCK data stops earlier)."""
        if not dated[player]:
            return {}
        since = (datetime.date.fromisoformat(max(d for d, _ in dated[player]))
                 - datetime.timedelta(days=POOL_DAYS)).isoformat()
        return dict(collections.Counter(c for d, c in dated[player] if d > since))

    pool = lambda player: pool_weights(dated[player])
    pred_pools = lambda player: {f"pred_{a}": pool_weights(dated[player], PRED_HALF[a], None) for a in PRED_HALF}

    for t in teams.values():
        # Each player's usual role; the latest game's guess only where two players would share one.
        usual = {pl: lane[pl].most_common(1)[0][0] for pl in t["roster"]}
        if len(set(usual.values())) < len(usual):
            usual = t["roster"]
        t["roster"] = {pos: {"player": pl, "champs": dict(played[pl]), "recent": recent(pl), "pool": pool(pl),
                             "faced": faced_rates(faced[pl]), **pred_pools(pl)} for pl, pos in usual.items()}
    in_order = sorted(games.values(), key=lambda g: g[0]["started_at"])
    macro = load_macro()
    tendencies = scout(in_order, key_of, macro)
    meta = meta_phases(in_order, key_of)
    # Each league's own recent meta: bans weighted by it matched pro bans better than all leagues pooled
    # (held-out LCS/LEC bans in our top 5, 2026-12-20: val 44.7% → 48.1%, test 39.1% → 41.0%).
    by_league = collections.defaultdict(list)
    for rows in in_order:
        by_league[league_family(rows[0]["event"])].append(rows)
    meta["leagues"] = {lg: meta_phases(gs, key_of) for lg, gs in by_league.items()}
    for name, t in teams.items():
        t["scout"] = tendencies.get(name)
    duels = lane_duels(lineups, {pl: ln.most_common(1)[0][0] for pl, ln in lane.items() if ln}, load_box())
    players = collections.defaultdict(lambda: {"teams": {}})
    for (player, team), champs in record.items():
        players[player]["teams"][team] = {c: v for c, v in champs.items()}
        players[player]["team"] = last_team[player]
        players[player]["role"] = lane[player].most_common(1)[0][0] if lane[player] else None
        players[player]["recent"] = recent(player)
        players[player]["pool"] = pool(player)
        players[player].update(pred_pools(player))
        players[player]["faced"] = faced_rates(faced[player])
        players[player]["duels"] = duels.get(player, {})
        # Saved for the next season, which is a new split for everyone.
        players[player]["elo"] = round(ELO_START + (rating[player] - ELO_START) * ELO_CARRY, 1)
    # Where each jungler starts, per side, over the last SCOUT_DAYS: it follows the player to a new team, like Elo.
    for name, js in jungle_starts(macro, {rows[0]["game_id"]: rows[0]["started_at"] for rows in in_order}).items():
        if name in players:
            players[name]["jungle_start"] = js
    return matches, dict(stats), len(games), unknown, teams, dict(players), meta


PLAYER_GAMES = ROOT / "cache" / "player_games.csv"   # fearless.player_stats: kills, deaths, assists, gold (GRID)


def load_box():
    """{(game_id, player): (kills, deaths, assists, gold at 15 min)}; empty when the extract is missing."""
    if not PLAYER_GAMES.exists():
        return {}
    with open(PLAYER_GAMES, encoding="utf-8") as f:
        return {(r["game_id"], r["player"].strip()): (int(r["kills"]), int(r["deaths"]), int(r["assists"]), int(r["gold15"]))
                for r in csv.DictReader(f)}


def lane_duels(lineups, usual, box=None):
    """{player: {lane opponent: [[day, event, pos, own champion, their champion, won, (k, d, a, gold diff at 15)], ...]}},
    oldest first. The box score is there when the GRID extract has both players. Players face the opponent in their
    usual position; on a side where two players share a usual position (a role swap), the game's champion-based
    roles are used instead."""
    box = box or {}
    out = collections.defaultdict(lambda: collections.defaultdict(list))
    for day, event, gid, sides, blue_won in lineups:
        by_pos = {}
        for side, slots in sides.items():
            moved = {usual.get(pl, pos): (pl, c) for pos, (pl, c) in slots.items()}
            by_pos[side] = moved if len(moved) == 5 and set(moved) == set(POSITIONS) else slots
        for pos in POSITIONS:
            (pb, cb), (pr, cr) = by_pos["blue"][pos], by_pos["red"][pos]
            b, r = box.get((gid, pb)), box.get((gid, pr))
            out[pb][pr].append([day, event, pos, cb, cr, int(blue_won)] + ([[*b[:3], b[3] - r[3]]] if b and r else []))
            out[pr][pb].append([day, event, pos, cr, cb, int(not blue_won)] + ([[*r[:3], r[3] - b[3]]] if b and r else []))
    return {pl: dict(opps) for pl, opps in out.items()}


# K picked on held-out pro games (2026-12-20): 12-48 all land within 0.005 log loss; 16 sits between the
# validation (12) and test (24-32) optimum. GRID has no international games, so ratings compare within a league only.
ELO_START, ELO_K = 1500.0, 16.0
# A player's first ELO_K_NEW_GAMES pro games move their rating ELO_K_NEW_X times as much: little is known yet.
# Rolling validation log loss 0.6381 → 0.6335 (3 of 4 periods better; 2x/5 and 3x/5 no gain, 4x/10 0.6329 but its
# latest period worse); test 0.6042 → 0.6023 (accuracy 70.6% → 69.0%, about 4 games), 2026-12-20.
ELO_K_NEW_X, ELO_K_NEW_GAMES = 3.0, 10
# Start offset for a player new to these leagues (see load_pro). Picked on validation games (2026-12-20):
# 0 → 0.6461, -50 → 0.6440, -75 → 0.6439, -100 → 0.6445, -150 → 0.6471; test accuracy 66.3% → 68.2%.
ELO_NEW = -75.0
# Share of a player's rating kept into a new split (validation 2026-12-20: 1.0 → 0.6447, 0.9 → 0.6435,
# 0.75 → 0.6427, 0.6 → 0.6430, 0.4 → 0.6452; test accuracy 68.2% → 69.0%).
ELO_CARRY = 0.75


def elo_logit(diff):
    """Elo points of difference as log-odds (400 points = 10:1)."""
    return diff * math.log(10) / 400


# Draft phases by step number (GRID seq 1-20, or ORDER index + 1).
PHASES = (("ban1", 1, 6), ("pick1", 7, 12), ("ban2", 13, 16), ("pick2", 17, 20))
SCOUT_DAYS = 365   # tendencies shown come from each team's last year of games
# Predicting the next pick/ban (held-out pro games, 2026-12-20; top-5 hit rate on validation / test):
# the team's last year alone 27% / 25%; its last 180 days + 2x the all-team share of the last 30 days 41% / 40%.
PREDICT_DAYS, META_DAYS, META_W = 180, 30, 2.0
# Opponent prediction weighs a team's games by age, halving every PREDICT_HALF days before its latest game: on held-out
# games (2026-12-20) top-5 hits val 45.0% → 45.9%, log loss −3.710 → −3.688 (test 45.2% → 46.0%); 30 and 120 days were no better.
PREDICT_HALF = 60
# Ban ranking = opponent's win with the champion + BAN_META_W * log(recent pro presence + EPS): a strong champion
# nobody picks is not worth a ban. Held-out pro bans in our top 5 (2026-12-20, val/test halves of the last 15%):
# threat alone 9.5%/8.1%, a=0.02 37%/33%, a=0.04 44%/39%, a=0.08 47%/41%, presence alone 51%/43%.
# Presence alone matches pros best but would only copy the meta; 0.04 keeps most of that and still lets the
# threat order the meta champions. Presence is NOT a win signal for picks (adding it to the win model: weight ≈0,
# test log loss unchanged), so pick ranking stays on win chance alone.
BAN_META_W, BAN_META_EPS = 0.04, 0.002
# Bans aim at roles the opponent still has to fill: + BAN_ROLE_W * log(share of the champion's games in those roles).
# Held-out phase-2 pro bans in our top 5: 23.6% → 39.2%; all bans 39.4% → 45.7% (2,530 ban steps, 2026-12-20).
BAN_ROLE_W, BAN_ROLE_EPS = 0.08, 0.02
# And toward our own bans in this series' earlier games (+ BAN_SERIES_W * log(1 + times)): pros repeat 1.8 of 5.
# Held-out pro bans in our top 5: val 54.4% → 57.3%, test 48.0% → 52.1% (0.04, all phases alike), 2026-12-20; counting
# other-phase bans at SERIES_BAN_OTHER: val 58.6%, test 54.5% (weight 0.06; 0.08 the same).
BAN_SERIES_W = 0.06
# And at what the opponent's own players keep getting banned (+ BAN_FACED_W * faced_rates() * share of the champion's games
# in that player's lane, summed over the five): without it every opponent in a league got the same list. Held-out pro bans
# in our top 5: val 61.3% → 63.3%, test 55.2% → 56.5% (103 gained, 61 lost of 2,530; half-lives 30-180 days alike, weight
# 0.4 worse), 2026-12-22. It follows players to new teams. Their pick pools or win rates on top added nothing beyond noise.
BAN_FACED_W, FACED_HALF, FACED_PRIOR = 0.1, 60, 3
BAN2_START = 12   # index of the first phase-2 ban in ORDER
# Our picks get the same nudge toward roles we still have to fill: the win model lets a champion play off-role
# almost at full strength, so our top pick fit our open roles only 49% (real pro picks 80%). Held-out pro picks in
# our top 5: 11.1% → 15.5% (val best weight, 2,530 pick steps, 2026-12-20). Re-tuned once role shares count pro
# lanes (role_pro): val 0.04 → 21.9%, 0.08 → 22.8%, 0.12 → 22.8%, 0.16-0.32 lower; test 18.4% at both.
PICK_ROLE_W = 0.08
# And toward the pro pools of our players still to pick: log(1 + their pro games on the champion). Ranking only:
# comfort does not raise the win chance beyond player strength (see COMFORT_TERM), but teams pick from their pools
# (85% of real picks). Held-out pro picks in our top 5: val 19.8% → 32.3%, test 17.3% → 29.5% (2,530 steps; val
# best of 0-0.64, flat from 0.12 up), 2026-12-20.
# The pool counts only the player's pro games in their last POOL_DAYS: pros pick what they play now. Real
# pro picks in our top 5 (val / test): career 32.3% / 29.5%, 365 days 33.0 / 32.5, 180 days 34.9 / 33.5 (q 0.16),
# 35.7 / 33.3 (q 0.32, flat up to 1.0). 60-120 days scored a little higher on val, but at a season start they would
# hold almost no games (2026-12-20).
# Weighing each pool game by age as well (halving every POOL_HALF days, within POOL_DAYS): val 35.3% → 38.9%,
# test 33.4% → 34.1% at q 0.32 (60 days: 38.3 / 34.5, 120 days: 36.9 / 34.3), 2026-12-20. Old games still count
# a little, so a season start keeps a pool.
PICK_POOL_W = 0.32
POOL_DAYS = 180
POOL_HALF = 30


def pool_weights(dated, half=POOL_HALF, days=POOL_DAYS):
    """{champion: weight} from one player's [(date, champion)] pro picks: each game counts 0.5 ** (age / half),
    age from their last game, over the `days` before it (None: all). POOL_HALF/POOL_DAYS: what our pick
    recommendations lean to; PRED_HALF: what the opponent prediction expects players to pick or have banned."""
    if not dated:
        return {}
    last = datetime.date.fromisoformat(max(d for d, _ in dated))
    w = collections.Counter()
    for d, c in dated:
        age = (last - datetime.date.fromisoformat(d)).days
        if days is None or age < days:
            w[c] += 0.5 ** (age / half)
    return {c: round(v, 3) for c, v in w.items()}


def faced_rates(dated):
    """{champion: share of a player's games it was banned against them in}, from [(date, the other team's bans)]:
    games count 0.5 ** (age / FACED_HALF) from the last one, and FACED_PRIOR empty games keep a short record low."""
    games = pool_weights([(d, "") for d, _ in dated], FACED_HALF, None).get("", 0)
    bans = pool_weights([(d, c) for d, bs in dated for c in [*bs, ""]], FACED_HALF, None)
    return {c: round(v / (games + FACED_PRIOR), 3) for c, v in bans.items() if c}


# The opponent's assumed reply also leans to roles it still needs, so the counter shown is one they could play.
# Held-out pro picks in our top 5: val 16.2% → 17.0%, test 14.3% → 14.4% (neutral; 2,277 steps, 2026-12-20).
# Re-checked with pro lane counts and PICK_ROLE_W 0.08: 0 → 20.5%, 0.08 → 20.1% val (noise); kept for the shown counter.
REPLY_ROLE_W = 0.08
# Tried 2026-12-20: the reply also leaning to the opponent players' pools (as PICK_POOL_W). Our top-5 hit rate on
# rolling validation folds fell 1062 → 1050 (0.16) → 1046 (0.32) of 3,360 picks, so the reply ignores pools.


def phase_of(step):
    return next(name for name, lo, hi in PHASES if lo <= step <= hi)


MACRO = ROOT / "cache" / "macro.csv"   # fearless.macro: early-game facts per team per game (GRID)


def load_macro():
    if not MACRO.exists():
        return {}
    with open(MACRO, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    total = collections.Counter()   # grubs per game: 6 in early 2025, 3 later, so shares compare across patches
    for r in rows:
        total[r["game_id"]] += int(r["grubs"] or 0)
    return {(r["game_id"], r["team_id"]): dict(r, grubs_total=total[r["game_id"]]) for r in rows}


def macro_summary(rows):
    """Early-game tendencies over a team's games: shares with their game counts, median times in seconds."""
    if not rows:
        return None
    n = len(rows)
    share = lambda k: sum(int(r[k] or 0) > 0 for r in rows)
    times = lambda k: sorted(int(r[k]) for r in rows if r[k] != "")
    median = lambda xs: xs[len(xs) // 2] if xs else None
    jungle = {side: collections.Counter(r["jungle_start"] for r in rows if r["side"] == side and r["jungle_start"])
              for side in ("blue", "red")}
    return {"games": n, "first_blood": share("first_blood"), "first_dragon": share("first_dragon"),
            "first_tower": share("first_tower"), "herald": share("herald"), "first_scuttle": share("first_scuttle"),
            "grubs": sum(int(r["grubs"] or 0) for r in rows), "grubs_total": sum(int(r.get("grubs_total") or 0) for r in rows),
            "first_blood_s": median(times("first_blood_s")), "first_dragon_s": median(times("first_dragon_s")),
            "first_tower_s": median(times("first_tower_s")),
            # Game length of the team's wins and losses (split-half +0.44 and +0.41 over 37 teams, README).
            "won_length_s": median(sorted(int(r["length_s"]) for r in rows if r.get("length_s") and r.get("won") == "1")),
            "lost_length_s": median(sorted(int(r["length_s"]) for r in rows if r.get("length_s") and r.get("won") == "0")),
            "jungle": {side: dict(c) for side, c in jungle.items()},
            "jungler": collections.Counter(r["jungler"] for r in rows if r["jungler"]).most_common(1)[0][0]
            if any(r["jungler"] for r in rows) else None}


def jungle_starts(macro, started):
    """{jungler: {"blue": {"top": n, "bot": n}, "red": {...}, "teams": [most games first]}} over each jungler's
    own last SCOUT_DAYS (leagues' data end at different dates). started: {game_id: started_at}; macro: load_macro()."""
    rows = collections.defaultdict(list)
    for (gid, _), r in macro.items():
        name = (r.get("jungler") or "").strip()   # GRID's event feed sometimes pads names
        if name and r.get("jungle_start") and r.get("side") in ("blue", "red") and gid in started:
            rows[name].append((started[gid], r))
    out = collections.defaultdict(lambda: {"blue": collections.Counter(), "red": collections.Counter(), "teams": collections.Counter()})
    for name, rs in rows.items():
        since = days_before(max(at for at, _ in rs), SCOUT_DAYS)
        for at, r in rs:
            if at >= since:
                out[name][r["side"]][r["jungle_start"]] += 1
                out[name]["teams"][r["team_name"]] += 1
    return {n: {"blue": dict(v["blue"]), "red": dict(v["red"]), "teams": [t for t, _ in v["teams"].most_common()]}
            for n, v in out.items()}


def scout(games, key_of, macro=None):
    """Per team, over its last SCOUT_DAYS: record, record by game in series, what it picks and bans
    in each draft phase, and what opponents ban against it. games: GRID draft rows per game, in time order."""
    per = collections.defaultdict(list)
    played = collections.Counter()   # (player, champion) pro games so far, to tell comfort picks from new ones
    longest = collections.Counter()   # games per series: a Bo1 has no Fearless context, so it stays out of the stages
    for rows in games:
        sid = rows[0].get("series_id")
        longest[sid] = max(longest[sid], int(rows[0]["game_number"]))
    for rows in games:
        for team in {r["team_name"] for r in rows}:
            mine = [r for r in rows if r["team_name"] == team]
            r0 = mine[0]
            picks = [(played[(r["player"], r["champion"])]) for r in mine if r["action"] == "pick" and r.get("player")]
            per[team].append({"at": rows[0]["started_at"], "n": int(rows[0]["game_number"]), "won": mine[0]["won"] == "1",
                              "side": r0.get("side"),
                              "series": longest[rows[0].get("series_id")] > 1 if rows[0].get("series_id") else True,
                              "acts": [(phase_of(int(r["seq"])), key_of(r["champion"])) for r in mine],
                              "comfort": sum(k >= COMFORT_MIN for k in picks), "new": sum(k == 0 for k in picks),
                              "known": len(picks), "macro": (macro or {}).get((r0.get("game_id"), r0.get("team_id"))),
                              "against": [key_of(r["champion"]) for r in rows
                                          if r["team_name"] != team and r["action"] == "ban"]})
        for r in rows:
            if r["action"] == "pick" and r.get("player"):
                played[(r["player"], r["champion"])] += 1
    out = {}
    for team, gs in per.items():
        recent = {name: collections.Counter() for name, *_ in PHASES}
        for g in gs:
            if g["at"] >= days_before(gs[-1]["at"], PREDICT_DAYS):
                age = (datetime.date.fromisoformat(gs[-1]["at"][:10]) - datetime.date.fromisoformat(g["at"][:10])).days
                for name, c in g["acts"]:
                    if c:
                        recent[name][c] += 0.5 ** (age / PREDICT_HALF)
        since = days_before(gs[-1]["at"], SCOUT_DAYS)
        gs = [g for g in gs if g["at"] >= since]
        phase = {name: collections.Counter() for name, *_ in PHASES}
        by_game = collections.defaultdict(lambda: [0, 0])
        by_side = {"blue": [0, 0], "red": [0, 0]}
        for g in gs:
            for name, c in g["acts"]:
                if c:
                    phase[name][c] += 1
            by_game[g["n"]][0] += 1
            by_game[g["n"]][1] += g["won"]
            if g["side"] in by_side:
                by_side[g["side"]][0] += 1
                by_side[g["side"]][1] += g["won"]
        # Fearless: how the draft shifts as the series goes on (game 1, game 2, games 3-5).
        stages = {}
        for stage, ok in (("1", lambda n: n == 1), ("2", lambda n: n == 2), ("3+", lambda n: n >= 3)):
            sg = [g for g in gs if ok(g["n"]) and g["series"]]
            if sg:
                stages[stage] = {"games": len(sg), "wins": sum(g["won"] for g in sg),
                                 "comfort": sum(g["comfort"] for g in sg), "new": sum(g["new"] for g in sg),
                                 "known": sum(g["known"] for g in sg),
                                 "picks": dict(collections.Counter(c for g in sg for ph, c in g["acts"] if c and ph.startswith("pick"))),
                                 "bans": dict(collections.Counter(c for g in sg for ph, c in g["acts"] if c and ph.startswith("ban")))}
        with_champ = collections.defaultdict(lambda: [0, 0])   # games and wins when the team picked it
        for g in gs:
            for c in {c for ph, c in g["acts"] if c and ph.startswith("pick")}:
                with_champ[c][0] += 1
                with_champ[c][1] += g["won"]
        banned = collections.defaultdict(lambda: [0, 0])   # games and wins when an opponent banned it
        for g in gs:
            for c in {c for c in g["against"] if c}:
                banned[c][0] += 1
                banned[c][1] += g["won"]
        out[team] = {"since": since, "games": len(gs), "wins": sum(g["won"] for g in gs), "stages": stages,
                     "with_champ": {c: v for c, v in with_champ.items() if v[0] >= COMFORT_MIN},
                     "banned_wl": {c: banned[c] for c in with_champ if c in banned},
                     "macro": macro_summary([g["macro"] for g in gs if g["macro"]]),
                     "by_game": {str(n): v for n, v in sorted(by_game.items())}, "by_side": by_side,
                     "phase": {name: dict(c) for name, c in phase.items()},
                     "recent": {name: {c: round(v, 3) for c, v in cnt.items()} for name, cnt in recent.items()},
                     "banned_against": dict(collections.Counter(c for g in gs for c in g["against"] if c))}
    return out


def days_before(at, days):
    return (datetime.date.fromisoformat(at[:10]) - datetime.timedelta(days=days)).isoformat()


def meta_phases(games, key_of):
    """All teams' picks and bans per draft phase over the last META_DAYS of the data: the current meta."""
    since = days_before(games[-1][0]["started_at"], META_DAYS)
    out = {name: collections.Counter() for name, *_ in PHASES}
    n = 0
    for rows in games:
        if rows[0]["started_at"] >= since:
            n += 1
            for r in rows:
                if key_of(r["champion"]):
                    out[phase_of(int(r["seq"]))][key_of(r["champion"])] += 1
    return {**{name: dict(c) for name, c in out.items()}, "games": n, "until": games[-1][0]["started_at"][:10]}


def league_family(name):
    """League family of a GRID event or roster league name: LTA North became LCS again, LTA South became CBLOL."""
    first = name.split(" - ")[0].split(" 20")[0]
    return {"LTA North": "LCS", "LTA South": "CBLOL"}.get(first, first)


def presence(meta):
    """{champion: share of the meta window's games it was picked or banned in}, from meta_phases()."""
    if not meta or not meta.get("games"):
        return {}
    total = collections.Counter()
    for name, *_ in PHASES:
        total.update(meta.get(name) or {})
    return {c: k / meta["games"] for c, k in total.items()}


# Fearless locks picks, not bans: a team repeats 1.8 of its 5 bans from the previous game of the series (0.97 from its
# previous series). Its bans in this series' earlier games, SERIES_BAN_W times their share, lifted top-5 hits for all
# predicted picks and bans from 46.0% to 47.1% on validation (log loss −3.687 → −3.674; test 46.0% → 47.2%), 2026-12-20.
# Bans repeat in the same phase: same-phase bans counted fully and the other phase's at SERIES_BAN_OTHER, with weight 1.0,
# gave val 47.5% / −3.664, test 47.8% / −3.607 (other-phase 0.25 and 0 about the same; weight 1.5-2 worse log loss).
SERIES_BAN_W, SERIES_BAN_OTHER = 1.0, 0.1
BAN1_PER_TEAM = 3   # each team's first three bans of a game are phase 1
# A predicted ban also leans to the champions the other team's players have played in pro games (their career pro picks,
# BAN_POOL_W times the share): top-5 hits for bans about the same (val 49.4% → 49.6%) but the shares shown fit much
# better (log loss −3.559 → −3.408; test −3.464 → −3.339), 2026-12-20; 0.25 about the same, 1.0 worse.
BAN_POOL_W = 0.5
# A predicted pick leans the same way to the picking team's own players' career pro picks: top-5 val 43.4% → 44.0%
# (test 43.0% → 43.2%), log loss −3.847 → −3.691 (test −3.858 → −3.711), weight 0.25 (0.5 the same, 1.0 worse).
# Weighing those pro picks by age (halving every PRED_HALF days from the player's last game) fit better still:
# picks (weight 0.5) top-5 val 44.0% → 48.6%, log loss −3.691 → −3.533 (test 43.2% → 44.9%, −3.711 → −3.576);
# bans val 49.6% → 50.1%, −3.402 → −3.366 (test −3.342 → −3.325). Half-lives 30-365 tried, 2026-12-20.
PICK_POOL_PRED_W = 0.5
PRED_HALF = {"pick": 365, "ban": 60}


def likely(tendency, step, available, top=6, meta=None, fits=None, power=1.0, series_bans=None, pool=None):
    """What a team will likely do at this draft step: [(champion, share, times)] among available champions.
    The team's recent games (same phase fully, same action in the other phase half), plus META_W times
    the current meta's share in this phase; times = the team's count in this phase over the last year (SCOUT_DAYS).
    fits = {champion: share of its games in the roles the team still has to fill} (picks after its first):
    multiplying by it lifted real pro picks in our top 5 from 30.2% to 42.8% on held-out games (2026-12-20).
    For bans, fits are the roles the *other* team still has to fill, with power 0.5 (val best): 26.1% → 35.4%.
    series_bans = the team's bans per earlier game of the series (SERIES_BAN_W); pool = age-weighted pro picks of the
    players the choice is about (PICK_POOL_PRED_W / BAN_POOL_W)."""
    if not tendency and not meta:
        return []
    tendency = tendency or {"phase": {n: {} for n, *_ in PHASES}}   # no games of this team: the meta alone
    name = phase_of(step)
    action = name[:-1]
    other_phase = next(n for n, *_ in PHASES if n[:-1] == action and n != name)
    mine = tendency.get("recent", tendency["phase"])
    team = collections.Counter()
    for c, k in mine[name].items():
        team[c] += k
    for c, k in mine[other_phase].items():
        team[c] += k / 2
    meta = {c: k for c, k in ((meta or {}).get(name) or {}).items() if c in available}
    team = {c: v for c, v in team.items() if c in available}
    sb = collections.Counter()   # series_bans: the team's bans of each earlier game of the series, in order
    for bans in (series_bans or ()) if action == "ban" else ():
        for i, c in enumerate(bans):
            if c in available:
                sb[c] += 1 if (i < BAN1_PER_TEAM) == (name == "ban1") else SERIES_BAN_OTHER
    # pool: career pro picks of the players the choice is about (ours for a pick, the other team's for a ban)
    tp = {c: k for c, k in (pool or {}).items() if c in available}
    pool_w = BAN_POOL_W if action == "ban" else PICK_POOL_PRED_W
    tt, mt, st, pt = sum(team.values()), sum(meta.values()), sum(sb.values()), sum(tp.values())
    score = {c: ((team.get(c, 0) / tt if tt else 0) + (META_W * meta.get(c, 0) / mt if mt else 0)
                 + (SERIES_BAN_W * sb.get(c, 0) / st if st else 0) + (pool_w * tp.get(c, 0) / pt if pt else 0))
                * ((fits.get(c, 1.0) + BAN_ROLE_EPS) ** power if fits else 1)
             for c in set(team) | set(meta) | set(sb) | set(tp)}
    total = sum(score.values())
    return [(c, v / total, tendency["phase"][name].get(c, 0)) for c, v in
            sorted(score.items(), key=lambda kv: -kv[1])[:top]] if total else []


def pro_roles(players):
    """{champion: {position: pro games}}, by each player's usual position (a role swap mid-career blurs it)."""
    out = collections.defaultdict(collections.Counter)
    for p in players.values():
        if not p.get("role"):
            continue
        for champs in p.get("teams", {}).values():
            for c, (g, _) in champs.items():
                out[c][p.get("role")] += g
    return {c: dict(r) for c, r in out.items()}


def flex(roles, min_games=5, share=0.15):
    """Positions a champion is a real pro pick in (min_games and share of its games each), if more than one."""
    total = sum(roles.values())
    pos = [p for p, g in sorted(roles.items(), key=lambda x: -x[1])
           if p and p != "null" and g >= min_games and g / total >= share]   # "null": a role-less key after JSON
    return pos if len(pos) > 1 else []


def comfort_rate(games):
    """Average comfort picks per pick, from the pro matches' comfort counts."""
    picks = sum(len(m[100]) + len(m[200]) for m in games)
    return sum(m["comfort_n"] for m in games) / picks if picks else 0.0


def fit_terms(model, games, comfort=None):
    """Weights (comfort, elo) on top of model's prediction: 2-D logistic regression with the
    draft model's log-odds as offset, by Newton's method. comfort=False (default COMFORT_TERM) fits Elo alone."""
    offs = [logit(model.blue_win(m[100], m[200])) for m in games]
    if not (COMFORT_TERM if comfort is None else comfort):
        w = 0.0
        for _ in range(30):
            g = h = 0.0
            for o, m in zip(offs, games):
                p = sigmoid(o + w * m["elo"])
                g += (p - (m["winner"] == 100)) * m["elo"]
                h += p * (1 - p) * m["elo"] ** 2
            if not h:
                break
            w -= g / h
        return [0.0, w]
    w = [0.0, 0.0]
    for _ in range(30):
        g, h = [0.0, 0.0], [[0.0, 0.0], [0.0, 0.0]]
        for o, m in zip(offs, games):
            x = (m["comfort"], m["elo"])
            p = sigmoid(o + w[0] * x[0] + w[1] * x[1])
            for i in range(2):
                g[i] += (p - (m["winner"] == 100)) * x[i]
                for j in range(2):
                    h[i][j] += p * (1 - p) * x[i] * x[j]
        det = h[0][0] * h[1][1] - h[0][1] * h[1][0]
        if not det:
            break
        w[0] -= (h[1][1] * g[0] - h[0][1] * g[1]) / det
        w[1] -= (h[0][0] * g[1] - h[1][0] * g[0]) / det
    return w


# ---------- CLI ----------

def load_model():
    if not MODEL.exists():
        raise SystemExit("Run `python -m riot.model build` first")
    saved = json.loads(MODEL.read_text(encoding="utf-8"))
    return Model(saved["counts"], saved["bans"]), saved


ROLE_PRO_S = 3


def draft_model(solo, saved):
    """The model for tournament drafts: pro games on top of solo queue when pro data exists."""
    if not saved.get("pro"):
        return solo
    m = Model(saved["pro"]["counts"], prior=solo)
    m.role_pro = saved["pro"].get("roles", {})
    m.comfort_w = saved["pro"]["comfort_w"]
    m.elo_w = saved["pro"].get("elo_w", 0.0)
    m.comfort_rate = saved["pro"].get("comfort_rate", 0.0)
    m.prior_scale = saved["pro"]["prior_scale"]
    return m


PRIOR_SCALES = (0.0, 0.25, 0.5, 0.75, 1.0)


def fit_prior_scale(solo, train, val):
    """How much of the solo queue effects to carry into pro play: the scale that predicts val best."""
    c = count(train)

    def loss(lam):
        m = Model(c, prior=solo)
        m.prior_scale = lam
        return score(m, val)["log_loss"]
    return min(PRIOR_SCALES, key=loss)


def read_snapshot():
    return json.loads(gzip.decompress(SNAPSHOT.read_bytes())) if SNAPSHOT.exists() else None


def cmd_snapshot(_args):
    """Save the solo queue part of the last build, the game-plan stats and damage shares for riot/solo_snapshot.json.gz."""
    from riot import builds, comp, plan, spells
    saved = json.loads(MODEL.read_text(encoding="utf-8"))
    snap = {k: saved[k] for k in ("patches", "counts", "bans", "evaluation")}
    snap.update(plan=json.loads(plan.PLAN.read_text(encoding="utf-8")), magic=comp.magic_shares(),
                spells=spells.load())   # Teleport counts per champion and lane
    if builds.OUT.exists():   # timeline summaries (riot.builds): counts and rates only, no match ids
        snap["builds"] = json.loads(builds.OUT.read_text(encoding="utf-8"))
    SNAPSHOT.write_bytes(gzip.compress(json.dumps(snap, ensure_ascii=False).encode("utf-8"), mtime=0))
    print(f"{snap['counts']['matches']} solo matches -> {SNAPSHOT} ({SNAPSHOT.stat().st_size / 1e6:.1f} MB)")


def build(patches=None):
    if not DB.exists() and SNAPSHOT.exists() and not patches:   # no collected games here: use the committed summary
        saved = {k: v for k, v in read_snapshot().items() if k in ("patches", "counts", "bans", "evaluation")}
    else:
        matches, bans = load_matches(patches)
        if len(matches) < 50:
            raise ValueError(f"Only {len(matches)} complete matches so far; collect more first")
        cut = int(len(matches) * 0.85)
        report = evaluate(matches[:cut], matches[cut:])
        _, _, by_id = champion_index()
        saved = {"patches": patches or "all", "counts": count(matches),
                 "bans": {by_id.get(i, str(i)): n for i, n in bans.items()}, "evaluation": report}
    solo_counts = saved["counts"]
    solo = Model(solo_counts)
    # Two passes: players' usual positions from solo-queue role guesses, then each pro game's lanes from those
    # positions (whole team right 84% → 95%; win model validation unchanged, 0.6431 vs 0.6432; README).
    pro, stats, pro_games, unknown, teams, players, meta = load_pro(solo, usual_roles(solo))
    if len(pro) >= 50:
        pcut, vcut = int(len(pro) * 0.85), int(len(pro) * 0.7)
        # The held-out check must not know a player's position from the games it is tested on.
        shipped, pro = pro, load_pro(solo, usual_roles(solo, before=pro[pcut]["created"]))[0]
        # Pick the solo queue share on a validation slice, so the held-out test below stays untouched.
        lam = fit_prior_scale(solo, pro[:vcut], pro[vcut:pcut])
        early = Model(count(pro[:pcut]), prior=solo)
        early.prior_scale = lam
        # Comfort counts and Elo need history: fit only on games after the first half year of data.
        settled = lambda ms: [m for m in ms if m["created"] >= pro[0]["created"][:4] + "-07-01"]
        w_early = fit_terms(early, settled(pro[:pcut]))
        # Second pass: champion counts net of team strength, then refit the weights on them.
        early = Model(count(pro[:pcut], w_early[1]), prior=solo)
        early.prior_scale = lam
        w_early = fit_terms(early, settled(pro[:pcut]))
        tested, pro = pro, shipped
        final = Model(count(pro), prior=solo)
        final.prior_scale = lam
        w_final = fit_terms(final, settled(pro))
        counts = count(pro, w_final[1])
        final = Model(counts, prior=solo)
        final.prior_scale = lam
        w_final = fit_terms(final, settled(pro))
        saved["pro"] = {
            "counts": counts, "lane_record": count(pro)["lane"], "stats": stats, "games": pro_games, "unknown_names": sorted(unknown),
            "teams": teams, "players": players, "meta": meta, "comfort_w": w_final[0], "elo_w": w_final[1], "prior_scale": lam,
            "comfort_rate": comfort_rate(pro), "roles": pro_roles(players),
            "heldout": heldout(early, w_early[1], tested[:pcut], tested[pcut:]),
            # Same held-out pro games, scored by solo queue alone, by solo + earlier pro games, and with the
            # Fearless comfort term and team strength (player Elo) fitted on earlier games only.
            "evaluation": {"solo_only": score(solo, tested[pcut:]),
                           "with_pro": score(early, tested[pcut:]),
                           "with_strength": score(early, tested[pcut:], *w_early)}}
    write_atomic(MODEL, json.dumps(saved, ensure_ascii=False))
    return saved


def heldout(early, w_elo, train, test):
    """The model behind the held-out test and its prediction for every test game, for riot.proof."""
    roles = collections.defaultdict(collections.Counter)
    for m in train:
        for team in (100, 200):
            for p, c in m[team].items():
                roles[c][p] += 1
    side = logit(early.blue_win({}, {}))
    return {"counts": early.c, "elo_w": w_elo, "prior_scale": early.prior_scale, "roles": {c: dict(r) for c, r in roles.items()},
            "trained_on": len(train), "trained_until": train[-1]["created"][:10],
            "games": [{"id": m["id"], "date": m["created"][:10], "event": m["event"], "number": m["number"],
                       "blue": m["teams"]["blue"], "red": m["teams"]["red"], "blue_won": m["winner"] == 100, "elo": m["elo"],
                       "before": sigmoid(side + w_elo * m["elo"]),   # sides and team strength only
                       "blue_win": sigmoid(logit(early.blue_win(m[100], m[200])) + w_elo * m["elo"]),
                       "lanes": {s: {c: p for p, c in m[n].items()} for s, n in (("blue", 100), ("red", 200))}}
                      for m in test]}


def write_atomic(path, text):
    """The running server may read the file at any moment: write a copy, then swap it in."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(50):   # Windows refuses the swap while a reader (or OneDrive) has the file open
        try:
            return tmp.replace(path)
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(0.1)


def cmd_build(args):
    try:
        saved = build(args.patch)
    except ValueError as e:
        raise SystemExit(str(e))
    print(f"{saved['counts']['matches']} solo matches, patches {saved['patches']} -> {MODEL}")
    print(json.dumps(saved["evaluation"], indent=1))
    if saved.get("pro"):
        ev = saved["pro"]["evaluation"]
        print(f"pro: {saved['pro']['counts']['matches']} games; unknown names: {saved['pro']['unknown_names']}")
        print(f"  solo queue carried into pro: {saved['pro']['prior_scale']:.0%}")
        print(f"  comfort weight {saved['pro']['comfort_w']:.3f} log-odds per comfort pick, "
              f"team strength weight {saved['pro']['elo_w']:.3f}, {len(saved['pro']['teams'])} teams")
        for name in ("solo_only", "with_pro", "with_strength"):
            print(f"  held-out pro games, {name}: accuracy {ev[name]['accuracy']:.1%}, "
                  f"log loss {ev[name]['log_loss']:.4f} (side only {ev[name]['side_only_log_loss']:.4f}), "
                  f"{ev[name]['test_games']} games")


def cmd_champ(args):
    model, saved = load_model()
    resolve, ko, _ = champion_index()
    champ = resolve(args.name)
    games = {p: model.c["base"].get(f"{champ}|{p}", (0, 0)) for p in POSITIONS}
    pos = args.pos or max(games, key=lambda p: games[p][0])
    g, w = games[pos]
    n = model.c["matches"]
    print(f"{ko(champ)} ({POS_KO[pos]}): {g} games, win rate {w / g:.1%}, pick rate {g / n:.1%}, "
          f"ban rate {saved['bans'].get(champ, 0) / n:.1%}" if g else f"{ko(champ)} ({POS_KO[pos]}): no games")
    rows = model.matchups(champ, pos)
    print(f"\n카운터 (상대하기 어려운 챔피언, {MIN_SHOW}판 이상):")
    for opp, og, wr, _ in [r for r in rows if r[3] < 0][:args.top]:
        print(f"  {ko(opp):<8} {wr:6.1%}  ({og}판)")
    print("\n상대하기 쉬운 챔피언:")
    for opp, og, wr, _ in [r for r in rows[::-1] if r[3] > 0][:args.top]:
        print(f"  {ko(opp):<8} {wr:6.1%}  ({og}판)")


def cmd_draft(args):
    model, _ = load_model()
    resolve, ko, _ = champion_index()
    names = lambda s: [resolve(x.strip()) for x in s.split(",") if x.strip()]
    state, advice = model.advise(args.first, names(args.actions), names(args.locked), top=args.top)
    print(f"블루 예상 승률: {model.draft_win(state['blue_picks'], state['red_picks']):.1%}")
    if advice is None:
        return print("밴픽이 끝났어요.")
    nxt = state["next"]
    print(f"{nxt['index'] + 1}/20 · {'블루' if nxt['side'] == 'blue' else '레드'} "
          f"{'밴' if nxt['action'] == 'ban' else '픽'}")
    for r in advice["rows"]:
        if advice["action"] == "ban":
            print(f"  {ko(r['key']):<8} 상대가 픽하면 상대 승률 {r['opp_win']:6.1%}  ({r['games']}판)")
        else:
            after = f" · 상대 최선 대응({ko(r['reply'])}) 후 {r['after_reply']:6.1%}" if r["reply"] else ""
            print(f"  {ko(r['key']):<8} 픽하면 {r['win']:6.1%}{after}  ({r['games']}판)")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--patch", nargs="*")
    c = sub.add_parser("champ")
    c.add_argument("name")
    c.add_argument("--pos", choices=POSITIONS)
    c.add_argument("--top", type=int, default=8)
    sub.add_parser("snapshot", help="write riot/solo_snapshot.json.gz from cache/model.json and cache/plan.json")
    d = sub.add_parser("draft")
    d.add_argument("--first", choices=("blue", "red"), default="blue", help="first selection: who drafts first")
    d.add_argument("--actions", default="", help="champions in draft order so far, comma-separated")
    d.add_argument("--locked", default="", help="Fearless: champions used earlier in the series")
    d.add_argument("--top", type=int, default=8)
    args = ap.parse_args()
    {"build": cmd_build, "champ": cmd_champ, "draft": cmd_draft, "snapshot": cmd_snapshot}[args.cmd](args)


if __name__ == "__main__":
    main()
