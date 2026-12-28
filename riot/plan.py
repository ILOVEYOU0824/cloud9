"""Game plans for a draft, from collected solo queue games.

stats() aggregates, per champion and role:
  curve  win/loss by game length (<25, 25-30, 30+ minutes): when a champion is strong
  vs     win/loss with a given champion on the enemy team (any roles): our pick against their pick
  fight  averages: share of team damage dealt and taken, CC and building damage per minute

plan() turns them into a matchup table, lane notes, a teamfight plan and a macro plan (Korean or English, riot.i18n).
Usage: python -m riot.plan          rebuild cache/plan.json
       python -m riot.plan check    does game length really change who wins? (held-out test)
"""
import collections
import json
import math
import sqlite3
import sys

from riot import builds, comp, skills
from riot.i18n import t
from riot import model as M

PLAN = M.ROOT / "cache" / "plan.json"
BUCKETS = (25 * 60, 30 * 60)          # game-length edges in seconds
MIN_DURATION = 15 * 60                # shorter games are remakes or early surrenders
K_CURVE, K_VS = 300, 100              # shrinkage in games; K_CURVE picked by `check` (50-600 tried)
MIN_FIGHT = 30                        # games before a champion's fight averages are trusted
LEAN = 0.12                           # log-odds difference that counts as "stronger early/late"
TANK_SHARE = 0.24                     # share of team damage taken that marks a real frontliner (even split: 0.20)


def bucket(seconds):
    return sum(seconds >= b for b in BUCKETS)


def stats(db_path=M.DB):
    db = sqlite3.connect(db_path, timeout=60)
    _, _, by_id = M.champion_index()
    rows = db.execute(
        "select m.match_id, m.duration, p.team, p.position, p.champion_id, p.win, "
        "s.physical + s.magic + s.true_dmg, s.taken + s.mitigated, s.cc, s.buildings "
        "from picks p join matches m using (match_id) "
        "left join stats s using (match_id, team, position) where m.duration >= ?", (MIN_DURATION,))
    games = collections.defaultdict(list)
    for r in rows:
        games[r[0]].append(r[1:])
    curve = collections.defaultdict(lambda: [[0, 0], [0, 0], [0, 0]])
    vs = collections.defaultdict(lambda: [0, 0])
    fight = collections.defaultdict(lambda: [0, 0.0, 0.0, 0.0, 0.0])   # n, dmg share, taken share, cc/min, bld/min
    for g in games.values():
        if len(g) != 10:
            continue
        minutes = g[0][0] / 60
        b = bucket(g[0][0])
        teams = collections.defaultdict(list)
        for _, team, pos, cid, win, dmg, taken, cc, bld in g:
            teams[team].append((by_id.get(cid, str(cid)), pos, win, dmg, taken, cc, bld))
        if len(teams) != 2:
            continue
        a, bb = teams.values()
        for mine, theirs in ((a, bb), (bb, a)):
            tot_dmg = sum(x[3] or 0 for x in mine)
            tot_taken = sum(x[4] or 0 for x in mine)
            for c, pos, win, dmg, taken, cc, bld in mine:
                key = f"{c}|{pos}"
                curve[key][b][0] += 1
                curve[key][b][1] += win
                for o, opos, *_ in theirs:
                    if opos != pos:   # the same lane has its own table; vs_rate uses this one across lanes only
                        vs[f"{c}|{o}"][0] += 1
                        vs[f"{c}|{o}"][1] += win
                if dmg is not None and tot_dmg and tot_taken:
                    f = fight[key]
                    f[0] += 1
                    f[1] += dmg / tot_dmg
                    f[2] += taken / tot_taken
                    f[3] += (cc or 0) / minutes
                    f[4] += (bld or 0) / minutes
    fights = {k: {"n": f[0], "dmg": f[1] / f[0], "tank": f[2] / f[0], "cc": f[3] / f[0], "bld": f[4] / f[0]}
              for k, f in fight.items() if f[0]}
    return {"curve": dict(curve), "vs": dict(vs), "fight": fights, **laning(db, by_id)}


OBJECTIVES = ("first_tower", "first_dragon", "first_grubs", "first_herald", "first_baron")
OBJ_KO = {"first_tower": "첫 포탑", "first_dragon": "첫 드래곤", "first_grubs": "첫 공허 유충",
          "first_herald": "첫 전령", "first_baron": "첫 바론"}
OBJ_EN = {"first_tower": "First tower", "first_dragon": "First dragon", "first_grubs": "First Voidgrubs",
          "first_herald": "First Herald", "first_baron": "First Baron"}


def obj_name(name):
    return t(OBJ_KO, OBJ_EN)[name]


def laning(db, by_id):
    """From games with Riot's laning fields (collected since 2026-12-20):
    lane     champ|pos|opp -> [games, lane wins (gold+XP lead at the end of laning), solo kills]
    lane_all champ|pos     -> the same over all opponents
    obj      champ|pos     -> [games, first tower, first dragon, first grubs, first herald, first baron] for its team"""
    if not db.execute("select 1 from sqlite_master where name='lane'").fetchone():
        return {"lane": {}, "lane_all": {}, "obj": {}}
    rows = db.execute("select l.match_id, l.team, l.position, p.champion_id, l.lane_adv, l.solo_kills "
                      "from lane l join picks p using (match_id, team, position) where l.lane_adv is not null")
    by_match = collections.defaultdict(dict)
    for mid, team, pos, cid, adv, solo in rows:
        by_match[mid][(team, pos)] = (by_id.get(cid, str(cid)), adv, solo or 0)
    lane, lane_all = collections.defaultdict(lambda: [0, 0, 0]), collections.defaultdict(lambda: [0, 0, 0])
    for g in by_match.values():
        for (team, pos), (c, adv, solo) in g.items():
            opp = g.get((300 - team, pos))
            for key in ([f"{c}|{pos}"] + ([f"{c}|{pos}|{opp[0]}"] if opp else [])):
                d = lane_all if key.count("|") == 1 else lane
                d[key][0] += 1
                d[key][1] += adv
                d[key][2] += solo
    obj = collections.defaultdict(lambda: [0] * (1 + len(OBJECTIVES)))
    for row in db.execute("select p.champion_id, p.position, " + ", ".join(f"o.{c}" for c in OBJECTIVES) +
                          " from objectives o join picks p using (match_id, team)"):
        d = obj[f"{by_id.get(row[0], str(row[0]))}|{row[1]}"]
        d[0] += 1
        for i, v in enumerate(row[2:], 1):
            d[i] += v or 0
    return {"lane": dict(lane), "lane_all": dict(lane_all), "obj": dict(obj)}


def build():
    snap = None if M.DB.exists() else M.read_snapshot()
    data = snap["plan"] if snap else stats()
    M.write_atomic(PLAN, json.dumps(data, ensure_ascii=False))
    return data


def load():
    """Cached stats; built when missing. Call build() after new games are collected."""
    return json.loads(PLAN.read_text(encoding="utf-8")) if PLAN.exists() else build()


# ---------- numbers ----------

def overall(P, key):
    rows = P["curve"].get(key, ())
    return sum(x[0] for x in rows), sum(x[1] for x in rows)


def curve_dev(P, key, b):
    """How much better (log-odds) the champion does in games of length bucket b than in all its games."""
    g, w = overall(P, key)
    base = M.shrunk(g, w, 50)
    bg, bw = P["curve"].get(key, [[0, 0]] * 3)[b]
    return M.logit(M.shrunk(bg, bw, K_CURVE, base)) - M.logit(base)


def lean(P, key):
    """> 0: stronger the longer the game goes; < 0: stronger early."""
    return curve_dev(P, key, 2) - curve_dev(P, key, 0)


def bucket_rates(P, key):
    return [{"games": g, "wr": w / g if g else None} for g, w in P["curve"].get(key, [[0, 0]] * 3)]


def vs_rate(P, solo, c, pc, o, po):
    """Win rate of c (role pc) in games where the enemy has o (role po), shrunk toward what the two
    champions' strengths predict. Same role: the lane matchup table, which is role-specific."""
    if pc == po:
        g = solo.c["lane"].get(f"{c}|{pc}|{o}", (0, 0))[0]
        return M.sigmoid(solo.strength(c, pc) - solo.strength(o, po) + solo.lane_edge(c, o, pc)), g
    g, w = P["vs"].get(f"{c}|{o}", (0, 0))
    expected = M.sigmoid(solo.strength(c, pc) - solo.strength(o, po))
    return M.shrunk(g, w, K_VS, expected), g


def fight_of(P, c, pos):
    f = P["fight"].get(f"{c}|{pos}")
    return f if f and f["n"] >= MIN_FIGHT else None


MIN_LANE = 15   # fewest games for a lane-phase matchup line
# Shrinkage for objective rates, checked on pro first objectives (cache/macro.csv, 2026-12-20): log loss over
# tower/dragon/grubs/herald 0.6877 at 200 → 0.6869 at 25 on the earlier half of games, 0.6875 → 0.6871 later.
K_OBJ = 25


# Checked against pro gold at 15 in 177 pro matchups with 8+ GRID games (2026-12-20): weighted correlation with the
# solo lead 0.30 at weight 0, 0.33 at 15, 0.45 at 1000 (sign agreement 56% → 67%); solo matchup-specific rates
# carry little that holds in pro, each champion's overall laning strength carries most of it.
LANE_PRIOR = 1000
LANE_EDGE = 0.03   # lead that counts as winning/losing lane: calls 52% of pro matchup games, 71% agree with pro gold (0.05: 34%, 78%)


def lane_phase(P, c, o, pos):
    """Who is ahead after laning (gold + XP), in games of exactly this matchup; else each champion's overall rate."""
    a, b = P.get("lane", {}).get(f"{c}|{pos}|{o}"), P.get("lane", {}).get(f"{o}|{pos}|{c}")
    ca, cb = P.get("lane_all", {}).get(f"{c}|{pos}"), P.get("lane_all", {}).get(f"{o}|{pos}")
    if a and a[0] >= MIN_LANE:
        # Matchup games pulled toward each champion's overall rate, LANE_PRIOR games' worth.
        rate = lambda x, base: (x[1] + LANE_PRIOR * base[1] / base[0]) / (x[0] + LANE_PRIOR) if base else x[1] / x[0]
        return {"games": a[0], "mine": rate(a, ca), "theirs": rate(b, cb) if b else None,
                "solo_kills": a[2] / a[0], "exact": True}
    a, b = ca, cb
    if a and b and a[0] >= MIN_LANE and b[0] >= MIN_LANE:
        return {"games": min(a[0], b[0]), "mine": a[1] / a[0], "theirs": b[1] / b[0], "solo_kills": a[2] / a[0], "exact": False}
    return None


def objectives(P, mine, theirs):
    """Chance our team takes each first objective, from how often each champion's team took it."""
    obj = P.get("obj", {})
    if not obj:
        return []
    out = []
    for i, name in enumerate(OBJECTIVES, 1):
        tot = [sum(v[0] for v in obj.values()), sum(v[i] for v in obj.values())]
        if not tot[0] or not tot[1]:
            continue
        base = tot[1] / tot[0]
        dev = lambda c, p: (lambda v: M.logit(M.shrunk(v[0], v[i], K_OBJ, base)) - M.logit(base))(obj.get(f"{c}|{p}", [0] * 6))
        games = min((obj.get(f"{c}|{p}", [0])[0] for p, c in [*mine.items(), *theirs.items()]), default=0)
        s =sum(dev(c, p) for p, c in mine.items()) - sum(dev(c, p) for p, c in theirs.items())
        # Each team's share of the objective, so ours and theirs add up to what gets taken at all.
        ours, opp = M.sigmoid(M.logit(base) + s / 2), M.sigmoid(M.logit(base) - s / 2)
        out.append({"key": name, "ko": obj_name(name), "ours": ours / (ours + opp), "games": games})
    return out


def time_curve(P, win, mine, theirs):
    """Our win probability if the game ends in each length bucket, starting from the draft estimate."""
    out = []
    for b in range(3):
        adj = sum(curve_dev(P, f"{c}|{p}", b) for p, c in mine.items()) \
            - sum(curve_dev(P, f"{c}|{p}", b) for p, c in theirs.items())
        out.append(M.sigmoid(M.logit(win) + adj))
    return out


# ---------- plans (Korean or English text, see riot.i18n) ----------

def verdict(p):
    """Internal code ("유리"/"팽팽"/"불리"); verdict_text() is what the page shows."""
    p = round(p, 3)   # as shown (one decimal): 47.0% is always 불리, never 팽팽 by a hair
    return "유리" if p >= 0.53 else "불리" if p <= 0.47 else "팽팽"


VERDICT_EN = {"유리": "Favored", "팽팽": "Even", "불리": "Unfavored"}


def verdict_text(v):
    return t(v, VERDICT_EN[v])


# Each sentence as (Korean, English); pick one with t(*pair).
LANE_TEXT = {
    ("유리", "early"): ("라인전 주도권이 있어요. 2·3·6레벨 타이밍에 적극적으로 딜교환하고, 웨이브를 밀어 둔 뒤 정글 합류·로밍으로 우위를 굴리세요.",
                      "You have lane priority. Trade hard on your level 2, 3 and 6 spikes, then shove the wave and roam "
                      "or join your jungler to snowball."),
    ("유리", "late"): ("라인전도 유리하고 시간도 우리 편이에요. 무리한 싸움 없이 CS·경험치 차이를 쌓고 포탑 방패를 챙기세요.",
                     "You win lane and time is on your side. Skip risky fights, build a CS and XP lead and take tower plates."),
    ("유리", "even"): ("라인전 우위를 CS와 포탑 방패 차이로 바꾸세요. 상대 정글 위치가 보일 때만 깊게 압박하세요.",
                     "Turn your lane lead into CS and tower plates. Only push deep when the enemy jungler is shown elsewhere."),
    ("팽팽", "early"): ("초반이 우리 시간이에요. 정글러와 선 2레벨·첫 갱 타이밍을 맞춰 먼저 앞서가세요.",
                      "The early game is ours. Sync level 2 and the first gank with your jungler to get ahead first."),
    ("팽팽", "late"): ("초반 손해만 피하면 돼요. 웨이브를 당겨 받고, 정글 갱에 대비해 와드를 먼저 두세요.",
                     "Just avoid falling behind early. Let the wave come to you and ward ahead of jungle ganks."),
    ("팽팽", "even"): ("실력 싸움이에요. 양 팀 정글 위치에 맞춰 웨이브를 밀지 당길지 정하세요.",
                     "A skill matchup. Push or freeze based on where both junglers are."),
    ("불리", "early"): ("라인전은 밀리기 쉽지만 게임이 빨리 끝날수록 우리에게 유리해요. 정글 지원으로 초반에 흐름을 바꾸거나, 어려우면 라인 스왑을 고려하세요.",
                      "This lane tends to go against us, but shorter games favor us. Use early jungle help to flip it, "
                      "or consider a lane swap."),
    ("불리", "late"): ("라인전은 버티는 게 목표예요. 포탑 가까이서 CS를 받고 상대가 로밍하면 바로 핑을 찍으세요. 후반에 역전할 수 있어요.",
                     "Survive the lane. Farm near your tower and ping as soon as they roam. You outscale them later."),
    ("불리", "even"): ("손해 최소화가 목표예요. 안전하게 CS를 받고 정글 갱을 피하며, 팀 싸움에서 만회하세요.",
                     "Minimize losses. Farm safely, avoid ganks and make it up in teamfights."),
}

# An even lane with even timing: the generic line would repeat in every lane, so each lane gets its own.
LANE_EVEN = {
    "TOP": ("팽팽한 맞대결이에요. 웨이브를 무리하게 밀지 말고, 상대 정글이 반대편에 보일 때만 딜교환하세요.",
            "Even matchup. Don't overpush, and trade only when the enemy jungler shows on the other side of the map."),
    "MIDDLE": ("팽팽한 맞대결이에요. 라인을 먼저 밀어 두고 강가에 먼저 도착하는 쪽이 정글 싸움 주도권을 가져요.",
               "Even matchup. Whoever shoves first and reaches the river first controls the jungle skirmishes."),
    "BOTTOM": ("팽팽한 맞대결이에요. 서포터와 2레벨 타이밍을 맞추고, 상대 정글 위치를 보고 웨이브를 밀지 당길지 정하세요.",
               "Even matchup. Sync level 2 with your support, and push or freeze based on the enemy jungler's position."),
}

JUNGLE_TEXT = {
    "유리": ("이 정글 대진은 우리 쪽 게임 승률이 높아요: 강가와 오브젝트 싸움을 먼저 여세요.",
           "Games with this jungle matchup go our way more often: open the river and objective fights first."),
    "불리": ("이 정글 대진은 우리 쪽 게임 승률이 낮아요: 혼자 싸우지 말고 라인 도움이 있을 때 싸우세요.",
           "Games with this jungle matchup go their way more often: do not fight alone, wait for lane help."),
    "early": ("상대 정글보다 초반이 강해요: 첫 바위게·카정·초반 교전으로 상대 성장을 막으세요.",
              "You are stronger early than their jungler: deny their growth with first Scuttle, invades and early skirmishes."),
    "late": ("상대 정글이 초반에 더 강해요: 상대 동선 반대편 캠프와 오브젝트를 챙기며 성장하세요.",
             "Their jungler is stronger early: farm camps and take objectives on the opposite side of their pathing."),
    "even": ("정글 힘의 시간대가 비슷해요: 라인 주도권이 있는 쪽 근처에서 움직이세요.",
             "Both junglers peak at similar times: play around the lanes with priority."),
}

SUPPORT_TEXT = {
    "유리": ("이 서포터 대진은 우리 쪽 게임 승률이 높아요: 원딜과 함께 레벨 우위 타이밍(2·3·6레벨)에 먼저 거세요.",
           "Games with this support matchup go our way more often: go in first with your ADC on level spikes (2, 3, 6)."),
    "팽팽": ("바텀 주도권은 정글 위치가 정해요: 강가·삼거리 시야를 먼저 잡으세요.",
           "Jungle positions decide bot priority: get river and tri-brush vision first."),
    "불리": ("이 서포터 대진은 우리 쪽 게임 승률이 낮아요: 무리하게 걸기보다 원딜이 CS를 받도록 시야와 갱 대비에 집중하세요.",
           "Games with this support matchup go their way more often: don't force engages. Focus on vision and gank cover so your ADC can farm."),
}

TIME_TEXT = (
    ("유충·첫 드래곤을 주도하고, 포탑 방패로 골드를 앞서가며 30분 전에 바론·한타로 끝내세요.",
     "Contest Voidgrubs and the first dragon, build a gold lead off tower plates and close with Baron or a teamfight before 30 minutes."),
    ("20분 전후 바론 시야를 먼저 잡고, 두 번째·세 번째 오브젝트 한타에서 승부하세요. 35분이 넘으면 무리한 교전을 줄이세요.",
     "Set up Baron vision first around 20 minutes and play for the second and third objective fights. "
     "Past 35 minutes, take fewer risky fights."),
    ("초반 교전을 피하고 상대 정글 반대편 오브젝트와 교환하세요. 웨이브를 관리하며 35분 이후 바론·장로 한타를 노리세요.",
     "Avoid early fights and trade objectives cross-map from their jungler. Manage waves and play for Baron "
     "and Elder fights after 35 minutes."),
)
# The best window's text assumes the other end is weak; when it is not, these replace it.
LATE_BUT_EARLY_OK = ("초반에도 앞서요: 오브젝트를 내주지 말고 웨이브를 관리하며 35분 이후 바론·장로 한타로 굳히세요.",
                     "We are ahead early too: give up no objectives, manage waves and seal it with Baron and Elder fights "
                     "after 35 minutes.")
MID_BUT_LATE_OK = ("20분 전후 바론 시야를 먼저 잡고, 두 번째·세 번째 오브젝트 한타에서 승부하세요. 35분 이후에도 앞서니 서두를 필요는 없어요.",
                   "Set up Baron vision first around 20 minutes and play for the second and third objective fights. "
                   "We are still ahead after 35 minutes, so there is no need to rush.")
# Favoured (or behind) at every game length: then "avoid early fights" / "fight head-on" would mislead.
AHEAD, BEHIND = 0.52, 0.48
# The curve is measured on solo queue lengths (BUCKETS: 25 and 30 min), shown as the same thirds of pro games: GRID
# pro games split into thirds at 30.0 and 34.5 min (solo: 37% under 25, 30% over 30; pro median 32 min). Read
# that way the curve's favoured side won 53.1% of 982 pro games where it moved the chance 2+ points; read on solo
# minutes it was a coin flip (50.8%), since only 3% of pro games end before 25 min (2026-12-20, README).
BUCKET_KO = ("30분 전", "30–35분", "35분 이후")
BUCKET_EN = ("before 30 min", "30–35 min", "after 35 min")

THREAT_TEXT = {
    "pick": ("끊는 능력이 강해요. 시야 없는 곳에 혼자 서지 마세요.",
             "Strong pick potential. Don't stand alone where you have no vision."),
    "engage": ("이니시가 강해요. 뭉쳐 있을 때 진입각을 주지 마세요.",
               "Strong engage. Don't give them an angle while you are grouped."),
    "dive": ("진입이 강해요. 백라인 보호 CC를 아껴 두세요.",
             "Strong dive. Save CC to peel for your backline."),
    "split": ("사이드 압박이 강해요. 사이드 웨이브를 놓치지 말고, 1:1보다 2명으로 대응하세요.",
              "Strong side-lane pressure. Don't lose side waves, and answer with two players rather than a 1v1."),
    "poke": ("견제가 강해요. 체력 관리가 우선이고, 붙을 각이 나올 때만 들어가세요.",
             "Strong poke. Manage your HP first and go in only when there is an angle."),
    "peel": ("아군 보호가 강해요. 보호 스킬이 빠진 뒤에 주 딜러를 노리세요.",
             "Strong peel. Go for their carry after the protective spells are down."),
    "scaling": ("후반 캐리력이 커요. 성장 전에 압박해야 해요.",
                "High late-game carry potential. Pressure them before they come online."),
    "early": ("초반이 강해요. 초반 교전을 피하고 버티세요.",
              "Strong early. Avoid early fights and survive."),
    "frontline": ("단단한 앞라인이에요. 무리하게 먼저 치기보다 뒤 라인을 노리세요.",
                  "Tanky front line. Rather than hitting it first, look for their backline."),
}

FIGHT_TEXT = {
    "engage": ("먼저 싸움을 여는 팀이에요. {engagers}의 진입을 신호로 5명이 함께 들어가고, 포커스는 상대 주 딜러 {their_carry}에게.",
               "We start the fights. Follow the engage from {engagers} as five and focus their main carry: {their_carry}."),
    "dive": ("백라인을 노리는 조합이에요. {engagers_ga} 상대 앞라인을 넘어 {their_carry_eul} 먼저 잡으세요. 진입은 상대 CC가 빠진 직후에.",
             "Backline dive comp. Use {engagers} to get past their front line and kill {their_carry} first. "
             "Go in right after their CC is down."),
    "poke": ("정면 한타보다 포킹이에요. 오브젝트 앞에서 거리를 유지하며 체력을 깎고, 상대 이니시({their_engage})에게 진입각을 주지 마세요.",
             "Poke rather than a straight 5v5. Hold range in front of objectives to chip HP, and give their engage "
             "({their_engage}) no angle."),
    "peel": ("주 딜러 {our_carry_eul} 지키는 조합이에요. CC를 아꼈다가 {our_carry}에게 들어오는 상대({their_divers})에게 쓰세요.",
             "Protect-the-carry comp around {our_carry}. Save CC for whoever dives {our_carry} ({their_divers})."),
    "pick": ("정면 5:5보다 끊는 싸움이에요. 시야를 먼저 장악하고 혼자 있는 상대를 잡은 뒤 오브젝트로 연결하세요.",
             "Look for picks rather than a straight 5v5. Take vision control first, pick off isolated enemies "
             "and turn it into objectives."),
    "split": ("사이드 운영 조합이에요. {splitter_ga} 사이드 라인을 밀고, 나머지는 중앙에서 버티며 정면 한타를 피하세요.",
              "Side-lane comp. {splitter} pushes a side lane while the other four hold the middle and avoid a straight teamfight."),
}


def names(keys, ko, nobody=None):
    return ", ".join(ko(k) for k in dict.fromkeys(keys)) or nobody or t("없음", "none")


def threat(prof, champ):
    """One line on the enemy champion's defining strength, from the comp labels."""
    strong = [tag for tag, w in prof.get(champ, {}).get("tags", {}).items() if w >= 2 and tag in THREAT_TEXT]
    return t(*THREAT_TEXT[strong[0]]) if strong else None


def lane_notes(P, solo, prof, mine, theirs, ko, pro_lane=None, sk=None, bd=None):
    """pro_lane: the pro model's lane counts {champ|pos|opp: [games, wins]}, shown next to solo queue.
    sk: skills.load(), for skill-by-skill advice and Riot's tips against the opponent.
    bd: (builds.read(), builds.item_names()), for danger windows, gank timing, builds and skill order."""
    out = []
    for pos in M.POSITIONS:
        c, o = mine.get(pos), theirs.get(pos)
        if not c or not o:
            continue
        p, g = vs_rate(P, solo, c, pos, o, pos)
        d = lean(P, f"{c}|{pos}") - lean(P, f"{o}|{pos}")
        timing = "late" if d > LEAN else "early" if d < -LEAN else "even"
        v = verdict(p)
        # Riot's flag marks a big gold+XP lead at the end of laning (11-19% of laners): only lanes, not jungle/support.
        lp = lane_phase(P, c, o, pos) if pos in ("TOP", "MIDDLE", "BOTTOM") else None
        lead = lp["mine"] - lp["theirs"] if lp and lp["theirs"] is not None else None
        # Who wins the lane follows the laning stat, not the matchup's win chance: against pro gold at 15 (177
        # matchups) the laning lead picked the side ahead 67% of the time, the win chance 50% (2026-12-20).
        lane_v = v if lead is None else "유리" if lead >= LANE_EDGE else "불리" if lead <= -LANE_EDGE else "팽팽"
        if pos == "JUNGLE":
            notes = ([t(*JUNGLE_TEXT[v])] if v in JUNGLE_TEXT else []) + [t(*JUNGLE_TEXT[timing])]
        elif pos == "UTILITY":
            notes = [t(*SUPPORT_TEXT[v])]
        else:
            notes = [t(*(LANE_EVEN[pos] if (lane_v, timing) == ("팽팽", "even") else LANE_TEXT[(lane_v, timing)]))]
        if pos == "BOTTOM" and mine.get("UTILITY") and theirs.get("UTILITY"):
            duo = {k: mine[k] for k in ("BOTTOM", "UTILITY")}
            vs_duo = {k: theirs[k] for k in ("BOTTOM", "UTILITY")}
            pd = M.sigmoid(solo.team_score(duo, vs_duo) - solo.team_score(vs_duo, duo))
            pair = f"{ko(duo['BOTTOM'])}+{ko(duo['UTILITY'])} vs {ko(vs_duo['BOTTOM'])}+{ko(vs_duo['UTILITY'])}"
            notes.append(t(f"바텀 2:2 ({pair}) 예상 승률 {pd:.0%}.", f"Bot 2v2 ({pair}): projected win rate {pd:.0%}."))
        th = threat(prof, o)
        if th:
            notes.append(t(f"상대 {ko(o)}: {th}", f"Enemy {ko(o)}: {th}"))
        if g < M.MIN_SHOW:
            notes.append(t(("이 맞대결은 솔로랭크 표본이 없어" if g == 0 else f"이 맞대결은 솔로랭크 표본이 {g}판뿐이라")
                           + ", 두 챔피언의 라인 기본 승률로 추정했어요.",
                           ("No solo queue games of this matchup" if g == 0 else f"Only {g} solo queue game{'s' if g > 1 else ''} of this matchup")
                           + ", so this is estimated from both champions' base lane win rates."))
        if lead is not None:
            if abs(lead) >= 0.05:
                # The generic line comes from the win rate and the game-length lean; the laning stat measures the
                # lane itself, so a generic line that says the opposite goes (it told a lane that falls behind to
                # "get ahead first").
                says_ahead = lane_v == "유리" or (lane_v, timing) == ("팽팽", "early")
                says_behind = lane_v == "불리" or (lane_v, timing) == ("팽팽", "late")
                if (says_ahead and lead < 0) or (says_behind and lead > 0):
                    notes = notes[1:]
                rates = f"{ko(c)} {lp['mine']:.0%} vs {ko(o)} {lp['theirs']:.0%}"
                notes.insert(0, t(f"라인전에서 크게 앞서는 비율: {rates}"
                                  + (f" (맞대결 {lp['games']}판, 챔피언 전체 성향으로 보정)" if lp["exact"] else " (각자 전체 경기 기준)") + ". "
                                  + ("라인전 주도권은 우리 쪽이에요." if lead > 0 else "라인전은 상대가 더 자주 앞서요. 버티는 운영을 하세요."),
                                  f"Big lead at the end of laning: {rates}"
                                  + (f" ({lp['games']} games of this matchup, leaning on each champion's overall rate)" if lp["exact"] else " (each across all their games)") + ". "
                                  + ("We have lane priority." if lead > 0 else "They get ahead more often: play to survive the lane.")))
        out.append({"pos": pos, "mine": c, "theirs": o, "win": p, "games": g, "verdict": verdict_text(v),
                    "pro": (pro_lane or {}).get(f"{c}|{pos}|{o}"), "lane_phase": lp,
                    "skills": skills.lane_advice(sk or {}, c, o, ko, pos=pos),
                    "tips": skills.tips((sk or {}).get(o, {}), "enemytips")[:2],
                    "build": builds.lane_lines(bd[0], bd[1], c, o, pos, list(theirs.values()), theirs.get("JUNGLE"), ko) if bd else [],
                    "timing": timing, "curve_mine": bucket_rates(P, f"{c}|{pos}"),
                    "curve_theirs": bucket_rates(P, f"{o}|{pos}"), "notes": notes})
    return out


def roles_of(P, team):
    """Carry (most damage), tank (most damage taken), CC per minute, from games with enough data."""
    known = {p: f for p, c in team.items() if (f := fight_of(P, c, p))}
    # With one or two picks the "most damage" champion may be a support: name roles from three picks on.
    carry = max(known, key=lambda p: known[p]["dmg"]) if len(known) >= 3 else None
    tank = max(known, key=lambda p: known[p]["tank"]) if len(known) >= 3 else None
    if tank and known[tank]["tank"] < TANK_SHARE:
        tank = None   # nobody on this team soaks much more than an even share
    return {"carry": carry and team[carry], "carry_share": carry and known[carry]["dmg"],
            "tank": tank and team[tank], "tank_share": tank and known[tank]["tank"],
            "cc": sum(x["cc"] for x in known.values()), "bld": {team[p]: x["bld"] for p, x in known.items()},
            "known": len(known)}


def with_tag(team, tag, prof):
    return [c for c in team.values() if prof.get(c, {}).get("tags", {}).get(tag)]


def leaders(team, tags, prof, n=2):
    """The n champions that carry these tags most (defining strengths first)."""
    score = {c: sum(prof.get(c, {}).get("tags", {}).get(tag, 0) for tag in tags) for c in team.values()}
    return [c for c in sorted(score, key=lambda c: -score[c]) if score[c]][:n]


def identity(team):
    """The fight style the teamfight section leads with: the comp's identity, else its strongest archetype."""
    return team["identity"] or max(comp.ARCHETYPES, key=lambda a: team["archetypes"][a])


def fight_plan(P, mine, theirs, prof, ko):
    us, them = comp.team(list(mine.values()), prof), comp.team(list(theirs.values()), prof)
    r_us, r_them = roles_of(P, mine), roles_of(P, theirs)
    ident = identity(us)
    splitters = sorted(with_tag(mine, "split", prof), key=lambda c: -r_us["bld"].get(c, 0))
    fill = {"engagers": names(leaders(mine, ("engage", "dive"), prof), ko, t("앞라인", "our front line")),
            "their_carry": ko(r_them["carry"]) if r_them["carry"] else t("원딜", "their ADC"),   # Korean templates already say "상대"
            "their_engage": names(leaders(theirs, ("engage",), prof), ko, t("들어오는 챔피언", "whoever goes in")),
            "our_carry": ko(r_us["carry"]) if r_us["carry"] else t("원딜", "our ADC"),
            "their_divers": names(leaders(theirs, ("dive", "engage"), prof), ko, t("들어오는 챔피언", "whoever goes in")),
            "splitter": ko(splitters[0]) if splitters else t("탑", "Our top laner")}
    fill.update({k + "_ga": skills.josa(fill[k], "이/가") for k in ("engagers", "splitter")})
    fill.update({k + "_eul": skills.josa(fill[k], "을/를") for k in ("their_carry", "our_carry")})
    out = [t(*FIGHT_TEXT[ident]).format(**fill)]
    if r_us["carry"]:
        out.append(t(f"우리 주 딜러: {ko(r_us['carry'])} (이 챔피언은 평균적으로 팀 피해의 {r_us['carry_share']:.0%}를 넣어요).",
                     f"Our main carry: {ko(r_us['carry'])} (deals {r_us['carry_share']:.0%} of team damage on average)."))
    if r_them["carry"]:
        out.append(t(f"상대 주 딜러: {ko(r_them['carry'])} (평균 팀 피해의 {r_them['carry_share']:.0%}): 한타 포커스 1순위예요.",
                     f"Their main carry: {ko(r_them['carry'])} ({r_them['carry_share']:.0%} of team damage on average): "
                     "first focus in teamfights."))
    if r_us["tank"]:
        out.append(t(f"우리 앞라인: {ko(r_us['tank'])} (팀이 받는 피해의 평균 {r_us['tank_share']:.0%}를 받아요).",
                     f"Our front line: {ko(r_us['tank'])} (takes {r_us['tank_share']:.0%} of the team's damage on average)."))
    if len(mine) == r_us["known"] == r_them["known"] == len(theirs):   # totals compare only when no pick is missing
        diff = r_us["cc"] - r_them["cc"]
        if abs(diff) >= 5:
            out.append(t(f"CC 총량은 {'우리가' if diff > 0 else '상대가'} 분당 {abs(diff):.0f}초 더 많아요: "
                         + ("먼저 묶고 싸우세요." if diff > 0 else "정면 대치보다 상대 CC를 빼고 들어가세요."),
                         f"{'We have' if diff > 0 else 'They have'} {abs(diff):.0f} more seconds of CC per minute: "
                         + ("lock them down first, then fight." if diff > 0
                            else "bait out their CC before going in instead of fighting head-on.")))
    if them["picks"] >= 3:
        magic = True if them["ap"] >= 0.65 else False if them["ap"] <= 0.35 else None
        if magic is not None:
            out.append(t(f"상대 피해가 {'마법' if magic else '물리'}에 몰려 있어요 (마법 {them['ap']:.0%}): "
                         f"{'마법 저항력' if magic else '방어력'} 아이템 효율이 높아요.",
                         f"Their damage is mostly {'magic' if magic else 'physical'} ({them['ap']:.0%} magic): "
                         f"{'magic resist' if magic else 'armor'} items are efficient."))
    # Timing comes from the measured game-length curve in the macro plan, not from the labels;
    # a champion that measurably soaks damage counts as frontline even if its label does not say so.
    return out + [w for w in comp.warnings(us, them, curve=False) if not (r_us["tank"] and w == comp.no_frontline())]


def macro_plan(P, curve, mine, theirs, prof, ko):
    best = max(range(3), key=lambda b: curve[b])
    buckets = t(BUCKET_KO, BUCKET_EN)
    path = " → ".join(f"{k} {p:.0%}" for k, p in zip(buckets, curve))
    # Under 5 points apart the solo queue time slices don't tell the windows apart; and when we are favoured
    # at every length, "avoid early fights" would be wrong even if one window is higher.
    flat = max(curve) - min(curve) < 0.05
    if min(curve) >= AHEAD:
        out = [t(f"어느 시간대든 우리가 앞서요 ({path}). 초반부터 오브젝트를 주도하고, 얻은 이득으로 바로 다음 오브젝트를 압박하세요."
                 + ("" if flat else f" 가장 유리한 건 {skills.josa(BUCKET_KO[best], '이에요/예요')}."),
                 f"We are ahead at every game length ({path}). Contest objectives from the start and use each lead "
                 "to pressure the next one." + ("" if flat else f" We are strongest when the game ends {'at ' * (best == 1)}{BUCKET_EN[best]}."))]
    elif max(curve) <= BEHIND:
        out = [t(f"어느 시간대든 불리해요 ({path}). 대등한 정면 한타는 피하고, 상대 실수(혼자 있는 상대, 빠진 궁극기)가 보일 때 싸움을 여세요."
                 + ("" if flat else f" 그나마 나은 건 {skills.josa(BUCKET_KO[best], '이에요/예요')}."),
                 f"We are behind at every game length ({path}). Skip even teamfights and start fights off their "
                 "mistakes (someone caught alone, a key ultimate used)." + ("" if flat else f" Our best window is {BUCKET_EN[best]}."))]
    elif flat:
        out = [t(f"시간대별 차이가 작아요 ({path}). 게임 시간보다 오브젝트마다 시야와 라인 우선권을 먼저 잡는 쪽이 이겨요.",
                 f"Game length barely matters ({path}). Each objective goes to the side that sets up vision and lane priority first.")]
    else:
        # Rounded like the path above: "25분 전 52%" next to "avoid early fights" reads as a contradiction.
        ok = lambda p: round(p, 2) >= AHEAD
        text = (LATE_BUT_EARLY_OK if best == 2 and ok(curve[0])
                else MID_BUT_LATE_OK if best == 1 and ok(curve[2]) else TIME_TEXT[best])
        out = [t(f"가장 강한 시간대는 {skills.josa(BUCKET_KO[best], '이에요/예요')} ({path}). {text[0]}",
                 f"Our strongest window is {BUCKET_EN[best]} ({path}). {text[1]}")]
    r = roles_of(P, mine)
    split = sorted(with_tag(mine, "split", prof), key=lambda c: -r["bld"].get(c, 0))
    if split:
        bld = r["bld"].get(split[0])
        out.append(t(f"사이드 담당: {ko(split[0])}" + (f" (분당 건물 피해 {bld:.0f})" if bld else "")
                     + ". 중반부터 사이드 웨이브를 맡기고, 나머지는 반대편 오브젝트 앞에서 대치하세요.",
                     f"Side laner: {ko(split[0])}" + (f" ({bld:.0f} building damage per minute)" if bld else "")
                     + ". From mid game give them the side wave while the rest hold in front of the objective on the other side."))
    us, them = comp.team(list(mine.values()), prof), comp.team(list(theirs.values()), prof)
    if us["archetypes"]["pick"] >= 3:
        out.append(t("시야 싸움이 핵심이에요: 오브젝트 1분 전부터 상대 정글 입구에 와드를 깔고 끊어 내세요.",
                     "Vision decides this game: ward their jungle entrances a minute before each objective and pick them off."))
    # An engage or dive comp is told to start fights in the teamfight section: "avoid straight fights" would contradict it.
    if us["archetypes"]["poke"] >= 3 and identity(us) not in ("engage", "dive"):
        out.append(t("포탑 공략은 포킹으로: 상대가 수비하러 오면 체력을 깎고, 정면 싸움은 피하세요.",
                     "Siege towers with poke: chip them down when they come to defend and avoid straight fights."))
    if them["archetypes"]["split"] >= 3:
        who = names(with_tag(theirs, 'split', prof), ko)
        out.append(t(f"상대 사이드 운영({who})에 대비: 사이드 웨이브를 먼저 밀어 두고, 1:1이 불리하면 2명이 대응하세요.",
                     f"Prepare for their side-lane pressure ({who}): push side waves out early and answer with two "
                     "if the 1v1 is lost."))
    return out


def plan(solo, P, prof, win, mine, theirs, ko, pro_lane=None, sk=None, bd=None):
    """Everything for one side. mine/theirs: {pos: champ}; win: our win probability from the draft model;
    sk: skills.load() for skill-level advice."""
    matrix = [{"mine": c, "pos": p, "cells": [{"theirs": o, "pos": q, **dict(zip(("win", "games"), vs_rate(P, solo, c, p, o, q)))}
                                              for q, o in theirs.items()]}
              for p, c in mine.items()]
    out = {"matrix": matrix}
    if mine and theirs:
        curve = time_curve(P, win, mine, theirs)
        obj = [o for o in objectives(P, mine, theirs) if o["games"] >= MIN_LANE]
        macro = macro_plan(P, curve, mine, theirs, prof, ko)
        strong = [o for o in obj if abs(o["ours"] - 0.5) >= 0.04]
        if strong:
            odds = ", ".join(f"{o['ko']} {o['ours']:.0%}" for o in strong)
            ahead = max(strong, key=lambda o: abs(o["ours"] - .5))["ours"] > .5
            macro.insert(1, t("오브젝트 예상: " + odds + ". "
                              + ("우리가 앞서는 오브젝트부터 주도하세요." if ahead else "상대가 앞서는 오브젝트는 내주고 반대편에서 교환하세요."),
                              "Objective odds: " + odds + ". "
                              + ("Lead with the objectives we are favored on." if ahead
                                 else "Concede the ones they are favored on and trade on the other side of the map.")))
        out.update(lanes=lane_notes(P, solo, prof, mine, theirs, ko, pro_lane, sk, bd), curve=curve, objectives=obj,
                   fight=fight_plan(P, mine, theirs, prof, ko) + skills.fight_keys(sk or {}, mine.values(), theirs.values(), ko),
                   macro=macro)
    return out


# ---------- check ----------

def check():
    """Held-out solo games: does knowing each champion's game-length curve improve the prediction for
    games of that length? If not, the time curve is noise and should not be shown."""
    db = sqlite3.connect(M.DB, timeout=60)
    dur = dict(db.execute("select match_id, duration from matches"))
    created = dict(db.execute("select match_id, created from matches"))
    _, _, by_id = M.champion_index()   # load_matches drops match ids, which the durations need
    games = collections.defaultdict(lambda: {100: {}, 200: {}, "winner": None})
    for mid, team, pos, cid, win in db.execute("select match_id, team, position, champion_id, win from picks"):
        g = games[mid]
        g[team][pos] = by_id.get(cid, str(cid))
        if win:
            g["winner"] = team
    full = sorted((mid for mid, g in games.items() if len(g[100]) == 5 and len(g[200]) == 5 and g["winner"]
                   and dur.get(mid, 0) >= MIN_DURATION), key=lambda m: created[m])
    cut = int(len(full) * 0.85)
    train, test = full[:cut], full[cut:]
    solo = M.Model(M.count([games[m] for m in train]))
    curve = collections.defaultdict(lambda: [[0, 0], [0, 0], [0, 0]])
    for mid in train:
        g, b = games[mid], bucket(dur[mid])
        for team in (100, 200):
            for pos, c in g[team].items():
                curve[f"{c}|{pos}"][b][0] += 1
                curve[f"{c}|{pos}"][b][1] += g["winner"] == team
    P = {"curve": dict(curve)}
    ll = [0.0, 0.0]
    for mid in test:
        g = games[mid]
        p0 = solo.blue_win(g[100], g[200])
        p1 = time_curve(P, p0, g[100], g[200])[bucket(dur[mid])]
        y = g["winner"] == 100
        for i, p in enumerate((p0, p1)):
            p = min(max(p, 1e-6), 1 - 1e-6)
            ll[i] -= math.log(p if y else 1 - p)
    n = len(test)
    return {"test_games": n, "log_loss_draft": ll[0] / n, "log_loss_with_length": ll[1] / n}


if __name__ == "__main__":
    if sys.argv[1:] == ["check"]:
        print(check())
    else:
        build()
        print(f"-> {PLAN}")
