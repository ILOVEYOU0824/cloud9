"""Local web dashboard for the draft model.

Usage: python -m riot.server   then open http://127.0.0.1:8765
"""
import collections
import csv
import functools
import statistics
import json
import re
import sys
import random
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from riot import builds, comp, ddragon, flow, i18n, plan, pro_solo, proof, skills, spells
from riot import model as M
from riot.i18n import t

WEB = M.ROOT / "web"
ROSTER = M.ROOT / "riot" / "roster.json"
LOGOS = M.ROOT / "cache" / "logos"
# GRID test-account names (e.g. "LECTest1") stand in for a real player: kept in the games, not offered as a name.
PLACEHOLDER = re.compile(r"[A-Za-z]*test\d+", re.I)
PLAYERS = M.ROOT / "cache" / "players.json"   # solo queue form, from `python -m riot.players`
PORT = 8765
MAX_BODY = 10_000
# Win-probability credit per point a pick adds to a comp goal the coach chose. Not used for the automatic goal:
# on held-out pro games comp features (no front line, damage type, identity strength) did not predict wins beyond
# the model (validation log loss 0.6421 → 0.6417-0.6426), and the auto bonus cut how often real pro picks were in
# our top 5 from 11.5% to 6.4% (2,530 picks; model fitted on all games, so only the comparison counts; 2026-12-20).
GOAL_BONUS = 0.015
POS_EN = {"TOP": "Top", "JUNGLE": "Jungle", "MIDDLE": "Mid", "BOTTOM": "Bot", "UTILITY": "Support"}


class State:
    lock = threading.Lock()
    mtime = None
    model = drafter = saved = champs = prof = stats = ko = en = skills = builds = None
    solo = {}
    flow_stamp, flow_data = None, None
    habit_stamp, habit_data = None, {}
    spell_stamp, spell_data = None, {}

    @classmethod
    def spells(cls):
        """Teleport takers per champion and lane (riot.spells), reloaded when a region's file changes."""
        with cls.lock:
            stamp = tuple(sorted((f.name, f.stat().st_mtime) for f in (M.ROOT / "cache").glob("spells_*.json")))
            if stamp != cls.spell_stamp:
                cls.spell_data, cls.spell_stamp = spells.load(), stamp
            return cls.spell_data

    @classmethod
    def habits(cls):
        """Pro players' solo queue builds and champion mastery (riot.pro_solo), reloaded when a region's file changes."""
        with cls.lock:
            stamp = tuple(sorted((f.name, f.stat().st_mtime) for f in (M.ROOT / "cache").glob("pro_solo_*.json")))
            if stamp != cls.habit_stamp:
                cls.habit_data, cls.habit_stamp = pro_solo.load(), stamp
            return cls.habit_data

    @classmethod
    def flow(cls):
        """cache/flow_games.json (fearless.macro), reloaded when rewritten; None before it exists."""
        with cls.lock:
            stamp = flow.GAMES.stat().st_mtime if flow.GAMES.exists() else None
            if stamp != cls.flow_stamp:
                cls.flow_data, cls.flow_stamp = flow.load(), stamp
            return cls.flow_data

    @classmethod
    def get(cls):
        """Reload model.json whenever `build` has rewritten it."""
        with cls.lock:
            mtime = M.MODEL.stat().st_mtime if M.MODEL.exists() else None
            stamp = (mtime, PLAYERS.stat().st_mtime if PLAYERS.exists() else None, ROSTER.stat().st_mtime,
                     plan.PLAN.stat().st_mtime if plan.PLAN.exists() else None,
                     builds.OUT.stat().st_mtime if builds.OUT.exists() else None)
            if stamp != cls.mtime:
                cls.stats = plan.load() if mtime else None
                cls.ko = M.champion_index()[1]
                en = {c["key"]: c["en"] for c in json.loads(M.CHAMPS.read_text(encoding="utf-8"))["champions"].values()}
                cls.en = lambda key: en.get(key, key)
                cls.skills = skills.load()
                cls.builds = (builds.read(), builds.item_names())
                cls.model, cls.saved = M.load_model() if mtime else (None, None)
                # Tournament drafts use pro games on top of solo queue; champion pages show solo queue.
                cls.drafter = M.draft_model(cls.model, cls.saved) if mtime else None
                cls.champs = json.loads(M.CHAMPS.read_text(encoding="utf-8"))
                cls.prof = comp.profiles()
                cls.solo = json.loads(PLAYERS.read_text(encoding="utf-8")) if PLAYERS.exists() else {}
                if cls.saved:
                    apply_rosters(cls.saved)
                cls.mtime = stamp
            return cls.model, cls.saved, cls.champs

    @classmethod
    def names(cls):
        """Champion key -> display name in the response language (the text builders call it `ko`)."""
        return t(cls.ko, cls.en)

    @classmethod
    def need_model(cls):
        model, saved, champs = cls.get()
        if model is None:
            raise FileNotFoundError
        return model, saved, champs


def apply_rosters(saved):
    """riot/roster.json lineups replace the last GRID lineup. A player's pool follows them across teams."""
    pro = saved.get("pro") or {}
    if not ROSTER.exists() or not pro.get("teams"):
        return
    record = pro.get("players", {})
    current = json.loads(ROSTER.read_text(encoding="utf-8"))["teams"]
    for t in current:
        # A renamed team keeps its GRID scouting under the new name (grid_team = its name in the GRID games).
        if t.get("grid_team") in pro["teams"] and t["team"] not in pro["teams"]:
            pro["teams"][t["team"]] = pro["teams"].pop(t["grid_team"])
            pro.setdefault("renamed", {})[t["grid_team"]] = t["team"]
        # A team new to the league has no GRID games: no scouting, only its players' records elsewhere.
        team = pro["teams"].setdefault(t["team"], {"last": "", "scout": None})
        roster = {p["pos"]: dict(roster_entry(record, p["pro_name"], p["name"]), note=p.get("note"), note_en=p.get("note_en"))
                  for p in t["players"]}
        team.update(roster=roster, season=t["season"], league=t["season"], **{k: t[k] for k in ("code", "color", "logo") if k in t})
    # A team with no current roster keeps its last GRID lineup, minus players a current roster has taken elsewhere:
    # their slot becomes an unknown player (newcomer Elo, no pool) the coach can fill with the substitute menu.
    moved = {p["pro_name"].lower(): t["team"] for t in current for p in t["players"]}
    for name, team in pro["teams"].items():
        if team.get("season"):
            continue
        for pos, r in list(team.get("roster", {}).items()):
            went = moved.get((r.get("pro_name") or r["player"]).lower())
            if went and went != name:
                team["roster"][pos] = {"player": "?", "pro_name": "", "champs": {},
                                       "note": f"{r['player']} → {went} (2027)", "note_en": f"{r['player']} → {went} (2027)"}


def roster_entry(record, pro_name, name=None):
    """One lineup slot: the player's pro champion counts across every team they played for."""
    champs = collections.Counter()
    for recs in record.get(pro_name, {}).get("teams", {}).values():
        champs.update({c: g for c, (g, _) in recs.items()})
    rec = record.get(pro_name, {})
    return {"player": name or pro_name, "pro_name": pro_name, "champs": dict(champs),
            **{k: dict(rec[k]) for k in ("recent", "pool", "pred_pick", "pred_ban", "faced") if k in rec}}


def with_subs(roster, subs, record):
    """The day's lineup: a substitute (any player in the pro record) replaces the roster player in that position."""
    if not isinstance(subs, dict) or any(p not in M.POSITIONS or not isinstance(n, str) or (n and n not in record)
                                         for p, n in subs.items()):
        raise ValueError("bad substitute")
    return {**roster, **{p: roster_entry(record, n) for p, n in subs.items() if n}}


def solo_of(player, key):
    """[games, wins] in this player's recent solo queue on a champion, if their accounts were looked up."""
    g = State.solo.get(player, {}).get("champs", {}).get(key)
    return g[:2] if g else None


def meta():
    model, saved, champs = State.get()
    base = model.c["base"] if model else {}
    out = []
    for c in champs["champions"].values():
        roles = {p: base[f"{c['key']}|{p}"] for p in M.POSITIONS if f"{c['key']}|{p}" in base}
        out.append({"key": c["key"], "ko": c["ko"], "en": c["en"], "roles": roles,
                    "pro_roles": (saved or {}).get("pro", {}).get("roles", {}).get(c["key"], {})})
    out.sort(key=lambda c: c["ko"])
    return {"version": champs["version"], "positions": M.POSITIONS, "pos_ko": t(M.POS_KO, POS_EN),   # display names
            "matches": model.c["matches"] if model else 0,
            "patches": saved["patches"] if saved else None,
            "evaluation": saved["evaluation"] if saved else None,
            "pro": {"games": saved["pro"]["games"], "evaluation": saved["pro"]["evaluation"]["with_strength"]}
                   if saved and saved.get("pro") else None,
            "teams": teams_list(saved), "comfort_min": M.COMFORT_MIN,
            "pro_players": {pos: sorted((n for n, r in ((saved or {}).get("pro", {}).get("players") or {}).items()
                                         if r.get("role") == pos and not PLACEHOLDER.fullmatch(n)), key=str.lower)
                            for pos in M.POSITIONS},
            "goals": [{"key": a, "ko": comp.comp_name(a)} for a in comp.ARCHETYPES],   # "ko": display name
            "min_show": M.MIN_SHOW, "order": M.ORDER, "champions": out}


def logo_path(name):
    return LOGOS / (re.sub(r"\W+", "-", name) + ".png")


def team_logo(name):
    """A team's logo as PNG bytes: a file in cache/logos (git-ignored: logos are the teams' trademarks), else fetched once
    from the freely licensed copy riot/roster.json links to. None: the page shows the team's short code instead."""
    team = State.need_model()[1].get("pro", {}).get("teams", {}).get(name)
    if not team:
        return None
    path = logo_path(name)
    if not path.exists():
        if not re.match(r"https://(upload|thumb)\.wikimedia\.org/", team.get("logo") or ""):
            return None
        try:
            with urllib.request.urlopen(urllib.request.Request(team["logo"], headers={"User-Agent": "fearless-draft-planner/1.0"}), timeout=10) as r:
                data = r.read()
        except OSError:
            return None
        if not data.startswith(b"\x89PNG"):
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return path.read_bytes()


def teams_list(saved):
    teams = (saved or {}).get("pro", {}).get("teams", {})
    return sorted(({"name": n, "league": t["league"], "last": t["last"][:10], "season": t.get("season"),
                    "code": t.get("code"), "color": t.get("color"), "logo": bool(t.get("logo")) or logo_path(n).exists(),
                    "roster": {p: r["player"] for p, r in t["roster"].items()}} for n, t in teams.items()),
                  key=lambda t: (not t["season"], t["league"], t["name"].lower()))   # current rosters first


def default_pos(roles, pro_roles, min_pro=20, min_solo=200):
    """The lane a champion page opens on: its main pro lane (jungle Pantheon) when pros play it there often enough
    and solo queue has games there to list counters; else its main solo queue lane."""
    top = max(pro_roles, key=pro_roles.get, default=None)
    if top in roles and pro_roles[top] >= min_pro and roles[top][0] >= min_solo:
        return top
    return max(roles, key=lambda p: roles[p][0])


def champ(key, pos):
    model, saved, champs = State.need_model()
    keys = {c["key"] for c in champs["champions"].values()}
    if key not in keys or (pos and pos not in M.POSITIONS):
        raise ValueError("unknown champion or position")
    roles = {p: model.c["base"].get(f"{key}|{p}", [0, 0]) for p in M.POSITIONS}
    pos = pos or default_pos(roles, saved.get("pro", {}).get("roles", {}).get(key, {}))
    g, w = roles[pos]
    n = model.c["matches"]
    # est: the model's head-to-head win chance (small samples pulled toward the two champions' strengths), the
    # number the lists are ordered by; wr and ci are the raw record behind it.
    base = model.strength(key, pos)
    rows = sorted(((o, og, wr, M.sigmoid(base - model.strength(o, pos) + edge)) for o, og, wr, edge in model.matchups(key, pos)),
                  key=lambda r: r[3])
    as_rows = lambda rs, n=10: [{"key": o, "games": og, "wr": wr, "est": est, "ci": M.wilson(round(wr * og), og)}
                                for o, og, wr, est in rs[:n]]
    return {"key": key, "pos": pos, "roles": roles, "games": g, "wr": w / g if g else None,
            "ci": M.wilson(w, g),
            "pick_rate": g / n, "ban_rate": saved["bans"].get(key, 0) / n,
            "pro": pro_stats(saved, key), "curve": plan.bucket_rates(State.stats, f"{key}|{pos}"),
            "skills": skills.localized(State.skills.get(key)), "tag_ko": skills.tag_names(), "early": early_game(key, pos),
            "pro_vs": pro_lane(key, pos), "build": builds.champion_view(*(State.builds or ({}, {})), key, pos),
            "pro_players": pro_players(saved, key), "partners": partners(model, key, pos),
            "pro_gold": lane_gold(saved, key, pos, min_games=1, overall=True),
            # Split by rank, not at 50%: a champion that is weak overall has few matchups above 50%, yet its best ones
            # are still the ones to look for (the colour shows which side of 50% each is on).
            "counters": as_rows(rows[:len(rows) // 2]),
            "easy": as_rows(rows[len(rows) // 2:][::-1]),
            "all": as_rows(rows[::-1], len(rows))}


def pro_players(saved, key, n=8, min_games=2):
    """Pro players who played this champion most (all their teams), with their team today."""
    now = current_teams(saved)
    rows = []
    for name, rec in saved.get("pro", {}).get("players", {}).items():
        g = sum(recs.get(key, [0, 0])[0] for recs in rec.get("teams", {}).values())
        w = sum(recs.get(key, [0, 0])[1] for recs in rec.get("teams", {}).values())
        if g >= min_games:
            rows.append({"name": name, "games": g, "wins": w, "ci": M.wilson(w, g), "team": now.get(name), "rec": rec})
    rows = sorted(rows, key=lambda r: (-r["games"], -r["wins"]))[:n]
    for r in rows:
        r["box"] = pro_box(r.pop("rec"))["champs"].get(key)   # [games, KDA ratio, gold lead at 15] on this champion
    return rows


def partners(model, key, pos, n=8):
    """Teammates that win more with this champion than their two strengths predict (solo queue duo synergy),
    best first; pairs with fewer than MIN_SHOW games are not listed."""
    rows = []
    for k, (g, w) in model.c["pair"].items():
        c1, p1, c2, p2 = k.split("|")
        if g < M.MIN_SHOW or (c1, p1) != (key, pos) and (c2, p2) != (key, pos):
            continue
        other, opos = (c2, p2) if (c1, p1) == (key, pos) else (c1, p1)
        edge = model.synergy(key, pos, other, opos)
        rows.append({"key": other, "pos": opos, "games": g, "wr": w / g, "ci": M.wilson(w, g), "edge": edge})
    return sorted(rows, key=lambda r: -r["edge"])[:n]


def early_game(key, pos):
    """Lane lead and first objectives for this champion in this role, next to the role's average.
    Held-out check (2026-12-20): these rates pick the lane leader 56% and first dragon 57% of the time."""
    P = State.stats or {}
    out = []
    la = P.get("lane_all", {})
    if pos in ("TOP", "MIDDLE", "BOTTOM") and la.get(f"{key}|{pos}", [0])[0] >= plan.MIN_LANE:
        g, adv, solo = la[f"{key}|{pos}"]
        tot = [sum(v[i] for k, v in la.items() if k.endswith("|" + pos)) for i in range(3)]
        out += [{"name": t("라인전 크게 앞섬", "Big lead after laning"), "rate": adv / g, "avg": tot[1] / tot[0], "games": g},
                {"name": t("솔로킬 (판당)", "Solo kills (per game)"), "rate": solo / g, "avg": tot[2] / tot[0], "games": g,
                 "count": True}]
    ob = P.get("obj", {})
    if ob.get(f"{key}|{pos}", [0])[0] >= plan.MIN_LANE:
        v = ob[f"{key}|{pos}"]
        for i, name in enumerate(plan.OBJECTIVES, 1):
            tot = [sum(x[0] for k, x in ob.items() if k.endswith("|" + pos)), sum(x[i] for k, x in ob.items() if k.endswith("|" + pos))]
            out.append({"name": t(plan.OBJ_KO[name] + " 가져감", "Takes " + plan.OBJ_EN[name][:1].lower() + plan.OBJ_EN[name][1:]), "rate": v[i] / v[0], "avg": tot[1] / tot[0], "games": v[0]})
    return out


def lane_record(saved):
    """{champ|pos|opponent: [pro games, wins]}; empty for a model.json built before it was kept."""
    return ((saved or {}).get("pro") or {}).get("lane_record", {})


def pro_lane(key, pos, min_games=3):
    """Pro head-to-heads in this lane: [{key, games, wins}] with min_games+, most played first (GRID games)."""
    head = f"{key}|{pos}|"
    # The real record. The model's own counts are adjusted for team strength, so they are not wins to show.
    rows = [{"key": k[len(head):], "games": g, "wins": w, "ci": M.wilson(w, g)}
            for k, (g, w) in lane_record(State.saved).items()
            if k.startswith(head) and g >= min_games]
    rows = sorted(rows, key=lambda r: -r["games"])[:8]
    gold = lane_gold(State.saved or {}, key, pos)
    for r in rows:
        r["gold15"] = gold.get(r["key"])
    return rows


def lane_gold(saved, key, pos, min_games=3, overall=False):
    """{opponent champion: [games, average gold lead at 15 min]} for this champion in this lane (pro games with a box
    score; players paired by usual position, so a few games differ from the champion-role pairing above)."""
    acc = collections.defaultdict(list)
    for rec in saved.get("pro", {}).get("players", {}).values():
        for games in rec.get("duels", {}).values():
            for g in games:
                if len(g) > 6 and g[2] == pos and g[3] == key:
                    acc[g[4]].append(g[6][3])
    if overall:   # all opponents together: [games, average gold lead at 15], or None
        allv = [x for v in acc.values() for x in v]
        return [len(allv), round(sum(allv) / len(allv))] if len(allv) >= 5 else None
    return {c: [len(v), round(sum(v) / len(v))] for c, v in acc.items() if len(v) >= min_games}


def pro_stats(saved, key):
    """How pro teams treat this champion in the GRID games."""
    if not saved.get("pro"):
        return None
    picks, wins, bans, first = saved["pro"]["stats"].get(key, [0, 0, 0, 0])
    n = saved["pro"]["games"]
    return {"games": n, "picks": picks, "wr": wins / picks if picks else None, "ci": M.wilson(wins, picks),
            "bans": bans, "presence": (picks + bans) / n, "first_phase": first / (picks + bans) if picks + bans else None,
            "roles": saved["pro"].get("roles", {}).get(key, {})}


def draft_context(body):
    """Checks a draft request and gathers what the draft and the simulation both need."""
    if not isinstance(body, dict) or not all(isinstance(body.get(k) or {}, dict) for k in ("teams", "roles", "goals", "subs")):
        raise ValueError("the body must be a JSON object; teams, roles, goals and subs must be objects")
    _, saved, _ = State.need_model()
    model, champs = State.drafter, State.champs
    teams = saved.get("pro", {}).get("teams", {})
    keys = {c["key"] for c in champs["champions"].values()}

    names = body.get("teams") or {}
    actions, locked = body.get("actions", []), body.get("locked", [])
    if not all(isinstance(x, list) for x in (actions, locked)):
        raise ValueError("actions and locked must be lists")
    series_bans = body.get("series_bans") or {}   # each side's bans per earlier game of the series (Fearless keeps bans open)
    if not isinstance(series_bans, dict) or not all(isinstance(v, list) and all(isinstance(g, list) for g in v)
                                                    for v in series_bans.values()):
        raise ValueError("series_bans must map a side to a list of per-game ban lists")
    unknown = [k for k in actions + locked + [c for v in series_bans.values() for g in v for c in g] if k not in keys]
    if unknown:
        raise ValueError(t(f"모르는 챔피언: {', '.join(map(str, unknown))}", f"unknown champion: {', '.join(map(str, unknown))}"))
    if len(set(actions)) != len(actions) or set(actions) & set(locked):
        raise ValueError("a champion can be picked or banned only once, and not if Fearless-locked")
    roles = {}
    for side in ("blue", "red"):
        fixed = (body.get("roles") or {}).get(side) or {}
        if not isinstance(fixed, dict) or any(k not in keys or p not in M.POSITIONS for k, p in fixed.items()):
            raise ValueError("bad roles")
        roles[side] = fixed
    rosters = {}
    for side, name in names.items():
        if side not in ("blue", "red") or (name and name not in teams):
            raise ValueError("unknown team")
        if name:
            rosters[side] = with_subs(teams[name]["roster"], (body.get("subs") or {}).get(side) or {},
                                      saved.get("pro", {}).get("players", {}))
    goals = body.get("goals") or {}
    if any(side not in ("blue", "red") or (g and g not in comp.ARCHETYPES) for side, g in goals.items()):
        raise ValueError("unknown comp goal")
    # A player with no pro record is left out of the pool: the model then assumes an average player.
    pools = {side: {p: r["champs"] for p, r in roster.items() if r["champs"]} for side, roster in rosters.items()}
    strength = team_strength(saved, {side: names[side] for side in rosters}, rosters)
    elo = M.elo_logit(strength["blue"]["elo"] - strength["red"]["elo"]) if strength["used"] else 0.0
    return {k: v for k, v in locals().items() if k in CONTEXT}


CONTEXT = ('saved', 'model', 'champs', 'teams', 'keys', 'names', 'actions', 'locked', 'series_bans', 'roles', 'rosters', 'pools', 'strength', 'elo', 'goals')


def likely_rows(x, scouts, state, nxt, taken, top=6):
    """The side to act's likely choices at this step [(champion, share, times)]: the predict panel and the simulation."""
    model, roles, rosters = x["model"], x["roles"], x["rosters"]
    available = x["keys"] - taken
    # Picks fill their own open roles; bans aim at the roles the other team still needs.
    aim = nxt["side"] if nxt["action"] == "pick" else M.other(nxt["side"])
    fits = None
    if state[aim + "_picks"]:
        filled = set(model.assignments(state[aim + "_picks"], roles.get(aim))[0][1])
        open_ = [p for p in M.POSITIONS if p not in filled]
        fits = {c: model.role_share(c, open_) for c in available}
    return M.likely(scouts.get(nxt["side"]), nxt["index"] + 1, available, top=top, meta=x["saved"]["pro"].get("meta"),
                    fits=fits, power=1.0 if nxt["action"] == "pick" else 0.5,
                    series_bans=x["series_bans"].get(nxt["side"]),
                    pool=sum((collections.Counter(r.get("pred_" + nxt["action"]) or r["champs"])
                              for r in rosters.get(aim, {}).values()), collections.Counter()))


def draft(body):
    x = draft_context(body)
    saved, model, champs, teams, keys, names, actions, locked, series_bans, roles, rosters, pools, strength, elo, goals = \
        (x[k] for k in CONTEXT)
    meta = saved.get("pro", {}).get("meta") or {}
    # Both teams in one league: that league's recent meta, else every league's.
    league = strength["blue"].get("league") if strength["used"] else None
    leagues = meta.get("leagues") or {}
    meta = leagues.get(league) or meta
    # Recommendations lean to what our players played lately (age-weighted pool; an older model.json: last POOL_DAYS or career).
    recent = {side: {p: r.get("pool") or r.get("recent", r["champs"]) for p, r in roster.items() if r["champs"]}
              for side, roster in rosters.items()}
    state, advice = model.advise(body.get("first", "blue"), actions, locked, roles, top=25, pools=recent, elo=elo,
                                 presence=M.presence(meta), series_bans=series_bans,
                                 faced={side: {p: r.get("faced") or {} for p, r in roster.items()} for side, roster in rosters.items()})
    assign = {side: model.assignments(state[side + "_picks"], roles[side])[0][1] for side in ("blue", "red")}
    players = {side: {c: {"player": rosters[side][p]["player"], "games": rosters[side][p]["champs"].get(c, 0),
                          "solo": solo_of(rosters[side][p]["player"], c)}
                      for p, c in assign[side].items()} for side in rosters}
    prof = State.prof
    teams_now = {side: comp.team(state[side + "_picks"], prof) for side in ("blue", "red")}
    # A comp goal the coach picked, else what the draft is already becoming.
    goal = {side: goals.get(side) or teams_now[side]["identity"] for side in ("blue", "red")}
    taken = set(actions) | set(locked)
    scouts = {side: teams[names[side]].get("scout") for side in rosters}
    if advice:
        advice["meta"] = {"until": meta.get("until"), "days": M.META_DAYS, "league": league if league in leagues else None}
        explain(advice, state, model, roles, rosters, teams_now, goal, chosen={s for s in goal if goals.get(s)})
        pro_roles = saved.get("pro", {}).get("roles", {})
        for r in advice["rows"]:
            r["flex"] = M.flex(pro_roles.get(r["key"], {}))   # hides which lane it goes to until late
        opp = M.other(state["next"]["side"])
        for r in advice["rows"] if advice["action"] == "ban" else ():
            if r["faced_pos"]:   # which of their players teams ban it against, and how often lately
                pl = rosters[opp][r["faced_pos"]]
                r["faced"] = {"player": pl["player"], "rate": pl["faced"][r["key"]]}
        if advice["action"] == "ban" and scouts.get(opp):
            # How often the opponent picked each ban candidate in the last year: ban what they actually play.
            ph = scouts[opp]["phase"]
            for r in advice["rows"]:
                r["opp_picks"] = ph["pick1"].get(r["key"], 0) + ph["pick2"].get(r["key"], 0)
        if advice["action"] == "pick":
            vs_picks(advice, state, model, roles, assign)
            if rosters.get(opp):
                for r in advice["rows"]:
                    who = r.get("reply") and who_plays(rosters[opp], r["reply"], assign[opp])
                    if who:
                        r["reply_by"], r["reply_games"] = who
    predict = None
    nxt = state["next"]
    if nxt and saved.get("pro"):
        # A team with no GRID games (or none chosen) still gets the meta's guess.
        available = keys - taken
        sc = scouts.get(nxt["side"])
        predict = {"side": nxt["side"], "action": nxt["action"], "team": names.get(nxt["side"]) or "", "games": sc["games"] if sc else 0,
                   "series_bans": sum(c in available for g in series_bans.get(nxt["side"]) or () for c in g)
                   if nxt["action"] == "ban" else 0,
                   "rows": [{"key": c, "share": sh, "times": n} for c, sh, n in likely_rows(x, scouts, state, nxt, taken)]}
    # A predicted pick names who would play it; a predicted ban names which of the other team's players it takes from.
    target = nxt["side"] if predict and nxt["action"] == "pick" else M.other(nxt["side"]) if predict else None
    if target and rosters.get(target):
        for r in predict["rows"]:
            who = who_plays(rosters[target], r["key"], assign[target])
            if who and (target == nxt["side"] or who[1] >= 3):   # a ban "targets" a player only with a real habit
                r["by"], r["by_games"] = who
    blue_win = model.draft_win(state["blue_picks"], state["red_picks"], roles, pools, elo)
    win = {"blue": blue_win, "red": 1 - blue_win}
    if predict and nxt["action"] == "pick":
        # What each likely pick would do to the win bar: the live impact of the opponent's probable choices.
        for r in predict["rows"]:
            picks = {s: state[s + "_picks"] + ([r["key"]] if s == nxt["side"] else []) for s in ("blue", "red")}
            r["blue_win"] = model.draft_win(picks["blue"], picks["red"], roles, pools, elo)
    plans = {side: plan.plan(State.model, State.stats, prof, win[side], assign[side], assign[M.other(side)], State.names(),
                             lane_record(saved), State.skills, State.builds)
             for side in ("blue", "red")}
    for side in plans:   # pro lane-phase gold for this exact matchup (GRID box scores), information only
        for l in plans[side].get("lanes", []):
            l["pro_gold"] = lane_gold(saved, l["mine"], l["pos"]).get(l["theirs"])
    return {"state": state, "advice": advice, "blue_win": blue_win, "plan": plans,
            "roles": {side: {c: p for p, c in assign[side].items()} for side in assign},
            "players": players, "predict": predict, "strength": strength,
            "h2h": head_to_head(saved, names["blue"], names["red"]) if names.get("blue") and names.get("red") else None,
            "duels": lane_duels(saved, rosters),
            "macro": {side: {"team": (scouts.get(side) or {}).get("macro"), "jungler": jungler_now(saved, rosters[side]),
                             "carried": carried(saved, names.get(side), rosters[side]),
                             "late": {k: v for k, v in ((scouts.get(side) or {}).get("stages", {}).get("3+") or {}).items()
                                      if k in ("games", "wins")} or None}
                      for side in rosters},
            "comp": {side: comp_view(teams_now[side], teams_now[M.other(side)], goal[side], side in goals and goals[side])
                     for side in ("blue", "red")},
            "pools": {side: pool_view(roster, taken, set(locked), saved["pro"].get("players")) for side, roster in rosters.items()}}


SIM_RUNS = 200


def simulate(body):
    """Monte Carlo practice: from the board as it stands, both teams finish the draft many times, each move drawn from
    that team's likely choices (the predict panel's scouting: their habits, the pro meta, their players' pools). For
    each side: how often each champion was banned or picked and the side's average win chance when it was picked."""
    x = draft_context(body)
    model, saved = x["model"], x["saved"]
    if not saved.get("pro"):
        raise ValueError("no pro data for the simulation")
    first = body.get("first", "blue")
    runs = body.get("runs", SIM_RUNS)
    if first not in ("blue", "red") or not isinstance(runs, int) or not 10 <= runs <= 1000:
        raise ValueError("first must be blue or red; runs between 10 and 1000")
    rng = random.Random(body.get("seed"))
    teams = saved["pro"].get("teams", {})
    scouts = {side: teams[n].get("scout") for side, n in x["names"].items() if n}
    start = list(x["actions"])
    locked = set(x["locked"])
    wins = []
    seen = {side: {"pick": collections.defaultdict(list), "ban": collections.Counter()} for side in ("blue", "red")}
    for _ in range(runs):
        acts = list(start)
        while len(acts) < len(M.ORDER):
            state = M.draft_state(first, acts)
            rows = likely_rows(x, scouts, state, state["next"], set(acts) | locked, top=None)   # every choice, at its share
            if rows:
                keys, weights = zip(*((c, sh) for c, sh, _ in rows))
                acts.append(rng.choices(keys, weights)[0])
            else:   # nothing scouted at all: any open champion
                acts.append(rng.choice(sorted(x["keys"] - set(acts) - locked)))
        state = M.draft_state(first, acts)
        w = model.draft_win(state["blue_picks"], state["red_picks"], x["roles"], x["pools"], x["elo"])
        wins.append(w)
        for i in range(len(start), len(acts)):
            slot, act = M.ORDER[i]
            side = M.state_side(first, slot)
            if act == "pick":
                seen[side]["pick"][acts[i]].append(w if side == "blue" else 1 - w)
            else:
                seen[side]["ban"][acts[i]] += 1
    wins.sort()
    q = lambda f: wins[min(len(wins) - 1, int(f * len(wins)))]
    return {"runs": runs, "start": len(start), "blue_win": sum(wins) / runs, "range": [q(0.1), q(0.9)],
            "sides": {side: {"team": x["names"].get(side) or "",
                             "picks": sorted(({"key": c, "share": len(v) / runs, "win": sum(v) / len(v)}
                                              for c, v in seen[side]["pick"].items()), key=lambda r: -r["share"])[:12],
                             "bans": [{"key": c, "share": n / runs} for c, n in seen[side]["ban"].most_common(8)]}
                      for side in ("blue", "red")}}


def preview(body):
    """Game-flow preview for the board as it stands: who plays what, the draft's win chance, both teams' habits."""
    x = draft_context(body)
    fl = State.flow()
    if fl is None:
        raise ValueError(t("대회 경기 흐름 데이터가 없어요. python -m fearless.macro 를 먼저 실행해 주세요.",
                           "No pro game-flow data yet. Run  python -m fearless.macro  first."))
    first = body.get("first", "blue")
    if first not in ("blue", "red"):
        raise ValueError("first must be blue or red")
    # Open slots are filled with each team's most likely choice (their habits, the meta, their players' pools), so
    # every champion on the map has a face; those picks are marked as guesses.
    teams = x["saved"].get("pro", {}).get("teams", {})
    scouts = {side: teams[n].get("scout") for side, n in x["names"].items() if n and n in teams}
    acts, guessed = list(x["actions"]), set()
    while len(acts) < len(M.ORDER):
        st = M.draft_state(first, acts)
        rows = likely_rows(x, scouts, st, st["next"], set(acts) | set(x["locked"]))
        if not rows:
            break
        key = max(rows, key=lambda r: r[1])[0]
        if st["next"]["action"] == "pick":
            guessed.add(key)
        acts.append(key)
    state = M.draft_state(first, acts)
    model, roles = x["model"], x["roles"]
    assign = {s: model.assignments(state[s + "_picks"], roles[s])[0][1] for s in ("blue", "red")}
    name = State.names()
    units = {s: {p: {"key": assign[s].get(p), "name": name(assign[s][p]) if assign[s].get(p) else "",
                     "guess": assign[s].get(p) in guessed,
                     "player": ((x["rosters"].get(s) or {}).get(p) or {}).get("player", "")}
                 for p in M.POSITIONS} for s in ("blue", "red")}
    blue_win = model.draft_win(state["blue_picks"], state["red_picks"], roles, x["pools"], x["elo"])
    identity = {s: comp.team(state[s + "_picks"], State.prof)["identity"] for s in ("blue", "red")}
    start = {}
    for s in ("blue", "red"):   # the current jungler's usual first camp on this side of the map
        js = (jungler_now(x["saved"], x["rosters"].get(s)) or {}).get(s) or {}
        start[s] = max(("top", "bot"), key=lambda k: js.get(k, 0)) if js else None
    out = flow.preview(fl, x["names"], blue_win, units, identity, start, ko=not i18n.is_en(), spells=State.spells())
    out["guessed"] = len(guessed)
    return out


@functools.lru_cache(maxsize=2)
def series_results(mtime=None):
    """Every GRID series, oldest first, by team id (a team keeps its id when it renames: Team Liquid Honda →
    Alienware): (date, event, {team id: games won}), plus {team name: team id}."""
    games, ids = collections.defaultdict(dict), {}
    with open(M.PRO_DRAFTS, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            games[(r["series_id"], r["game_id"])][r["team_id"]] = (r["won"] == "1", r["started_at"][:10], r["event"])
            ids[r["team_name"]] = r["team_id"]
    series = {}
    for (sid, _), teams in games.items():
        date, event = next(iter(teams.values()))[1:]
        s = series.setdefault(sid, [date, event, collections.Counter()])
        s[0] = min(s[0], date)
        for team, (won, *_) in teams.items():
            s[2][team] += won
    return sorted(((d, e, dict(w)) for d, e, w in series.values()), key=lambda s: s[:2]), ids


def head_to_head(saved, a, b, last=5):
    """Series between two chosen teams in the GRID data, newest first; None without the drafts file (only model.json was kept)."""
    if not M.PRO_DRAFTS.exists():
        return None
    grid = {new: old for old, new in (saved.get("pro") or {}).get("renamed", {}).items()}
    series, ids = series_results(M.PRO_DRAFTS.stat().st_mtime)
    ia, ib = (ids.get(grid.get(n, n)) for n in (a, b))
    rows = [{"date": d, "event": e, "score": [w.get(ia, 0), w.get(ib, 0)]}
            for d, e, w in series if ia and ib and ia != ib and ia in w and ib in w]
    return {"series": len(rows), "games": [sum(r["score"][i] for r in rows) for i in (0, 1)], "last": rows[::-1][:last],
            "drafts": last_meeting(ia, ib) if rows else None}


@functools.lru_cache(maxsize=1)
def grid_keys():
    """GRID champion name → champion key (K'Sante → KSante)."""
    norm = lambda s: "".join(ch for ch in s.lower() if ch.isalnum())
    data = json.loads(M.CHAMPS.read_text(encoding="utf-8"))["champions"]
    by = {norm(n): c["key"] for c in data.values() for n in (c["key"], c["en"])}
    return lambda name: by.get(norm(name))


@functools.lru_cache(maxsize=2)
def grid_series(path, mtime=None):
    """{series id: {game id: [draft rows]}} of the GRID drafts file (read again when its mtime changes)."""
    series = collections.defaultdict(lambda: collections.defaultdict(list))
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            series[r["series_id"]][r["game_id"]].append(r)
    return series


def last_meeting(ia, ib):
    """Bans and picks of every game of the latest series between team ids ia and ib, game 1 first:
    {"date", "event", "games": [{"game", "a_won", "a_side", "a": {"ban": [...], "pick": [...]}, "b": {...}}]}."""
    key = grid_keys()
    both = [g for g in grid_series(M.PRO_DRAFTS, M.PRO_DRAFTS.stat().st_mtime).values() if all({ia, ib} <= {r["team_id"] for r in rows} for rows in g.values())]
    if not both:
        return None
    games = max(both, key=lambda g: min(r["started_at"] for rows in g.values() for r in rows))
    out = []
    for rows in sorted(games.values(), key=lambda rows: int(rows[0]["game_number"] or 0)):
        rows = sorted(rows, key=lambda r: int(r["seq"]))   # cached rows: sort a copy
        side = {r["team_id"]: r["side"] for r in rows}
        team = lambda tid: {**{act: [key(r["champion"]) or r["champion"] for r in rows if r["team_id"] == tid and r["action"] == act]
                               for act in ("ban", "pick")},
                            "players": [r["player"].strip() for r in rows if r["team_id"] == tid and r["action"] == "pick"]}
        out.append({"game": int(rows[0]["game_number"] or 0), "a_side": side.get(ia),
                    "a_won": any(r["won"] == "1" for r in rows if r["team_id"] == ia), "a": team(ia), "b": team(ib)})
    first = min(r["started_at"] for rows in games.values() for r in rows)
    return {"date": first[:10], "event": next(iter(games.values()))[0]["event"], "games": out}


def jungler_now(saved, roster):
    """The current jungler's own jungle-start record: it follows the player, not the team."""
    r = (roster or {}).get("JUNGLE")
    rec = r and saved.get("pro", {}).get("players", {}).get(r.get("pro_name", r["player"]), {})
    return dict(rec["jungle_start"], player=r["player"]) if rec and rec.get("jungle_start") else None


def team_strength(saved, names, rosters):
    """Each chosen team's mean player Elo (a player with no GRID games counts as a newcomer: ELO_START + ELO_NEW).
    used: both teams chosen and in the same league, since GRID has no games between leagues."""
    record = saved.get("pro", {}).get("players", {})
    teams = saved.get("pro", {}).get("teams", {})
    out = {"used": False}
    for side in ("blue", "red"):
        roster = rosters.get(side)
        if not roster:
            out[side] = {"elo": M.ELO_START, "known": 0}
            continue
        elos = [record.get(r.get("pro_name", r["player"]), {}).get("elo") for r in roster.values()]
        out[side] = {"elo": sum(e or M.ELO_START + M.ELO_NEW for e in elos) / 5, "known": sum(e is not None for e in elos),
                     "league": league_of(teams[names[side]]["league"])}
    if "blue" in rosters and "red" in rosters:
        out["used"] = out["blue"]["league"] == out["red"]["league"]
    # A later game of the series, before its draft: team strength alone, side left out.
    w = State.drafter.elo_w if State.drafter else 0.0   # the weight lives on the pro (draft) model
    out["even_blue"] = M.sigmoid(w * M.elo_logit(out["blue"]["elo"] - out["red"]["elo"])) if out["used"] else 0.5
    # This game before any pick (side + strength): the win bar minus this is what the draft itself has moved.
    side = State.drafter.side() if State.drafter else 0.0
    out["before_draft"] = M.sigmoid(side + M.logit(out["even_blue"]))
    out["side"] = side   # blue side's edge in log-odds, for the side-choice line before a game
    return out


def explain(advice, state, model, roles, rosters, teams_now, goal, chosen=()):
    """Add reasons to each recommendation, nudge picks toward the comp goal, keep the top 10."""
    side = state["next"]["side"]
    actor = side if advice["action"] == "pick" else M.other(side)   # whose draft the champion would join
    before, picks = teams_now[actor], state[actor + "_picks"]
    for r in advice["rows"]:
        after = comp.team(picks + [r["key"]], State.prof)
        codes = comp.gain_codes(before, after)
        r["why"] = comp.gains(before, after, codes)
        g = goal[actor]
        fixes = {a for a, _ in codes}
        r["fit"] = (after["archetypes"][g] - before["archetypes"][g] if g else 0) \
            + ("frontline" in fixes) + ("balance" in fixes)
        if actor in rosters:
            pos = {c: p for p, c in model.assignments(picks + [r["key"]], roles[actor])[0][1].items()}[r["key"]]
            pl = rosters[actor][pos]
            r["player"] = {"name": pl["player"], "games": pl["champs"].get(r["key"], 0), "solo": solo_of(pl["player"], r["key"])}
            rec = (State.saved or {}).get("pro", {}).get("players", {}).get(pl.get("pro_name", pl["player"]), {})
            r["player"]["box"] = pro_box(rec)["champs"].get(r["key"])   # [games, KDA, gold lead at 15] on it, or None
            opp = rosters.get(M.other(actor), {}).get(pos) if advice["action"] == "pick" else None
            if opp:
                r["player"]["vs"] = vs_lane(pl, opp, r["key"])
    if advice["action"] == "pick" and M.other(side) in rosters:
        # Fearless: a pick is gone for both teams for the rest of the series. Information only: taking the
        # opponent's comfort picks showed no win effect beyond team strength (969 later-series games, z -0.6).
        for r in advice["rows"]:
            r["deny"] = sorted(({"player": pl["player"], "games": pl["champs"][r["key"]]}
                                for pl in rosters[M.other(side)].values()
                                if pl["champs"].get(r["key"], 0) >= M.COMFORT_MIN), key=lambda d: -d["games"])
    if advice["action"] == "pick" and actor in chosen:
        base = lambda r: r["after_reply"] if r["after_reply"] is not None else r["win"]
        advice["rows"].sort(key=lambda r: -(base(r) + r["nudge"] + GOAL_BONUS * r["fit"]))   # nudge: as model.advise
    advice["rows"] = advice["rows"][:10]
    advice["goal"] = goal[actor]


def vs_lane(pl, opp, champ):
    """Our player against today's lane opponent in pro games: overall, and on this champion."""
    rec = (State.saved or {}).get("pro", {}).get("players", {}).get(pl.get("pro_name", pl["player"]), {})
    games = rec.get("duels", {}).get(opp.get("pro_name", opp["player"]), [])
    on = [g for g in games if g[3] == champ]
    return {"opp": opp["player"], "games": len(games), "wins": sum(g[5] for g in games),
            "on": len(on), "on_wins": sum(g[5] for g in on)}


def who_plays(roster, champ, filled):
    """(player, pro games) of the player in a role not yet filled with the most pro games on champ, else None."""
    g, pos = max(((roster[p]["champs"].get(champ, 0), p) for p in M.POSITIONS if p not in filled and p in roster),
                 default=(0, None))
    return (roster[pos]["player"], g) if g else None


def vs_picks(advice, state, model, roles, assign):
    """Each pick candidate's win rate against every enemy champion already picked (solo queue)."""
    side = state["next"]["side"]
    theirs = assign[M.other(side)]
    for r in advice["rows"]:
        mine = model.assignments(state[side + "_picks"] + [r["key"]], roles[side])[0][1]
        pos = next(p for p, c in mine.items() if c == r["key"])
        r["vs"] = [{"key": o, "pos": q, **dict(zip(("win", "games"), plan.vs_rate(State.stats, State.model, r["key"], pos, o, q)))}
                   for q, o in theirs.items()]


def comp_view(mine, theirs, goal, chosen):
    return {"archetypes": [{"key": a, "ko": comp.label(a), "score": mine["archetypes"][a]} for a in comp.ARCHETYPES],
            "identity": comp.comp_name(mine["identity"]), "goal": goal, "goal_chosen": bool(chosen),
            "frontline": mine["frontline"], "ap": mine["ap"], "curve": mine["curve"],
            "warnings": comp.warnings(mine, theirs)}


SOLO_MIN = 3   # recent solo queue games on a champion before it is listed for a player


def pool_view(roster, taken, locked, record=None):
    """Per player: champions still open to them (with pro wins from record), and comfort picks Fearless has already taken away."""
    out = []
    for pos in M.POSITIONS:
        r = roster.get(pos)
        if not r:
            continue
        ranked = sorted(r["champs"].items(), key=lambda kv: -kv[1])
        teams = (record or {}).get(r.get("pro_name", r["player"]), {}).get("teams", {}).values()
        wins = lambda c: sum(recs.get(c, (0, 0))[1] for recs in teams)
        recent = r.get("recent") or {}
        # What they play now first (the age-weighted pool the picks lean to, else the last POOL_DAYS), then the rest.
        lean = r.get("pool") or recent
        now_first = sorted(ranked, key=lambda kv: (-lean.get(kv[0], 0), -recent.get(kv[0], 0), -kv[1]))
        out.append({"pos": pos, "player": r["player"], "no_record": not r["champs"],   # e.g. from LPL: not in GRID
                    "open": [{"key": c, "games": g, "wins": wins(c), "recent": recent.get(c, 0)} for c, g in now_first if c not in taken][:6],
                    # Shown where the pro record is thin (rookies); the win model does not use it.
                    "solo": [{"key": c, "games": g[0], "wins": g[1]}
                             for c, g in sorted(State.solo.get(r["player"], {}).get("champs", {}).items(), key=lambda kv: -kv[1][0])
                             if g[0] >= SOLO_MIN and c not in taken][:4],
                    "comfort_left": sum(1 for c, g in ranked if g >= M.COMFORT_MIN and c not in taken),
                    "comfort_gone": [{"key": c, "games": g} for c, g in ranked if g >= M.COMFORT_MIN and c in locked]})
    return out


def carried(saved, name, roster):
    """How many of today's five played for this team in the data: its tendencies are theirs only that far."""
    record, renamed = saved["pro"].get("players", {}), saved["pro"].get("renamed", {})
    return sum(name in {renamed.get(tm, tm) for tm in record.get(r.get("pro_name", r["player"]), {}).get("teams", {})}
               for r in roster.values())


def proof_page(game):
    """The held-out games with the model's prediction for each, or one of them replayed step by step."""
    model, saved, _ = State.need_model()
    return proof.replay(model, saved, game) if game else proof.summary(saved)


def team_page(name):
    _, saved, _ = State.need_model()
    teams = saved.get("pro", {}).get("teams", {})
    if name not in teams:
        raise ValueError("unknown team")
    t = teams[name]
    sc = t["scout"]
    top = lambda d, n=8: [{"key": c, "times": k} for c, k in sorted(d.items(), key=lambda kv: -kv[1])[:n]]
    record = saved["pro"].get("players", {})
    now = current_teams(saved)
    return {"name": name, "league": t["league"], "last": t["last"][:10], "season": t.get("season"), "scout": sc and {
                "since": sc["since"], "games": sc["games"], "wins": sc["wins"], "by_game": sc["by_game"], "by_side": sc.get("by_side"),
                "phase": {ph: top(v) for ph, v in sc["phase"].items()}, "banned_against": top(sc["banned_against"]),
                "stages": {k: dict(v, picks=top(v["picks"], 6), bans=top(v["bans"], 6)) for k, v in sc.get("stages", {}).items()},
                # Champions the team won the most with, beyond its usual rate (lower Wilson bound, so 2/2 does not lead).
                "signature": sorted(({"key": c, "games": g, "wins": w, "ci": M.wilson(w, g), "banned": sc.get("banned_wl", {}).get(c)}
                                     for c, (g, w) in sc.get("with_champ", {}).items()),
                                    key=lambda r: -r["ci"][0])[:8],
                "macro": sc.get("macro")},
            "jungler": jungler_now(saved, t["roster"]),
            # How many of today's five played for this team in the data: the team's tendencies are theirs only that far.
            "carried": carried(saved, name, t["roster"]),
            "players": [dict(player_view(pos, r, record.get(r.get("pro_name", r["player"]), {}), name),
                             elo_from=elo_elsewhere(saved, record.get(r.get("pro_name", r["player"]), {}), t["league"]),
                             opponents=opponents_view(record.get(r.get("pro_name", r["player"]), {}), pos, now))
                        for pos, r in sorted(t["roster"].items(), key=lambda kv: M.POSITIONS.index(kv[0]))]}


league_of = M.league_family


def elo_elsewhere(saved, rec, league):
    """Leagues a player's Elo was earned in, when none is this team's league: GRID has no games between
    leagues, so that Elo is a standing among other players and only roughly comparable here."""
    teams, renamed = saved["pro"]["teams"], saved["pro"].get("renamed", {})
    names = [renamed.get(tm, tm) for tm in rec.get("teams", {})]
    got = {league_of(teams[tm]["league"]) for tm in names if tm in teams} - {"LTA Cross-Conference"}
    return sorted(got) if got and league_of(league) not in got else None


def duel_summary(games, last=5):
    """One player's lane games against one opponent: record, both sides' most played champions, latest games."""
    top = lambda i: [{"key": c, "games": n, "wins": sum(g[5] for g in games if g[i] == c)}
                     for c, n in collections.Counter(g[i] for g in games).most_common(3)]
    box = [g[6] for g in games if len(g) > 6]   # (kills, deaths, assists, gold lead at 15 min) where GRID has it
    avg = lambda i: round(sum(b[i] for b in box) / len(box), 1)
    return {"games": len(games), "wins": sum(g[5] for g in games), "mine": top(3), "theirs": top(4),
            "box": {"games": len(box), "k": avg(0), "d": avg(1), "a": avg(2), "gold15": round(avg(3))} if box else None,
            "last": [{"date": g[0], "event": g[1], "mine": g[3], "theirs": g[4], "won": g[5], "box": g[6] if len(g) > 6 else None}
                     for g in games[::-1][:last]]}


def current_teams(saved):
    """{GRID player name: team on today's roster}."""
    return {r.get("pro_name", r["player"]): name for name, t in saved.get("pro", {}).get("teams", {}).items()
            for r in (t.get("roster") or {}).values()}


def lane_duels(saved, rosters):
    """For each lane where both chosen teams have a player: their pro games against each other."""
    record = saved.get("pro", {}).get("players", {})
    out = []
    for pos in M.POSITIONS:
        b, r = (rosters.get(side, {}).get(pos) for side in ("blue", "red"))
        if not b or not r:
            continue
        nb, nr = (x.get("pro_name", x["player"]) for x in (b, r))
        games = record.get(nb, {}).get("duels", {}).get(nr, [])
        out.append(dict(duel_summary(games), pos=pos, blue=b["player"], red=r["player"]))
    return out


def opponents_view(rec, pos, now, n=6):
    """A player's most frequent lane opponents (same position), with each one's team today."""
    rows = [(opp, [g for g in games if g[2] == pos]) for opp, games in rec.get("duels", {}).items()]
    rows = sorted(((o, g) for o, g in rows if g), key=lambda og: (-(og[0] in now), -len(og[1])))[:n]
    return [dict(duel_summary(g, 3), name=o, team=now.get(o)) for o, g in rows]


RECENT_BOX = 30   # a player's latest pro games used for their lane-gold line on the team page


def pro_box(rec):
    """A player's pro box score from their lane games (GRID): overall average K/D/A and gold lead at 15 minutes over
    the lane opponent, and per champion [games, KDA ratio, average gold lead at 15]."""
    rows = [g for games in rec.get("duels", {}).values() for g in games if len(g) > 6]
    def summ(rs):
        k, d, a, gd = (sum(g[6][i] for g in rs) for i in range(4))
        return len(rs), round((k + a) / max(1, d), 1), round(gd / len(rs))
    by = collections.defaultdict(list)
    for g in rows:
        by[g[3]].append(g)
    n = len(rows)
    # Recent lane gold lead with its z: a stable trait (first vs second half of 216 players' games correlate 0.5;
    # of 66 flagged at |z| >= 1.64 in the first half, 49 kept the sign), though not a win predictor beyond Elo.
    rec_gold = [g[6][3] for g in sorted(rows)[-RECENT_BOX:]]
    sd = statistics.stdev(rec_gold) if len(rec_gold) > 2 else 0
    recent = {"games": len(rec_gold), "gold15": round(statistics.mean(rec_gold)),
              "z": round(statistics.mean(rec_gold) / (sd / len(rec_gold) ** 0.5), 2) if sd else 0.0} if len(rec_gold) >= 10 else None
    return {"recent": recent, "all": {"games": n, "k": round(sum(g[6][0] for g in rows) / n, 1), "d": round(sum(g[6][1] for g in rows) / n, 1),
                    "a": round(sum(g[6][2] for g in rows) / n, 1), "gold15": round(sum(g[6][3] for g in rows) / n)} if n else None,
            "champs": {c: summ(rs) for c, rs in by.items()}}


def player_view(pos, r, rec, team):
    """One player: tournament record per champion (all teams, and on this team) next to recent solo queue."""
    total = collections.defaultdict(lambda: [0, 0])
    for recs in rec.get("teams", {}).values():
        for c, (g, w) in recs.items():
            total[c][0] += g
            total[c][1] += w
    here = rec.get("teams", {}).get(team, {})
    solo = State.solo.get(r["player"], {})
    sc = solo.get("champs", {})
    keys = sorted(total, key=lambda c: -total[c][0])[:10]
    # Champions they grind in solo queue but have not shown on stage: possible hidden picks.
    keys += sorted((c for c, v in sc.items() if c not in total and v[0] >= 3), key=lambda c: -sc[c][0])[:4]
    box = pro_box(rec)
    # Lane opponents' champions they met most (3+ games): record and gold lead at 15 where the box score exists.
    faced = collections.defaultdict(list)
    for games in rec.get("duels", {}).values():
        for gm in games:
            faced[gm[4]].append(gm)
    vs_champs = [{"key": c, "games": len(gs), "wins": sum(gm[5] for gm in gs),
                  "gold15": round(statistics.mean(gm[6][3] for gm in gs if len(gm) > 6)) if any(len(gm) > 6 for gm in gs) else None}
                 for c, gs in sorted(faced.items(), key=lambda kv: -len(kv[1])) if len(gs) >= 3][:6]
    row = lambda c: {"key": c, "pro": total.get(c, [0, 0]), "ci": M.wilson(*total[c][::-1]) if c in total else None,
                     "here": here.get(c), "solo": sc[c][:2] if c in sc else None,
                     "kda": round((sc[c][2] + sc[c][4]) / max(1, sc[c][3]), 1) if c in sc else None,
                     "pro_kda": box["champs"].get(c)}
    g, w = (sum(v[i] for v in total.values()) for i in (0, 1))
    return {"habits": habits_view(State.habits().get(r["player"])), "pos": pos, "player": r["player"], "games": g, "wins": w, "elo": rec.get("elo"), "box": box["all"], "lane_gold": box["recent"], "vs_champs": vs_champs,
            "note": t(r.get("note"), r.get("note_en") or r.get("note")),
            "teams": {tm: sum(v[0] for v in recs.values()) for tm, recs in rec.get("teams", {}).items()},
            "accounts": [{k: a.get(k) for k in ("found", "tier", "lp", "season_wins", "season_losses", "recent_games", "positions")}
                         for a in solo.get("accounts", [])],
            "comfort": sum(1 for v in total.values() if v[0] >= M.COMFORT_MIN), "rows": [row(c) for c in keys]}


def habits_view(h, n_mastery=6, n_builds=5):
    """Champion mastery (all-time points) and, per champion with 2+ recent solo games, the usual first item, boots
    and skill max order, with how many of those games used it."""
    if not h:
        return None
    items = State.builds[1] if State.builds else {}
    name = lambda i: (items.get(str(i)) or {}).get(t("ko", "en")) or str(i)
    top = lambda rows: rows[0] if rows else None
    builds_ = []
    for c, v in sorted(h.get("champs", {}).items(), key=lambda kv: -kv[1]["games"]):
        if v["games"] < 2 or len(builds_) >= n_builds:
            continue
        i1, bt, sk = top(v["item1"]), top(v["boots"]), top(v["skill_max"])
        builds_.append({"key": c, "games": v["games"], "item1": [name(i1[0]), i1[1]] if i1 else None,
                        "boots": [name(bt[0]), bt[1]] if bt else None, "skill_max": sk})
    return {"mastery": [[c, pts] for c, pts, _ in h.get("mastery", [])[:n_mastery]], "builds": builds_,
            "games": h.get("games", 0)}


REBUILDING = threading.Lock()


def rebuild():
    if not REBUILDING.acquire(blocking=False):   # a second click or tab would write the same files at once
        raise ValueError(t("이미 다시 계산하는 중이에요. 끝날 때까지 기다려 주세요.", "Already recalculating. Please wait for it to finish."))
    try:
        saved = M.build()
        plan.build()
    finally:
        REBUILDING.release()
    State.mtime = None
    return {"matches": saved["counts"]["matches"], "evaluation": saved["evaluation"]}


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_api(self, fn):
        try:
            self.send(200, fn())
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
            self.send(400, {"error": str(e)})
        except FileNotFoundError:
            self.send(503, {"error": "No model yet: run `python -m riot.model build`"})
        except SystemExit as e:   # a rebuild that stops on missing data says why instead of dropping the request
            self.send(503, {"error": str(e)})
        except OSError as e:   # e.g. a data file still locked by OneDrive after the retries: answer instead of dropping
            self.send(503, {"error": t(f"데이터 파일을 지금 쓸 수 없어요. 잠시 뒤 다시 눌러 주세요 ({e})",
                                       f"A data file is busy. Try again in a moment ({e})")})

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        with i18n.using(q.get("lang")):   # ?lang=en: English text in the JSON; anything else Korean
            self.route_get(url, q)

    def route_get(self, url, q):
        if url.path == "/":
            self.send(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/api/meta":
            self.handle_api(meta)
        elif url.path == "/api/proof":
            self.handle_api(lambda: proof_page(q.get("game")))
        elif url.path == "/api/team":
            self.handle_api(lambda: team_page(q.get("name", "")))
        elif url.path == "/api/champ":
            self.handle_api(lambda: champ(q.get("key", ""), q.get("pos")))
        elif url.path.startswith("/img/") and url.path.endswith(".png"):
            png = ddragon.champion_image(State.get()[2]["version"], url.path[5:-4])
            self.send(200, png, "image/png") if png else self.send(404, {"error": "no image"})
        elif url.path.startswith("/art/") and url.path.endswith(".jpg"):
            jpg = ddragon.champion_image(State.get()[2]["version"], url.path[5:-4], art=True)
            self.send(200, jpg, "image/jpeg") if jpg else self.send(404, {"error": "no image"})
        elif url.path == "/logo":
            png = team_logo(q.get("team", ""))
            self.send(200, png, "image/png") if png else self.send(404, {"error": "no logo"})
        else:
            self.send(404, {"error": "not found"})

    def do_POST(self):
        size = self.headers.get("Content-Length", "0").strip()
        if not size.isdecimal():
            return self.send(400, {"error": "bad Content-Length"})
        length = int(size) if len(size) < 20 else MAX_BODY + 1   # int() refuses thousands of digits
        if length > MAX_BODY:
            return self.send(413, {"error": "body too large"})
        raw = self.rfile.read(length) or b"{}"
        url = urlparse(self.path)
        try:
            body = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = None   # draft() parses it again and answers 400
        lang = body.get("lang") if isinstance(body, dict) else None
        with i18n.using(lang or parse_qs(url.query).get("lang", [None])[0]):
            if url.path == "/api/draft":
                self.handle_api(lambda: draft(json.loads(raw)))
            elif url.path == "/api/simulate":
                self.handle_api(lambda: simulate(json.loads(raw)))
            elif url.path == "/api/preview":
                self.handle_api(lambda: preview(json.loads(raw)))
            elif url.path == "/api/rebuild":
                self.handle_api(rebuild)
            else:
                self.send(404, {"error": "not found"})

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):   # the browser reloaded or left: not an error
            super().handle_error(request, client_address)


def main():
    server = Server(("127.0.0.1", PORT), Handler)
    print(f"Dashboard: http://127.0.0.1:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
