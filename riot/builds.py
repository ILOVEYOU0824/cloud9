"""Laning danger windows, gank timings, skill orders and item builds from solo queue timelines (riot.timeline).

    python -m riot.builds        -> cache/builds.json  (needs cache/riot.sqlite with tl_* tables, cache/items.json)

What it computes, per champion and role (solo queue Master+ games with a timeline):
  * skill order: which basic skill is maxed first (the one that reaches 5 points first) and the first three levels;
  * builds: first and second finished item and tier-2 boots, with win rates;
  * items against the enemy team: for each enemy profile (expected magic-damage share x number of frontline
    champions, both from each enemy champion's average in all stored games) the item with the best win rate after
    standardising for the lane state at 10 minutes (ahead / even / behind on gold), because players who are behind
    buy different items than players who are ahead. Every rate is shrunk toward the item's rate over all enemy
    teams. The newest 20% of games are held out: "evaluation" says whether players who bought the recommended
    item won more than players who bought another one there, and against the "most bought" item as a baseline;
  * per lane matchup: lane kills by minute window (killer and helpers all from the enemy lane, so no ganks),
    compared with the champion's usual rate in that window over all opponents; deaths with the enemy jungler
    involved; gold difference at 10 and 15 minutes;
  * per jungle champion: when it first joins a kill on a laner and which lane, before 10 minutes.
"""
import collections
import json
import math
import sqlite3
import statistics

from riot.collect import DB
from riot import model as M
from riot.model import ROOT

OUT = ROOT / "cache" / "builds.json"
ITEMS = ROOT / "cache" / "items.json"
WINDOWS = (0, 3, 6, 9, 12, 15, 20)            # minute edges of the laning windows
LANE = {"TOP": {"TOP"}, "JUNGLE": {"JUNGLE"}, "MIDDLE": {"MIDDLE"}, "BOTTOM": {"BOTTOM", "UTILITY"},
        "UTILITY": {"BOTTOM", "UTILITY"}}
LEAD = 300                                    # gold at 10 min: ahead / behind beyond this
SHRINK = 30                                   # pseudo-games pulling a bucket's rate toward the item's overall rate
MIN_GAMES = 20                                # an item needs this many games in a bucket
MIN_CHAMP_GAMES, MIN_MATCHUP_GAMES, MIN_JUNGLE_GAMES = 100, 30, 100
SHRINK_GAMES = 50                             # pseudo-games behind each matchup's danger window
MIN_EVENTS = 5                                # fewest real kills in a window before it is called out
TEST_SHARE = 0.2


def finished(items_db):
    """Item id -> "item" (finished legendary) or "boots" (tier 2)."""
    kind = {}
    for i, it in items_db.items():
        if "Boots" in it["tags"] and it["depth"] == 2:
            kind[int(i)] = "boots"
        elif not it["into"] and it["gold"] >= 2200 and "Consumable" not in it["tags"]:
            kind[int(i)] = "item"
    return kind


def skill_max(skills):
    """'QEWQQRQE...' -> order the basic skills reach 5 points, e.g. 'QEW'; None when the game was too short."""
    done, count = [], collections.Counter()
    for s in skills:
        if s == "R":
            continue
        count[s] += 1
        if count[s] == 5:
            done.append(s)
    if not done:
        return None
    rest = sorted("QWE", key=lambda s: (s not in done, -count[s]))
    return "".join(dict.fromkeys(done + rest))


def core(items, kind):
    """'3078:612 3047:780 ...' -> (first item, second item, boots)."""
    seen, boots = [], None
    for tok in items.split():
        i = int(tok.split(":")[0])
        if kind.get(i) == "item" and i not in seen:
            seen.append(i)
        elif kind.get(i) == "boots" and boots is None:
            boots = i
    return (seen[0] if seen else None), (seen[1] if len(seen) > 1 else None), boots


def window(seconds):
    m = seconds / 60
    for i in range(len(WINDOWS) - 1):
        if WINDOWS[i] <= m < WINDOWS[i + 1]:
            return i
    return None


def grouped(cursor):
    """Rows ordered by match_id -> (match_id, [rows])."""
    mid, rows = None, []
    for r in cursor:
        if r[0] != mid:
            if rows:
                yield mid, rows
            mid, rows = r[0], []
        rows.append(r)
    if rows:
        yield mid, rows


def champion_profiles(db, by_id):
    """Each champion's average share of its team's magic damage and of damage taken: who brings magic, who tanks."""
    rows = db.execute("""select p.champion_id, p.champion, avg(1.0 * s.magic / max(1, s.physical + s.magic + s.true_dmg)),
                                avg(s.taken + s.mitigated), count(*)
                         from stats s join picks p using (match_id, team, position) group by p.champion_id""").fetchall()
    tank = sorted(r[3] for r in rows if r[4] >= 200)
    cut = tank[int(len(tank) * 0.75)] if tank else 0  # top quarter of champions by damage soaked = frontline
    return {by_id.get(i, c): {"magic": m, "front": t >= cut} for i, c, m, t, n in rows}


def enemy_bucket(enemies, prof, cuts):
    magic = sum(prof.get(c, {}).get("magic", 0.3) for c in enemies) / max(1, len(enemies))
    front = sum(prof.get(c, {}).get("front", False) for c in enemies)
    level = 0 if magic < cuts[0] else 1 if magic < cuts[1] else 2
    return level * 2 + (front >= 2)


BUCKETS = [f"{m} magic, {f} frontline" for m in ("low", "mid", "high") for f in ("0-1", "2+")]


def load(db, by_id):
    """Every game with a timeline, oldest first, streamed: (match_id, created, 10 player rows, kill rows)."""
    # Champion keys as the model writes them (Data Dragon ids from champion_id), not Match-V5 championName.
    rows = db.execute("""select t.match_id, t.pid, t.team, t.position, p.champion_id, p.win, t.skills, t.items,
                                t.gold10, t.gold15, m.created, p.champion
                         from tl_player t join picks p using (match_id, team, position) join matches m using (match_id)
                         order by m.created, t.match_id, t.pid""")
    kills = grouped(db.cursor().execute("""select k.match_id, k.t, k.killer, k.victim, k.assists, m.created
                                           from tl_kills k join matches m using (match_id)
                                           order by m.created, k.match_id"""))
    pending = next(kills, None)
    for mid, ps in grouped(rows):
        ps = [(r[0], r[1], r[2], r[3], by_id.get(r[4], r[11]), *r[5:11]) for r in ps]
        here = (ps[0][10], mid)
        while pending and (pending[1][0][5], pending[0]) < here:  # games without a timeline row
            pending = next(kills, None)
        ks = []
        if pending and pending[0] == mid:
            ks, pending = pending[1], next(kills, None)
        if len(ps) == 10:
            yield mid, ps, ks


def magic_cuts(db, prof, by_id):
    """Tertiles of a team's expected magic-damage share, over every stored team."""
    teams = collections.defaultdict(list)
    for mid, team, cid, name in db.execute("select match_id, team, champion_id, champion from picks"):
        teams[(mid, team)].append(by_id.get(cid, name))
    vals = sorted(sum(prof.get(c, {}).get("magic", 0.3) for c in champs) / 5 for champs in teams.values())
    return (vals[len(vals) // 3], vals[2 * len(vals) // 3]) if vals else (0.3, 0.4)


def summarise(games, kind, prof, cuts, split):
    """`games` oldest first (load); games created at or after `split` are the held-out newest ones."""
    n_games = 0
    recs = collections.defaultdict(list)                  # (champ, pos) -> [(test, win, state, bucket, i1, i2, boots, smax, first3)]
    lane_kills = collections.defaultdict(lambda: [[0] * 6, [0] * 6, [0] * 6, 0])  # (pos, A, B): A died, A killed, A ganked, games
    base = collections.defaultdict(lambda: [[0] * 6, 0, [0] * 6])  # (pos, A): A died in lane, games, A killed in lane
    gold = collections.defaultdict(list)                  # (pos, A, B): (gold10 diff, gold15 diff)
    gank = collections.defaultdict(lambda: {"first": [], "lanes": collections.Counter(), "games": 0})
    for mid, ps, ks in games:
        n_games += 1
        test = ps[0][10] >= split
        by_pid = {r[1]: r for r in ps}
        pos_of = {r[1]: r[3] for r in ps}
        opp = {r[1]: next(o[1] for o in ps if o[3] == r[3] and o[2] != r[2]) for r in ps}
        jungler = {r[2]: r[1] for r in ps if r[3] == "JUNGLE"}
        for r in ps:
            pid, team, pos, champ, win = r[1], r[2], r[3], r[4], r[5]
            o = by_pid[opp[pid]]
            diff10 = (r[8] - o[8]) if r[8] is not None and o[8] is not None else None
            diff15 = (r[9] - o[9]) if r[9] is not None and o[9] is not None else None
            state = 1 if diff10 is None or abs(diff10) <= LEAD else (2 if diff10 > 0 else 0)
            enemies = [e[4] for e in ps if e[2] != team]
            i1, i2, boots = core(r[7], kind)
            recs[(champ, pos)].append((test, win, state, enemy_bucket(enemies, prof, cuts), i1, i2, boots,
                                       skill_max(r[6]), r[6][:3] if len(r[6]) >= 3 else None))
            if test:
                continue
            key = (pos, champ, o[4])
            lane_kills[key][3] += 1
            base[(pos, champ)][1] += 1
            if diff10 is not None:
                gold[key].append((diff10, diff15))
        if test:
            continue
        first_gank = {}
        for _, t, killer, victim, assists, _created in ks:
            w = window(t)
            if w is None or victim not in pos_of or killer not in pos_of:
                continue
            helpers = [int(a) for a in assists.split(",") if a]
            vpos, vteam = pos_of[victim], by_pid[victim][2]
            enemy_lane = LANE[vpos]
            lane_kill = pos_of[killer] in enemy_lane and all(pos_of.get(a) in enemy_lane for a in helpers)
            ej = jungler.get(300 - vteam)
            with_jungler = ej is not None and (killer == ej or ej in helpers) and vpos != "JUNGLE"
            key = (vpos, by_pid[victim][4], by_pid[opp[victim]][4])
            if lane_kill:
                lane_kills[key][0][w] += 1
                base[(vpos, by_pid[victim][4])][0][w] += 1
                kpos, kchamp = pos_of[killer], by_pid[killer][4]
                if kpos == vpos:
                    lane_kills[(kpos, kchamp, by_pid[victim][4])][1][w] += 1
                    base[(kpos, kchamp)][2][w] += 1
            if with_jungler:
                lane_kills[key][2][w] += 1
                if t < 600:
                    first_gank.setdefault(ej, (t, vpos))
        for team, j in jungler.items():
            g = gank[by_pid[j][4]]
            g["games"] += 1
            if j in first_gank:
                g["first"].append(first_gank[j][0])
                g["lanes"]["BOTTOM" if first_gank[j][1] == "UTILITY" else first_gank[j][1]] += 1
    return recs, lane_kills, base, gold, gank, n_games


def rate(wins, n, prior, k=SHRINK):
    return (wins + k * prior) / (n + k)


def standardised(rows, weights):
    """Win rate of these games, re-weighted so the lane state at 10 min matches `weights`."""
    by = [[0, 0] for _ in range(3)]
    for win, state in rows:
        by[state][0] += win
        by[state][1] += 1
    overall = sum(b[0] for b in by) / max(1, sum(b[1] for b in by))
    return sum(w * rate(b[0], b[1], overall, 10) for w, b in zip(weights, by))


def item_table(rows, slot, weights):
    """{bucket: [(item, games, standardised win)]}, best first, for one champion/role and item slot."""
    overall = collections.defaultdict(list)
    for r in rows:
        if r[slot] is not None:
            overall[r[slot]].append((r[1], r[2]))
    item_prior = {i: standardised(v, weights) for i, v in overall.items()}
    table = {}
    for b in range(len(BUCKETS)):
        here = collections.defaultdict(list)
        for r in rows:
            if r[3] == b and r[slot] is not None:
                here[r[slot]].append((r[1], r[2]))
        total = sum(len(v) for v in here.values())
        out = []
        for i, v in here.items():
            if len(v) < MIN_GAMES or len(v) < 0.05 * total:
                continue
            raw = standardised(v, weights)
            shrunk = (raw * len(v) + item_prior[i] * SHRINK) / (len(v) + SHRINK)
            out.append((i, len(v), round(shrunk, 4)))
        table[b] = sorted(out, key=lambda x: -x[2])
    return table


def stratified(cells):
    """cells[state] = [[other wins, other games], [followed wins, followed games]] -> (followed win rate - other win
    rate) compared only within the same lane state at 10 min and averaged (Mantel-Haenszel weights), its z score,
    and the raw rates. Players who are ahead buy different items and win more anyway; this keeps that out."""
    num = den = var = 0.0
    raw = [[0, 0], [0, 0]]
    for (w0, n0), (w1, n1) in cells:
        for side, (w, n) in enumerate(((w0, n0), (w1, n1))):
            raw[side][0] += w
            raw[side][1] += n
        if n0 and n1:
            p0, p1, wt = w0 / n0, w1 / n1, n0 * n1 / (n0 + n1)
            num += wt * (p1 - p0)
            den += wt
            var += wt * wt * (p1 * (1 - p1) / n1 + p0 * (1 - p0) / n0)
    diff = num / den if den else 0.0
    z = diff / math.sqrt(var / den / den) if var else 0.0
    return {"followed_games": raw[1][1], "followed_win": round(raw[1][0] / max(1, raw[1][1]), 4),
            "other_games": raw[0][1], "other_win": round(raw[0][0] / max(1, raw[0][1]), 4),
            "same_lane_state_gap": round(diff, 4), "z": round(z, 2)}


def evaluate(recs):
    """Held-out check of the item recommendation: in the newest games, did players who bought the recommended first
    item for that enemy profile win more than players in the same lane state who bought another one? Same for the
    most bought item, the baseline the recommendation has to beat."""
    tally = {name: [[[0, 0], [0, 0]] for _ in range(3)] for name in ("rec", "popular")}
    for rows in recs.values():
        train = [r for r in rows if not r[0]]
        test = [r for r in rows if r[0] and r[4] is not None]
        if len(train) < 2 * MIN_CHAMP_GAMES or not test:
            continue
        table = item_table(train, 4, lane_weights(train))
        popular = {}
        for b in range(len(BUCKETS)):
            c = collections.Counter(r[4] for r in train if r[3] == b and r[4] is not None)
            popular[b] = c.most_common(1)[0][0] if c else None
        for r in test:
            best = table.get(r[3]) or []
            if len(best) < 2:  # only where there is a real choice
                continue
            for name, pick in (("rec", best[0][0]), ("popular", popular[r[3]])):
                cell = tally[name][r[2]][r[4] == pick]
                cell[0] += r[1]
                cell[1] += 1
    out = {name: stratified(cells) for name, cells in tally.items()}
    out["recommend"] = out["rec"]["z"] >= 1.96 and \
        out["rec"]["same_lane_state_gap"] > out["popular"]["same_lane_state_gap"]
    return out


def lane_weights(rows):
    c = collections.Counter(r[2] for r in rows)
    n = sum(c.values()) or 1
    return [c[s] / n for s in range(3)]


def distribution(rows, idx):
    c = collections.defaultdict(lambda: [0, 0])
    for r in rows:
        if r[idx] is not None:
            c[r[idx]][0] += 1
            c[r[idx]][1] += r[1]
    n = sum(v[0] for v in c.values()) or 1
    return [{"key": k, "share": round(v[0] / n, 3), "games": v[0], "win": round(v[1] / v[0], 4)}
            for k, v in sorted(c.items(), key=lambda kv: -kv[1][0])[:4]]


def build(db_path=DB, items_path=ITEMS, by_id=None):
    db = sqlite3.connect(db_path)
    try:
        return _build(db, items_path, M.champion_index()[2] if by_id is None else by_id)
    finally:
        db.close()


def _build(db, items_path, by_id):
    kind = finished(json.loads(items_path.read_text(encoding="utf-8"))["items"])
    prof = champion_profiles(db, by_id)
    cuts = magic_cuts(db, prof, by_id)
    created = [r[0] for r in db.execute("select m.created from matches m where m.match_id in "
                                        "(select match_id from tl_done where ok=1) order by m.created")]
    if not created:
        raise SystemExit("No timelines yet: run python -m riot.timeline first")
    split = created[int(len(created) * (1 - TEST_SHARE))]
    recs, lane_kills, base, gold, gank, n_games = summarise(load(db, by_id), kind, prof, cuts, split)
    champions = {}
    for (champ, pos), rows in recs.items():
        train = [r for r in rows if not r[0]]
        if len(train) < MIN_CHAMP_GAMES:
            continue
        weights = lane_weights(train)
        champions.setdefault(champ, {})[pos] = {
            "games": len(train),
            "skill_max": distribution(train, 7), "first_levels": distribution(train, 8),
            "item1": distribution(train, 4), "item2": distribution(train, 5), "boots": distribution(train, 6),
            "vs_team": {BUCKETS[b]: [{"item": i, "games": n, "win": w} for i, n, w in v[:3]]
                        for b, v in item_table(train, 4, weights).items() if v},
        }
    matchups = {}
    for (pos, a, b), (died, killed, ganked, n) in lane_kills.items():
        if n < MIN_MATCHUP_GAMES:
            continue
        bd, bn, bk = base[(pos, a)]
        # Few games of a matchup: pull each window toward the champion's usual rate (SHRINK_GAMES pseudo-games), so
        # two unlucky deaths in 30 games do not read as a danger window.
        usual_d = [x / max(1, bn) for x in bd]
        usual_k = [x / max(1, bn) for x in bk]
        shrink = lambda xs, usual: [round(100 * (x + SHRINK_GAMES * u) / (n + SHRINK_GAMES), 1) for x, u in zip(xs, usual)]
        g = gold.get((pos, a, b), [])
        matchups.setdefault(f"{pos}|{a}", {})[b] = {
            "games": n,
            "died": shrink(died, usual_d),                            # per 100 games, by window
            "died_count": died,
            "usual_died": [round(100 * u, 1) for u in usual_d],
            "killed": shrink(killed, usual_k),
            "killed_count": killed,
            "ganked": [round(100 * x / n, 1) for x in ganked],
            "gold10": round(statistics.fmean(x[0] for x in g)) if g else None,
            "gold15": round(statistics.fmean(x[1] for x in g if x[1] is not None)) if any(x[1] is not None for x in g) else None,
        }
    junglers = {c: {"games": g["games"], "first_gank": round(statistics.median(g["first"])) if g["first"] else None,
                    "ganked_before_10": round(len(g["first"]) / g["games"], 3),
                    "lanes": {k: round(v / max(1, len(g["first"])), 3) for k, v in g["lanes"].items()}}
                for c, g in gank.items() if g["games"] >= MIN_JUNGLE_GAMES}
    out = {"games": n_games, "windows": WINDOWS, "buckets": BUCKETS, "magic_cuts": cuts,
           "profiles": {c: [round(v["magic"], 3), int(v["front"])] for c, v in prof.items()},
           "evaluation": evaluate(recs), "champions": champions, "matchups": matchups, "junglers": junglers}
    OUT.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def read():
    """cache/builds.json, or the summary shipped in riot/solo_snapshot.json.gz when there are no timelines here."""
    if OUT.exists():
        return json.loads(OUT.read_text(encoding="utf-8"))
    return (M.read_snapshot() or {}).get("builds") or {}


def item_names():
    return json.loads(ITEMS.read_text(encoding="utf-8"))["items"] if ITEMS.exists() else {}


BUCKET_KO = ("마법 피해 적음", "마법 피해 보통", "마법 피해 많음")
BUCKET_EN = ("little magic damage", "some magic damage", "heavy magic damage")


def bucket_name(b):
    from riot.i18n import t
    return t(f"{BUCKET_KO[b // 2]}·탱커 {'2명 이상' if b % 2 else '0–1명'}",
             f"{BUCKET_EN[b // 2]}, {'2+' if b % 2 else '0–1'} frontliners")


def lane_lines(B, items, c, o, pos, enemies, enemy_jungler, ko):
    """Text for one lane card of the game plan: danger windows, the enemy jungler's gank timing, build and skills."""
    from riot.i18n import t
    if not B:
        return []
    out = []
    name = lambda i: (items.get(str(i)) or {}).get(t("ko", "en")) or str(i)
    span = lambda w: f"{B['windows'][w]}–{B['windows'][w + 1]}"
    duo = pos in ("BOTTOM", "UTILITY")
    m = (B["matchups"].get(f"{pos}|{c}") or {}).get(o)
    if m and pos != "JUNGLE":
        w = max(range(6), key=lambda i: m["died"][i])
        if m["died"][w] >= 8 and m.get("died_count", [MIN_EVENTS] * 6)[w] >= MIN_EVENTS:
            usual = m["usual_died"][w]
            more = f" · {t('평소의', 'vs usual')} {m['died'][w] / usual:.1f}{t('배', 'x')}" if usual and m["died"][w] >= 1.3 * usual else ""
            out.append(t(f"{'라인 킬' if duo else '솔킬'} 주의 시간: {span(w)}분 (상대 {ko(o)}에게 100판당 {m['died'][w]:g}번 죽음, "
                         f"{ko(c)} 평소 {usual:g}번{more}) · 솔랭 맞대결 {m['games']}판",
                         f"{'Lane' if duo else 'Solo'} kill danger: {span(w)} min ({m['died'][w]:g} deaths to {ko(o)} per 100 games, "
                         f"{ko(c)} usually {usual:g}{more}) · {m['games']} solo queue games"))
        k = max(range(6), key=lambda i: m["killed"][i])
        if m["killed"][k] >= 8 and m.get("killed_count", [MIN_EVENTS] * 6)[k] >= MIN_EVENTS:
            out.append(t(f"우리가 {'라인 킬' if duo else '솔킬'}을 내기 좋은 시간: {span(k)}분 (100판당 {m['killed'][k]:g}번)",
                         f"Our best {'lane' if duo else 'solo'} kill window: {span(k)} min ({m['killed'][k]:g} per 100 games)"))
        if m.get("gold10") is not None:
            out.append(t(f"맞라인 골드 차이 평균: 10분 {m['gold10']:+d}, 15분 {m['gold15']:+d}" if m.get("gold15") is not None
                         else f"맞라인 골드 차이 평균: 10분 {m['gold10']:+d}",
                         f"Average gold vs lane opponent: {m['gold10']:+d} at 10 min" + (f", {m['gold15']:+d} at 15" if m.get("gold15") is not None else "")))
    j = B["junglers"].get(enemy_jungler) if enemy_jungler and pos != "JUNGLE" else None
    if j and j.get("first_gank") is not None:
        lane = "BOTTOM" if pos == "UTILITY" else pos
        share = j["lanes"].get(lane, 0)
        if share >= 0.3:
            mm, ss = divmod(j["first_gank"], 60)
            out.append(t(f"상대 정글 {ko(enemy_jungler)}: 첫 갱 평균 {mm}:{ss:02d}, 그중 {share:.0%}가 이 라인 · 그 전에 와드와 퇴로 확보",
                         f"Enemy jungler {ko(enemy_jungler)}: first gank around {mm}:{ss:02d}, {share:.0%} of them in this lane · ward and keep an exit before then"))
    me = (B["champions"].get(c) or {}).get(pos)
    if me:
        if me["skill_max"]:
            sm = me["skill_max"][0]
            first = me["first_levels"][0]["key"] if me["first_levels"] else None
            out.append(t(f"스킬: {'→'.join(sm['key'])} 순으로 마스터 ({sm['share']:.0%}, 승률 {sm['win']:.1%})"
                         + (f" · 1~3레벨 {'-'.join(first)}" if first else ""),
                         f"Skills: max {'>'.join(sm['key'])} ({sm['share']:.0%}, {sm['win']:.1%} win)"
                         + (f" · levels 1-3 {'-'.join(first)}" if first else "")))
        core = " · ".join(f"{name(x['key'])} {x['share']:.0%} ({t('승률', 'win')} {x['win']:.1%})" for x in me["item1"][:2])
        if core:
            boots = me["boots"][0] if me["boots"] else None
            out.append(t(f"첫 코어 아이템: {core}" + (f" · 신발 {name(boots['key'])}" if boots else ""),
                         f"First core item: {core}" + (f" · boots {name(boots['key'])}" if boots else "")))
        prof = B.get("profiles", {})
        cuts = B["magic_cuts"]
        magic = sum(prof.get(e, [0.3, 0])[0] for e in enemies) / max(1, len(enemies))
        b = (0 if magic < cuts[0] else 1 if magic < cuts[1] else 2) * 2 + (sum(prof.get(e, [0, 0])[1] for e in enemies) >= 2)
        vs = me["vs_team"].get(B["buckets"][b]) or []
        if len(vs) >= 2:
            best = vs[0]
            tested = B["evaluation"].get("recommend")
            out.append(t(f"상대 조합({bucket_name(b)}) {'추천' if tested else '상대로 가장 많이 이긴'} 첫 코어: {name(best['item'])} "
                         f"승률 {best['win']:.1%} ({best['games']}판, 라인전 상태 보정) · 다음 {name(vs[1]['item'])} {vs[1]['win']:.1%}",
                         f"{'Recommended' if tested else 'Highest-win-rate'} first core vs this team ({bucket_name(b)}): {name(best['item'])} "
                         f"{best['win']:.1%} ({best['games']} games, adjusted for lane state) · next {name(vs[1]['item'])} {vs[1]['win']:.1%}"))
    return out


def champion_view(B, items, key, pos):
    """Champion page: skill order, items, boots, the matchups where this champion dies most in lane, and (junglers)
    first-gank timing. None without timeline data for this champion and role."""
    from riot.i18n import t
    me = (B.get("champions") or {}).get(key, {}).get(pos) if B else None
    if not me:
        return None
    name = lambda i: (items.get(str(i)) or {}).get(t("ko", "en")) or str(i)
    named = lambda rows: [{**r, "name": name(r["key"])} for r in rows]
    danger = []
    for opp, m in (B["matchups"].get(f"{pos}|{key}") or {}).items():
        w = max(range(6), key=lambda i: m["died"][i])
        danger.append({"key": opp, "games": m["games"], "window": [B["windows"][w], B["windows"][w + 1]],
                       "died": m["died"][w], "usual": m["usual_died"][w], "gold10": m.get("gold10")})
        danger[-1]["count"] = m.get("died_count", [MIN_EVENTS] * 6)[w]
    danger = sorted((d for d in danger if d["died"] >= 8 and d["count"] >= MIN_EVENTS), key=lambda d: -d["died"])[:6]
    return {"games": me["games"], "skill_max": me["skill_max"], "first_levels": me["first_levels"],
            "item1": named(me["item1"]), "item2": named(me["item2"]), "boots": named(me["boots"]),
            "danger": danger, "jungle": B["junglers"].get(key) if pos == "JUNGLE" else None}


def main():
    out = build()
    print(f"{out['games']} games with timelines -> {OUT}")
    print(f"{len(out['champions'])} champions, {sum(len(v) for v in out['matchups'].values())} matchups, "
          f"{len(out['junglers'])} junglers")
    print("item recommendation held-out check:", json.dumps(out["evaluation"]))


if __name__ == "__main__":
    main()
