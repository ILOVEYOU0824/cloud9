"""Early-game macro per team per game from the GRID LoL feeds: where the jungler starts, first blood, void grubs,
first dragon, Rift Herald and first tower, each with its game-clock time, and the game's length.

Output: cache/macro.csv (derived from licensed data, git-ignored). One row per team per game.
Also cache/flow_games.json: per game the timed, placed events (kills, objectives, towers) the game-flow preview reads.

Usage:
    set STL_DATA_DIR=<path to stl-hackathon-2026-grid-starter>
    python -m fearless.macro
"""
import collections
import csv
import datetime
import json
from concurrent.futures import ProcessPoolExecutor

import zstandard

from fearless.extract import DATA_DIR, ROOT, read_meta

OUT = ROOT / "cache" / "macro.csv"
FLOW = ROOT / "cache" / "flow_games.json"
# Monster -> event kind in flow_games.json; dragons keep their element ("dragon:Mountain").
# Ultimates that move a champion across the map to join a fight (like Teleport): kept as "ult:<champion>" events.
JOIN_ULTS = {"shen-r": "Shen", "twisted-fate-r": "TwistedFate", "galio-r": "Galio", "pantheon-r": "Pantheon",
             "nocturne-r": "Nocturne", "ryze-r": "Ryze", "taliyah-r": "Taliyah"}
SLAY = {"VoidGrub": "grub", "RiftHerald": "herald", "Baron": "baron", "ElderDragon": "elder",
        "RiftScuttlerTop": "scuttle", "RiftScuttlerBot": "scuttle"}
FIELDS = ["game_id", "team_id", "team_name", "side", "won", "jungler", "jungle_start", "first_scuttle",
          "first_blood", "first_blood_s", "grubs", "first_dragon", "first_dragon_s", "herald", "first_tower", "first_tower_s", "length_s"]
# Jungle monsters a jungler takes (smite targets): the player with most of these in a team is its jungler.
MONSTER = ("player-killed-BTierNPC", "player-killed-ATierNPC", "player-killed-STierNPC")
DRAGONS = ("slayMountainDrake", "slayOceanDrake", "slayCloudDrake", "slayInfernalDrake", "slayHextechDrake", "slayChemtechDrake")


def when(s):
    return datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))


def side_of(pos):
    """Summoner's Rift: blue base bottom-left, red base top-right; the river runs along the other diagonal."""
    return "top" if pos["y"] > pos["x"] else "bot"


def game_rows(path):
    """{game_id: per-team facts}. Game time follows the game clock: it stops while the game is paused."""
    games = {}

    def game(gid):
        return games.setdefault(gid, {"clock": None, "base": 0.0, "since": None, "teams": {}, "players": {}, "monsters": collections.Counter(),
                                      "level2": {}, "first": {}, "grubs": collections.Counter(), "herald": collections.Counter(),
                                      "events": [], "structures": set()})
    current = None
    with zstandard.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            env = json.loads(line)
            for e in env["events"]:
                ty = e["type"]
                delta_games = (e.get("seriesStateDelta") or {}).get("games") or []
                if delta_games:
                    current = delta_games[0].get("id", current)
                if current is None:
                    continue
                g = game(current)
                now = when(env["occurredAt"])
                clock = delta_games[0].get("clock") or {} if delta_games else {}
                if ty == "game-set-gameClock" and "currentSeconds" in clock:
                    g["base"], g["since"] = float(clock["currentSeconds"]), (now if g["since"] else None)
                elif ty == "game-started-gameClock":
                    g["clock"] = g["clock"] or now
                    g["since"] = g["since"] or now
                elif ty == "game-stopped-gameClock" and g["since"]:
                    g["base"] += (now - g["since"]).total_seconds()
                    g["since"] = None
                if g["clock"] is None:
                    continue
                t = g["base"] + ((now - g["since"]).total_seconds() if g["since"] else 0.0)
                actor = e.get("actor") or {}
                st = actor.get("state") or {}
                if actor.get("type") == "player" and st.get("teamId"):
                    pid, team = st["id"], st["teamId"]
                    g["players"][pid] = (team, st.get("name", ""), st.get("side", ""))
                    g["teams"].setdefault(team, st.get("side", ""))
                    pos = (st.get("game") or {}).get("position")
                    if ty == "player-completed-increaseLevel" and pid not in g["level2"] and pos:
                        g["level2"][pid] = (t, pos)
                    if ty in MONSTER:
                        g["monsters"][pid] += 1
                    target = (e.get("target") or {}).get("id", "")
                    flow_event(g, ty, t, st.get("side", ""), pos, e.get("target") or {})
                    def first(key):
                        g["first"].setdefault(key, (team, t))
                    if ty == "player-killed-player":
                        first("blood")
                    elif ty.startswith("player-completed-slayRiftScuttler"):
                        first("scuttle")
                    elif ty == "player-completed-slayVoidGrub":
                        g["grubs"][team] += 1
                    elif ty == "player-completed-slayRiftHerald":
                        g["herald"][team] += 1
                    elif ty.startswith("player-completed-") and ty[len("player-completed-"):] in DRAGONS:
                        first("dragon")
                    elif ty in ("player-destroyed-tower",):
                        first("tower")
                if actor.get("type") == "team" and ty == "team-won-game":
                    g["winner"], g["end"] = actor.get("id"), t   # game length on the game clock, pauses excluded
                if actor.get("type") == "team" and ty == "team-destroyed-tower":   # minions took it, no player last hit
                    g["first"].setdefault("tower", (actor.get("id"), t))
                if actor.get("type") == "team" and ty in ("team-destroyed-tower", "team-destroyed-fortifier"):
                    flow_event(g, ty.replace("team-", "player-"), t, g["teams"].get(actor.get("id"), ""), None,
                               e.get("target") or {})
    return games


def flow_event(g, ty, t, side, pos, target):
    """Kills (placed where the victim died), monsters and structures, as [seconds, kind, side, x, y]."""
    kind = None
    if ty == "player-used-ability" and target.get("id") in JOIN_ULTS:
        kind = "ult:" + JOIN_ULTS[target["id"]]
    elif ty == "player-killed-player":
        kind = "kill"
        pos = (((target.get("state") or {}).get("game") or {}).get("position")) or pos
    elif ty.startswith("player-completed-slay"):
        name = ty[len("player-completed-slay"):]
        kind = SLAY.get(name) or ("dragon:" + name[:-5] if name in [d[4:] for d in DRAGONS]
                                  else "atakhan" if "Atakhan" in name else None)
    elif ty in ("player-destroyed-tower", "player-destroyed-fortifier") and target.get("id") not in g["structures"]:
        g["structures"].add(target.get("id"))   # the player and the team event both report a structure
        kind = target.get("id")                 # e.g. "red-turret-top-1", "blue-inhibitor-mid"
    if kind and side in ("blue", "red"):
        g["events"].append([round(t), kind, side[0], round(pos["x"]) if pos else None, round(pos["y"]) if pos else None])


def process(args):
    series_id, path = args
    try:
        return series_id, game_rows(path)
    except Exception as exc:  # a broken file should not stop the whole run
        return series_id, exc


def rows_for(gid, g, names):
    out = []
    for team, side in g["teams"].items():
        mine = [pid for pid, (tm, *_) in g["players"].items() if tm == team]
        jungler = max(mine, key=lambda pid: g["monsters"][pid], default=None)
        if jungler and not g["monsters"][jungler]:   # no monster kills: no jungler to guess
            jungler = None
        lv = g["level2"].get(jungler)
        f = lambda k: g["first"].get(k, (None, None))
        sec = lambda k: round(f(k)[1]) if f(k)[0] == team else ""
        out.append({"game_id": gid, "team_id": team, "team_name": names.get(team, ""), "side": side,
                    "won": int(g.get("winner") == team) if g.get("winner") else "",
                    "jungler": g["players"][jungler][1] if jungler else "",
                    "jungle_start": side_of(lv[1]) if lv and lv[0] < 150 else "",   # level 2 after the first camp
                    "first_scuttle": int(f("scuttle")[0] == team), "first_blood": int(f("blood")[0] == team),
                    "first_blood_s": sec("blood"), "grubs": g["grubs"][team],
                    "first_dragon": int(f("dragon")[0] == team), "first_dragon_s": sec("dragon"),
                    "herald": g["herald"][team], "first_tower": int(f("tower")[0] == team), "first_tower_s": sec("tower"),
                    "length_s": round(g["end"]) if g.get("end") else ""})
    return out


def main():
    games, roster, series = read_meta()
    jobs = [(sid, DATA_DIR / s["file"]) for sid, s in series.items()]
    names, started = {}, {}
    with open(ROOT / "cache" / "drafts.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            names[r["team_id"]] = r["team_name"]
            started[r["game_id"]] = r["started_at"]
    flow = []
    rows, errors = [], []
    with ProcessPoolExecutor() as pool:
        for sid, result in pool.map(process, jobs, chunksize=4):
            if isinstance(result, Exception):
                errors.append((sid, result))
                continue
            for gid, g in result.items():
                if gid in games and g["clock"] is not None and len(g["teams"]) == 2:
                    rows += rows_for(gid, g, names)
                    if g.get("winner") and g.get("end"):
                        flow.append({"game": gid, "started": started.get(gid, ""), "end": round(g["end"]),
                                     "teams": {side: names.get(tm, "") for tm, side in g["teams"].items()},
                                     "winner": g["teams"].get(g["winner"], ""), "events": g["events"]})
    if not rows:   # keep the last good file
        raise SystemExit(f"no game events extracted ({len(errors)} series failed, e.g. {errors[:1]})")
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    FLOW.write_text(json.dumps(flow, separators=(",", ":")), encoding="utf-8")
    print(f"{len(rows)} team-games -> {OUT}; {len(flow)} game flows -> {FLOW}; {len(errors)} files failed")
    for sid, exc in errors[:5]:
        print(" ", sid, exc)


if __name__ == "__main__":
    main()
