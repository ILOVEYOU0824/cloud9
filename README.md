# Fearless Draft Planner

[![Checks](https://github.com/ILOVEYOU0824/cloud9/actions/workflows/checks.yml/badge.svg)](https://github.com/ILOVEYOU0824/cloud9/actions/workflows/checks.yml)

A draft room for Cloud9's League of Legends coaches under Fearless Draft: the real 20-step tournament draft with
first selection and Fearless locks across a Bo3/Bo5, a live win chance, pick and ban recommendations, the
opponent's likely next choice, and the evidence behind every number.
Cloud9 x JetBrains: Sky's The Limit Hackathon 2026, Category 2 (LoL). It is a PyCharm project (shared
run configurations are in `.idea/runConfigurations`); how JetBrains tools were used is in [AI_SHOWCASE.md](AI_SHOWCASE.md).

## Quick start (no Riot API key needed)

You need Python 3.11+ and the official GRID starter data. The data must never be committed here: clone it next to
this repository and point `STL_DATA_DIR` at it.

```
git clone --filter=blob:none --sparse https://github.com/cloud9esports/stl-hackathon-2026-grid-starter.git
cd stl-hackathon-2026-grid-starter
git sparse-checkout set lol meta
cd ..
```

Then, in this repository, one command builds everything and opens the dashboard on http://127.0.0.1:8765
(two to three minutes; it stops and names the step if one fails):

```
pip install -r requirements.txt     # zstandard, to read the GRID feeds
python -m riot.setup                # all build steps below, then the dashboard (--no-serve: build only)
```

In PyCharm this is the run configuration "Setup and run (judges)". If the data is somewhere else, set
`STL_DATA_DIR` to it (PowerShell: `$env:STL_DATA_DIR = "..\stl-hackathon-2026-grid-starter"`; macOS/Linux:
`export STL_DATA_DIR=../stl-hackathon-2026-grid-starter`), or put the line `STL_DATA_DIR=<path>` in a file named `.env` here,
which every PyCharm run configuration picks up.

On macOS and Linux, make a virtual environment first (`python3 -m venv .venv && source .venv/bin/activate`): Homebrew
and Debian refuse `pip install` without one, and inside it `python` is the right name. If step 4 stops with
`CERTIFICATE_VERIFY_FAILED` on macOS, run "Install Certificates.command" from the Python folder in Applications.

The same steps one by one:

```
python -m fearless.extract          # GRID drafts -> cache/drafts.csv
python -m fearless.macro            # GRID game events -> cache/macro.csv (jungle starts, first objectives)
                                    #   and cache/flow_games.json (placed, timed kills, objectives, towers)
python -m fearless.player_stats     # GRID game events -> cache/player_games.csv (K/D/A, gold at 15)
python -m riot.ddragon              # champion names, abilities and icons from Riot's Data Dragon -> cache/
python -m riot.model build          # fit the draft model -> cache/model.json
python -m riot.plan                 # game-plan statistics -> cache/plan.json
python -m riot.server               # dashboard on http://127.0.0.1:8765
python -m unittest discover         # tests
```

In PyCharm the same steps are the run configurations "1 GRID drafts" to "6 Game plan stats", then "Dashboard"
(`STL_DATA_DIR` in `.env` or your environment if the data is not next to this repository).

Solo queue statistics (about 162,000 Master+ games from KR, NA and EUW, collected through Riot's official API)
ship as a summary, `riot/solo_snapshot.json.gz`: champion and matchup counts, game-length, laning and teamfight
stats, and what 135,701 of those games' minute-by-minute timelines show (skill orders, item builds, lane danger
windows by matchup, jungle gank timing) and how often each champion takes Teleport, with no match ids and no player data. The model build uses it whenever `cache/riot.sqlite` is missing.

### Collecting solo queue games yourself (optional, needs a Riot API key)

```
python -m riot.collect --platform kr --region asia   # Master+ solo queue games -> cache/riot.sqlite (RIOT_API_KEY in .env)
python -m riot.model build && python -m riot.plan
python -m riot.timeline --region asia               # minute-by-minute timelines of the stored games
python -m riot.builds                                # skill orders, builds, lane danger windows -> cache/builds.json
python -m riot.model snapshot                        # refresh riot/solo_snapshot.json.gz from the new build
```

The item-against-this-enemy-team table was checked on the newest 20% of timeline games, comparing players in
the same lane state at 10 minutes: those who bought the suggested first core item won 50.4%, others 50.3%
(z 0.99), no better than simply buying the most common item. So the screen calls it the item that won most
against such teams, not a recommendation. Lane danger windows pull each matchup toward the champion's usual
death rate in that window (50 pseudo-games), so a few unlucky games do not read as a danger window.

At a development key's rate limits one region adds about 2,000 games an hour; it resumes where it stopped, and
other regions (`--platform na1 --region americas`, `--platform euw1 --region europe`) run in parallel because
each region has its own limit. Players' solo queue form (`python -m riot.players`) reads their Riot IDs from a
local, git-ignored `riot/accounts.json`: pro players' accounts are never committed or shown on screen.
`python -m riot.pro_solo --region americas` (and `asia`, `europe`) adds, from the same accounts, their champion mastery
and the first item, boots and skill order of their last 30 ranked games (Match-V5 timelines) to
`cache/pro_solo_<region>.json`; stop `riot.timeline` for that region while it runs.

## Data and license

The code is MIT-licensed (LICENSE). The GRID data is licensed by Cloud9 for this hackathon only and is not in
this repository; everything built from it stays in the git-ignored `cache/`. Champion names, abilities and icons
come from Riot's Data Dragon. Fearless Draft Planner isn't endorsed by Riot Games and doesn't reflect the views or
opinions of Riot Games or anyone officially involved in producing or managing Riot Games properties. Riot Games,
and all associated properties are trademarks or registered trademarks of Riot Games, Inc.

## Dashboard

- **Draft**: the 20-step tournament draft with first selection and Fearless locks. Each step ranks picks by the
  win chance left after the opponent's best counter-pick (or bans by the opponent's win chance), using pro games
  and team strength (players' tournament Elo), with the order leaning toward champions our remaining players played
  in their last six months of pro games (recent games count more, halving every 30 days). The opponent's likely next choices come from their last six months (newer
  games count more, halving every 60 days) plus the current pro meta, and for bans the team's bans in this series' earlier games, each with the player who would play it and the blue win chance if it is picked (for a
  ban, the player of ours it would take a champion from, if they have 3+ pro games on it).
  Picks that pros play in more than one lane are tagged as flex picks (by each player's usual position). Once
  picks are in, everything leans toward the roles still open: our picks, the counter we expect, the bans we
  suggest (the hint names the roles the opponent still needs) and the opponent's predicted picks and bans. A pick
  card warns in red when the champion mostly plays a role we already filled.
- **Before the first ban**: the blue-listed team's win chance on blue and on red (side term + team strength), for
  choosing a side; hovering the first-selection label shows that drafting first did not win more in the data.
- **Computer opponent (practice)**: "Computer drafts for" (under "Practice & preview") lets the computer ban and pick for blue, red or both. Each move is drawn
  from that team's likely choices (their scouting share), so repeated runs of "Restart this game" explore
  different drafts; undo steps back to your own turn. "Toughest picks" makes it play its own top
  recommendation instead.
- **Simulate the rest**: "Simulate the rest 200 times" finishes the draft 200 times from the board as it stands, both teams
  drafting from their habits (`/api/simulate`, about 1.5 s), and lists per team the average win chance, the most
  picked and banned champions and the team's win chance when each pick came up.
- **Game preview on the map**: "Game preview on the map" plays the likely game between the two chosen teams on a drawn
  Summoner's Rift: the drafted champions start in base, junglers open on their usual side, and the expected moments
  arrive at both teams' usual times (each team's last year of GRID games, shrunk toward the league with 6 games of
  league average): first kill in the lane where the likely taker gets its early kills, grubs, each dragon, Herald,
  Atakhan, Baron, Elder, teamfights (3+ kills within 15 s; the first comes at about 15:00 in pro play), towers and
  inhibitors (the ones winners and losers of such games usually take, at their usual times) and the end, at the
  winner's usual win length. Each moment shows who is likely to get it: the side's league share (blue takes the
  first dragon in only ~37% of pro games but the first grubs in ~62% and the first Herald in ~64%) plus each team's
  edge over what its sides would give an average team (log-odds, shrunk by 24 games), nudged by the draft's win
  chance. Which objectives exist and their times come from the newest season (Atakhan is gone in 2026); sides and
  edges from every game. Held-out check (oldest 80% of games predict the newest 340): who takes it first, log loss
  3.417 → 3.266 over first kill, dragon, grubs, Herald and Baron (the old side-blind version was worse than a coin
  flip on dragon and grubs); teamfight winner 0.6931 (coin flip) → 0.6757. Times stay rough: typical miss is about
  50 s for grubs and Herald, 1.5 min for the first dragon, 2.5 min for first blood, 3.5 min for Baron and 7 min for
  the first teamfight, so the map shows a usual game, not a forecast to the minute. Teams group 35 s before an objective or fight (a dashed ring; GRID has
  no continuous positions, so this lead time is a convention, not a measurement), champions lost in a fight wait in
  base for their respawn, and destroyed structures fade. Open pick slots are filled with each team's most likely
  pick (dashed ring), so every champion has a face. A champion far from a fight joins by Teleport (if solo queue
  Master+ players take it on that champion in that lane at least half the time, shrunk toward the lane with 10 games;
  `python -m riot.spells --region asia` samples the spells) or by a map-wide ultimate (Shen, Twisted Fate, Galio,
  Pantheon, Nocturne, Ryze, Taliyah: as many casts as pros make per game in GRID), one per team per fight, within
  rough cooldowns; a beam shows it. Play, pause, speed, a time slider, a clickable list of
  moments, each team's habits in words and an optional layer of where each team got its kills.
- **Players' solo queue habits**: player cards show champion mastery (all-time points: old mains recent games miss)
  and, per champion, the usual first item, boots and skill order of their last 30 ranked games.
- **Rookies**: a player with no main champion in the pro data (new to LCS, or from a league GRID does not cover) shows
  their most played recent solo queue champions instead, labeled as solo queue. They are information for the coach; the
  win chance still treats the player as unproven.
- **Check on real games** (`/api/proof`, `riot/proof.py`): the 255 held-out pro games with the model's call for each, how
  often its favorites really won, and a step-by-step replay: the real ban or pick, our top five at that moment and the
  win chance after it. The model behind it is the one the published test score comes from (built only from the older 85%
  of pro games), and each replay counts only what was known before that game: player pools, bans faced, league meta,
  the series so far. The last step equals the published prediction for that game (tested). Two games have incomplete draft
  records and show the final call only.
- **Champion lists**: role filters follow where pros play a champion (10%+ of its pro games, solo queue 20%+ when it
  has under 10 pro games), and the draft's full list has its own search box.
- **Matchup screen** (main screen; click the title to return): the draft tab opens on team choice by logo, series format and first selection. With both teams
  set it shows the briefing: each lane's two players with their record against each other, gold at 15 and main
  champions; past meetings, win chance before the draft on either side, lopsided lanes (5+ meetings), early habits;
  and three ban targets for each team. "Start the draft" opens the pick screen; "Matchup & briefing" returns to it.
- **Commentary**: every draft step says what it is for (common pro drafting principles, not a model result) and which
  lanes and players are still open. The recommendation under the pointer gets a few sentences built only from the numbers
  the ranking and records hold; a ban that barely moves the win chance says so. After the last pick, a table
  gives each lane's matchup win rate with its first piece of advice.
- **Pick screen**: laid out like the in-game champion select: team logos, bans and win chance on top, one slot per
  lane on each side, champion tiles in the middle (role filter, search, recommended order; used and Fearless-locked
  champions grayed out at the end). An open slot shows that player's main champions still available: click one to pick
  it, or to ban it from the other side. Each recommendation shows one reason; the numbers behind it, the likely
  choices, comps, champions left and team records are folded under it. After the last pick the middle shows the few
  things to remember and the win buttons. Settings and practice tools sit in two menus at the bottom right.
- **Team logos**: 18 of the 35 current teams have a freely licensed logo on Wikimedia Commons. `riot/roster.json` holds
  only the link; the server fetches each once into `cache/logos` (git-ignored). The other teams show their short code on
  a team color. To use your own file, save it as `cache/logos/<team name>.png` (spaces and symbols as `-`, e.g.
  `Team-Liquid-Alienware.png`).
- **Series record**: each game recorded with the win buttons keeps its bans, picks and winner in "Earlier games
  this series" (also in the copied summary), and the team page has a notes box per team (kept in the browser only)
  that shows again under the board when that team is chosen.
- **Substitutes**: each player row in "Champions left per player" has a picker. Choose another pro player for the
  day and their champion pool, comfort and Elo replace the roster player's (for this series only; "New series" or a
  team change clears it). A substitute from another league brings that league's Elo, which is only a rough guide.
- **Head-to-head**: with both teams chosen, their past series in the GRID data (matched by team id, so renames
  such as Team Liquid Honda → Alienware count as one team): series count, game score and the last five results,
  plus the latest series' drafts game by game (sides, winner, both teams' bans and picks with the player on each pick).
  It is a record only: added next to team strength it made rolling validation worse (0.6335 → 0.6352 on 1,148
  games with 2+ earlier meetings), so the win chance does not use it.
- **Lane duels**: for each lane, the two chosen players' pro games against each other: record, the champions each
  played in those games (with wins), the average K/D/A and gold lead at 15 minutes (game clock, from the GRID
  event feed: 16,930 of 16,970 picks matched, the rest from 4 games with no events; every game's kills equal the other team's deaths) and the latest three. Players are paired by their usual position, so a game
  where champions put a bot laner in the support slot still counts as bot against bot. The team tab lists each
  player's most frequent lane opponents the same way, players on today's rosters first. Each recommended pick
  card adds our player's record against today's lane opponent, overall and on that champion ("vs Ackerman 2-1,
  on it 0-1"): information only, not part of the win chance. Tested as a predictor (each lane's earlier duel win
  share, 3+ games, on 1,038 games), it added nothing beyond player Elo (rolling validation 0.6336 → 0.6347).
  Players' earlier average gold lead at 15 minutes (last 20 games, 5+ needed, 1,606 games) did worse too
  (0.6338 → 0.6410): lane-phase gold is shown, not used in the win chance.
- **Series**: Bo3/Bo5 score and series win chance (checked on 92 held-out series); from game 3 the team line
  under the win bar adds each team's record in games 3–5; recording a winner locks that game's ten picks. While more
  games can follow, pick cards say when a champion is one of our player's comfort picks (gone for later games once
  used) or one of the opponent's (picking it takes it away from them). This is information only: taking the
  opponent's comfort picks showed no win effect beyond team strength in 969 later-series games.
  The "Champions left per player" panel of each team counts the games the series can still have (Bo5 at 2:1 → 2)
  and marks a player with fewer comfort picks left than that; each comfort pick already gone says which
  game and which team used it. It reports, it does not advise saving a champion: the data shows no such effect.
- **Old rosters**: a team with no 2027 roster keeps its last GRID lineup, minus players a 2027 roster has taken to
  another team (their slot shows "?" with a note such as "FBI → Team Liquid Alienware (2027)"; pick today's player
  in the substitute menu). GRID test-account names like "LECTest1" are not offered there.
- **Game plan**: lane-by-lane skill matchups, teamfight focus and macro timing for the finished draft. Each lane card
  also shows the pro gold lead at 15 minutes in that exact matchup (3+ GRID games). The lane badge is the matchup's
  game win chance; the lane advice ("you have lane priority", "survive the lane") follows the laning stat instead,
  and first-objective odds (tower, dragon, grubs, herald) close the plan (both checked against pro games below).
- **Teams and champions**: a short "how to beat them" list (only differences that clear a sample-size check), each
  team's pick/ban tendencies by phase, how its draft shifts from game 1 to games 3–5 of a Fearless series
  (comfort-pick share, first-time picks, most picked and banned; Bo1 series left out), early-game macro from GRID
  game events (the current jungler's start side from their own games on any team, first scuttle, first blood, void
  grub share, first dragon, Herald, first tower, with median game times, pauses excluded; all but first tower and the jungle start are faded as history, see checks below), champions the team won
  with (a past record: in later games they did not win more, 46.5% vs 50.4%, so they are not called ban candidates), how many of today's five played in the
  team's record, its record on blue and red side, every player's pro and solo record, champion counters and pro head-to-heads with 95% intervals,
  and each champion's pro positions. On an all-new roster the team's objective habits are hidden (they belonged to
  other players); the jungle start still shows, since it follows the player. Rates from fewer than 3 games show the count only.
- **At the venue**: every visit or refresh opens on the empty matchup screen; the series so far is saved in the browser and
  comes back with "Continue" (one series is kept). `/` jumps to the champion box (Korean initials like ㅇㅈㄹ or an unambiguous start like "ori" work),
  Ctrl+Z undoes, "Copy summary" copies a plain-text summary for the staff chat, champion icons are served from
  `cache/img` so the board works offline. 한국어 / English follows the browser on the first visit, with a switch in the header (all text, including the game
  plan and skill advice).

Held-out pro games (last 15%, never used for fitting): 69.4% of winners called, log loss 0.601.
History on the same games: 68.2-68.6% / 0.604 with the comfort term, 70.6% / 0.604 without it, then 69.0% / 0.602
after bigger Elo steps for new players (decided on validation log loss; it cost about 4 correct calls), then
69.4% / 0.601 once pro games take their lanes from the players' usual positions (see the roles bullet below).
How sure it was against what happened (same 255 games, the favorite's side): given 50-60% won 57% (93 games), 60-70% won
75% (85), 70-80% won 77% (60), 80-90% won 82% (17). In the replays 1,522 of 2,530 real bans (60.2%) and 918 of 2,530
real picks (36.3%) were in our top five at that step.
A code review by Junie (2026-12-22) found two small leaks in this check, both fixed: a player's usual position was read
from all games, test games included (log loss 0.6006 → 0.6012, accuracy unchanged), and the replay knew the final lanes
while the draft was still open (picks 37.2% → 36.3%, bans 60.4% → 60.2%). The numbers here are the ones after the fix.
The ranking weights were tuned on earlier validation games, but the
test games were looked at while comparing ideas, so read these as a fair check, not a blind trial.
The test games run from 2026-04-05 to 2026-10-13: 147 LCS games (70.1%, log loss 0.599) and 108 LEC games (68.5%,
0.603). GRID's LCK data ends in 2025, so no LCK game is in the test set.
Most of that is team strength, not the draft: side and team strength alone, before any pick, called 70.6% of the
same games (log loss 0.606); after the first three picks 0.603, after the full draft 0.601. So the screen shows
the win chance before the draft next to the live one ("draft +1.2 pts"), and a draft swing of a few points should be
read as a small edge on top of who the stronger team is. The live bar stays calibrated at every step.
Accuracy is actually higher before the picks (70.6%) than after them (69.4%): the draft flips some close games
both ways. Scaling the draft part down was tested (x0, 0.25, 0.5, 0.75, 1 on four validation slices) and full
weight gave the best log loss on validation (0.6412) and test (0.6043), so it stays at full weight.

## Match day, step by step

1. Start the app and open http://127.0.0.1:8765. It works without internet once it has been built.
2. Choose both teams, Bo3 or Bo5 and who drafts first. Read the briefing. "Match prep sheet" prints it for the team meeting.
3. "Start the draft". Our turn: pick or ban from the recommended cards. Their turn: press `/`, type the champion they took
   and press Enter. Ctrl+Z undoes a mistake.
4. A role shown under a pick is an estimate (all five right in 95% of pro drafts). Change it in the same place if it is wrong.
5. "Save as a plan" keeps a draft for later. The matchup screen lists your plans and compares two or three of them.
6. After the last pick, open "Full game plan" for lanes, teamfights and macro.
7. After the game, press the winner's button. The ten picks lock and the board asks about sides for the next game.
   "Review game 1" shows which choices moved the win chance most.
8. Someone else is playing today? Change the player under "Champions left per player".

Treat the win chance as an estimate: on held-out games about 3 calls in 10 are wrong, and most of the signal is team strength.

<details>
<summary>Coach's guide in Korean (코치용 사용법)</summary>

## 코치용 사용법 (대회장)

1. `python -m riot.server`를 켜고 브라우저에서 http://127.0.0.1:8765 를 엽니다. 인터넷이 없어도 됩니다.
2. **드래프트** 탭에서 블루·레드 팀과 3판/5판을 고르고, 퍼스트 셀렉션(먼저 밴픽하는 팀)을 정합니다. 첫 밴 전에는
   승률 막대 아래에 **진영 선택 참고**(블루 칸 팀이 블루일 때·레드일 때 승률)가 나와 진영을 고를 때 볼 수 있어요.
2b. 두 팀을 고르면 **밴픽 시작** 아래에 **경기 준비 한 장**이 생깁니다. 노릴 밴, 우리 첫 픽 후보, 상대 선수의 주력
   챔피언과 맞대결 기록, 조심할 점, 메모 칸이 A4 한 장으로 나옵니다. 첫 픽 후보는 예상 밴을 가정한 결과이고,
   가정한 내용도 종이에 적힙니다. 스크림 기록은 넣지 않습니다.
2c. 드래프트 화면 아래 **계획으로 저장**을 누르면 지금 밴픽을 "A안", "B안"처럼 이름 붙여 저장합니다. 첫 화면에서 같은 두 팀을
   고르면 저장한 계획이 나오고, 두세 개를 골라 나란히 비교할 수 있습니다. 앞 세트에서 쓴 챔피언 때문에 못 쓰게 된 계획은
   막힌 챔피언과 함께 표시됩니다. 계획은 이 브라우저에만 저장됩니다.
   화면을 녹화하거나 공개할 때는 **설정 → 팀 로고 숨기기**로 로고 대신 팀 약자를 보여 줄 수 있습니다.
3. 차례마다 가운데 **1순위 추천**이 크게 나옵니다. 상대가 실제로 고른 챔피언은 `/` 키를 누르고 이름을 입력한 뒤 Enter (초성 ㅇㅈㄹ, 앞글자 "오리"도 돼요. 여러 개가 맞으면 후보를 보여줘요).
   잘못 넣었으면 Ctrl+Z. 카드의 "플렉스 미드·원딜"은 대회에서 여러 라인으로 쓰인 챔피언이라 일찍 골라도 라인을 숨길 수
   있다는 뜻입니다. 3판이 안 되는 기록은 승률 없이 판수만 나옵니다. 픽 아래 "자동 · 정글" 같은 라인은 솔로랭크와 대회
   기록으로 추정해요 (대회 경기에서 다섯 명 모두 맞힌 비율 95%). 틀리면 그 메뉴에서 바로 고치세요.
   픽이 나온 뒤에는 추천이 아직 못 채운 라인 쪽으로 기웁니다. 팀을 고르면 순서가 아직 안 고른 우리 선수들이 대회에서
   마지막 대회 경기 전 6개월 동안 써 본 챔피언 쪽으로도 기웁니다 (승률 숫자는 그대로, 순서만). 2차 밴 안내에는 "상대 빈 라인(탑·정글) 먼저"처럼
   상대가 남긴 라인이 나오고 (안내 문장에 마우스를 올리면 자세한 설명), 추천 카드 아래의 상대 예상도 그 라인 기준이고, 예상 픽마다 그 챔피언을 맡을 상대 선수와 대회 판수가, 예상 밴에는 그 밴이 견제하는 우리 선수(그 챔피언 대회 3판 이상)가 붙습니다. 예상은 선수들이 최근 대회에서 쓴 챔피언 쪽으로도 기웁니다. 빨간 "남은 라인 경험 N%"는 그 챔피언이 주로 이미
   채운 라인에서 쓰여서 승률이 실제보다 높게 나왔을 수 있다는 경고입니다.
   카드의 "(지금보다 +1.8%p)"는 이 픽·밴으로 승률이 얼마나 움직이는지입니다. 승률 막대 아래 "밴픽 전 → 지금 (밴픽 효과)"는
   두 팀 전력만으로 본 승률과 지금 승률의 차이입니다. 시험 경기에서 승부 예측의 대부분은 팀 전력에서 나왔고 밴픽은
   보통 몇 %p만 움직이므로, 큰 숫자 차이보다 방향(+인지 -인지)을 보세요.
4. 세트가 끝나면 **블루 승 기록** 또는 **레드 승 기록**을 누릅니다. 그 세트의 픽 10개가 다음 세트부터 피어리스로 잠깁니다. 끝난 세트의 밴·픽·승자는
   **이번 시리즈 지난 세트**에 쌓여 다음 세트 중에도 펼쳐 볼 수 있어요.
   밴은 피어리스로 잠기지 않아서 프로 팀은 앞 세트 밴 5개 중 평균 2개 가까이를 다시 밴해요. 그래서 다음 세트의 밴 추천과
   상대 예상 밴은 그 팀이 이번 시리즈에서 했던 밴 쪽으로 기울고, 카드에 "이번 시리즈에서 N번 밴"이 붙습니다.
   새로고침해도 시리즈는 그대로 남습니다.
   승자를 잘못 눌렀으면 다음 세트 첫 밴 전에 **세트 결과 취소**를 누르세요. 다음 세트를 시작할 때 진영과 먼저 밴픽하는 팀을 확인하는 칸이 나옵니다.
   **○세트 복기**를 누르면 끝난 세트의 밴픽을 한 수씩 다시 볼 수 있어요: 그때의 추천 3개, 실제 선택의 추천 순위, 고르기 전후 승률, 승률이 가장 크게 움직인 선택 3개.
   지금 모델로 다시 계산한 추정치이고, 진행 중인 밴픽은 바뀌지 않아요.
   시리즈 도중에 팀을 바꾸면 새 시리즈로 시작하고, 하던 시리즈는 **이어서 하기**에 남습니다.
5. 밴픽이 끝나면 아래에 라인별 스킬 상대법·한타 포커스·시간대별 운영·첫 오브젝트 예상이 나옵니다. Ctrl+P로 인쇄하면 이 부분만 흰 종이에 나옵니다.
   라인 카드의 배지(유리/팽팽/불리 %)는 그 맞대결의 게임 승률이고, "라인전 주도권" 같은 문장은 라인전 지표를 따릅니다
   (프로 15분 골드와 비교해 보니 게임 승률은 라인전 승자를 맞히지 못했고 라인전 지표는 71% 맞았어요).
6. 다음 세트가 남아 있으면 추천 카드에 "지금 쓰면 남은 세트엔 못 씀"(우리 선수 주력)과 "상대 ○○ 주력 뺏기"가 표시됩니다.
   승률 계산에는 넣지 않은 참고 정보입니다.
   각 팀 칸 아래 **선수별 남은 챔피언**은 남은 세트 수(최대)와 선수마다 남은 익숙한 챔피언 수를 보여 주고, 남은 세트보다 적으면 빨갛게 표시합니다.
   이미 잠긴 챔피언에는 몇 세트에 어느 팀이 썼는지 붙습니다. 아껴 두라는 추천은 하지 않습니다 (데이터상 그런 효과가 없었어요).
7. **요약 복사**는 지금 밴픽·승률·다음 추천과 상대 예상 선택을 텍스트로 복사합니다 (스태프 메신저용). 밴픽이 끝났으면 라인별 전망과
   양 팀의 한타·운영 첫 줄도 함께 들어갑니다.
8. 승률 막대 아래 한 줄에 두 팀 정글러의 이번 진영 시작 방향(위쪽/아래쪽)과 첫 포탑 비율이 나오고(첫 드래곤·전령은 팀의 앞뒤 경기 사이에 꾸준하지 않아 뺐어요), 3세트부터는
   각 팀의 3~5세트 승률도 붙습니다. 그 아래에 두 팀의 맞대결 기록(시리즈·세트 스코어·최근 5번), **지난 맞대결 밴픽**(가장 최근
   시리즈의 세트별 진영·승패·양 팀 밴과 픽)과 **라인별 선수
   맞대결**(예: 미드 Loki 3승 10패 Quid, 평균 KDA와 15분 골드 차이, 서로 고른 챔피언, 최근 3경기)이 나옵니다. 팀·선수 탭의
   선수 카드에는 대회 평균 KDA, 챔피언별 대회 KDA와 라인 상대와의 15분 골드 차이, 자주 만난 상대 챔피언별 기록,
   자주 만난 같은 라인 상대가 나옵니다.
9. 오늘 다른 선수가 나오면 **선수별 남은 챔피언**을 열고 그 라인의 선수 이름을 바꿉니다. 추천 순서·남은 챔피언·팀 전력이
   그 선수 기록으로 바뀝니다. 팀을 바꾸거나 새 시리즈를 누르면 원래 로스터로 돌아갑니다.
10. **팀·선수** 탭 맨 위 **공략 포인트**는 표본으로 확인된 차이만 모은 요약입니다 (블루 진영 정글 시작, 첫 포탑. 레드 진영 위쪽 시작은 대부분의 정글러가 그래서 뺐고, 시험에서
   우연과 구별되지 않은 밴 후보·3세트 이후 변화·진영 차이와, 팀의 앞뒤 경기 사이에 꾸준하지 않았던 첫 드래곤·전령은 뺐습니다).
   초반 운영 표에서 흐리게 나온 줄(공허 유충·첫 드래곤·전령·퍼스트 블러드·첫 바위게)은 지난 기록으로만 보세요. 그 아래에 세트별 드래프트 변화, 초반 운영, 선수별 대회·솔로랭크 기록이 있고, 이 탭에서 Ctrl+P를 누르면
   상대 분석 자료로 인쇄됩니다. 로스터가 많이 바뀐 팀은 "지금 로스터 중 N/5명이 뛴 기록"으로 표시됩니다.
   블루·레드 진영별 성적도 세트별 표 아래에 있습니다. 초반 운영 표의 **경기 시간**은 이긴 경기와 진 경기의 중앙값입니다
   (이긴 경기가 짧은 팀은 빨리 끝내는 팀).
   공략 포인트에는 최근 30판의 15분 골드가 맞상대보다 뚜렷하게(z ≥ 1.64) 앞서거나 뒤지는 선수도 나옵니다 (예: 서포터
   Ackerman 초반 약함 -202 · 바텀 초반 공략 대상). 초반 골드 차이는 시기가 바뀌어도 유지되는 성향이었지만 (216명 앞뒤 절반
   상관 0.5), 팀 전력(Elo)에 더해 승패를 더 맞히지는 않아서 승률 계산에는 넣지 않았어요.
   드래프트 탭 게임 플랜의 **시간대별 예상 승률**은 대회 경기 길이 기준(30분 전 / 30–35분 / 35분 이후)으로 표시하지만, 솔로랭크 챔피언
   기록으로 계산해 대회에서는 시기에 따라 맞기도 하고 안 맞기도 했어요. 운영 방향 참고용으로만 보세요.
10b. **팀·선수** 탭 맨 위 **내 메모** 칸에 팀별 메모를 적어 두면 이 브라우저에 저장되고, 드래프트 탭에서 그 팀을 고르면 맞대결
   기록 아래에 다시 보입니다 (서버로 보내지지 않아요).
10c. **팀·선수** 탭의 **스크림 기록 넣기**에 엑셀이나 구글 시트에서 복사한 표를 붙여넣거나 CSV 파일을 고르면, 선수와 챔피언별 스크림 전적이 저장돼요.
   한 줄에 한 선수의 한 판(날짜, 선수, 챔피언, 결과, 상대 챔피언)을 적고, 읽지 못한 줄은 이유와 함께 보여 줘요. 드래프트에서는 추천 픽 아래에 "스크림 5판 4승"처럼 나와요.
   이 브라우저에만 저장되고, 맞는지 검증할 수 없는 기록이라 승률과 추천 순서는 바꾸지 않아요.
11. **챔피언** 탭은 대회에서 주로 쓰는 라인으로 먼저 열립니다 (예: 판테온은 정글, 탈리야는 미드). 카운터와 상대하기 쉬운 챔피언, 펼쳐 보는 **모든 맞대결** 목록(20판 이상 전부), 대회 맞대결 기록,
    대회 블록의 15분 골드 타일(라인 맞상대 대비 평균), 이 챔피언을 많이 쓴 프로 선수(지금 팀, 승률, KDA, 15분 골드), 같이 쓰면 좋은 챔피언(조합 시너지)입니다. 대회 맞대결 표의
    **15분 골드**는 그 맞대결에서 라인전을 누가 앞섰는지(3판 이상 평균)입니다.

승률은 예측입니다. 시험 경기에서 이긴 팀을 맞힌 비율은 약 70%라 열 판 중 세 판 정도는 빗나갑니다.

</details>

### How the recommendations were checked (held-out pro games, never used for fitting)

- Bans: rank = opponent's win chance with the champion + 0.04 × log(recent pro presence) + 0.08 × log(share of the
  champion's games in roles the opponent has not filled yet). 48% of real pro bans were in our top 5; in the
  second ban phase the open-role term lifted it from 26% to 42%. Counting each champion's pro lanes in that share
  (jungle Pantheon is a jungle threat) raised the tuning half from 52.7% to 54.4% (second phase 41.1% → 45.2%)
  and the held-out half from 47.6% to 48.1% (40.7% → 41.9%); real pro picks in our top 5 went 442 → 469 of
  2,530. With those shares the pick nudge was re-tuned (0.04 → 0.08, val 21.9% → 22.8% of real picks in our
  top 5, test unchanged at 18.4%). An extra push toward the opponent team's own
  most-picked champions (last 180 days) lowered the validation hit rate (52.6% → 51.5% at the smallest weight), so it
  is left out. So did the opponent players' career pools, log(1 + games of the players still to pick) (validation
  53.0% → 50.8% at the smallest weight, worse above it): pros ban the meta and the threat, not the other team's pool.
  Re-checked with the pools weighted by age (halving every 60 days) on top of series bans: validation 57.2% at no weight,
  54.0–57.0% with it, so our ban ranking still leaves pools out (the opponent prediction uses them).
- Bans aimed at the opponent (2026-12-22): without anything about the opponent's players, every team of a league got the
  same ban list. What teams ban against these five players (share of their games, halving every 60 days, counted for the
  lane each plays; it follows a player to a new team) does help: + 0.1 × that share lifted held-out pro bans in our top 5
  from 61.3% to 63.3% on validation and 55.2% to 56.5% on test (103 bans gained, 61 lost of 2,530). Half-lives of 30–180
  days are alike, a weight of 0.4 is worse. The players' pick pools or win rates on top moved it only within noise, so
  their main champions are listed on the ban step as information instead. The first ban still often names a champion
  seen in 90%+ of recent games, as real first bans do.
- How much recent meta (2026-12-20, every held-out game seeing only the games before it):
  | Meta window | Our bans, own league (val / test) | Our bans, all leagues | Opponent prediction, all leagues | own league |
  |---|---|---|---|---|
  | 14 days | 60.2% / 54.1% | 57.4% / 54.5% | 47.6% / 47.2% | 46.9% / 47.4% |
  | **30 days (used)** | **59.4% / 54.5%** | 57.2% / 54.3% | **47.6% / 47.2%** | 46.0% / 47.3% |
  | 60 days | 58.3% / 53.8% | 56.0% / 52.6% | 46.8% / 45.7% | 45.3% / 46.3% |
  | 90 days | 55.6% / 53.9% | 52.9% / 52.1% | 46.4% / 44.4% | 45.0% / 44.6% |
  | 180 days | 55.3% / 47.5% | 52.1% / 44.2% | 42.0% / 42.3% | 42.4% / 42.6% |
  | last 30 games of the league | 60.0% / 54.4% | 57.5% / 53.4% | 46.8% / 47.6% | 44.7% / 47.5% |
  | last 100 games | 56.9% / 50.8% | 56.1% / 51.5% | 45.8% / 46.6% | 43.2% / 44.4% |
  | last 300 games | 43.7% / 40.5% | 51.4% / 43.5% | 43.6% / 42.5% | 41.0% / 39.9% |

  Longer windows are worse everywhere: the meta moves within weeks. Bans read the team's own league, the opponent
  prediction all leagues, both over 30 days (14 days and the last 30 games are within noise of it). Between seasons
  "30 days" means the last 30 days of that league's data (LCS: 35 games ending 2026-10-13), the same size that tested
  best; it is refreshed with the first games of the new season.
- Opponent's next pick: their own habits plus the meta, weighted by how well each champion fits the roles they still
  need. For picks after a team's first, 43% of real picks were in our top 5 (30% without the role weight);
  with pro lane counts in the role shares, 47.2% on validation and 45.4% on test (42.5% / 42.6% before). Their
  bans are weighted (more softly) toward the roles the other team still needs: 35% in our top 5 (26% without);
  with pro lane counts 41.1% on validation and 36.4% on test (38.5% / 35.7% before).
  Weighing the team's games by age (halving every 60 days) lifted all picks and bans together from 45.0% to 45.9%
  on validation and 45.2% to 46.0% on test, with better log loss; half-lives of 30 and 120 days were no better.
  Repeating the bans used in the last meeting with the same opponent was checked and is weaker than the team's
  latest series against anyone (game-1 bans in common: 0.98 vs 1.15 of 5), so it is not used.
  Adding the team's choices against this same opponent over the last year on top of everything else moved
  validation by about 10 of 5,096 choices (47.6% → 47.8%) and test log loss not at all, so it stays out.
  Also tried and left out: a league-only meta and favoring champions that counter
  our laner (validation 44.1% → 44.7%, about 13 of 2,295 picks: within noise).
- Bans inside a series: Fearless locks picks, not bans, and a team repeats 1.8 of its 5 bans from the previous game of
  the series (0.97 from its previous series). Adding the team's bans from this series' earlier games (weight 0.5)
  lifted top-5 hits for predicted picks and bans from 46.0% to 47.1% on validation and 47.2% on test (half-weight best;
  1 ties, 2 and 4 worse). Bans mostly repeat in the same phase, so counting same-phase bans fully and the other phase's
  at 0.1 (weight 1.0) raised it to 47.5% on validation and 47.8% on test. The board takes them from the games recorded
  with the win buttons.
- Predicted bans and the other team's players: adding their career pro picks (weight 0.5) left top-5 ban hits about
  the same (49.4% → 49.6%) but made the shares shown fit much better (log loss −3.559 → −3.408; test −3.464 → −3.339).
  Predicted picks lean the same way to the picking team's own players (weight 0.25): top-5 43.4% → 44.0%, log loss
  −3.847 → −3.691 (test −3.858 → −3.711). An earlier test that judged only top-5 hits had rejected this.
  Weighing those pro picks by age fit better still: picks halve every 365 days (weight 0.5): top-5 val 48.6%, log
  loss −3.533 (test 44.9%, −3.576); bans halve every 60 days: val 50.1%, −3.366 (half-lives 30-365 tried).
  All predicted picks and bans together: top 5 about 48%, log loss −3.674 → −3.495 on validation (−3.622 → −3.478 test).
  Our own ban suggestions lean the same way (+0.04·log(1 + times banned this series)): held-out pro bans in our top 5
  rose from 54.4% to 57.3% on validation and 48.0% to 52.1% on test; counting the other phase's bans at 0.1 (weight
  0.06) took it to 58.6% and 54.5%. Ban cards say "banned N× earlier this series".
- First selection: drafting first showed no edge. Blue won 52.5% of 1,455 games where blue drafted first and 53.7%
  of 242 where red did (2026 LCS/LEC first selection), so the model keeps a side term only; the board says so on hover.
- Solo queue shrinkage, re-tuned on 85,000 games (time split 70/15/15): same-lane matchups now blend with 1,200 games
  of "no effect" and teammate pairs with 8,000 (was 300 and 1,000). Validation log loss 0.6894 → 0.6880, test
  0.6880 → 0.6868, solo accuracy 54.3%. Matchup tables are calmer as a result: only well-sampled counters stand out.
  Training on the newest patch alone (16.24) instead of both collected patches was worse on validation
  (0.6877 vs 0.6875), so both are used.
- Solo queue under the pro games: the validation slice picks a weight of 0 (grid 0–1, and 0–0.25 in steps of
  0.05: log loss 0.6420 at 0 vs 0.6433 at 0.25), so the pro draft win chance does not use solo queue strength.
  Solo queue is used for roles, champion pages, matchup advice and the game plan. Using only the latest patch
  (16.24) instead of 16.23 + 16.24 made no difference either (validation 0.6863 vs 0.6864).
- Shrinkage of pro champion rates (how many games of "no effect" each estimate is blended with): re-tuned once the
  comfort and Elo terms existed, on four rolling validation periods before the test games. Strength 300 → 1500 and
  lane matchups 200 → 100 lowered validation log loss in all four periods (0.6447 → 0.6412): once team strength is
  in, a champion's pro win rate is mostly noise. On the test games it moved 0.6028 → 0.6043 (68.6% → 68.2%; 68.2-68.6% across later data refreshes), about
  one game, so the change is within noise either way; it was kept because the decision is made on validation.
- Picks: ranked by win chance after the opponent's best reply, plus 0.04 × log(share of
  the champion's games in roles we have not filled yet): the win model lets a champion play off-role almost at full
  strength, so without it our top pick fit an open role only 48% of the time (real pro picks: 80%). The role term
  lifted real pro picks in our top 5 from 12% to 18% (without team data). With the teams chosen, a second term,
  0.32 × log(1 + pro games of our players still to pick on the champion in their last 180 days of pro play), leans the
  order toward their current pools (85% of real picks come from their career pools): real pro picks in our top 5
  went from 19.8% to 35.7% on validation (test 17.3% → 33.3%); counting the whole career gave 32.3% (29.5%), the
  last year 33.0% (32.5%). Weighing each of those games by age (halving every 30 days) raised it again, to 38.9%
  on validation and 34.1% on test (60 days: 38.3% / 34.5%, 120 days: 36.9% / 34.3%). It changes the order only; the win chance shown stays the draft + team-strength estimate. Recent pro
  presence does not predict winning beyond the model (weight ≈ 0), so it is not used.
- Comp archetypes (engage, poke, front line, damage type) did not predict pro wins beyond the model either
  (validation log loss unchanged), and nudging picks toward the team's automatic archetype cut real pro picks in
  our top 5 from 11.5% to 6.4% (same model both ways, fitted on all games: only the comparison counts). So the
  archetype lift only applies when the coach chooses a comp goal.
- Series win chance (Bo3/Bo5, before game 1, team strength only): 92 held-out series, the favorite won 77%
  (log loss 0.483 vs 0.693 for a coin flip). By band: said 55% → won 52% (21), 65% → 75% (24), 75% → 83% (24),
  87% → 96% (23), so it errs on the cautious side.
- Game plan text, run on 300 real pro drafts (Korean and English) and checked for lines that contradict each other:
  an engage comp told to avoid fights, "avoid early fights" next to a favored early game, head-on advice for a poke
  comp. Each case found was fixed and is now a unit test.
- North American weight. Counting LCS and LTA North games 0.5, 1.5, 2 or 3 times in the pro champion records and scoring
  on held-out North American games only (129 validation, 147 test): validation log loss 0.6517, 0.6513, 0.6512 and 0.6514
  against 0.6514 at equal weight, test 0.5989, 0.6000, 0.6007 and 0.6022 against 0.5994. No gain, so all leagues count alike.
- Laning line in the game plan (solo queue share of games with a big lead after laning), checked against pro gold
  at 15 minutes in 177 pro matchups with 8+ GRID games: leaning almost fully on each champion's overall laning
  rate agrees best (weighted correlation 0.30 with raw matchup rates, 0.45 at a prior of 1,000 games; the side
  ahead agrees 67% of the time), so the line now leans that way. The matchup's solo win chance, by contrast, does
  not tell who wins the lane in pro play (correlation -0.01, sign 50%), so the lane advice ("you have lane priority",
  "survive the lane") now follows the laning lead (a 0.03 gap: half of the lanes get a call, 71% of those agree
  with pro gold); the win chance stays as the lane's badge.
- Blue side by game number (Fearless): after team strength (Elo), blue won about 6 points more than expected in
  games 2+ of a series (logit +0.24 ± 0.14, the same in both halves of the data; game 1: +0.06 ± 0.16). The
  loser of the previous game usually takes blue, so the raw game 2 blue rate (48.9%) hides it. As an extra term
  on top of the full model it did not help on validation (log loss 0.6422 → 0.6432; test 0.6025 → 0.6010): the
  model's side term already covers most of it, so it is not added.
- First objectives in the game plan (from solo queue: how often each champion's team took them), checked against
  1,685 pro games (GRID): they beat a coin flip for first tower, dragon, grubs and herald (correlation +0.13,
  +0.13, +0.14, +0.07; where the plan leans 3+ points one way, pros went that way 56-61% of the time). Lighter
  shrinkage fitted better on the earlier half of games and held on the later half (log loss 0.6877 → 0.6869 and
  0.6875 → 0.6871), so it went from 200 to 25 games.
- Team habits (GRID events), split-half over 38 teams with 20+ games (earlier vs later games): first tower +0.64
  and blue-side jungle start +0.40 hold up; first dragon +0.08, herald +0.09, grubs share +0.11, first scuttle
  +0.10, first blood -0.02 are weak. On the four time cuts below (180 days before, the next stretch after), herald
  and first dragon correlate 0.21 and 0.26 and their flags kept their side 9 of 14 and 7 of 13 times, first tower
  0.31 and 24 of 30. So the draft line and the key points use first tower only, and the team tab fades the other
  rows as history.
- Game-length curve (solo queue win rate of each champion by game length) against 1,685 pro games with their
  length (GRID game clock, pauses excluded): on solo minutes (under 25, 25-30, over 30) it said nothing (the side
  it favored for the actual length won 50.8%), since pro games run longer (median 32 min, only 3% under 25).
  Read as the same thirds of pro games (under 30, 30-35, over 35 min) the favored side won 53.1% of the 982
  games where it moved the chance 2+ points (log loss 0.6933 → 0.6931): a weak signal, so the game plan now
  speaks in pro minutes and the time windows stay advice, not part of the win chance.
  Blending each champion's own pro record per length third into the solo curve (first 70% of pro games, scored
  on the last 30%) made it worse at every weight (log loss 0.6858 solo-only → 0.6914 at 300 games of shrinkage,
  0.7406 at 10): per-champion pro samples are too small, so the curve stays solo queue.
  The signal is also unstable over time: on the first 70% of pro games the curve is no better than ignoring
  length at any shrinkage (K_CURVE 100-2000, log loss 0.6941-0.6977 vs 0.6932), on the last 30% it helps
  (0.6858 vs 0.6933). K_CURVE stays 300, and the time windows are advice to weigh, not a forecast.
- Lanes. Pro games used to take their lanes from solo queue guesses by champion; flex picks landed wrong (jungle
  Pantheon as top, mid Taliyah as jungle): all five right in 84% of team drafts. Now a first pass finds each
  player's usual position and every pro game takes its lanes from its players (when the five differ), and the live
  draft adds each champion's pro lane counts to the solo shares (solo counted as 3 pro games; 1-100 all within 1.2
  points). Validation (pro games 70-85%, counts from the first 70%): whole team right 83.8% → 95.1%, single picks
  93.3% → 98.0%, first pick alone 86.2% → 94.7%. The win model did not move on validation (log loss 0.6431 vs
  0.6432); test 69.0% / 0.6019 → 69.4% / 0.6006. Adopted for correct lanes, not for accuracy. The champion page
  opens on the main pro lane when pros played it there 20+ times and solo queue has 200+ games there (9 champions
  change, e.g. Pantheon jungle, Taliyah and Tristana mid, Senna bot, Elise support). Regression check on
  the recommendations (test games, live lanes only): real pro picks in our top 5 went 423 → 442 of 2,530.
- Team game length, split-half over 37 teams with 30+ games: mean length +0.28, length of wins +0.44, of losses
  +0.41. The win-rate gap between long and short games (+0.41) is mostly team strength (+0.27 once each half's win
  rate is taken out), so the team tab shows the median length of the team's wins and of its losses, not a long-game win rate.
- Team-page key points, checked on the games after four time cuts: a jungle start flagged at 70%+ matched 68% of
  later games (top starts overall: 60%). By side: blue flags matched 72.8% of later games vs 59.9% for "always top"
  on the same games, red flags 70.3% vs 69.7% (red junglers mostly start top anyway), so a red-side top start is
  no longer a key point; teams flagged for taking or giving up Herald, first dragon or first tower
  leaned 9-11 points the same way afterwards, but only the first tower flags kept their side reliably (above). Dropped because they did not hold: "ban candidates" (champions a team
  won with won 46.5% in later games vs 50.4% for its other games), game 1 vs games 3-5 gaps and blue/red gaps
  (flagged about as many teams as chance would).
- Does following the planner win? Five time periods, each judged by a model fitted only on games before it
  (925 games, teams' 180-day player pools on; 32% of real picks were in our top 5). With the current ranking the
  side that picked more of our top 5 won 53.4% of the 671 games where the sides differed; with team strength in the
  same regression each extra pick from our top 5 is worth +0.06 log-odds (z = 1.25). Before the pool term it was
  50.8% and +0.04 (z = 0.7). So: a lean in the right direction, not proof that following the picks wins more games. The planner is a fast, checked
  summary of the data, not a proven edge.
- Are the percentages honest? Held-out pro games grouped by the win chance the model gave blue:

  | Model said | Games | Blue actually won |
  |---|---|---|
  | 10–30% | 25 | 16% |
  | 30–50% | 77 | 39% |
  | 50–70% | 105 | 68% |
  | 70–90% | 48 | 77% |

  The order is right and the extremes are close; in the middle the model is a little cautious (it says 55%, teams
  win about two in three). Rescaling the percentages did not help on the validation slice, so they are left as is.
- Comfort late in a Fearless series: on 885 pro games (241 in games 3-5) the comfort effect was no larger in games
  3-5 (interaction +0.01, z 0.1).
- Comfort in the win chance at all: with team strength in the model, a comfort term (champions the player has played
  1, 2, 3, 4, 6 or 10+ times in pro) made the four rolling validation periods worse every time (no comfort 0.6378;
  with it 0.6391-0.6515; test 0.6040 vs 0.6055 at 3+). Player strength already carries it, so the term is off;
  comfort picks are still shown on cards and player tables as information.
- Roster continuity (how many of the five played at least half of the team's last 10 games) next to Elo: rolling
  validation 0.6383 → 0.6410, so not used. Player Elo already follows players across roster changes.
- Recent pro games weighted more for champion strength (half-life 365, 180 or 90 days): rolling validation
  0.6338 with equal weights vs 0.6350, 0.6361 and 0.6380, so every game counts the same.
- Series momentum (did this side win the previous game of the series?) on 969 later-series games: no effect beyond
  team strength (weight -0.07, rolling validation 0.6335 → 0.6340), so a lost game 1 does not lower the next game's
  chance beyond what the Elo update already does.
- Elo for new players: a player's first 10 pro games move their rating 3x as much (little is known about them yet).
  Rolling validation log loss 0.6381 → 0.6335, three of four periods better (2x or 3x over 5 games: no gain; 4x over
  10: 0.6329 but its latest period worse). With it in place the other Elo settings were re-checked and stay: update
  size 16 (10-20 all 0.6330-0.6339), newcomer start 1425 and 75% carried into a new split (alternatives within 0.001).
