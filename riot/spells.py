"""Who takes Teleport and how often they use it, per champion and lane, from a sample of the stored solo queue games.

cache/riot.sqlite keeps no summoner spells, so this re-reads Match-V5 match details for the newest stored games of
one region (summoner1Id/2Id, summoner1Casts/2Casts, challenges.teleportTakedowns) and writes per champion-lane
counts to cache/spells_<region>.json (load() merges the regions). Teleport is summoner spell 12.

Usage: python -m riot.spells --region asia [--games 2500]
Uses the region's routing value: stop riot.timeline for that region while this runs (shared rate limit).
"""
import argparse
import collections
import json
import sqlite3

from riot.collect import DB, Riot, api_key
from riot.model import CHAMPS, ROOT, read_snapshot
from riot.timeline import PREFIX

TELEPORT = 12


def out_path(region):
    return ROOT / "cache" / f"spells_{region}.json"


def add(counts, match, by_id):
    """One match's participants into {"CHAMP|POS": [games, teleport takers, teleport casts, teleport takedowns]}."""
    for p in match["info"]["participants"]:
        pos = p.get("teamPosition")
        if not pos:
            continue
        key = f"{by_id.get(p['championId'], p.get('championName'))}|{pos}"
        c = counts.setdefault(key, [0, 0, 0, 0])
        c[0] += 1
        for slot in ("1", "2"):
            if p.get(f"summoner{slot}Id") == TELEPORT:
                c[1] += 1
                c[2] += p.get(f"summoner{slot}Casts", 0)
                c[3] += (p.get("challenges") or {}).get("teleportTakedowns", 0)


def load():
    """{"CHAMP|POS": [games, takers, casts, takedowns]} over every region's file, or the committed summary without them."""
    out = collections.defaultdict(lambda: [0, 0, 0, 0])
    for f in sorted((ROOT / "cache").glob("spells_*.json")):
        for k, v in json.loads(f.read_text(encoding="utf-8"))["counts"].items():
            out[k] = [a + b for a, b in zip(out[k], v)]
    return dict(out) or (read_snapshot() or {}).get("spells") or {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", choices=sorted(PREFIX), required=True)
    ap.add_argument("--games", type=int, default=2500)
    args = ap.parse_args()
    by_id = {int(i): c["key"] for i, c in json.loads(CHAMPS.read_text(encoding="utf-8"))["champions"].items()}
    path = out_path(args.region)
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"done": [], "counts": {}}
    done = set(saved["done"])
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, timeout=120)
    marks = ",".join("?" * len(PREFIX[args.region]))
    ids = [m for (m,) in db.execute(f"select match_id from matches where substr(match_id, 1, instr(match_id, '_') - 1) in ({marks})"
                                    " order by created desc limit ?", (*PREFIX[args.region], args.games))]
    riot = Riot(api_key())
    for i, mid in enumerate(ids, 1):
        if mid in done:
            continue
        m = riot.get(f"https://{args.region}.api.riotgames.com/lol/match/v5/matches/{mid}")
        if m:   # nothing back (an expired key, an outage): left for the next run
            add(saved["counts"], m, by_id)
            saved["done"].append(mid)
        if i % 50 == 0 or i == len(ids):   # saved in batches: a stop loses at most 50 games
            path.write_text(json.dumps(saved), encoding="utf-8")
            print(f"[{args.region}] {i}/{len(ids)} games", flush=True)


if __name__ == "__main__":
    main()
