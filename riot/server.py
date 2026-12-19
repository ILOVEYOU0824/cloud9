"""Local web dashboard for the draft model.

Usage: python -m riot.server   then open http://127.0.0.1:8765
"""
import json
import pathlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from riot import comp
from riot import model as M

WEB = M.ROOT / "web"
PORT = 8765
MAX_BODY = 10_000
GOAL_BONUS = 0.015   # win-probability credit per point a pick adds to the team's comp goal or fixes a weakness


class State:
    lock = threading.Lock()
    mtime = None
    model = drafter = saved = champs = prof = None

    @classmethod
    def get(cls):
        """Reload model.json whenever `build` has rewritten it."""
        with cls.lock:
            mtime = M.MODEL.stat().st_mtime if M.MODEL.exists() else None
            if mtime != cls.mtime:
                cls.model, cls.saved = M.load_model() if mtime else (None, None)
                # Tournament drafts use pro games on top of solo queue; champion pages show solo queue.
                cls.drafter = M.draft_model(cls.model, cls.saved) if mtime else None
                cls.champs = json.loads(M.CHAMPS.read_text(encoding="utf-8"))
                cls.prof = comp.profiles()
                cls.mtime = mtime
            return cls.model, cls.saved, cls.champs

    @classmethod
    def need_model(cls):
        model, saved, champs = cls.get()
        if model is None:
            raise FileNotFoundError
        return model, saved, champs


def meta():
    model, saved, champs = State.get()
    base = model.c["base"] if model else {}
    out = []
    for c in champs["champions"].values():
        roles = {p: base[f"{c['key']}|{p}"] for p in M.POSITIONS if f"{c['key']}|{p}" in base}
        out.append({"key": c["key"], "ko": c["ko"], "en": c["en"], "roles": roles})
    out.sort(key=lambda c: c["ko"])
    return {"version": champs["version"], "positions": M.POSITIONS, "pos_ko": M.POS_KO,
            "matches": model.c["matches"] if model else 0,
            "patches": saved["patches"] if saved else None,
            "evaluation": saved["evaluation"] if saved else None,
            "pro": {"games": saved["pro"]["games"], "evaluation": saved["pro"]["evaluation"]["with_comfort"]}
                   if saved and saved.get("pro") else None,
            "teams": teams_list(saved), "comfort_min": M.COMFORT_MIN,
            "goals": [{"key": a, "ko": comp.COMP_KO[a]} for a in comp.ARCHETYPES],
            "min_show": M.MIN_SHOW, "order": M.ORDER, "champions": out}


def teams_list(saved):
    teams = (saved or {}).get("pro", {}).get("teams", {})
    return sorted(({"name": n, "league": t["league"], "last": t["last"][:10],
                    "roster": {p: r["player"] for p, r in t["roster"].items()}} for n, t in teams.items()),
                  key=lambda t: (t["league"], t["name"].lower()))


def champ(key, pos):
    model, saved, champs = State.need_model()
    keys = {c["key"] for c in champs["champions"].values()}
    if key not in keys or (pos and pos not in M.POSITIONS):
        raise ValueError("unknown champion or position")
    roles = {p: model.c["base"].get(f"{key}|{p}", [0, 0]) for p in M.POSITIONS}
    pos = pos or max(roles, key=lambda p: roles[p][0])
    g, w = roles[pos]
    n = model.c["matches"]
    rows = model.matchups(key, pos)
    as_rows = lambda rs: [{"key": o, "games": og, "wr": wr, "ci": M.wilson(round(wr * og), og)}
                          for o, og, wr, _ in rs[:10]]
    return {"key": key, "pos": pos, "roles": roles, "games": g, "wr": w / g if g else None,
            "ci": M.wilson(w, g),
            "pick_rate": g / n, "ban_rate": saved["bans"].get(key, 0) / n,
            "pro": pro_stats(saved, key),
            "counters": as_rows([r for r in rows if r[3] < 0]),
            "easy": as_rows([r for r in rows[::-1] if r[3] > 0])}


def pro_stats(saved, key):
    """How pro teams treat this champion in the GRID games."""
    if not saved.get("pro"):
        return None
    picks, wins, bans, first = saved["pro"]["stats"].get(key, [0, 0, 0, 0])
    n = saved["pro"]["games"]
    return {"games": n, "picks": picks, "wr": wins / picks if picks else None, "ci": M.wilson(wins, picks),
            "bans": bans, "presence": (picks + bans) / n, "first_phase": first / (picks + bans) if picks + bans else None}


def draft(body):
    _, saved, _ = State.need_model()
    model, champs = State.drafter, State.champs
    teams = saved.get("pro", {}).get("teams", {})
    keys = {c["key"] for c in champs["champions"].values()}

    actions, locked = body.get("actions", []), body.get("locked", [])
    if not all(isinstance(x, list) and all(k in keys for k in x) for x in (actions, locked)):
        raise ValueError("unknown champion")
    if len(set(actions)) != len(actions) or set(actions) & set(locked):
        raise ValueError("a champion can be picked or banned only once, and not if Fearless-locked")
    roles = {}
    for side in ("blue", "red"):
        fixed = (body.get("roles") or {}).get(side) or {}
        if not isinstance(fixed, dict) or any(k not in keys or p not in M.POSITIONS for k, p in fixed.items()):
            raise ValueError("bad roles")
        roles[side] = fixed
    rosters = {}
    for side, name in (body.get("teams") or {}).items():
        if side not in ("blue", "red") or (name and name not in teams):
            raise ValueError("unknown team")
        if name:
            rosters[side] = teams[name]["roster"]
    goals = body.get("goals") or {}
    if any(side not in ("blue", "red") or (g and g not in comp.ARCHETYPES) for side, g in goals.items()):
        raise ValueError("unknown comp goal")
    pools = {side: {p: r["champs"] for p, r in roster.items()} for side, roster in rosters.items()}
    state, advice = model.advise(body.get("first", "blue"), actions, locked, roles, top=25, pools=pools)
    assign = {side: model.assignments(state[side + "_picks"], roles[side])[0][1] for side in ("blue", "red")}
    players = {side: {c: {"player": rosters[side][p]["player"], "games": rosters[side][p]["champs"].get(c, 0)}
                      for p, c in assign[side].items()} for side in rosters}
    prof = State.prof
    teams_now = {side: comp.team(state[side + "_picks"], prof) for side in ("blue", "red")}
    # A comp goal the coach picked, else what the draft is already becoming.
    goal = {side: goals.get(side) or teams_now[side]["identity"] for side in ("blue", "red")}
    if advice:
        explain(advice, state, model, roles, rosters, teams_now, goal)
    taken = set(actions) | set(locked)
    return {"state": state, "advice": advice,
            "blue_win": model.draft_win(state["blue_picks"], state["red_picks"], roles, pools),
            "roles": {side: {c: p for p, c in assign[side].items()} for side in assign},
            "players": players,
            "comp": {side: comp_view(teams_now[side], teams_now[M.other(side)], goal[side], side in goals and goals[side])
                     for side in ("blue", "red")},
            "pools": {side: pool_view(roster, taken, set(locked)) for side, roster in rosters.items()}}


def explain(advice, state, model, roles, rosters, teams_now, goal):
    """Add reasons to each recommendation, nudge picks toward the comp goal, keep the top 10."""
    side = state["next"]["side"]
    actor = side if advice["action"] == "pick" else M.other(side)   # whose draft the champion would join
    before, picks = teams_now[actor], state[actor + "_picks"]
    for r in advice["rows"]:
        after = comp.team(picks + [r["key"]], State.prof)
        r["why"] = comp.gains(before, after)
        g = goal[actor]
        r["fit"] = (after["archetypes"][g] - before["archetypes"][g] if g else 0) \
            + ("앞라인 보강" in r["why"]) + ("피해 유형 균형" in r["why"])
        if actor in rosters:
            pos = {c: p for p, c in model.assignments(picks + [r["key"]], roles[actor])[0][1].items()}[r["key"]]
            pl = rosters[actor][pos]
            r["player"] = {"name": pl["player"], "games": pl["champs"].get(r["key"], 0)}
    if advice["action"] == "pick":
        base = lambda r: r["after_reply"] if r["after_reply"] is not None else r["win"]
        advice["rows"].sort(key=lambda r: -(base(r) + GOAL_BONUS * r["fit"]))
    advice["rows"] = advice["rows"][:10]
    advice["goal"] = goal[actor]


def comp_view(mine, theirs, goal, chosen):
    return {"archetypes": [{"key": a, "ko": comp.KO[a], "score": mine["archetypes"][a]} for a in comp.ARCHETYPES],
            "identity": comp.COMP_KO.get(mine["identity"]), "goal": goal, "goal_chosen": bool(chosen),
            "frontline": mine["frontline"], "ap": mine["ap"], "curve": mine["curve"],
            "warnings": comp.warnings(mine, theirs)}


def pool_view(roster, taken, locked):
    """Per player: champions still open to them, and comfort picks Fearless has already taken away."""
    out = []
    for pos in M.POSITIONS:
        r = roster.get(pos)
        if not r:
            continue
        ranked = sorted(r["champs"].items(), key=lambda kv: -kv[1])
        out.append({"pos": pos, "player": r["player"],
                    "open": [{"key": c, "games": g} for c, g in ranked if c not in taken][:6],
                    "comfort_left": sum(1 for c, g in ranked if g >= M.COMFORT_MIN and c not in taken),
                    "comfort_gone": [{"key": c, "games": g} for c, g in ranked if g >= M.COMFORT_MIN and c in locked]})
    return out


def rebuild():
    saved = M.build()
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

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/":
            self.send(200, (WEB / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif url.path == "/api/meta":
            self.handle_api(meta)
        elif url.path == "/api/champ":
            self.handle_api(lambda: champ(q.get("key", ""), q.get("pos")))
        else:
            self.send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_BODY:
            return self.send(413, {"error": "body too large"})
        raw = self.rfile.read(length) or b"{}"
        if self.path == "/api/draft":
            self.handle_api(lambda: draft(json.loads(raw)))
        elif self.path == "/api/rebuild":
            self.handle_api(rebuild)
        else:
            self.send(404, {"error": "not found"})

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Dashboard: http://127.0.0.1:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
