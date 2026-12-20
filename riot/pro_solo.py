"""Pro players' solo queue habits: per champion the first core item, boots and skill max order they use (Match-V5
timelines of their recent ranked games), and their champion mastery (Champion-Mastery-V4).

Usage: python -m riot.pro_solo --region americas [--games 30]   -> cache/pro_solo_<region>.json (one file per region,
so the three regions can run at once; load() merges them)
Uses the region's routing value (and its platforms for mastery): stop riot.timeline / riot.collect for that region
while this runs, so the two do not share the rate limit. Riot IDs stay in riot/accounts.json (git-ignored).
"""
import argparse
import collections
import json
import urllib.parse

from riot import builds
from riot.collect import SOLO, Riot, api_key
from riot.model import CHAMPS, ROOT
from riot.players import ACCOUNTS, REGION
from riot.timeline import parse_timeline

def out_path(region):
    return ROOT / "cache" / f"pro_solo_{region}.json"


def load():
    """{player: {"mastery", "champs", "games"}} over every region's file (a player with accounts in two regions:
    mastery summed, champion counts added)."""
    out = {}
    for f in sorted((ROOT / "cache").glob("pro_solo_*.json")):
        for name, rec in json.loads(f.read_text(encoding="utf-8")).items():
            if name not in out:
                out[name] = rec
                continue
            cur = out[name]
            pts = collections.Counter({c: n for c, n, _ in cur["mastery"]})
            pts.update({c: n for c, n, _ in rec["mastery"]})
            cur["mastery"] = [[c, n, None] for c, n in pts.most_common(15)]
            cur["champs"].update({c: v for c, v in rec["champs"].items() if c not in cur["champs"]})
            cur["games"] += rec["games"]
    return out


def summarise(games, kind):
    """games: [(champion, skills, items)] of one player -> {champion: {games, item1, boots, skill_max}} with counts."""
    out = {}
    by = collections.defaultdict(list)
    for champ, skills, items in games:
        by[champ].append((skills, items))
    for champ, rows in by.items():
        c = {"item1": collections.Counter(), "boots": collections.Counter(), "skill_max": collections.Counter()}
        for skills, items in rows:
            first, _, boots = builds.core(items, kind)
            for k, v in (("item1", first), ("boots", boots), ("skill_max", builds.skill_max(skills))):
                if v is not None:
                    c[k][v] += 1
        out[champ] = {"games": len(rows), **{k: v.most_common(3) for k, v in c.items()}}
    return out


def mastery(riot, platform, puuid, by_id):
    rows = riot.get(f"https://{platform}.api.riotgames.com/lol/champion-mastery/v4/champion-masteries/by-puuid/{puuid}/top?count=15") or []
    return [[by_id.get(r["championId"], str(r["championId"])), r["championPoints"], r.get("lastPlayTime")] for r in rows]


def player(riot, accounts, games, by_id):
    """All found accounts of one player -> (mastery summed per champion, [(champion, skills, items)])."""
    points, last, played = collections.Counter(), {}, []
    for a in accounts:
        region = REGION[a["platform"]]
        name, tag = a["riot_id"].rsplit("#", 1)
        q = urllib.parse.quote
        acc = riot.get(f"https://{region}.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{q(name)}/{q(tag)}")
        if not acc:
            continue
        puuid = acc["puuid"]
        for champ, pts, when in mastery(riot, a["platform"], puuid, by_id):
            points[champ] += pts
            last[champ] = max(last.get(champ) or 0, when or 0)
        base = f"https://{region}.api.riotgames.com/lol/match/v5/matches"
        for mid in riot.get(f"{base}/by-puuid/{puuid}/ids?queue={SOLO}&type=ranked&count={games}") or []:
            m = riot.get(f"{base}/{mid}")
            p = m and next((x for x in m["info"]["participants"] if x["puuid"] == puuid), None)
            if not p or m["info"].get("gameDuration", 0) < 900:
                continue
            tl = riot.get(f"{base}/{mid}/timeline")
            parsed = tl and parse_timeline(mid, tl)
            if not parsed:
                continue
            row = parsed[0][p["participantId"] - 1]
            played.append((by_id.get(p["championId"], p["championName"]), row[4], row[5]))
    return [[c, n, last.get(c)] for c, n in points.most_common(15)], played


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", choices=sorted(set(REGION.values())), required=True)
    ap.add_argument("--games", type=int, default=30)
    args = ap.parse_args()
    by_id = {int(i): c["key"] for i, c in json.loads(CHAMPS.read_text(encoding="utf-8"))["champions"].items()}
    kind = builds.finished(builds.item_names())
    known = json.loads(ACCOUNTS.read_text(encoding="utf-8")) if ACCOUNTS.exists() else {}
    riot = Riot(api_key())
    for name, accounts in known.items():
        mine = [a for a in accounts if REGION.get(a["platform"]) == args.region]
        if not mine:
            continue
        points, played = player(riot, mine, args.games, by_id)
        path = out_path(args.region)
        out = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if not points and not played and name in out:
            continue   # an expired key looks like nothing found: keep the last good record
        out[name] = {"mastery": points, "champs": summarise(played, kind), "games": len(played)}
        path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")   # saved per player
        print(f"[{args.region}] {name}: {len(played)} games, {len(points)} mastery rows", flush=True)


if __name__ == "__main__":
    main()
