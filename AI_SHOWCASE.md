# How AI and JetBrains tools were used

Fearless Draft Planner was built by one author with two AI agents. The author set the goals and the rules.
**Claude Code** wrote most of the code and ran the experiments. **Junie**, the JetBrains agent, was the second pair
of eyes: it reviewed the code three times, wrote the keyboard and screen reader support and built four features: the game review, the scrim import, the match prep sheet and the draft plans. **PyCharm** is where the
project runs, is tested and is inspected.

Most of the app existed before Junie joined on 2026-12-22. On that day the author asked Claude Code to operate
PyCharm and the Junie CLI on the author's computer, so the button presses and prompts below were Claude Code's.

## The idea: one agent builds, another tries to break it

An agent that checks its own work repeats its own blind spots. So Junie got a clean copy of the repository, without the
other agent's opinion of the code, and one instruction: find real defects, each with a file, a trigger and the expected
behaviour. Every finding was then checked against the code before anything changed.

The rules for Junie are in [`.junie/AGENTS.md`](.junie/AGENTS.md): standard library only, both languages, smallest
change, never invent a number. Its copy did not contain the API key, the GRID data or player accounts.

## What it found

The app's main claim is "check our win chances on real games we did not train on". Junie found that the check itself
leaked a little:

| | Published before | After the fix |
|---|---|---|
| Winners called, 255 held-out games | 69.4% | 69.4% |
| Log loss (lower is better) | 0.6006 | 0.6012 |
| Real bans in our top five, replays | 60.4% | 60.2% |
| Real picks in our top five, replays | 37.2% | 36.3% |

A player's usual position was read from all games, test games included, and the replay knew the final lanes while the
draft was still open. The numbers got slightly worse, and those are the ones the project now reports.

**First review: 8 findings, all confirmed, all fixed.** Besides the leaks:

- a double click on the winner recorded the game twice, which breaks the Fearless locks
- sides could be swapped in the middle of a draft
- crowd control was compared between teams with a different number of picks
- the build crashed without pro data, and advice crashed with one champion left
- a malformed request got no answer

**Accessibility task.** Junie added tab roles and arrow keys, spoken draft updates, labelled team buttons, focus that
returns after each action, and two tests. Its patch was changed before it went in: whole table rows are clickable again,
21 needless Tab stops in a chart were removed, and the page no longer moves focus for mouse users.

**Second review, of the fixes themselves: 11 findings, 9 fixed.** The most useful one was that the first leak fix was
incomplete: the replay still matched players to lanes through their final picks. It also found that switching a finished
Bo3 to a Bo5 could record a game twice. Two were left alone:

- one needs a setting the app never uses
- one is about choosing the solo queue weight on the validation games. The test games are not involved.

**Third review, as a coach on match day: 14 findings, 11 fixed, 1 partly.** This time Junie was asked what would mislead
or slow down a coach. The best catch: pro head-to-heads showed wins adjusted for team strength as if they were real
wins, so Varus into Kalista read 11 wins in 25 games when the record is 7. The app now shows the real record. It also led to:

- a wrong winner can be undone, and a different team starts a new series instead of keeping the old score
- before each next game the board asks about sides and who drafts first
- each pick card shows our win chance and what is left of it after their best answer
- "where we win" is labelled as a game win rate, with the number of games
- the simulation draws from every likely choice, not only the top six

Not changed: a speed concern that measured 2.5 ms per lookup, and sample sizes for two averages, which are still to do.

## Four features built by Junie

The coach-view review asked for a way to look back at a game. Junie got that as a task: what the coach needs and what
must never happen, not how to build it ([the full text](.junie/tasks/game-review.md)). It designed and wrote the
**game review**: every ban and pick of a finished game, one step at a time, with our recommendations at that moment, the
win chance before and after, and the choices that moved it most. It also wrote five tests for it, including late answers from
the server and failed requests.

Then the roles were swapped: Claude Code reviewed Junie's work with the real data, which Junie never sees.

- **One defect.** Opening the review during the computer's turn stopped the computer for good. The waiting code behind
  it was removed, and a test now covers it.
- **One misleading number.** The ranking could disagree with the three recommendations beside it. It now matches them.
- **Presentation.** Champion pictures replaced a text list, the summary appears without a button, and a line explains
  why a recommended pick can still lower the win chance.

The second task was the **scrim import** ([the full text](.junie/tasks/scrim-results.md)): a coach pastes the team's practice
results from a spreadsheet and sees them under the recommended picks. Junie wrote the reader for messy sheets, the
preview that names every row it could not read, the protection against adding a sheet twice, and thirteen tests, one of
them proving that no scrim data is sent with a draft request. Trying it with a sheet like a real team's showed what to
change: one extra column, such as notes, made it refuse the whole file, and it did not read dates like 2026/12/20. Now
extra columns are listed and skipped. A table of Korean characters it had written by hand was replaced by the browser's
own decoder.

The third task was the **match prep sheet** ([the full text](.junie/tasks/match-prep-sheet.md)): one printable page about
the opponent. Junie wrote the data part, the retry after a failed request, the check that a late answer never replaces a
newer one, and nine tests. It also noticed a gap in the task: the first pick advice belongs to the side that drafts
first. It got around that by assuming we draft first. The sheet now assumes the opponent's most likely first pick
instead and prints every assumption. Printing it to PDF from a real browser led to the other changes: the page became a
real A4 layout with champion pictures, and a very long note no longer runs on to more pages.

The fourth task was **saving draft plans and comparing them** ([the full text](.junie/tasks/draft-plans.md)). Junie built the
storage, the check for champions Fearless has already used, the comparison with a retry per plan, and fifteen tests: broken
saved data, a full browser storage, two plans with the same name, a late answer. It moved the existing code that cleans a
saved draft into one shared function instead of copying it. The review ran the page in a real browser with real data and
changed what a coach reads: one row per question instead of the source repeated in every cell, picks in lane order, and no
"hardest lane" from a matchup with almost no games.

## What PyCharm and Qodana caught

- **Run configurations.** Opening ours in the editor failed because an option was missing from the shared files. All
  nine are fixed, and "Setup and run (judges)" now builds everything and starts the dashboard with one button.
- **Data location.** That button failed when the GRID data was not next to the repository. One line in `.env` now
  sets it for every configuration.
- **Test runner.** It showed files left open, which the command line run had hidden. 128 tests passed there; one more
  was added after the second review.
- **Run window.** It filled with red errors when the browser reloaded. A closed tab is no longer an error.
- **Code inspection.** Two unused leftovers were removed. Most other reports were naming and style.
- **Qodana**, run locally on a clean copy: 240 reports. Two unused imports and four unused parameters were removed. The
  45 "unreachable code" reports were wrong: they are lines of the server that run on every visit. A later scan led to a
  few more small clean-ups.
- **Qodana on every push.** GitHub now runs [Qodana and the tests](.github/workflows/checks.yml) on Linux and
  Windows after each push, and the tests on [macOS](.github/workflows/macos.yml) once a week. [qodana.yaml](qodana.yaml) lists each rule we turned off and why; any other report fails
  the check.

## What we learned

1. Ask the second agent to break the work, not to praise it, and do not tell it what the first agent thinks.
2. Review the fixes too. The most important bug was only half fixed the first time.
3. An agent's finding is a claim. Check it, and measure the effect before changing a published number.
4. A lower number that is right is worth more than a higher one that is not.
