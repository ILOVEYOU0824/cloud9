<!--
제출 전 체크리스트 (Devpost 규칙·Submission Specifics·GRID LICENSE.md, 2026-12-28 다시 확인)
- [x] 오픈소스 라이선스 파일 (MIT, LICENSE)
- [x] 심사위원이 API 키 없이 실행 가능 (riot/solo_snapshot.json.gz, README Quick start; 새 폴더에서 확인)
- [x] 선수 솔로랭크 계정은 저장소·화면에서 제외 (riot/accounts.json, git-ignored; 히스토리에서도 제거)
- [x] 공개 GitHub 저장소 (GRID 데이터·cache/는 올리지 않음)
- [x] 데모 링크: 공개 웹사이트로 호스팅하지 않음 (GRID 라이선스 3(a)). "judge-accessible build" = 저장소 + README
- [x] 데모 영상 파일 (2분 37초, 아래 대본). 팀 로고와 선수 계정 ID가 화면에 나오지 않음
- [x] Devpost 임시 저장본: 설명·방법·도구·테스트 안내·사진 7장·대표 사진
- [ ] Claude 설정에서 대화가 모델 학습에 쓰이지 않게 끄기 (GRID LICENSE 4(c), 본인만)
- [ ] 유튜브에 "공개"로 올리고 주소를 Devpost에 넣기
- [ ] Devpost 설문 2개, 자격 확인 칸, 약관 칸, 최종 Submit (본인만)
마감: 2027-01-13 04:00 (한국 시간) = 2027-01-12 11:00 PT. 심사 1/27–2/3 PT 동안 저장소 공개 유지
-->

# Fearless Draft Planner — Cloud9 x JetBrains Hackathon 2026, Category 2

A draft room for League of Legends coaches playing under Fearless Draft. It follows the real 20-step tournament
draft (first selection, two ban phases, Fearless locks across a Bo3/Bo5), and at every step it shows the best
picks or bans for Cloud9 with a live win chance, the opponent's likely next choice, and the evidence behind each
number. After the draft it writes a game plan: lane-by-lane skill matchups, teamfight focus and timing.

**What sets it apart: you can check it.** A win chance on a screen is easy to show and hard to trust. This app has a
page where a coach (or a judge) picks any of 255 real 2026 games kept out of training and replays the draft ban by
ban: the real choice, what the app would have advised knowing only what was known that day, and how the win chance
moved, ending on the real result. The games it got wrong are in the list too.

## What a coach gets

- **Check on real games**: 255 held-out pro games (2026-04-05 to 2026-10-13) with the model's call for each, filters
  for team and for right or wrong calls, and a step-by-step replay of 253 of them (two have incomplete draft records).
  When the model gave a side 60-70%, it won 75% of those games (85 games); 70-80%: 77% (60); 80-90%: 82% (17).
  Over all replays 60% of the real bans and 36% of the real picks were in the app's top five at that step.
- **Live draft win chance** that moves with every pick and ban, plus the series win chance for Bo3/Bo5. Beside it,
  the chance before the draft (side and team strength only), so the coach sees how much the draft itself has moved
  it; every recommended pick or ban shows its own change against the current chance.
- **Pick recommendations ranked by the win chance left after the opponent's best counter-pick**, adjusted for
  the two teams' strength, and leaning toward the roles still open and the champions our remaining players have
  played in their last 180 days of pro games, recent ones counting more (real pro picks in our top 5: 17% → 34% on held-out games). Picks pros play in more than one lane are tagged as flex picks,
  and lanes are read from solo queue and pro lane counts together (all five lanes right in 95% of pro drafts).
- **Ban recommendations** from the opponent's win chance with the champion, how often it is played in
  recent pro games, whether it fits a role the opponent still has to fill (named in the hint), and our own bans in
  earlier games of the series (Fearless does not lock bans, and pros repeat about 2 of 5).
- **Opponent prediction**: the champions the opponent is most likely to pick or ban next, from their last
  six months (newer games count more), the current meta, the players involved (its own for a pick, ours for a ban) and, for bans, its bans earlier in the series, weighted by the roles still open (in the top five about 48% of the time on
  held-out games, 45% for picks after a team's first), each with the win chance if they
  pick it, so the coach sees how the likely next picks would move the odds.
- **Fearless tracking**: picks lock for the rest of the series; each player's remaining comfort pool is shown,
  and pick cards say when a champion is our player's comfort pick (gone for the series once used) or the opponent's (picking it
  takes it from them). Each finished game's bans, picks and winner stay listed for the rest of the series.
- **Opponent scouting**: pick/ban tendencies by draft phase, win rate by game number and by side, and how the draft shifts
  from game 1 to games 3–5 (share of comfort picks, first-time picks, most picked and banned champions; Bo1
  series left out, since they have no Fearless context). The page says how many of today's five players are in
  the team's record, and warns when the roster changed so much that the team's history is only a rough guide.
- **Head-to-head**: the two teams' past series in the GRID data (renamed teams matched by team id), shown as a
  record, with the latest series' drafts game by game (sides, winner, both teams' bans and picks). Tested as a
  predictor next to team strength, the record added nothing, so the win chance does not use it.
- **Coach notes**: a notes box per team on the team page, kept in the browser (localStorage, never sent anywhere)
  and shown again in the draft tab when that team is chosen.
- **Lane duels**: each lane's two players against each other in pro games (record, champions each played in
  those games, average K/D/A and gold lead at 15 minutes, latest results), and on the team tab every player's most frequent lane opponents
  plus their pro KDA and lane-phase gold lead per champion.
- **How to beat them**: the top of the team page lists only the clear differences (a jungle start of 70%+ over
  10+ games, objectives the team takes or gives up at z ≥ 1.64), each with its sample size. Lines we tested and dropped:
  "ban candidates" (champions a team won with did not keep winning later: 46.5% vs 50.4%), game 1 vs games 3–5 gaps
  and blue/red gaps (flagged about as many teams as chance would).
- **Macro context** from GRID game events: where the opponent's current jungler starts on each side (their own
  games on any team, since a start follows the player), first scuttle, first blood, void grub share, first dragon,
  Herald and first tower with median game times (only first tower and the jungle start hold up from a team's earlier to later games, so the rest is shown faded, as history); and the champions the opponent won with, as a past record
  (ranked by the lower end of the 95% interval so small samples don't lead), each with the team's record in games
  where opponents banned it. The draft screen shows each team's jungle start for the side it plays that game.
- **Player pages**: pro record per champion, plus solo queue rank and record when the staff has looked up the
  players' accounts locally (Riot IDs are never shown or committed). A rate from fewer
  than 3 games shows only the game count.
- **Game plan**: matchups with skill-level advice (from Riot's ability data), damage and tank shares, the enemy
  ultimate to wait for, and when the composition is strongest. The text was run on 300 real pro drafts in both
  languages to catch lines that contradict each other (an engage comp told to avoid fights, for example); each
  case found is fixed and covered by a test.
- **Game review**: any finished game of the series, one ban or pick at a time: our top three at that moment, where the real
  choice ranked, the win chance before and after, and the three choices that moved it most
- **Draft plans**: save several drafts for a matchup, compare two or three side by side (win chance by game time, weak
  points, hardest lane, main champions used up), and see at once which plans Fearless has already blocked
- **Match prep sheet**: one A4 page for the team meeting: ban targets, first pick candidates with the bans assumed for
  them, the five opponents with their main champions and lane records, what to watch for, and room for notes
- **Scrim results**: paste the team's practice games from Excel or Google Sheets, or open a CSV file. Rows that are not
  understood are listed with the reason, the same sheet is never counted twice, and the record appears under
  recommended picks. It stays in the browser and does not change the win chance, because it cannot be checked
- **Champion pages**: solo queue counters and pro head-to-heads in the same lane, each with a 95% interval
  (colored only when the interval clears 50%), ban share and the positions pros play it in; the pros who play it
  most (with today's team) and the teammates it pairs best with (solo queue synergy net of both champions' strength).
- Korean and English interface, works offline, series survives a page refresh, one-click text summary for staff (bans, picks, lane outlook, each team's fight and macro plan), fast champion entry (Korean initials like ㅇㅈㄹ, unambiguous starts, common nicknames).

## Methodology

1. **Data.** GRID official pro data (1,697 games, 2025–2026, LCK, LEC, LTA/LCS, CBLOL) for drafts, players and
   results. Riot's official API for about 162,000 Master+ solo queue games (KR, NA, EUW) for champion strength,
   matchups, synergy, game-length curves, laning and objective stats, plus 135,701 of their timelines
   for skill orders, builds and lane danger windows. Data Dragon for champions and abilities.
   No scraping of third-party sites.
2. **Win model.** An additive log-odds model: champion strength per role, lane matchups and pair synergies, each
   shrunk toward zero by its sample size. Solo queue is offered as a prior under the pro games, but the validation
   slice sets its weight to 0 (tried 0–1; a finer 0–0.25 grid also picked 0: solo-queue champion strength does
   not predict pro results beyond pro games). So pro win chances come from pro games, and solo queue drives role
   detection (with pro lane counts on top), champion pages, matchup advice and the game plan. One pro-only term is
   fitted with Newton's method: **team strength** (each player's tournament Elo, carried across team changes,
   averaged per team; a player's first 10 pro games move it 3x as much). A comfort term (picks the player has played 3+ times in pro) was dropped: with player
   strength in, it made every rolling validation period worse.
3. **Validation.** Every weight and every rejected idea was decided on a validation slice; the last 15% of pro
   games were never used for fitting. Held-out accuracy: 69.4% of winners called (LCS games alone: 70.1% of 147; log loss 0.601; 70.6% / 0.604 before the new-player Elo step, which
   validation preferred; side-only
   baseline 0.690). The percentages mean what they say: when the model made one side a 60–70% favorite, that side
   won 75% of those games (85 games); 70–80%: 77% (60 games); 80–90%: 82% (17 games). The series win chance
   called the winner of 77% of 92 held-out Bo3/Bo5 series before game 1. Calibration table and the
   ideas that failed are in the README. Honest limit: most of the accuracy comes from team strength. Side and
   strength alone, before any pick, called 70.6% of the test games (log loss 0.606); the full draft only lowers log
   loss to 0.601. The app therefore shows the pre-draft chance beside the live one, so a coach sees how much the
   draft itself has moved it.
4. **Recommendations.** For each candidate pick, the model assumes the opponent answers with its best reply and
   reports the win chance left, nudged toward roles we still need (the win model alone let champions play off-role
   almost for free: real pro picks in our top 5 went from 12% to 18% with the nudge). Bans weigh the opponent's win chance with the champion, recent pro presence and
   whether it fits a role the opponent still has to fill (48% of real pro bans land in our top 5; second ban phase
   42%, up from 26% before the role term; adding our bans from earlier games of the series, mostly those of the same ban phase, lifted it from 48.0% to 54.5%). In a rolling test over 925 games, the side that followed our top 5
   more often won 53.4% of the games where the sides differed (+0.06 log-odds per pick with team strength
   controlled, z = 1.25): a lean in the right direction, not proof that following the picks wins more, and we say so.
   Lanes come from solo queue and pro lane counts together, so flex picks (jungle Pantheon, mid Taliyah) land in
   the right lane: all five lanes right in 95% of pro team drafts (84% from solo queue alone), and the open-role
   terms got sharper with it (real pro bans in our top 5: 52.7% → 54.4% on the tuning half; the opponent's next
   pick in our top 5: 42.5% → 47.2% on validation).
5. **Macro extraction** (`fearless/macro.py`). From the GRID event feeds: the jungler is the player with the most
   jungle monster kills, the start side is where they reach level 2 in the first 150 s (blue base bottom-left, so
   y > x is the top side), times follow the in-game clock so pauses don't count, and towers killed by minions
   count as first towers. Checks: every game has exactly one first blood, dragon, tower and scuttle, and the side
   and winner match the draft data. Game length is the game clock when the winner is declared (median 32 min);
  the game plan's time windows are read in pro minutes (under 30, 30-35, over 35) because solo queue games end
  earlier, and checked on pro games: only a weak lean (53.1% of 982 games), so they stay advice.
6. **Honesty in the UI.** Every rate shows its sample size or a 95% interval, small samples are labeled, and
   information that did not prove predictive (for example taking the opponent's comfort picks) is shown as
   information only, never added to the win chance.

## Tooling

- **PyCharm** (JetBrains IDE): the project is a PyCharm project with shared run configurations (`.idea` is in the
  repository). The full build, the dashboard and the test suite run from it, and its code inspection was run on the
  whole project. It exposed broken run configurations, a data path problem and files left open; all are fixed.
- **Junie** (JetBrains coding agent): reviewed the code three times (33 findings, 28 fixed) and wrote the keyboard and
  screen reader support. It found two leaks in our own accuracy check, and it built the step-by-step game review,
  the scrim import, the match prep sheet and the draft plans from written tasks (`.junie/tasks`). Its rules are in `.junie/AGENTS.md`.
- **Qodana** (JetBrains code analysis): runs on every push together with the tests on Linux and Windows
  (`.github/workflows/checks.yml`; macOS is tested once a week). `qodana.yaml` gives the reason for each rule we turned off; any other report fails
  the check.
- **Claude Code** (AI coding agent): wrote most of the code from the team's design decisions, ran the experiments
  and the browser checks.
- The full story, with the numbers before and after, is in [AI_SHOWCASE.md](AI_SHOWCASE.md).

## Testing instructions (for judges)

No Riot API key and no account needed. With Python 3.11+:

1. Clone the official GRID starter data next to this repository (`git sparse-checkout set lol meta` is enough;
   if it lives elsewhere, set `STL_DATA_DIR` to it).
2. `pip install -r requirements.txt`
3. `python -m riot.setup` (in PyCharm: the run configuration "Setup and run (judges)"). It runs the six build
   steps in two to three minutes, names the step if one fails, then starts the dashboard.
4. Open http://127.0.0.1:8765. Choose Cloud9 Kia and an opponent, a Bo5, and draft. To check the win chances yourself, open "Check on real
   games" and press Play.

Solo queue statistics ship as an aggregate summary (`riot/solo_snapshot.json.gz`), so the build does not need
the Riot API. The GRID data is not hosted anywhere by this project, as its license requires.

## Demo video script (2:42)

Recorded from a fresh clone of this repository, with team logos hidden in Settings. The narration is a computer-generated voice.

| Start | On screen | Say |
|---|---|---|
| 0:00 | A counter of locked champions, game 1 to game 5 | Under Fearless Draft, every champion picked is locked for the rest of the series. By game five, forty champions can be gone. Coaches track that in spreadsheets, between games, against the clock. |
| 0:13 | Choose Cloud9 Kia and Team Liquid; the briefing | Fearless Draft Planner is a draft room for Cloud9's League of Legends coaches. Choose the match, and the briefing shows each lane's record, main champions, early habits, and bans to consider. |
| 0:25 | The match prep sheet | One click turns it into a page to print for the team meeting. |
| 0:32 | First ban phase with the computer as the opponent | The draft follows the real tournament order. Every ban comes with its reason: who plays it, and how often it appears in pro games. |
| 0:42 | Pick phase: the cards, then the likely choices | Each pick shows our win chance, and what is left of it after the opponent's best answer. The card says when a pick uses up one of our comfort picks, or takes away one of theirs. And this is what they are most likely to choose next. |
| 0:57 | The computer finishes the draft; the game plan | The computer can draft like the opponent, so coaches can practice. Then the game plan covers every lane, who to focus, and which ultimate to wait for. |
| 1:15 | Two saved plans side by side | Save the draft as a plan, try another, and compare them side by side. |
| 1:27 | Record the winner; game 2; plans that no longer work | Record the winner, and all ten picks lock. You see what every player has left, and which saved plans no longer work. |
| 1:35 | Review game 1 and its biggest swings | Replay any finished draft to see the choices that moved the win chance most. |
| 1:43 | Check on real games: Cloud9's latest game, step by step | Any tool can show a win chance. This one lets you check it. These are two hundred fifty-five real pro games the model never trained on. Press play. The real draft runs step by step, beside what we would have advised, knowing only what was known that day. |
| 2:06 | Calibration bars, then the "Wrong" filter | When the model gave a team seventy to eighty percent, that team won seventy-seven percent of the time. The misses are listed too. Most of the accuracy comes from team strength, and the app says so. |
| 2:19 | JetBrains tools, and our numbers before and after the leaks were fixed | The project runs, and is tested, in PyCharm. JetBrains Junie reviewed the code three times, and found two leaks in our own accuracy check. Then it built four features, including the prep sheet, the plans, and the game review. Qodana checks every push. |
| 2:36 | Name, repository, disclaimer | Fearless Draft Planner. Drafts a coach can plan, play, and check. |

## AI workflow case study (draft for the optional bonus)

The story to submit is [AI_SHOWCASE.md](AI_SHOWCASE.md). Background: how the work was split between the coach-side
author and the AI agents (Claude Code for building, Junie for review and accessibility), with PyCharm to run, test and
inspect the project:

- **The author set the goals and the rules**: tournament draft only, solo queue and pro data kept apart, every
  number validated on held-out pro games, no scraping, Riot's rate limits respected, nothing presented as certain.
- **The agent proposed, built and measured**: each idea ran as an experiment on a validation slice first and was
  kept only if it improved held-out results. Kept examples: league-specific meta for bans (validation top-5 hit
  44.7% → 48.1%), open-role weighting for bans and opponent prediction (second-phase bans 24% → 39% when measured, 42% now, opponent's
  later picks 30% → 43%), the players' age-weighted pro picks in opponent prediction (rejected at first on top-5 hits alone;
  the shares shown fit far better, log loss −3.674 → −3.495), Fearless-open bans repeated within a series, new-player and new-split Elo starts (test accuracy 66.3% → 69.0% when measured; 68.2-68.6% after later data refreshes and a shrinkage re-tune). Rejected examples, with numbers
  in the README: game-number habits in opponent prediction (games 3–5 top-5
  35.1% → 33.5%), recency weighting of the win model, rescaling win rates, an automatic comp-archetype bonus (real pro picks in our
  top 5 fell from 11.5% to 6.4%, so the bonus now applies only to a goal the coach chooses).
- **A second agent reviewed the first one's code** without seeing its conclusions. It found two real data bugs
  that the tests had missed (towers killed by minions were not counted as first towers; Bo1 games were mixed into
  the "game 1" Fearless statistics); both were fixed with tests.
- **Browser checks after every change** (both languages, phone width, print), which caught layout and wording
  problems unit tests could not, such as advice lines that contradicted each other.
- **Where the AI was not trusted**: rosters and solo queue accounts were checked against several sources and kept
  only when the account's main role matched the player's; anything unconfirmed is labeled in the app.
