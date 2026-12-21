"""Collect ranked solo queue matches from the official Riot API into cache/riot.sqlite.

Seeds from KR Challenger, Grandmaster and Master players, pulls their recent
ranked match IDs, then stores each match's picks and bans. Safe to stop and
rerun: matches and players already done are skipped.

Usage:
    put RIOT_API_KEY=... in .env (git-ignored), then
    python -m riot.collect [--days 14] [--platform kr --region asia]
    python -m riot.collect --platform na1 --region americas      # each routing value has its own rate limit,
    python -m riot.collect --platform euw1 --region europe       # so regions can run side by side
"""
import argparse
import gzip
import http.client
import json
import os
import pathlib
import sqlite3
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "cache" / "riot.sqlite"
SOLO = 420
MIN_GAME_SECONDS = 300  # shorter games are remakes

SCHEMA = """
create table if not exists matches (match_id text primary key, patch text, created integer, duration integer);
create table if not exists picks (match_id text, team integer, position text, champion_id integer,
                                  champion text, win integer, primary key (match_id, team, position));
create table if not exists bans (match_id text, team integer, turn integer, champion_id integer,
                                 primary key (match_id, team, turn));
create table if not exists players (puuid text primary key, tier text, fetched integer default 0,
                                    platform text default 'kr');
create table if not exists skipped (match_id text primary key);
create table if not exists stats (match_id text, team integer, position text, physical integer, magic integer,
                                  true_dmg integer, taken integer, mitigated integer, cc integer,
                                  immobilize integer, buildings integer, heal_shield integer, gold integer,
                                  primary key (match_id, team, position));
create table if not exists lane (match_id text, team integer, position text, early_adv integer, lane_adv integer,
                                 cs_adv real, solo_kills integer, plates integer, cs10 integer, vision real,
                                 kp real, first_blood integer, primary key (match_id, team, position));
create table if not exists objectives (match_id text, team integer, first_tower integer, first_dragon integer,
                                       first_herald integer, first_grubs integer, first_baron integer,
                                       dragons integer, barons integer, towers integer, grubs integer,
                                       primary key (match_id, team));
"""
STAT_FIELDS = ("physicalDamageDealtToChampions", "magicDamageDealtToChampions", "trueDamageDealtToChampions",
               "totalDamageTaken", "damageSelfMitigated", "timeCCingOthers")


def api_key():
    key = os.environ.get("RIOT_API_KEY")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("RIOT_API_KEY="):
                key = line.split("=", 1)[1].strip()
    if not key:
        raise SystemExit("RIOT_API_KEY is missing: put RIOT_API_KEY=... in .env")
    return key


class Riot:
    # shortcut: fixed 1.25 s spacing fits the dev key (100 per 2 min); lower it for a production key.
    SPACING = 1.25

    def __init__(self, key):
        self.key, self.last = key, 0.0

    def get(self, url):
        for attempt in range(5):
            time.sleep(max(0.0, self.last + self.SPACING - time.time()))
            self.last = time.time()
            # Riot's edge rejects Python's default User-Agent (error 1010), so name the client.
            req = urllib.request.Request(url, headers={"X-Riot-Token": self.key,
                                                       "User-Agent": "fearless-draft-planner/0.1",
                                                       "Accept-Encoding": "gzip"})  # timelines are ~1 MB raw
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    body = r.read()
                    return json.loads(gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(int(e.headers.get("Retry-After", "10")))
                elif e.code in (500, 502, 503, 504):
                    time.sleep(5 * (attempt + 1))
                elif e.code == 404:
                    return None
                elif e.code in (401, 403):
                    raise SystemExit(f"Riot API refused the key ({e.code}): dev keys expire every 24 h")
                else:
                    raise
            except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead):  # dropped mid-reply
                time.sleep(5 * (attempt + 1))
        raise RuntimeError(f"gave up on {url}")


def parse_match(m):
    """Match-V5 JSON -> (match row, pick rows, ban rows, stat rows), or None if not a usable solo queue game."""
    info = m["info"]
    if info.get("queueId") != SOLO or info.get("gameDuration", 0) < MIN_GAME_SECONDS:
        return None
    mid = m["metadata"]["matchId"]
    patch = ".".join(info["gameVersion"].split(".")[:2])
    picks = [(mid, p["teamId"], p["teamPosition"], p["championId"], p["championName"], int(p["win"]))
             for p in info["participants"]]
    if len(picks) != 10 or any(not p[2] for p in picks):
        return None  # positions missing: cannot use for matchups
    bans = [(mid, t["teamId"], b["pickTurn"], b["championId"])
            for t in info["teams"] for b in t.get("bans", []) if b["championId"] > 0]
    # What each champion did in the game: damage type, CC, tanking, sieging, peel. Feeds team-comp profiles.
    stats = [(mid, p["teamId"], p["teamPosition"], *(p.get(f, 0) for f in STAT_FIELDS),
              p.get("challenges", {}).get("enemyChampionImmobilizations", 0), p.get("damageDealtToBuildings", 0),
              p.get("totalHealsOnTeammates", 0) + p.get("totalDamageShieldedOnTeammates", 0), p.get("goldEarned", 0))
             for p in info["participants"]]
    # Laning phase against the direct opponent (Riot's challenge fields): who won lane, not just the game.
    lane = []
    for p in info["participants"]:
        ch = p.get("challenges") or {}
        lane.append((mid, p["teamId"], p["teamPosition"], ch.get("earlyLaningPhaseGoldExpAdvantage"),
                     ch.get("laningPhaseGoldExpAdvantage"), ch.get("maxCsAdvantageOnLaneOpponent"),
                     ch.get("soloKills"), ch.get("turretPlatesTaken"), ch.get("laneMinionsFirst10Minutes"),
                     ch.get("visionScoreAdvantageLaneOpponent"), ch.get("killParticipation"),
                     int(bool(p.get("firstBloodKill") or p.get("firstBloodAssist")))))
    objectives = []
    for t in info["teams"]:
        o = t.get("objectives") or {}
        first = lambda k: int(bool(o.get(k, {}).get("first")))
        kills = lambda k: o.get(k, {}).get("kills", 0)
        objectives.append((mid, t["teamId"], first("tower"), first("dragon"), first("riftHerald"), first("horde"),
                           first("baron"), kills("dragon"), kills("baron"), kills("tower"), kills("horde")))
    return (mid, patch, info["gameCreation"], info["gameDuration"]), picks, bans, stats, lane, objectives


def seed_players(db, riot, platform):
    base = f"https://{platform}.api.riotgames.com/lol/league/v4"
    for tier in ("challenger", "grandmaster", "master"):
        league = riot.get(f"{base}/{tier}leagues/by-queue/RANKED_SOLO_5x5") or {}
        rows = [(e["puuid"], tier, platform) for e in league.get("entries", []) if e.get("puuid")]
        db.executemany("insert or ignore into players (puuid, tier, platform) values (?, ?, ?)", rows)
        db.commit()
        print(f"{tier}: {len(rows)} players")


def collect(db, riot, region, platform, days):
    since = int(time.time()) - days * 86400
    base = f"https://{region}.api.riotgames.com/lol/match/v5/matches"
    players = db.execute("select puuid from players where fetched < ? and platform = ? order by fetched",
                         (since, platform)).fetchall()
    for i, (puuid,) in enumerate(players, 1):
        ids = riot.get(f"{base}/by-puuid/{puuid}/ids?queue={SOLO}&type=ranked&startTime={since}&count=100") or []
        for mid in ids:
            if db.execute("select 1 from matches where match_id=? union select 1 from skipped where match_id=?",
                          (mid, mid)).fetchone():
                continue
            m = riot.get(f"{base}/{mid}")
            parsed = parse_match(m) if m else None
            if parsed is None:
                db.execute("insert or ignore into skipped values (?)", (mid,))
            else:
                match, picks, bans, stats, lane, objectives = parsed
                db.execute("insert or ignore into matches values (?,?,?,?)", match)
                db.executemany("insert or ignore into picks values (?,?,?,?,?,?)", picks)
                db.executemany("insert or ignore into bans values (?,?,?,?)", bans)
                db.executemany("insert or ignore into stats values (?,?,?,?,?,?,?,?,?,?,?,?,?)", stats)
                db.executemany("insert or ignore into lane values (?,?,?,?,?,?,?,?,?,?,?,?)", lane)
                db.executemany("insert or ignore into objectives values (?,?,?,?,?,?,?,?,?,?,?)", objectives)
            db.commit()
        db.execute("update players set fetched=? where puuid=?", (int(time.time()), puuid))
        db.commit()
        total = db.execute("select count(*) from matches").fetchone()[0]
        print(f"[{platform}] player {i}/{len(players)}: {len(ids)} ids, {total} matches stored", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--platform", default="kr")
    ap.add_argument("--region", default="asia")
    ap.add_argument("--days", type=int, default=14)
    args = ap.parse_args()
    DB.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(DB, timeout=120)   # several regions write to the same file
    db.executescript(SCHEMA)
    if "platform" not in {r[1] for r in db.execute("pragma table_info(players)")}:
        db.execute("alter table players add column platform text default 'kr'")   # databases from before regions
    riot = Riot(api_key())
    seed_players(db, riot, args.platform)
    collect(db, riot, args.region, args.platform, args.days)


if __name__ == "__main__":
    main()
