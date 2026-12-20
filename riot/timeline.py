"""Add Match-V5 timelines (minute-by-minute record) to the solo queue games already in cache/riot.sqlite.

For each stored match it keeps, per player: skill order, item purchases (undos removed), first back,
gold / xp / cs at 10 and 15 minutes; and every champion kill before 20 minutes (who, whom, helpers, where).
Feeds riot.builds: solo-kill danger windows, gank timings, build and skill-order stats per matchup.

Usage: python -m riot.timeline --region asia      (one process per routing value: asia, americas, europe)
Newest games first; safe to stop and rerun.
"""
import argparse
import sqlite3

from riot.collect import DB, Riot, api_key

POS = ("TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY")  # Match-V5 orders participants 1-5 / 6-10 by these roles
PREFIX = {"asia": ("KR",), "americas": ("NA1",), "europe": ("EUW1",)}
KILL_UNTIL = 20 * 60_000  # kills after 20 minutes are teamfights, not laning
# Potions, wards, trinkets, elixirs: noise for build order.
CONSUMABLES = {2003, 2031, 2033, 2055, 2138, 2139, 2140, 2150, 2151, 2152, 3340, 3363, 3364, 3330, 2010, 2052}

SCHEMA = """
create table if not exists tl_player (match_id text, pid integer, team integer, position text, skills text,
                                      items text, first_back integer, gold10 integer, gold15 integer,
                                      xp10 integer, xp15 integer, cs10 integer, cs15 integer,
                                      primary key (match_id, pid));
create table if not exists tl_kills (match_id text, t integer, killer integer, victim integer, assists text,
                                     x integer, y integer);
create index if not exists tl_kills_match on tl_kills (match_id);
create table if not exists tl_done (match_id text primary key, ok integer);
"""


def team_pos(pid):
    return (100 if pid <= 5 else 200), POS[(pid - 1) % 5]


def parse_timeline(mid, tl):
    """Timeline JSON -> (player rows, kill rows), or None when the participant order does not look like
    top/jungle/mid/bot/support (checked with jungle camps at 5 minutes)."""
    frames = tl["info"]["frames"]
    if len(frames) < 6:
        return None
    at5 = frames[5]["participantFrames"]
    for jungler, team in ((2, range(1, 6)), (7, range(6, 11))):
        camps = {p: at5[str(p)]["jungleMinionsKilled"] for p in team}
        if camps[jungler] < 8 or camps[jungler] != max(camps.values()):
            return None
    skills = {p: [] for p in range(1, 11)}
    items = {p: [] for p in range(1, 11)}
    back = {}
    kills = []
    for f in frames:
        for e in f["events"]:
            kind, pid = e["type"], e.get("participantId", 0)
            if kind == "SKILL_LEVEL_UP" and e.get("levelUpType") == "NORMAL" and 1 <= pid <= 10:
                skills[pid].append("QWER"[e["skillSlot"] - 1])
            elif kind == "ITEM_PURCHASED" and 1 <= pid <= 10 and e["itemId"] not in CONSUMABLES:
                items[pid].append((e["itemId"], e["timestamp"] // 1000))
                if e["timestamp"] > 90_000:
                    back.setdefault(pid, e["timestamp"] // 1000)
            elif kind == "ITEM_UNDO" and 1 <= pid <= 10 and e.get("afterId") == 0:
                bought = items[pid]
                for i in range(len(bought) - 1, -1, -1):  # undo the latest purchase of that item
                    if bought[i][0] == e.get("beforeId"):
                        del bought[i]
                        break
            elif kind == "CHAMPION_KILL" and e["timestamp"] < KILL_UNTIL:
                pos = e.get("position") or {}
                kills.append((mid, e["timestamp"] // 1000, e.get("killerId", 0), e["victimId"],
                              ",".join(map(str, sorted(e.get("assistingParticipantIds") or []))),
                              pos.get("x"), pos.get("y")))

    def at(minute, pid, key):
        if len(frames) <= minute:
            return None
        pf = frames[minute]["participantFrames"][str(pid)]
        return pf["minionsKilled"] + pf["jungleMinionsKilled"] if key == "cs" else pf[key]

    players = [(mid, p, *team_pos(p), "".join(skills[p][:18]), " ".join(f"{i}:{t}" for i, t in items[p]),
                back.get(p), at(10, p, "totalGold"), at(15, p, "totalGold"), at(10, p, "xp"), at(15, p, "xp"),
                at(10, p, "cs"), at(15, p, "cs")) for p in range(1, 11)]
    return players, kills


def collect(db, riot, region):
    marks = ",".join("?" * len(PREFIX[region]))
    todo = db.execute(f"select match_id from matches where substr(match_id, 1, instr(match_id, '_') - 1) in ({marks})"
                      " and match_id not in (select match_id from tl_done) order by created desc",
                      PREFIX[region]).fetchall()
    print(f"[{region}] {len(todo)} games without a timeline", flush=True)
    for i, (mid,) in enumerate(todo, 1):
        tl = riot.get(f"https://{region}.api.riotgames.com/lol/match/v5/matches/{mid}/timeline")
        parsed = parse_timeline(mid, tl) if tl else None
        if parsed:
            players, kills = parsed
            db.executemany("insert or replace into tl_player values (?,?,?,?,?,?,?,?,?,?,?,?,?)", players)
            db.execute("delete from tl_kills where match_id=?", (mid,))
            db.executemany("insert into tl_kills values (?,?,?,?,?,?,?)", kills)
        db.execute("insert or replace into tl_done values (?,?)", (mid, int(bool(parsed))))
        db.commit()
        if i % 100 == 0:
            print(f"[{region}] {i}/{len(todo)} timelines", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", choices=sorted(PREFIX), required=True)
    args = ap.parse_args()
    db = sqlite3.connect(DB, timeout=120)  # three regions write to the same file
    db.executescript(SCHEMA)
    collect(db, Riot(api_key()), args.region)


if __name__ == "__main__":
    main()
