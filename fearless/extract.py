"""Extract every pick/ban from the GRID LoL feeds into one table.

Output: cache/drafts.csv (derived from licensed data, git-ignored).
One row per draft action, joined with game metadata and the player who
played each picked champion.

Usage:
    set STL_DATA_DIR=<path to stl-hackathon-2026-grid-starter>   (or that line in .env)
    python -m fearless.extract
"""
import csv
import json
import pathlib
from concurrent.futures import ProcessPoolExecutor

import zstandard

from fearless import setting

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = pathlib.Path(setting("STL_DATA_DIR") or ROOT.parent / "stl-hackathon-2026-grid-starter")
OUT = ROOT / "cache" / "drafts.csv"

FIELDS = [
    "series_id", "event", "stage", "game_id", "game_number", "patch", "started_at",
    "seq", "action", "team_id", "team_name", "side", "champion", "player",
    "won",
]


def read_meta():
    if not (DATA_DIR / "meta" / "games.csv").exists():
        raise SystemExit(f"GRID data not found in {DATA_DIR}: clone it and set STL_DATA_DIR (see README)")
    games, roster = {}, {}
    with open(DATA_DIR / "meta" / "games.csv", encoding="utf-8") as f:
        for g in csv.DictReader(f):
            if g["title"] != "lol" or g["session_valid"] != "True":
                continue
            games[g["game_id"]] = g
    with open(DATA_DIR / "meta" / "rosters.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["title"] == "lol":
                roster[(r["game_id"], r["team_id"], r["character_name"])] = r["player_name"].strip()
    series = {}
    with open(DATA_DIR / "lol" / "series.csv", encoding="utf-8") as f:
        for s in csv.DictReader(f):
            series[s["series_id"]] = s
    return games, roster, series


def draft_actions(path):
    """Yield (game_id, seq, action, team_id, team_name, side, champion), applying undo events."""
    actions = {}
    with zstandard.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if "-character" not in line:
                continue
            env = json.loads(line)
            for e in env["events"]:
                t = e["type"]
                if not t.startswith("team-") or not t.endswith("-character"):
                    continue
                verb = t[len("team-"):-len("-character")]
                undo = verb.startswith("!")
                verb = verb.lstrip("!")
                if verb not in ("picked", "banned"):
                    continue
                games = (e.get("seriesStateDelta") or {}).get("games") or []
                if not games:
                    continue
                g = games[0]
                game_id = g["id"]
                for da in g.get("draftActions") or []:
                    key = (game_id, da["id"])
                    if undo:
                        actions.pop(key, None)
                        continue
                    actor = e["actor"]["state"]
                    actions[key] = (
                        game_id,
                        int(da.get("sequenceNumber") or 0),
                        "pick" if verb == "picked" else "ban",
                        actor.get("id"),
                        actor.get("name", "").strip(),
                        actor.get("side", ""),
                        e["target"]["state"]["name"],
                    )
    return list(actions.values())


def process(args):
    series_id, path = args
    try:
        return series_id, draft_actions(path)
    except Exception as exc:  # a broken file should not stop the whole run
        return series_id, exc


def main():
    games, roster, series = read_meta()
    jobs = [(sid, DATA_DIR / s["file"]) for sid, s in series.items()]
    OUT.parent.mkdir(exist_ok=True)
    rows, errors = [], []
    with ProcessPoolExecutor() as pool:
        for sid, result in pool.map(process, jobs, chunksize=8):
            if isinstance(result, Exception):
                errors.append((sid, result))
                continue
            s = series[sid]
            for game_id, seq, action, team_id, team_name, side, champ in result:
                g = games.get(game_id)
                if g is None:  # rolled-back, invalid or second-session game
                    continue
                # The feed's team side can lag behind a side swap between games,
                # so take the side from the game's own metadata.
                meta_side = {g["team1_id"]: g["team1_side"], g["team2_id"]: g["team2_side"]}
                side = meta_side.get(team_id, side)
                rows.append({
                    "series_id": sid, "event": s["event"], "stage": s["stage"],
                    "game_id": game_id, "game_number": g["game_number"], "patch": g["patch"],
                    "started_at": g["started_at"], "seq": seq, "action": action,
                    "team_id": team_id, "team_name": team_name, "side": side, "champion": champ,
                    "player": roster.get((game_id, team_id, champ), "") if action == "pick" else "",
                    "won": int(g["winner_team_id"] == team_id),
                })
    if not rows:   # keep the last good extract instead of replacing it with an empty file
        raise SystemExit(f"no drafts extracted ({len(errors)} series failed, e.g. {errors[:1]})")
    rows.sort(key=lambda r: (r["started_at"], r["game_id"], r["seq"]))
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} draft actions from {len({r['game_id'] for r in rows})} games -> {OUT}")
    for sid, exc in errors:
        print("error", sid, exc)


if __name__ == "__main__":
    main()
