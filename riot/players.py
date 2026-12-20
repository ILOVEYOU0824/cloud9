"""Solo queue form of the players in riot/roster.json: rank, and record per champion over recent ranked games.

Usage: python -m riot.players [--games 60]   -> cache/players.json
Uses the same routing values as riot.collect: stop the collector for a region while this runs there,
so the two do not share that region's rate limit.
"""
import argparse
import collections
import json
import urllib.parse

from riot.collect import SOLO, Riot, api_key
from riot.model import CHAMPS, ROOT

ROSTER = ROOT / "riot" / "roster.json"
# {player name: [{"platform", "riot_id", "how"}]}: pro players' solo queue Riot IDs stay on this machine (git-ignored),
# since the hackathon data license forbids combining GRID data with other data to identify individuals publicly.
ACCOUNTS = ROOT / "riot" / "accounts.json"
OUT = ROOT / "cache" / "players.json"
REGION = {"na1": "americas", "br1": "americas", "la1": "americas", "la2": "americas",
          "kr": "asia", "jp1": "asia", "euw1": "europe", "eun1": "europe", "tr1": "europe"}


def account_form(riot, platform, riot_id, games, by_id):
    region = REGION[platform]
    name, tag = riot_id.rsplit("#", 1)
    q = urllib.parse.quote
    acc = riot.get(f"https://{region}.api.riotgames.com/riot/account/v1/accounts/by-riot-id/{q(name)}/{q(tag)}")
    if not acc:
        return {"platform": platform, "riot_id": riot_id, "found": False}
    puuid = acc["puuid"]
    entries = riot.get(f"https://{platform}.api.riotgames.com/lol/league/v4/entries/by-puuid/{puuid}") or []
    solo = next((e for e in entries if e.get("queueType") == "RANKED_SOLO_5x5"), None)
    base = f"https://{region}.api.riotgames.com/lol/match/v5/matches"
    ids = riot.get(f"{base}/by-puuid/{puuid}/ids?queue={SOLO}&type=ranked&count={games}") or []
    champs = collections.defaultdict(lambda: [0, 0, 0, 0, 0])   # games, wins, kills, deaths, assists
    positions = collections.Counter()   # checks the account is really that pro: a top laner plays top
    last = None
    for mid in ids:
        m = riot.get(f"{base}/{mid}")
        if not m:
            continue
        p = next((x for x in m["info"]["participants"] if x["puuid"] == puuid), None)
        if p is None or m["info"].get("gameDuration", 0) < 300:
            continue
        positions[p.get("teamPosition") or "?"] += 1
        c = champs[by_id.get(p["championId"], p["championName"])]
        for i, v in enumerate((1, int(p["win"]), p["kills"], p["deaths"], p["assists"])):
            c[i] += v
        last = max(last or 0, m["info"]["gameCreation"])
    return {"platform": platform, "riot_id": f"{acc.get('gameName', name)}#{acc.get('tagLine', tag)}", "found": True,
            "tier": f"{solo['tier']} {solo['rank']}" if solo else None, "lp": solo["leaguePoints"] if solo else None,
            "season_wins": solo["wins"] if solo else 0, "season_losses": solo["losses"] if solo else 0,
            "recent_games": sum(v[0] for v in champs.values()), "last_game": last, "champs": dict(champs),
            "positions": dict(positions)}


def merged(accounts):
    """One per-champion record over all found accounts of a player."""
    out = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
    for a in accounts:
        for c, v in a.get("champs", {}).items():
            out[c] = [x + y for x, y in zip(out[c], v)]
    return dict(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=60)
    args = ap.parse_args()
    by_id = {int(i): c["key"] for i, c in json.loads(CHAMPS.read_text(encoding="utf-8"))["champions"].items()}
    roster = json.loads(ROSTER.read_text(encoding="utf-8"))
    known = json.loads(ACCOUNTS.read_text(encoding="utf-8")) if ACCOUNTS.exists() else {}
    riot = Riot(api_key())
    out = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    for team in roster["teams"]:
        for pl in team["players"]:
            if not known.get(pl["name"]):   # new players whose solo queue account isn't known yet
                continue
            accs = [account_form(riot, a["platform"], a["riot_id"], args.games, by_id) for a in known[pl["name"]]]
            print(pl["name"], [(a["riot_id"], a["found"], a.get("tier"), a.get("recent_games")) for a in accs], flush=True)
            games = lambda r: sum(x.get("recent_games") or 0 for x in r["accounts"])
            if pl["name"] in out and games({"accounts": accs}) < games(out[pl["name"]]):
                continue   # an expired key or an outage looks like fewer games or "not found": keep the last good record
            out[pl["name"]] = {"accounts": accs, "champs": merged(accs)}
            OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")   # saved per player: a stop loses one


if __name__ == "__main__":
    main()
