# Fearless Draft Planner: rules for Junie

- Python standard library plus `zstandard` only. The page is one file, `web/index.html`, plain JavaScript, no build step.
- Run the tests with `python -m unittest discover -s tests`. Every fix or new branch in the logic comes with a small test.
  Tests that need the built model are skipped when `cache/` is missing.
- Every text on screen has Korean and English: `t("한국어", "English")` in the page, `i18n` in Python.
- Make the smallest change that fully works. No new dependency, no refactor nobody asked for.
- A number shown to a coach must come from data. Never invent one, and never drop the sample size next to it.
- Never read, print or commit `.env`, `cache/`, `riot/accounts.json` or GRID data. Do not call the Riot API and do not scrape OP.GG.
- Do not commit or push. Leave the changes in the working tree for review.
