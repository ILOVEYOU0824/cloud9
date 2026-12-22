"""Fearless Draft analysis over cache/drafts.csv.

Writes reports/fearless_report.md: aggregate findings only (no raw data),
so the report is safe to commit.

Usage:
    python -m fearless.analyze [--team "Cloud9 Kia"] [--season 2026]
"""
import argparse
import collections
import csv
import pathlib
import statistics

ROOT = pathlib.Path(__file__).resolve().parent.parent
DRAFTS = ROOT / "cache" / "drafts.csv"
REPORT = ROOT / "reports" / "fearless_report.md"

COMFORT_MIN = 3        # a pick is "comfort" if the player had played it at least this often before
HISTORY_FROM = "2025-07-01"  # familiarity stats only after six months of history exist


def load():
    with open(DRAFTS, encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["seq"] = int(r["seq"])
        r["game_number"] = int(r["game_number"])
        r["won"] = int(r["won"])
    games = collections.defaultdict(list)
    for r in rows:
        games[r["game_id"]].append(r)
    for g in games.values():
        g.sort(key=lambda r: r["seq"])
        first_team = g[0]["team_id"]
        for r in g:
            r["drafts_first"] = int(r["team_id"] == first_team)
    return rows, games


def add_familiarity(rows):
    """prior = how many earlier pro games this player had on this champion."""
    seen = collections.Counter()
    picks = [r for r in rows if r["action"] == "pick"]
    picks.sort(key=lambda r: (r["started_at"], r["seq"]))
    by_game = collections.defaultdict(list)
    for r in picks:
        by_game[r["game_id"]].append(r)
    for gid in sorted(by_game, key=lambda g: by_game[g][0]["started_at"]):
        for r in by_game[gid]:
            r["prior"] = seen[(r["player"], r["champion"])]
        for r in by_game[gid]:
            seen[(r["player"], r["champion"])] += 1
    return picks


def pct(a, b):
    return f"{100 * a / b:.0f}%" if b else "-"


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def fearless_check(picks):
    series = collections.defaultdict(list)
    for r in picks:
        series[r["series_id"]].append(r)
    multi = repeats = 0
    for ps in series.values():
        if len({r["game_id"] for r in ps}) < 2:
            continue
        multi += 1
        c = collections.Counter(r["champion"] for r in ps)
        repeats += any(v > 1 for v in c.values())
    return multi, repeats


def comfort_by_game_number(picks):
    rows = []
    for n in range(1, 6):
        ps = [r for r in picks if r["game_number"] == n and r["started_at"] >= HISTORY_FROM]
        if not ps:
            continue
        comfort = sum(r["prior"] >= COMFORT_MIN for r in ps)
        new = sum(r["prior"] == 0 for r in ps)
        rows.append([f"Game {n}", len({r['game_id'] for r in ps}), pct(comfort, len(ps)), pct(new, len(ps)),
                     f"{statistics.mean(r['prior'] for r in ps):.1f}"])
    return rows


def comfort_edge_winrate(picks):
    """In games 3-5, does the team with more comfort picks left win more often?"""
    by_game = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in picks:
        if r["game_number"] >= 3 and r["started_at"] >= HISTORY_FROM:
            by_game[r["game_id"]][r["team_id"]].append(r)
    edge_games = edge_wins = 0
    for teams in by_game.values():
        if len(teams) != 2:
            continue
        (a, pa), (b, pb) = teams.items()
        ca = sum(r["prior"] >= COMFORT_MIN for r in pa)
        cb = sum(r["prior"] >= COMFORT_MIN for r in pb)
        if ca == cb:
            continue
        better = pa if ca > cb else pb
        edge_games += 1
        edge_wins += better[0]["won"]
    return edge_games, edge_wins


def first_drafter_winrate(games, season):
    total = wins = 0
    blue_first = 0
    for g in games.values():
        if not g[0]["started_at"].startswith(season):
            continue
        total += 1
        wins += g[0]["won"]
        blue_first += g[0]["side"] == "blue"
    return total, wins, blue_first


def team_profile(team, rows, picks, season):
    lines = []
    tp = [r for r in picks if r["team_name"] == team and r["started_at"].startswith(season)]
    if not tp:
        return [f"_No {season} games found for {team}._"]
    games = {r["game_id"]: r for r in tp}
    series_ids = {r["series_id"] for r in tp}
    lines.append(f"**{len(games)} games in {len(series_ids)} series ({season})**, "
                 f"record {sum(r['won'] for r in games.values())}-{sum(1 - r['won'] for r in games.values())}.\n")

    by_n = collections.defaultdict(lambda: [0, 0])
    for r in games.values():
        by_n[r["game_number"]][0] += 1
        by_n[r["game_number"]][1] += r["won"]
    lines.append(table(["Game in series", "Games", "Win rate"],
                       [[f"Game {n}", v[0], pct(v[1], v[0])] for n, v in sorted(by_n.items())]))

    lines.append("\n**Champion pools** (distinct champions per player; a Bo5 under Fearless needs 5 per player):\n")
    pool = collections.defaultdict(collections.Counter)
    for r in tp:
        pool[r["player"]][r["champion"]] += 1
    prow = []
    for player, c in sorted(pool.items(), key=lambda kv: len(kv[1])):
        top = ", ".join(f"{ch} {n}" for ch, n in c.most_common(5))
        prow.append([player, sum(c.values()), len(c), top])
    lines.append(table(["Player", "Games", "Distinct", "Most played (games)"], prow))

    lines.append("\n**What they spend first** (Game 1 picks, most frequent):\n")
    g1 = collections.Counter(r["champion"] for r in tp if r["game_number"] == 1)
    n_g1 = sum(1 for r in games.values() if r["game_number"] == 1)
    lines.append(", ".join(f"{ch} {n}/{n_g1}" for ch, n in g1.most_common(8)))

    lines.append("\n\n**What they reach for late** (Game 3+ picks):\n")
    late = collections.Counter(r["champion"] for r in tp if r["game_number"] >= 3)
    n_late = sum(1 for r in games.values() if r["game_number"] >= 3)
    lines.append(", ".join(f"{ch} {n}/{n_late}" for ch, n in late.most_common(8)) or "-")

    bans = [r for r in rows if r["action"] == "ban" and r["started_at"].startswith(season)
            and r["series_id"] in series_ids]
    own = collections.Counter(r["champion"] for r in bans if r["team_name"] == team and r["seq"] <= 6)
    vs = collections.Counter(r["champion"] for r in bans if r["team_name"] != team and r["seq"] <= 6)
    lines.append(f"\n\n**First-phase bans by {team}:** " + ", ".join(f"{c} {n}" for c, n in own.most_common(6)))
    lines.append(f"\n\n**First-phase bans against {team}:** " + ", ".join(f"{c} {n}" for c, n in vs.most_common(6)))

    fam = [r for r in tp if r["started_at"] >= HISTORY_FROM]
    lines.append("\n\n**Comfort by game number** (share of picks the player had played "
                 f"{COMFORT_MIN}+ times before):\n")
    lines.append(table(["Game", "Picks", "Comfort", "First-time"],
                       [[f"Game {n}", len(ps), pct(sum(r['prior'] >= COMFORT_MIN for r in ps), len(ps)),
                         pct(sum(r['prior'] == 0 for r in ps), len(ps))]
                        for n in range(1, 6)
                        for ps in [[r for r in fam if r["game_number"] == n]] if ps]))
    return lines


def league_overview(picks, team, season, league="LCS"):
    """One line per team in the target team's league: depth and late-series results."""
    lp = [r for r in picks if r["started_at"].startswith(season) and r["event"].startswith(league)]
    by_team = collections.defaultdict(list)
    for r in lp:
        by_team[r["team_name"]].append(r)
    out = []
    for name, ps in by_team.items():
        games = {r["game_id"]: r for r in ps}
        late = [r for r in games.values() if r["game_number"] >= 3]
        pool = collections.defaultdict(set)
        for r in ps:
            pool[r["player"]].add(r["champion"])
        regulars = {p: c for p, c in pool.items() if sum(r["player"] == p for r in ps) >= 10}
        shallow = min(regulars.items(), key=lambda kv: len(kv[1])) if regulars else ("-", set())
        g1 = collections.Counter(r["champion"] for r in ps if r["game_number"] == 1)
        out.append([name, len(games),
                     pct(sum(r["won"] for r in games.values()), len(games)),
                     f"{pct(sum(r['won'] for r in late), len(late))} ({len(late)})",
                     f"{shallow[0]} ({len(shallow[1])})",
                     ", ".join(c for c, _ in g1.most_common(3))])
    out.sort(key=lambda row: -row[1])
    return table(["Team", "Games", "Win rate", "Game 3+ win rate (games)",
                  "Shallowest regular pool", "Top Game 1 picks"], out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--team", default="Cloud9 Kia")
    ap.add_argument("--season", default="2026")
    args = ap.parse_args()

    rows, games = load()
    picks = add_familiarity(rows)
    out = ["# Fearless Draft findings", "",
           f"Source: official GRID LoL data, {len(games)} games. Generated by `python -m fearless.analyze`.", ""]

    multi, repeats = fearless_check(picks)
    out += ["## 1. Every league in the data plays hard Fearless", "",
            f"Of {multi} multi-game series, {repeats} had any champion picked twice (by either team). "
            "So a champion picked once is gone for both teams for the rest of the series.", ""]

    out += ["## 2. Comfort drains as a series goes on", "",
            f"Picks from {HISTORY_FROM} on, so every player has six months of history. "
            f"Comfort = player had played the champion {COMFORT_MIN}+ times before in pro play.", "",
            table(["Game", "Games", "Comfort picks", "First-time picks", "Avg prior games on champ"],
                  comfort_by_game_number(picks)), ""]

    eg, ew = comfort_edge_winrate(picks)
    out += ["## 3. In Games 3-5, the team with more comfort left wins more", "",
            f"In {eg} late games where one team had more comfort picks than the other, "
            f"that team won {ew} ({pct(ew, eg)}).", ""]

    total, wins, blue_first = first_drafter_winrate(games, args.season)
    out += [f"## 4. First selection in {args.season}", "",
            f"In {total} games, the team that banned and picked first was on blue side in "
            f"{pct(blue_first, total)} of them and won {pct(wins, total)}.", ""]

    out += [f"## 5. Team profile: {args.team}", ""] + team_profile(args.team, rows, picks, args.season) + [""]

    out += [f"## 6. LCS {args.season} at a glance", "",
            "Shallowest regular pool = the player (10+ games) with the fewest distinct champions: "
            "the first one Fearless squeezes in a long series.", "",
            league_overview(picks, args.team, args.season), ""]

    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
