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
import itertools
import json
import math
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "cache" / "riot.sqlite"
MODEL = ROOT / "cache" / "model.json"
CHAMPS = ROOT / "cache" / "champions.json"

POSITIONS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")
POS_KO = {"TOP": "탑", "JUNGLE": "정글", "MIDDLE": "미드", "BOTTOM": "원딜", "UTILITY": "서포터"}
K_BASE, K_LANE, K_PAIR = 500, 300, 1000  # games of "no effect" each estimate is blended with; tuned on held-out games
# Pro games on top of solo queue: tuned on held-out pro games (pair counts there were noise, so pairs
# keep the solo queue value).
K_PRO = (300, 200, 10 ** 9)
COMFORT_MIN = 3     # pro games a player needs on a champion before it counts as a comfort pick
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


def count(matches):
    base, lane, pair = collections.defaultdict(lambda: [0, 0]), collections.defaultdict(lambda: [0, 0]), \
        collections.defaultdict(lambda: [0, 0])
    side = [0, 0]
    for m in matches:
        side[0] += 1
        side[1] += m["winner"] == 100
        for team, opp in ((100, 200), (200, 100)):
            won = int(m["winner"] == team)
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

    def strength(self, champ, pos):
        g, w = self.c["base"].get(f"{champ}|{pos}", (0, 0))
        start = sigmoid(self.prior.strength(champ, pos)) if self.prior else 0.5
        return logit(shrunk(g, w, self.k[0], start))

    def lane_edge(self, champ, opp, pos):
        """Log-odds champ gains against this specific opponent beyond the two champions' strengths."""
        expected = self.strength(champ, pos) - self.strength(opp, pos)
        start = expected + (self.prior.lane_edge(champ, opp, pos) if self.prior else 0)
        g, w = self.c["lane"].get(f"{champ}|{pos}|{opp}", (0, 0))
        return logit(shrunk(g, w, self.k[1], sigmoid(start))) - expected

    def synergy(self, c1, p1, c2, p2):
        if POSITIONS.index(p1) > POSITIONS.index(p2):
            c1, p1, c2, p2 = c2, p2, c1, p1
        expected = self.strength(c1, p1) + self.strength(c2, p2)
        start = expected + (self.prior.synergy(c1, p1, c2, p2) if self.prior else 0)
        g, w = self.c["pair"].get(f"{c1}|{p1}|{c2}|{p2}", (0, 0))
        return logit(shrunk(g, w, self.k[2], sigmoid(start))) - expected

    def team_score(self, team, opp):
        s = sum(self.strength(c, p) for p, c in team.items())
        s += sum(self.lane_edge(c, opp[p], p) / 2 for p, c in team.items() if p in opp)
        s += sum(self.synergy(team[p1], p1, team[p2], p2)
                 for p1, p2 in itertools.combinations([p for p in POSITIONS if p in team], 2))
        return s

    def side(self):
        g, w = self.c["side"]
        return logit(shrunk(g, w, self.k[0], sigmoid(self.prior.side()) if self.prior else 0.5))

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
        return {p: (k + 0.2) / (sum(n) + 1) for p, k in zip(POSITIONS, n)}

    def assignments(self, champs, fixed=None, top=3):
        """Most likely role assignments [(probability, {pos: champ})] for an unordered set of picks."""
        fixed = fixed or {}
        if len(champs) > len(POSITIONS):
            raise ValueError("a team can have at most five picks")
        key = (tuple(champs), tuple(sorted(fixed.items())))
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

    def draft_win(self, blue, red, roles=None, pools=None):
        """Blue win probability averaged over the likely role assignments of both teams.

        pools = {"blue": {pos: {champ: pro games}}, "red": ...}: each team's players. Under Fearless
        a team runs out of comfort picks as a series goes on, and that costs games.
        """
        roles, pools = roles or {}, pools or {}
        a = self.assignments(blue, roles.get("blue"))
        b = self.assignments(red, roles.get("red"))
        w = self.comfort_w
        return sum(wa * wb * sigmoid(logit(self.blue_win(ra, rb))
                                     + w * (comfort(ra, pools.get("blue")) - comfort(rb, pools.get("red"))))
                   for wa, ra in a for wb, rb in b)

    def advise(self, first, actions, locked=(), roles=None, top=10, replies=12, pools=None):
        """Recommendation for the next step of a tournament draft.

        Picks are ranked by the win probability left after the opponent's best reply pick,
        so a champion that is easy to counter-pick ranks below a safer one.
        Bans are ranked by how strong the champion would be in the opponent's hands now.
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
            p = self.draft_win(picks["blue"] + list(extra_blue), picks["red"] + list(extra_red), roles, pools)
            return p if who == "blue" else 1 - p

        def add(who, champ):
            return {"extra_blue": [champ]} if who == "blue" else {"extra_red": [champ]}

        def evidence(c):
            return {"games": self.ref.games(c), "pro_games": self.games(c) if self.prior else None}

        if act == "ban":
            rows = sorted(((p_for(opp, **add(opp, c)), c) for c in pool), reverse=True)[:top]
            return state, {"action": "ban", "rows": [{"key": c, "opp_win": p, **evidence(c)} for p, c in rows]}

        now = sorted(((p_for(side, **add(side, c)), c) for c in pool), reverse=True)
        opp_picks_left = sum(1 for s, a in ORDER[i + 1:] if (state_side(first, s), a) == (opp, "pick"))
        # The opponent's strongest replies right now: checked against every candidate below.
        reply_pool = [c for _, c in sorted(((p_for(opp, **add(opp, c)), c) for c in pool), reverse=True)[:replies]] \
            if opp_picks_left else []
        rows = []
        for p, c in now[:top * 2]:
            row = {"key": c, "win": p, **evidence(c), "after_reply": None, "reply": None}
            if opp_picks_left:
                worst = min((p_for(side, **add(side, c), **add(opp, r)), r) for r in reply_pool if r != c)
                row["after_reply"], row["reply"] = worst
            rows.append(row)
        rows.sort(key=lambda r: -(r["after_reply"] if r["after_reply"] is not None else r["win"]))
        return state, {"action": "pick", "rows": rows[:top]}

    def _pool(self):
        """Champions with enough evidence to recommend: solo queue games, or pro picks on top."""
        if not hasattr(self, "_pool_cache"):
            names = {k.split("|")[0] for k in self.ref.c["base"]} | {k.split("|")[0] for k in self.c["base"]}
            self._pool_cache = sorted(c for c in names if self.ref.games(c) >= MIN_PICK
                                      or (self.prior and self.games(c) >= MIN_PRO_PICK))
        return self._pool_cache


def comfort(assign, pool):
    """How many picks in {pos: champ} the player in that role has played COMFORT_MIN+ times in pro."""
    if not pool:
        return 0
    return sum(pool.get(p, {}).get(c, 0) >= COMFORT_MIN for p, c in assign.items())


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
    p = wins / games
    d = 1 + z * z / games
    centre = (p + z * z / (2 * games)) / d
    half = z * math.sqrt(p * (1 - p) / games + z * z / (4 * games * games)) / d
    return centre - half, centre + half


def evaluate(train, test):
    return score(Model(count(train)), test)


def score(m, test, w=0.0):
    """Accuracy, log loss and calibration of model m on held-out games (w: comfort weight)."""
    ll = acc = side_ll = 0.0
    blue_rate = m.blue_win({}, {})  # side-only baseline
    buckets = collections.defaultdict(lambda: [0, 0])
    for x in test:
        p = sigmoid(logit(m.blue_win(x[100], x[200])) + w * x.get("comfort", 0))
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

def load_pro(solo):
    """GRID pro games as matches with roles inferred from solo queue, plus pro pick/ban counts.

    Returns (matches sorted by time, {champion: [picks, wins, bans, first_phase]}, games, unknown names,
    teams). Each match carries "comfort": blue's comfort picks minus red's, counting each player's pro games
    on the champion before that game. teams = {name: {"league", "last", "roster": {pos: {"player", "champs"}}}}
    with the roster of the team's latest game and each player's pro games per champion so far.
    """
    if not PRO_DRAFTS.exists():
        return [], {}, 0, set(), {}
    data = json.loads(CHAMPS.read_text(encoding="utf-8"))["champions"]
    norm = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())
    by_name = {norm(n): c["key"] for c in data.values() for n in (c["key"], c["en"])}
    games = collections.defaultdict(list)
    for r in csv.DictReader(open(PRO_DRAFTS, encoding="utf-8")):
        games[r["game_id"]].append(r)
    stats = collections.defaultdict(lambda: [0, 0, 0, 0])
    played = collections.defaultdict(collections.Counter)   # player -> champion -> pro games so far
    lane = collections.defaultdict(collections.Counter)     # player -> inferred role -> games
    matches, unknown, teams = [], set(), {}
    for rows in sorted(games.values(), key=lambda g: g[0]["started_at"]):
        picks = {"blue": [], "red": []}
        player_of = {}
        winner = None
        for r in rows:
            key = by_name.get(norm(r["champion"]))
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
                s[2] += 1
            s[3] += int(r["seq"]) <= 12   # first ban and pick phase: what teams prioritise
        if len(picks["blue"]) == 5 and len(picks["red"]) == 5 and winner:
            assign = {side: solo.assignments(picks[side])[0][1] for side in ("blue", "red")}
            pools = {side: {pos: played[player_of[c][0]] for pos, c in assign[side].items()} for side in assign}
            matches.append({"created": rows[0]["started_at"], "winner": winner,
                            100: assign["blue"], 200: assign["red"],
                            "comfort": comfort(assign["blue"], pools["blue"]) - comfort(assign["red"], pools["red"])})
            for side in assign:
                for pos, c in assign[side].items():
                    lane[player_of[c][0]][pos] += 1
                c0 = next(iter(assign[side].values()))
                teams[player_of[c0][1]] = {"league": player_of[c0][2].split(" - ")[0], "last": rows[0]["started_at"],
                                           "roster": {player_of[c][0]: pos for pos, c in assign[side].items()}}
        for c, (player, _, _) in player_of.items():
            played[player][c] += 1
    for t in teams.values():
        # Each player's usual role; the latest game's guess only where two players would share one.
        usual = {pl: lane[pl].most_common(1)[0][0] for pl in t["roster"]}
        if len(set(usual.values())) < len(usual):
            usual = t["roster"]
        t["roster"] = {pos: {"player": pl, "champs": dict(played[pl])} for pl, pos in usual.items()}
    return matches, dict(stats), len(games), unknown, teams


def fit_comfort(model, games):
    """Log-odds per comfort pick of difference, on top of model's prediction (1-D logistic, Newton)."""
    offs = [logit(model.blue_win(m[100], m[200])) for m in games]
    w = 0.0
    for _ in range(25):
        g = h = 0.0
        for o, m in zip(offs, games):
            p = sigmoid(o + w * m["comfort"])
            g += (p - (m["winner"] == 100)) * m["comfort"]
            h += p * (1 - p) * m["comfort"] ** 2
        if not h:
            break
        w -= g / h
    return w


# ---------- CLI ----------

def load_model():
    if not MODEL.exists():
        raise SystemExit("Run `python -m riot.model build` first")
    saved = json.loads(MODEL.read_text(encoding="utf-8"))
    return Model(saved["counts"], saved["bans"]), saved


def draft_model(solo, saved):
    """The model for tournament drafts: pro games on top of solo queue when pro data exists."""
    if not saved.get("pro"):
        return solo
    m = Model(saved["pro"]["counts"], prior=solo)
    m.comfort_w = saved["pro"]["comfort_w"]
    return m


def build(patches=None):
    matches, bans = load_matches(patches)
    if len(matches) < 50:
        raise ValueError(f"Only {len(matches)} complete matches so far; collect more first")
    cut = int(len(matches) * 0.85)
    report = evaluate(matches[:cut], matches[cut:])
    _, _, by_id = champion_index()
    solo_counts = count(matches)
    saved = {"patches": patches or "all", "counts": solo_counts,
             "bans": {by_id.get(i, str(i)): n for i, n in bans.items()}, "evaluation": report}
    solo = Model(solo_counts)
    pro, stats, pro_games, unknown, teams = load_pro(solo)
    if len(pro) >= 50:
        pcut = int(len(pro) * 0.85)
        early = Model(count(pro[:pcut]), prior=solo)
        # Comfort counts need history: fit only on games after the first half year of data.
        settled = lambda ms: [m for m in ms if m["created"] >= pro[0]["created"][:4] + "-07-01"]
        w_early = fit_comfort(early, settled(pro[:pcut]))
        final = Model(count(pro), prior=solo)
        saved["pro"] = {
            "counts": count(pro), "stats": stats, "games": pro_games, "unknown_names": sorted(unknown),
            "teams": teams, "comfort_w": fit_comfort(final, settled(pro)),
            # Same held-out pro games, scored by solo queue alone, by solo + earlier pro games,
            # and with the Fearless comfort term fitted on earlier games only.
            "evaluation": {"solo_only": score(solo, pro[pcut:]),
                           "with_pro": score(early, pro[pcut:]),
                           "with_comfort": score(early, pro[pcut:], w_early)}}
    MODEL.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    return saved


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
        print(f"  comfort weight {saved['pro']['comfort_w']:.3f} log-odds per comfort pick, "
              f"{len(saved['pro']['teams'])} teams")
        for name in ("solo_only", "with_pro", "with_comfort"):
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
    d = sub.add_parser("draft")
    d.add_argument("--first", choices=("blue", "red"), default="blue", help="first selection: who drafts first")
    d.add_argument("--actions", default="", help="champions in draft order so far, comma-separated")
    d.add_argument("--locked", default="", help="Fearless: champions used earlier in the series")
    d.add_argument("--top", type=int, default=8)
    args = ap.parse_args()
    {"build": cmd_build, "champ": cmd_champ, "draft": cmd_draft}[args.cmd](args)


if __name__ == "__main__":
    main()
