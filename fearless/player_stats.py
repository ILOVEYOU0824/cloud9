"""Per-player box score per game from the GRID LoL feeds: kills, deaths, assists, gold earned at 15 minutes
(game clock, pauses excluded) and at the end. Used for lane duels ("how did they do against each other").

Output: cache/player_games.csv (derived from licensed data, git-ignored). One row per player per game.

Usage:
    set STL_DATA_DIR=<path to stl-hackathon-2026-grid-starter>
    python -m fearless.player_stats
"""
import collections
import csv
import json
from concurrent.futures import ProcessPoolExecutor

import zstandard

from fearless.extract import DATA_DIR, ROOT, read_meta
from fearless.macro import when

OUT = ROOT / "cache" / "player_games.csv"
FIELDS = ["game_id", "player", "team_id", "kills", "deaths", "assists", "gold15", "gold"]
AT = 900   # seconds of game time for the lane-phase gold snapshot


def game_stats(path):
    """{game_id: {player id: stats}}. Every counter in the feed is cumulative, so the largest value seen is the total."""
    games = {}
    current = None
    with zstandard.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            env = json.loads(line)
            for e in env["events"]:
                delta_games = (e.get("seriesStateDelta") or {}).get("games") or []
                if delta_games:
                    current = delta_games[0].get("id", current)
                if current is None:
                    continue
                g = games.setdefault(current, {"base": 0.0, "since": None, "started": False, "players": {},
                                               "assists": {}})
                now = when(env["occurredAt"])
                clock = delta_games[0].get("clock") or {} if delta_games else {}
                ty = e["type"]
                if ty == "game-set-gameClock" and "currentSeconds" in clock:
                    g["base"], g["since"] = float(clock["currentSeconds"]), (now if g["since"] else None)
                elif ty == "game-started-gameClock":
                    g["started"] = True
                    g["since"] = g["since"] or now
                elif ty == "game-stopped-gameClock" and g["since"]:
                    g["base"] += (now - g["since"]).total_seconds()
                    g["since"] = None
                if not g["started"]:
                    continue
                t = g["base"] + ((now - g["since"]).total_seconds() if g["since"] else 0.0)
                for who in (e.get("actor") or {}, e.get("target") or {}):
                    st = who.get("state") or {}
                    if who.get("type") != "player" or not st.get("teamId"):
                        continue
                    gs = st.get("game") or {}
                    p = g["players"].setdefault(st["id"], {"name": st.get("name", ""), "team": st["teamId"],
                                                           "kills": 0, "deaths": 0, "gold": 0, "gold15": 0})
                    for k in ("kills", "deaths"):
                        p[k] = max(p[k], gs.get(k) or 0)
                    money = gs.get("totalMoneyEarned") or 0
                    p["gold"] = max(p["gold"], money)
                    if t <= AT:
                        p["gold15"] = max(p["gold15"], money)
                    # Assists live on the killer: how many of their kills each teammate helped with (cumulative).
                    for a in gs.get("killAssistsReceivedFromPlayer") or []:
                        key = (st["id"], a["playerId"])
                        g["assists"][key] = max(g["assists"].get(key, 0), a.get("killAssistsReceived") or 0)
    return games


def process(args):
    series_id, path = args
    try:
        return series_id, game_stats(path)
    except Exception as exc:  # a broken file should not stop the whole run
        return series_id, exc


def rows_for(gid, g):
    assists = collections.Counter()
    for (_, helper), n in g["assists"].items():
        assists[helper] += n
    return [{"game_id": gid, "player": p["name"].strip(), "team_id": p["team"], "kills": p["kills"], "deaths": p["deaths"],
             "assists": assists[pid], "gold15": p["gold15"], "gold": p["gold"]} for pid, p in g["players"].items()]


def main():
    games, roster, series = read_meta()
    jobs = [(sid, DATA_DIR / s["file"]) for sid, s in series.items()]
    rows, errors = [], []
    with ProcessPoolExecutor() as pool:
        for sid, result in pool.map(process, jobs, chunksize=4):
            if isinstance(result, Exception):
                errors.append((sid, result))
                continue
            for gid, g in result.items():
                if gid in games and len(g["players"]) == 10:
                    rows += rows_for(gid, g)
    if not rows:   # keep the last good file
        raise SystemExit(f"no player stats extracted ({len(errors)} series failed, e.g. {errors[:1]})")
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} player-games -> {OUT}; {len(errors)} files failed")
    for sid, exc in errors[:5]:
        print(" ", sid, exc)


if __name__ == "__main__":
    main()
