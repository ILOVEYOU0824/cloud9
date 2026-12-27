# Task given to Junie on 2026-12-25: scrim results

Build one feature end to end: a coach brings the team's own scrim (practice game) results into the app and sees them beside our pro statistics. Today teams keep these in a spreadsheet. Follow .junie/AGENTS.md. Read web/index.html first (memoBox and MEMO, openTeam, playerCard, renderAdvice, talk, whyRow and the notes on pick cards, resolve / candidates / byName for champion names, fill, el, t, api) and tests/test_web.py.

What the coach needs:
1. On the Teams and players page, for the opened team, a folded box to add scrim results: paste rows copied from Excel or Google Sheets, or choose a CSV file. One row is one player in one game: date, player, champion, result, and optionally the opposing champion. A header row is optional and its columns may come in any order (Korean or English names); without a header the order above applies. Show a short example the coach can copy.
2. Before anything is saved, a preview: how many rows were read, and each row that was not understood with its line number and the reason (unknown champion, unknown player, unclear result). Good rows can be saved without the bad ones. Nothing is guessed silently.
3. Saved results show per player and champion as games, wins and losses, most played first, on that team's page, with a way to delete all of this team's results after a confirmation in the page. Adding the same sheet again must not double the results; two real games of the same player and champion on one day must both be kept.
4. In the draft, when a recommended pick is for a player with scrim results on that champion, a short line such as '스크림 5판 4승' / 'Scrims: 4 wins in 5'. It is shown for the team those scrims belong to, never as the opponent's.

Rules that matter:
- Scrim results are confidential. They stay in this browser's localStorage only and are never sent to the server, put in the copied staff summary, or written to the console. Say this in one plain line in the box.
- They must not change any win chance, ranking or recommendation, because we cannot check them against real results. Say so once, in plain words. Do not show a percentage under 5 games.
- Real spreadsheets are messy: tabs, commas or semicolons, quoted cells, Windows line ends, a byte order mark, empty lines, results as 승/패, W/L, win/loss, 1/0, dates as 2026-12-20, 2026.12.20, 12/20/2026 or 2026. 12. 20., and Korean Excel CSV files that are not UTF-8 but CP949. A date that could be read two ways, or no date, is reported and not guessed. Champion names come in Korean, English or a nickname the page already understands. Player names match without regard to upper and lower case.
- Text from the sheet is data: set it as text, never as HTML. Broken or old localStorage content, or a full localStorage, must not stop the page; tell the coach when saving failed.
- Both languages, keyboard and screen reader support, 375 px wide without sideways scrolling. Reuse the page's existing classes and look. No new dependency and no server change.

Tests: put reading, checking, duplicate handling and counting in small functions between two marker comments, as the page already does for other logic, and test them with node in tests/test_web.py the way its other tests do. Cover the messy cases above, the same sheet added twice, two games on one day, a sheet for another team, and that the request body sent to /api/draft contains no scrim data. Run python -m unittest tests.test_web and the whole suite. The built model is not available here, so say what you could not check in a browser.

Finish with a list of changed files, the decisions you made, and what is untested.
