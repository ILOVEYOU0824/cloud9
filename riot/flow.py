"""Game-flow preview: how a game between two teams is likely to unfold on Summoner's Rift, from GRID pro games.

Per team (its last SCOUT_DAYS of games) and for the league as a whole: when the first kill, void grubs, dragons,
Rift Herald, Atakhan, Baron, towers and inhibitors come, how often the team takes each first, where it gets its early
kills, when its teamfights happen and how often it wins them, which towers it takes, how long its wins and losses run.
`preview` turns two teams (and a draft's win chance) into a script the dashboard plays on the map: 10 champions'
positions over time plus the expected events, each with the chance that blue gets it.

Input: cache/flow_games.json from `python -m fearless.macro` (licensed data, git-ignored).
Coordinates are game units (0..14800); blue's base is bottom-left. The map is mirror-symmetric across the line from
top-left to bottom-right, so a red team's events are mirrored to read as if it played on blue ("own side").
"""
import collections
import datetime
import json
import math
import statistics

from riot.model import ROOT, SCOUT_DAYS

GAMES = ROOT / "cache" / "flow_games.json"
W = 14800
FIGHT_GAP = 15     # seconds between kills that still belong to one fight
FIGHT_KILLS = 3    # kills (both teams) in one fight: 3+ within 15 s gives the first fight at ~15:00, about 4 a game
EARLY = 14 * 60    # laning phase: turret plates fall at 14:00
PRIOR = 6          # games of league average blended into a team's timings and shares (few games: mostly league)
SIDE_K = 24        # games of "no edge" in a team's first-take and teamfight edge (held-out: best of k 6-96)
SEASON_MIN = 100   # games of the newest season needed to take timings and which objectives exist from it alone
OBJECTIVES = ("grub", "dragon", "herald", "atakhan", "baron", "elder")
TP_CD = 300        # Teleport's cooldown in seconds, roughly (Unleashed Teleport after 14:00 is a little shorter)
TP_PRIOR = 10      # games of the lane's Teleport rate blended into a champion's own (few games: mostly the lane's)
JOIN_FAR = 5500    # a champion farther than this from a fight walks too long: Teleport / a map-wide ultimate instead
# Ultimates that carry a champion across the map to a fight, with rough mid-game cooldowns (seconds).
ULT_CD = {"Shen": 150, "TwistedFate": 150, "Galio": 160, "Pantheon": 150, "Nocturne": 140, "Ryze": 180, "Taliyah": 160}
ULT_FROM = 6 * 60 + 30   # level 6
POS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")

# Structures (Riot's map coordinates). Turret tier 1 = outer, 2 = inner, 3 = inhibitor turret.
TOWERS = {
    "blue-turret-top-1": (981, 10441), "blue-turret-top-2": (1512, 6699), "blue-turret-top-3": (1169, 4287),
    "blue-turret-mid-1": (5846, 6396), "blue-turret-mid-2": (5048, 4812), "blue-turret-mid-3": (3651, 3696),
    "blue-turret-bot-1": (10504, 1029), "blue-turret-bot-2": (6919, 1483), "blue-turret-bot-3": (4281, 1253),
    "blue-turret-base-1": (1748, 2270), "blue-turret-base-2": (2177, 1807),
    "blue-inhibitor-top": (1171, 3571), "blue-inhibitor-mid": (3203, 3208), "blue-inhibitor-bot": (3452, 1236),
    "red-turret-top-1": (4318, 13875), "red-turret-top-2": (7943, 13411), "red-turret-top-3": (10481, 13650),
    "red-turret-mid-1": (8955, 8510), "red-turret-mid-2": (9767, 10113), "red-turret-mid-3": (11134, 11207),
    "red-turret-bot-1": (13866, 4505), "red-turret-bot-2": (13327, 8226), "red-turret-bot-3": (13624, 10572),
    "red-turret-base-1": (12611, 13084), "red-turret-base-2": (13052, 12612),
    "red-inhibitor-top": (11261, 13676), "red-inhibitor-mid": (11598, 11667), "red-inhibitor-bot": (13604, 11316),
}
NEXUS = {"blue": (1551, 1659), "red": (13142, 12965)}
# Where each role stands, for blue ("own side"); red's spots are the mirror image.
BASE = (900, 900)
LANE = {"TOP": (1500, 12300), "MIDDLE": (6600, 6800), "BOTTOM": (12300, 1500), "UTILITY": (12000, 1950)}
CAMP = {"top": [(2100, 8400), (3850, 7900), (3800, 6500)], "bot": [(7000, 5400), (7750, 4050), (8400, 2700)]}
SCUTTLE = {"top": (4900, 9700), "bot": (9900, 4900)}
# After the laning phase pros group: bot duo to mid, top on a side lane, everyone around the next objective.
MIDGAME = {"TOP": (2600, 11000), "JUNGLE": (5600, 6600), "MIDDLE": (6300, 6600), "BOTTOM": (6000, 5900),
           "UTILITY": (6500, 6100)}


def mirror(p):
    return (W - p[1], W - p[0])


def own(side, p):
    """A blue-side spot as the given side sees it."""
    return p if side == "blue" else mirror(p)


def region(x, y):
    """Map area of a blue-normalised point: lanes, river, own/enemy jungle, bases."""
    if x + y < 5200:
        return "own_base"
    if x + y > 24400:
        return "enemy_base"
    if x < 2600 or y > 12200:
        return "top"
    if y < 2600 or x > 12200:
        return "bot"
    if abs(x - y) < 1400:
        return "mid"
    if abs(x + y - W) < 1500:
        return "river"
    return "own_jungle" if x + y < W else "enemy_jungle"


def fights(kills):
    """[(t, side)] kills in time order -> [{"t", "end", "kills": {"b", "r"}, "x", "y"}] teamfights."""
    out, cur = [], []
    for k in kills + [None]:
        if k and (not cur or k[0] - cur[-1][0] <= FIGHT_GAP):
            cur.append(k)
            continue
        if len(cur) >= FIGHT_KILLS:
            n = collections.Counter(c[1] for c in cur)
            out.append({"t": cur[0][0], "end": cur[-1][0], "kills": {"b": n["b"], "r": n["r"]},
                        "x": statistics.median(c[2] for c in cur if c[2] is not None),
                        "y": statistics.median(c[3] for c in cur if c[3] is not None)})
        cur = [k] if k else []
    return out


def kind_of(k):
    return "dragon" if k.startswith("dragon:") else k


def team_games(games, name, days=SCOUT_DAYS):
    """A team's games of its last `days` (each as (game, its side letter)), newest first."""
    mine = [(g, s[0]) for g in games for s, n in g["teams"].items() if n == name]
    if not mine:
        return []
    mine.sort(key=lambda gs: gs[0]["started"], reverse=True)
    last = datetime.datetime.fromisoformat(mine[0][0]["started"][:10])
    return [(g, s) for g, s in mine if (last - datetime.datetime.fromisoformat(g["started"][:10])).days <= days]


def summarise(rows):
    """rows: [(game, side letter)] -> a team's (or, with both sides of every game, the league's) game flow."""
    n = len(rows)
    first_t = collections.defaultdict(list)     # kind -> time of the game's first one
    first_us = collections.Counter()            # kind -> games where this team got the first one
    blue_n, blue_us = collections.Counter(), collections.Counter()   # the same, only games on the blue side
    took = collections.Counter()                # kind -> how many this team took in all
    nth = collections.defaultdict(list)         # (kind, i) -> time of the game's i-th one (dragons, fights)
    early_kills, kill_points = collections.Counter(), []
    fb_region = collections.Counter()
    fight_t, fight_won, fight_n, fight_region, obj_fights = [], 0, 0, collections.Counter(), 0
    struct = collections.defaultdict(lambda: {"won": [], "lost": []})   # enemy structure -> times taken, by result
    length = {"won": [], "lost": []}
    jungle = collections.Counter()
    for g, s in rows:
        won = g["winner"][0] == s
        length["won" if won else "lost"].append(g["end"])
        ev = g["events"]
        flip = (lambda x, y: (x, y)) if s == "b" else (lambda x, y: mirror((x, y)))
        seen, count = set(), collections.Counter()
        for t, k, side, x, y in ev:
            kk = kind_of(k)
            count[kk] += 1
            if kk in OBJECTIVES or kk in ("kill", "scuttle"):
                nth[(kk, count[kk])].append(t)
            if kk not in seen and (kk in OBJECTIVES or kk in ("kill", "scuttle")):
                seen.add(kk)
                first_t[kk].append(t)
                blue_n[kk] += s == "b"
                if side == s:
                    first_us[kk] += 1
                    blue_us[kk] += s == "b"
                    if kk == "kill" and x is not None:
                        fb_region[region(*flip(x, y))] += 1
            if side == s and kk in OBJECTIVES:
                took[kk] += 1
            if kk == "scuttle" and side == s and count[kk] <= 2 and x is not None:
                jungle[region_side(*flip(x, y))] += 1
            if kk == "kill" and side == s and x is not None:
                p = flip(x, y)
                if t < EARLY:
                    early_kills[region(*p)] += 1
                if len(kill_points) < 600:
                    kill_points.append([round(p[0]), round(p[1]), t])
            if ("turret" in k or "inhibitor" in k) and k.split("-")[0][0] != s and side == s:
                struct[k.split("-", 1)[1]]["won" if won else "lost"].append(t)
        objs = [(t, kind_of(k)) for t, k, _, _, _ in ev if kind_of(k) in OBJECTIVES]
        for i, f in enumerate(fights([(t, side, x, y) for t, k, side, x, y in ev if k == "kill"]), 1):
            nth[("fight", i)].append(f["t"])
            fight_n += 1
            fight_t.append(f["t"])
            mine, theirs = f["kills"][s], f["kills"]["r" if s == "b" else "b"]
            fight_won += mine > theirs
            fight_region[region(*flip(f["x"], f["y"]))] += 1
            obj_fights += any(abs(t - f["t"]) <= 60 for t, _ in objs)
    med = lambda v: round(statistics.median(v)) if v else None
    return {
        "games": n, "wins": len(length["won"]),
        "first": {k: {"t": med(v), "us": first_us[k], "n": len(v), "blue_us": blue_us[k], "blue_n": blue_n[k]}
                  for k, v in first_t.items()},
        "per_game": {k: round(took[k] / n, 2) for k in OBJECTIVES} if n else {},
        "nth": {f"{k}:{i}": med(v) for (k, i), v in nth.items() if len(v) >= max(3, n // 10)},
        "nth_share": {f"{k}:{i}": round(len(v) / n, 3) for (k, i), v in nth.items()} if n else {},
        "early_kills": dict(early_kills), "first_kill_region": dict(fb_region), "kills": kill_points,
        "fights": {"per_game": round(fight_n / n, 2) if n else 0, "first_t": med(nth[("fight", 1)]),
                   "won": fight_won, "n": fight_n, "regions": dict(fight_region), "near_objective": obj_fights},
        "structures": {k: {r: (len(v[r]), med(v[r])) for r in ("won", "lost")} for k, v in struct.items()},
        "length": {r: med(v) for r, v in length.items()},
        "scuttle_side": dict(jungle),
    }


def region_side(x, y):
    return "top" if y > x else "bot"


def league(games):
    return summarise([(g, s[0]) for g in games for s in g["teams"]])


def blend(team, base, get, k=PRIOR):
    """A team's number pulled toward the league's by k games of league average."""
    tv, bv, n = get(team) if team else None, get(base), (team or {}).get("games", 0)
    if tv is None:
        return bv
    if bv is None:
        return tv
    return (n * tv + k * bv) / (n + k)


def share(fl, base, kind, k=PRIOR * 2):
    """Shrunk share of games in which the team took the first `kind`."""
    f = (fl or {}).get("first", {}).get(kind) or {"us": 0, "n": 0}
    b = base["first"].get(kind) or {"us": 1, "n": 2}
    prior = b["us"] / max(1, b["n"])
    return (f["us"] + k * prior) / (f["n"] + k)


def logit(p):
    return math.log(p / (1 - p))


def side_chance(fb, fr, base, kind, k=PRIOR * 2):
    """Chance that blue takes the first `kind`. The map side matters a lot (blue is nearer the grubs and Herald, red
    nearer the dragon), so start from the league's blue share and add each team's edge over what its sides would
    give an average team, in log-odds, shrunk toward no edge by k games."""
    b = base["first"].get(kind) or {}
    pb = (b.get("blue_us", 0) + 1) / (b.get("blue_n", 0) + 2)

    def edge(fl):
        f = (fl or {}).get("first", {}).get(kind)
        if not f or not f["n"]:
            return 0.0
        exp = f["blue_n"] * pb + (f["n"] - f["blue_n"]) * (1 - pb)   # what an average team gets from these sides
        m = exp / f["n"]
        return logit((f["us"] + k * m) / (f["n"] + k)) - logit((exp + k * m) / (f["n"] + k))

    return 1 / (1 + math.exp(-(logit(pb) + edge(fb) - edge(fr))))


def log5(a, b):
    """Chance that A beats B when A wins a share a and B a share b of the same contest against average teams."""
    if a in (0, 1) or b in (0, 1):
        return a
    return a * (1 - b) / (a * (1 - b) + b * (1 - a))


def lean(p_obj, blue_win, weight=0.35):
    """Objective chance nudged by who is favoured overall (draft and players): stronger teams take more of them."""
    z = math.log(p_obj / (1 - p_obj)) + weight * math.log(blue_win / (1 - blue_win))
    return 1 / (1 + math.exp(-z))


def pit(games, kind):
    """Median spot of a monster's kills (Atakhan: on the side of the river it spawns most)."""
    pts = [(x, y) for g in games for t, k, s, x, y in g["events"] if kind_of(k) == kind and x is not None]
    if not pts:
        return None
    if kind in ("atakhan", "scuttle"):
        top = [p for p in pts if p[1] > p[0]]
        pts = top if len(top) * 2 >= len(pts) else [p for p in pts if p[1] <= p[0]]
    return (round(statistics.median(p[0] for p in pts)), round(statistics.median(p[1] for p in pts)))


def ult_rates(games, gap=40):
    """{champion: casts per game} of the map-wide joining ultimates in pro games (several feed events within `gap`
    seconds are one cast), over the games in which the champion used it at all."""
    casts, played = collections.Counter(), collections.Counter()
    for g in games:
        last = {}
        seen = set()
        for t, k, side, _, _ in g["events"]:
            if k.startswith("ult:"):
                who = (k[4:], side)
                seen.add(k[4:])
                if t - last.get(who, -10 ** 6) >= gap:
                    casts[k[4:]] += 1
                last[who] = t
        played.update(seen)
    return {c: round(casts[c] / played[c], 2) for c in played}


def tp_rate(spells, key, pos):
    """(share taking Teleport, casts per game when taken) of a champion in a lane, pulled toward the whole lane's."""
    rows = [v for k, v in (spells or {}).items() if k.endswith("|" + pos)]
    lane = [sum(v[i] for v in rows) for i in range(4)]
    if not lane[0]:
        return None
    own = (spells.get(f"{key}|{pos}") if key else None) or [0, 0, 0, 0]
    share = (own[1] + TP_PRIOR * lane[1] / lane[0]) / (own[0] + TP_PRIOR)
    casts = (own[2] + lane[2]) / max(1, own[1] + lane[1]) if not own[1] else own[2] / own[1]
    return share, casts


class Flow:
    """flow_games.json with the league summary and per-team summaries cached."""

    def __init__(self, games):
        self.games = games
        self.base = league(games)
        # Objectives change between seasons (Atakhan is gone in 2026): which ones appear and their times come from
        # the newest season; who takes them first (side, team edges) from every game.
        year = max((g["started"][:4] for g in games), default="")
        season = [g for g in games if g["started"][:4] == year]
        self.now = league(season) if len(season) >= SEASON_MIN else self.base
        self.pits = {k: pit(games, k) for k in OBJECTIVES}
        self.ults = ult_rates(games)
        self._teams = {}

    def team(self, name):
        if name not in self._teams:
            rows = team_games(self.games, name) if name else []
            self._teams[name] = summarise(rows) if rows else None
        return self._teams[name]


def load(path=GAMES):
    return Flow(json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None


def mmss(t):
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def style_lines(fl, base, ko=True):
    """A team's habits in plain words, compared with the league."""
    if not fl:
        return [("대회 기록이 없어 리그 평균으로 그렸어요." if ko else "No pro games: drawn from the league average.")]
    out = []
    t = lambda k: (fl["first"].get(k) or {}).get("t")
    sh = lambda k: (fl["first"].get(k) or {}).get("us", 0) / max(1, (fl["first"].get(k) or {}).get("n", 0))

    def usual(k):
        """What an average team gets on the same sides (blue takes most grubs and Heralds, red most first dragons)."""
        f, b = fl["first"].get(k) or {}, base["first"].get(k) or {}
        if not f.get("n") or not b.get("blue_n"):
            return None
        pb = b["blue_us"] / b["blue_n"]
        return (f["blue_n"] * pb + (f["n"] - f["blue_n"]) * (1 - pb)) / f["n"]
    ek = fl["early_kills"]
    total = sum(ek.values())
    if total:
        lane, n = max(((r, ek.get(r, 0)) for r in ("top", "mid", "bot", "river", "own_jungle", "enemy_jungle")),
                      key=lambda rn: rn[1])
        names = {"top": "탑", "mid": "미드", "bot": "봇", "river": "강가", "own_jungle": "자기 정글",
                 "enemy_jungle": "상대 정글"} if ko else {"top": "top", "mid": "mid", "bot": "bot", "river": "the river",
                                                         "own_jungle": "their own jungle", "enemy_jungle": "the enemy jungle"}
        out.append(f"14분 전 킬의 {n / total:.0%}가 {names[lane]}에서 나와요" if ko else
                   f"{n / total:.0%} of their kills before 14:00 come in {names[lane]}")
    for k, kname, en in (("grub", "공허 유충", "void grubs"), ("dragon", "첫 용", "the first dragon"),
                         ("herald", "전령", "the Herald"), ("baron", "첫 바론", "the first Baron")):
        if t(k) is not None:
            u = usual(k)
            out.append(f"{kname}: 평균 {mmss(t(k))}, 먼저 가져간 경기 {sh(k):.0%}" + (f" (같은 진영 보통 {u:.0%})" if u is not None else "")
                       if ko else f"{en}: around {mmss(t(k))}, theirs first in {sh(k):.0%} of games"
                       + (f" (usual for their sides {u:.0%})" if u is not None else ""))
    f = fl["fights"]
    if f["n"]:
        out.append(f"첫 한타 평균 {mmss(f['first_t'])} · 한타 승률 {f['won'] / f['n']:.0%} · 오브젝트 근처 한타 {f['near_objective'] / f['n']:.0%}"
                   if ko else f"first teamfight around {mmss(f['first_t'])} · win {f['won'] / f['n']:.0%} of teamfights · "
                              f"{f['near_objective'] / f['n']:.0%} of fights at an objective")
    if fl["length"]["won"]:
        out.append(f"이긴 경기 평균 {mmss(fl['length']['won'])}" + (f", 진 경기 {mmss(fl['length']['lost'])}" if fl['length']['lost'] else "")
                   if ko else f"wins last {mmss(fl['length']['won'])}" + (f", losses {mmss(fl['length']['lost'])}" if fl['length']['lost'] else ""))
    return out


def preview(flow, names, blue_win, units, identity=None, jungle_start=None, ko=True, spells=None):
    """Script of a likely game. names: {side: team name}; units: {side: {position: {"key", "player", "name"}}};
    identity: {side: comp archetype or None}; jungle_start: {side: "top"/"bot" or None} (where the jungler starts);
    spells: riot.spells.load() (who takes Teleport), for Teleport joins.
    Returns {"length", "winner", "blue_win", "units", "frames", "events", "towers", "styles", "teams"}."""
    base, now = flow.base, flow.now
    fl = {side: flow.team(names.get(side)) for side in ("blue", "red")}
    sides = ("blue", "red")
    other = {"blue": "red", "red": "blue"}
    winner = "blue" if blue_win >= 0.5 else "red"
    loser = other[winner]
    # Game length: the winner's usual wins and the loser's usual losses (pauses excluded).
    length = round(statistics.mean(v for v in (blend(fl[winner], now, lambda f: f["length"]["won"]),
                                                 blend(fl[loser], now, lambda f: f["length"]["lost"])) if v))

    def when(kind, i=1):
        key = f"{kind}:{i}"
        vals = [blend(fl[s], now, lambda f: f["nth"].get(key)) for s in sides]
        vals = [v for v in vals if v is not None]
        return round(statistics.mean(vals)) if vals else None

    def chance(kind):
        """Chance that blue takes the first `kind`: the side's league share and each team's edge, then who is favoured."""
        return lean(side_chance(fl["blue"], fl["red"], base, kind, SIDE_K), blue_win)

    events = []

    def add(t, kind, p, x, y, text, **extra):
        if t is not None and t < length - 20:
            events.append({"t": round(t), "kind": kind, "p": round(p, 3), "side": "blue" if p >= 0.5 else "red",
                           "x": round(x), "y": round(y), "text": text, **extra})

    label = (lambda ko_s, en_s: ko_s) if ko else (lambda ko_s, en_s: en_s)
    # First kill where the likely taker usually gets its early kills.
    p_fb = chance("kill")
    taker = "blue" if p_fb >= 0.5 else "red"
    reg = (fl[taker] or now)["first_kill_region"] or now["first_kill_region"]
    lane = max(("top", "mid", "bot"), key=lambda r: reg.get(r, 0))
    lane_pos = {"top": "TOP", "mid": "MIDDLE", "bot": "BOTTOM"}[lane]
    spot = own(other[taker], LANE[lane_pos])
    add(when("kill"), "kill", p_fb, *spot, label("첫 킬", "First blood"), lane=lane_pos)
    scuttle = when("scuttle")
    for kind, ko_name, en_name in (("grub", "공허 유충", "Void grubs"), ("herald", "협곡의 전령", "Rift Herald"),
                                   ("atakhan", "아타칸", "Atakhan"), ("baron", "내셔 남작", "Baron Nashor")):
        if now["nth_share"].get(f"{kind}:1", 0) >= 0.5 and flow.pits.get(kind):
            add(when(kind), kind, chance(kind), *flow.pits[kind], label(ko_name, en_name))
    p_drag = chance("dragon")
    for i in range(1, 5):
        if now["nth_share"].get(f"dragon:{i}", 0) >= 0.5 and flow.pits.get("dragon"):
            # Later dragons go a little more to whoever is ahead.
            p = lean(p_drag, blue_win, 0.2 * (i - 1)) if i > 1 else p_drag
            add(when("dragon", i), "dragon", p, *flow.pits["dragon"], label("첫 용" if i == 1 else f"{i}번째 용", "First dragon" if i == 1 else f"Dragon {i}"))
    if length > (now["first"].get("elder") or {}).get("t", 10 ** 6) and flow.pits.get("elder"):
        add(now["first"]["elder"]["t"], "elder", chance("elder"), *flow.pits["elder"], label("장로 드래곤", "Elder dragon"))
    # Teamfights: the usual i-th fight times; place each at the objective it is closest to.
    fight_rate = lambda f: f["fights"]["won"] / f["fights"]["n"] if f["fights"]["n"] else None
    f_blue, f_red = (blend(fl[s], base, fight_rate, SIDE_K) for s in sides)   # k 24: held-out ll 0.6804 (k 6) -> 0.6757
    p_fight = lean(log5(f_blue, f_red), blue_win, 1.0)
    objs = sorted((e for e in events if e["kind"] in OBJECTIVES), key=lambda e: e["t"])
    for i in range(1, 8):
        tf = when("fight", i)
        if tf is None or now["nth_share"].get(f"fight:{i}", 0) < 0.4:
            break
        near = min(objs, key=lambda e: abs(e["t"] - tf), default=None)
        if near and abs(near["t"] - tf) <= 90:
            tf, x, y = near["t"] - 10, near["x"] + 350, near["y"] - 350   # the fight for the objective comes first
        else:
            x, y = 7400, 7400
        add(tf, "fight", p_fight, x, y, label("첫 한타" if i == 1 else f"{i}번째 한타", "First teamfight" if i == 1 else f"Teamfight {i}"))
    # Towers and inhibitors: what winners and losers of this kind of game usually take, at their usual times.
    scale = length / max(1, now["length"]["won"] or length)
    towers = []
    for tid, xy in TOWERS.items():
        owner = tid.split("-")[0]
        attacker = other[owner]
        role = "won" if attacker == winner else "lost"
        n_taken, t_med = now["structures"].get(tid.split("-", 1)[1], {}).get(role, (0, None))
        games_role = now["wins"] if role == "won" else now["games"] - now["wins"]
        down = t_med is not None and n_taken >= 0.5 * max(1, games_role) and t_med * scale < length - 15
        towers.append({"id": tid, "x": xy[0], "y": xy[1], "t": round(t_med * scale) if down else None})
        if down:   # "p" is who takes it; "often": share of such games in which it falls
            add(t_med * scale, "tower" if "turret" in tid else "inhib", 1.0 if attacker == "blue" else 0.0, *xy,
                label(tower_name(tid, True), tower_name(tid, False)), owner=owner,
                often=round(n_taken / max(1, games_role), 2))
    events.sort(key=lambda e: e["t"])
    add_end = {"t": length, "kind": "end", "p": round(blue_win, 3), "side": winner, "x": NEXUS[loser][0],
               "y": NEXUS[loser][1], "text": label("넥서스 파괴 · 경기 끝", "Nexus down · game over")}
    events.append(add_end)
    joins = []
    for s in sides:
        for p in POS:
            u = (units.get(s) or {}).get(p) or {}
            ways = []
            if u.get("key") in ULT_CD and u["key"] in flow.ults:
                ways.append({"kind": "ult", "cd": ULT_CD[u["key"]], "from": ULT_FROM, "chance": 1.0,
                             "left": max(1, round(flow.ults[u["key"]] * length / 1800))})
            tp = tp_rate(spells, u.get("key"), p)
            if tp and tp[0] >= 0.5:   # shown only for champions that usually take it
                ways.append({"kind": "tp", "cd": TP_CD, "from": 0, "chance": round(tp[0], 3),
                             "left": max(1, round(tp[1] * length / 1800))})
            joins.append({"name": u.get("name") or u.get("key") or "", "ways": ways})
    frames, joined = script(events, units, length, winner, identity or {}, jungle_start or {}, scuttle, joins, ko)
    events = sorted(events + joined, key=lambda e: e["t"])
    return {"length": length, "winner": winner, "blue_win": round(blue_win, 3), "frames": frames, "events": events,
            "towers": towers, "nexus": NEXUS, "pits": {k: v for k, v in flow.pits.items() if v},
            "units": [dict((units.get(s) or {}).get(p) or {}, side=s, pos=p) for s in sides for p in POS],
            "teams": {s: {"name": names.get(s) or "", "games": (fl[s] or {}).get("games", 0),
                          "styles": style_lines(fl[s], base, ko),
                          "kills": (fl[s] or {}).get("kills", [])[:300]} for s in sides}}


def tower_name(tid, ko):
    side, kind, *rest = tid.split("-")
    lane = {"top": ("탑", "top"), "mid": ("미드", "mid"), "bot": ("봇", "bot"), "base": ("넥서스", "Nexus")}
    if kind == "inhibitor":
        return f"{'블루' if side == 'blue' else '레드'} {lane[rest[0]][0]} 억제기" if ko else f"{side.title()} {lane[rest[0]][1]} inhibitor"
    tier = {"1": ("1차", "outer"), "2": ("2차", "inner"), "3": ("3차", "inhibitor")}.get(rest[1], ("", ""))
    if rest[0] == "base":
        return f"{'블루' if side == 'blue' else '레드'} 쌍둥이 포탑" if ko else f"{side.title()} Nexus turret"
    return (f"{'블루' if side == 'blue' else '레드'} {lane[rest[0]][0]} {tier[0]} 포탑" if ko
            else f"{side.title()} {lane[rest[0]][1]} {tier[1]} turret")


def rest_spot(side, pos, t, identity):
    """Where a role waits between events: its lane until 14:00, then grouped mid (a split comp's top stays out)."""
    if t < EARLY:
        if pos == "JUNGLE":
            return own(side, CAMP["top"][1] if (t // 120) % 2 else CAMP["bot"][1])
        return own(side, LANE[pos])
    if pos == "TOP" and identity == "split":
        return own(side, (12300, 1700))   # split-pushes the opposite side lane
    return own(side, MIDGAME[pos])


def spread(center, i, r=800):
    """Spots around a point so icons do not sit on top of each other: blue (0-4) on an inner ring, red (5-9) on a
    wider ring turned half a step, so both teams at one place interleave."""
    outer = i >= 5
    a = 2 * math.pi * (i % 5) / 5 + 0.6 + (math.pi / 5 if outer else 0)
    r = r * 1.6 if outer else r
    return (center[0] + r * math.cos(a), center[1] + r * math.sin(a))


def script(events, units, length, winner, identity, jungle_start, scuttle, joins=None, ko=True):
    """Keyframes [{"t", "p": [[x, y] * 10], "dead": [indexes]}] for blue TOP..UTILITY then red TOP..UTILITY, and the
    Teleport / ultimate joins it scripted (events of kind "tp" / "ult")."""
    order = [(s, p) for s in ("blue", "red") for p in POS]
    keys, joined = [], []
    dead_until = {}
    ready = collections.Counter()   # unit -> time its join (Teleport / ultimate) is back
    joins = joins or [{"name": "", "ways": []}] * 10

    def frame(t, place, dead=()):
        """Champions killed in a fight wait in their base (shown faded) until they respawn."""
        t = round(t)
        if keys and t <= keys[-1]["t"]:
            if t < keys[-1]["t"]:
                return
            keys.pop()
        dead = sorted(set(dead) | {i for i, u in dead_until.items() if u > t})
        keys.append({"t": t, "p": [[min(W - 300, max(300, round(c))) for c in (own(s, BASE) if i in dead else place(i, s, p))]
                                   for i, (s, p) in enumerate(order)], "dead": dead})

    rest = lambda t: (lambda i, s, p: rest_spot(s, p, t, identity.get(s)))
    frame(0, lambda i, s, p: own(s, spread(BASE, i % 5, 450)))
    # Junglers start on their usual side and clear to the other side by about 3:15, then the scuttle crab.
    start = {s: jungle_start.get(s) or "bot" for s in ("blue", "red")}
    def opening(t):
        def place(i, s, p):
            if p != "JUNGLE":
                return own(s, LANE[p]) if t >= 90 else own(s, spread(BASE, i % 5, 450))
            first, second = CAMP[start[s]], CAMP["top" if start[s] == "bot" else "bot"]
            path = first + second
            k = min(len(path) - 1, max(0, int((t - 90) / 20)))
            return own(s, path[k])
        return place
    for t in range(90, 211, 20):
        frame(t, opening(t))
    if scuttle:
        frame(scuttle, lambda i, s, p: own(s, SCUTTLE["top" if start[s] == "bot" else "bot"]) if p == "JUNGLE"
              else own(s, LANE[p]))
    for e in events:
        t, xy = e["t"], (e["x"], e["y"])
        frame(t - 35, rest(t - 35))
        if e["kind"] == "kill":
            lane = e.get("lane", "MIDDLE")
            def place(i, s, p, lane=lane, xy=xy):
                if p == lane or p == "JUNGLE" or (lane == "BOTTOM" and p == "UTILITY"):
                    return spread(xy, i, 650)
                return rest_spot(s, p, e["t"], identity.get(s))
            frame(t, place)
            frame(t + 20, rest(t + 20))
        elif e["kind"] in OBJECTIVES or e["kind"] == "fight":
            big = e["kind"] == "fight" or t >= EARLY
            def place(i, s, p, xy=xy, big=big):
                taker = s == e["side"]
                if big or p in ("JUNGLE", "MIDDLE", "UTILITY") or (p == "BOTTOM" and xy[1] < xy[0]) or (p == "TOP" and xy[1] > xy[0]):
                    c = xy if taker else (xy[0] + (700 if s == "red" else -700), xy[1] + (700 if s == "red" else -700))
                    return spread(c, i, 850)
                return rest_spot(s, p, e["t"], identity.get(s))
            rest_at = [rest_spot(s, p, t - 35, identity.get(s)) for s, p in order]
            gathered = [place(i, s, p) for i, (s, p) in enumerate(order)]
            # A champion far from it (a top laner when dragon is up, a split pusher) joins by Teleport or a map-wide
            # ultimate if one is ready: at most one per team per fight, channelled from 15 s to 11 s before.
            movers = {}
            for i, (s, p) in enumerate(order):
                if s in [order[k][0] for k in movers] or dead_until.get(i, 0) > t - 15:
                    continue
                far = math.dist(rest_at[i], xy) > JOIN_FAR
                stays = math.dist(gathered[i], xy) > 3000
                if not (far and (stays or math.dist(rest_at[i], gathered[i]) > 7000)):
                    continue
                way = next((w for w in joins[i]["ways"] if w["left"] > 0 and t - 15 >= max(w["from"], ready[(i, w["kind"])])), None)
                if way:
                    way["left"] -= 1
                    ready[(i, way["kind"])] = t + way["cd"]
                    taker = s == e["side"]
                    c = xy if taker else (xy[0] + (700 if s == "red" else -700), xy[1] + (700 if s == "red" else -700))
                    gathered[i] = spread(c, i, 850)
                    movers[i] = way
                    name = joins[i]["name"]
                    joined.append({"t": t - 15, "kind": way["kind"], "p": 1.0 if s == "blue" else 0.0, "side": s,
                                   "x": round(gathered[i][0]), "y": round(gathered[i][1]),
                                   "fx": round(rest_at[i][0]), "fy": round(rest_at[i][1]), "unit": i,
                                   "chance": way["chance"],
                                   "text": (f"{name} 텔레포트 합류" if way["kind"] == "tp" else f"{name} 궁극기로 합류") if ko
                                   else (f"{name} teleports in" if way["kind"] == "tp" else f"{name} joins with ultimate")})
            if movers:
                mix = lambda f, i, moved: gathered[i] if moved else (
                    rest_at[i][0] + (gathered[i][0] - rest_at[i][0]) * f, rest_at[i][1] + (gathered[i][1] - rest_at[i][1]) * f)
                frame(t - 15, lambda i, s, p: rest_at[i] if i in movers else mix(0.55, i, False))
                frame(t - 11, lambda i, s, p: mix(0.7, i, i in movers))
            frame(t, lambda i, s, p: gathered[i])
            if e["kind"] == "fight":
                lost = "red" if e["side"] == "blue" else "blue"
                # The losers of a close fight lose 3 champions, of a one-sided one 4 (ADC and mid last).
                down = [i for i, (s, p) in enumerate(order) if s == lost][:3 if abs(e["p"] - 0.5) < 0.15 else 4]
                for i in down:
                    dead_until[i] = t + 12 + 30
                frame(t + 12, lambda i, s, p, xy=xy: spread(xy, i, 850))
            else:
                frame(t + 15, rest(t + 15))
        elif e["kind"] in ("tower", "inhib"):
            att = "red" if e.get("owner") == "blue" else "blue"
            frame(t, lambda i, s, p, xy=xy, att=att: spread(xy, i, 800) if s == att else rest_spot(s, p, e["t"], identity.get(s)))
            frame(t + 15, rest(t + 15))
        elif e["kind"] == "end":
            lost = "red" if winner == "blue" else "blue"
            frame(t - 25, lambda i, s, p: spread(NEXUS[lost], i, 1100) if s == winner else spread(NEXUS[lost], i, 1900))
            frame(t, lambda i, s, p: spread(NEXUS[lost], i, 900), [i for i, (s, p) in enumerate(order) if s == lost])
    return keys, joined
