# Project notes for Claude

## Riot API rate limits (always respect)

Current key (development key):

- **20 requests every 1 second**
- **100 requests every 2 minutes**
- Limits are enforced **per routing value** (e.g. `kr`, `na1`, `euw1`, `asia`, `americas`). `kr` (League-V4) and `asia` (Match-V5) are separate buckets.
- `riot/collect.py` spaces every request 1.25 s apart (= 96 per 2 min) and backs off on 429 using `Retry-After`. Change `Riot.SPACING` only if the key's limits change.
- At this limit one routing value gives about 69,000 requests a day.

## Riot API gotchas

- Send a `User-Agent` header: Riot's edge returns 403 `error code: 1010` for Python's default one.
- Development keys expire every 24 hours (403 after that). The key lives in `.env` as `RIOT_API_KEY=...`; never print it, commit it or paste it anywhere.

## Data rules

- GRID hackathon data and anything extracted from it stay out of git (`cache/`, `*.zst`, `*.jsonl`, ...).
- Do not scrape OP.GG: its terms forbid automated collection. Use Riot's official APIs and Data Dragon.
