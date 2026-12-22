# Task given to Junie on 2026-12-22: step-by-step game review

Build one feature end to end: a step-by-step review of a recorded game, for a coach who wants to look back between games or after a Fearless series. Follow .junie/AGENTS.md. Read web/index.html first (recordWin, undoResult, renderHistory, update, the #proof replay with goProof / renderProof, talk, el, fill, t, api) and riot/server.py draft() and draft_context().

What exists: each entry of series.history keeps game, winner, blue, red, bans, picks and, since the last commit, board = {first, actions, roles, teams, goals, subs, locked}: the 20 bans and picks in order as they stood when the winner was recorded. renderHistory lists earlier games as plain text. POST /api/draft with a board whose actions are cut to the first n entries returns the advice, state.next and blue_win for that moment.

What the coach needs:
1. In the list of earlier games, a Review button on every game that has a board. Games saved without a board get no button.
2. The review shows the draft one step at a time with Previous and Next, a slider or step list, and keyboard arrows that do not break the page's other shortcuts. For each step: which team acted, ban or pick, the champion chosen, our top three recommendations at that moment, the place of the chosen champion in our full ranking (advice.all), and the acting team's win chance before and after the choice.
3. A short summary: up to three choices that moved the win chance most, each a button that jumps to that step. Say plainly that these are the model's estimates and not proof of a mistake.
4. The winner of the real game, and a way back to the live draft with nothing lost.

Rules that matter:
- The review is read only. It must never change draft, series, game, last, pending or what is saved in localStorage, and must never start the computer opponent. Work on a copy of the board.
- Recreate the moment truthfully: cut roles to champions already picked at that step, use the board's own locked list, and pass series_bans from games before the reviewed one only, not from it or later games.
- Load steps as needed and keep them in memory. Leaving the review, opening another game, or a slow or failed request must never show the wrong step; a failed request shows a message and a retry.
- The win chance is the acting team's own, so red's is 1 - blue_win. A ban usually moves it very little: do not dress up tiny changes, and treat a change under 0.3 percentage points as no real change, as the page already does.
- Both languages, keyboard and screen reader support, and a phone width of 375 px without sideways scrolling. Reuse existing CSS classes and the look of the page. Champion and team names come from users' data, so set them as text, never as HTML.
- No server change unless it is truly needed; if you need one, explain why.

Tests: put the step logic (request body for a step, place in the ranking, biggest moves) in small functions between two marker comments, as the page already does for other logic, and test them with node in tests/test_web.py the way its other tests do: roles cut correctly, series_bans excludes this and later games, red's perspective, missing champion in the ranking, no mutation of the saved board. Run python -m unittest tests.test_web and the whole suite. The built model is not available here, so say what you could not check in a browser.

Finish with a list of changed files, the decisions you made, and what is untested.
