# IPL Insights

Interactive IPL statistics for **every season since 2008**, kept up to date automatically, built on
[Cricsheet](https://cricsheet.org)'s free ball-by-ball data.

- **Season**: the champion next to the model's pre-playoff favourite, a title-odds race, the points table and the
  season's best batter, bowler, all-rounder and wicketkeeper.
- **Players**: leaderboards for batting, bowling, all-rounders and keepers over any season or date range.
- **Match-up**: drag a date range, pick two teams, get each side's win probability, with a pitch report
  (batting / balanced / bowling pitch) for the same range underneath.
- **Compare**: two players side by side, their direct duel and season-by-season impact.
- **Tiers**: batters, bowlers and all-rounders ranked S and A-E within their role.
- **Explore**: pick a category (batting, bowling, fielding, matches, team innings, ball-by-ball), group-by fields,
  metrics and filters, and see the result as a table, a chart or CSV.

```
Cricsheet zip ──(Docker build on Render)──▶ ETL ─▶ CSVs baked into image
                                                        │ first boot: COPY
Browser ─▶ Cloudflare Worker (ipl.kannanappadurai.com) ─▶ FastAPI on Render ─▶ Supabase Postgres (schema `ipl`)
           static site + /api proxy with edge cache       (ipl-backend.kannanappadurai.com)
```

| Part | Where | Code |
|---|---|---|
| Database | Supabase (Singapore), schema `ipl`, role `ipl_app` | `db/migrations/` |
| Data pipeline | runs inside the Docker build | `backend/etl/` |
| API | Render web service (Docker, Singapore), `ipl-backend.kannanappadurai.com` | `backend/app/` |
| Frontend | Cloudflare Worker with custom domain | `frontend/` |

## Access: the API is private

- The backend (`ipl-backend.kannanappadurai.com`) answers only the site's Worker. The Worker signs every
  request with an Ed25519 key that was generated inside Cloudflare and exists only as the Worker secret
  `EDGE_SIGNING_KEY`; Render holds just the public half (`EDGE_PUBLIC_KEY`), which can check signatures
  but not make them. The signature covers the time and the exact URL, so it can't be reused for another
  request and expires after 5 minutes. Anything else gets `403`; `/api/health` without a signature returns
  only `{"status": ...}`.
- CORS on the backend names only `https://ipl.kannanappadurai.com` (`ALLOWED_ORIGINS`), so no other website's
  pages can read its responses. Browsers never call the backend directly in normal use: the Worker does.
- The Worker's own `/api/*` answers only requests from the site's pages (`Sec-Fetch-Site: same-origin`, or a
  same-origin `Origin`/`Referer` from older browsers) and sends no CORS headers, so other sites and plain
  scripts get `403`. A determined scraper can imitate a browser; no public website can fully prevent that.
- To rotate the key: generate a new pair, then set the public key on Render and the private key as the Worker
  secret, one right after the other (requests in between fail with 403 for a moment).
- Uploading new Worker code must keep the secrets (`wrangler deploy` does; with the API, add
  `"keep_bindings": ["secret_text"]` to the upload metadata).

## Staying up to date (no manual steps)

`.github/workflows/refresh-data.yml` checks Cricsheet's IPL release every 4 hours. When it changes
(new matches, usually within a day or two of each game, or corrections; a re-packed zip with the same matches does not count), the workflow commits the
new fingerprint to `backend/data-source.json`. Render rebuilds on that commit: the Docker build downloads the
release, rebuilds the dataset, and the API reloads Supabase on start-up (only when the data version
changed). The Cloudflare edge cache is keyed by data version, so pages switch to the new data within
minutes. Nothing is tied to specific years: a 2027 season, new venues and new franchises appear on
their own (a renamed franchise needs one line in `backend/app/teams.py` to keep its history together).
While a season is running, its remaining league games are not in the data, so the title odds fill
in each side's usual number of games and simulate those too.
If nothing changes for 45 days, the workflow commits a heartbeat, because GitHub pauses scheduled
workflows in public repos after 60 quiet days.

## How the numbers are made

**Impact (runs above average).** An expected-runs table ER(balls left, wickets down) is fitted on complete first
innings with a DLS-style curve per wicket count, rescaled to each season's average score. Every ball is then valued:
the batter gets runs off the bat minus the expected runs that ball was worth (and loses the value of their wicket
when out); the bowler gets the opposite, plus the wicket's value when they took it. Totals are centred so an average
player of that season scores 0.

- **Best batter / bowler**: highest total impact (minimum workload scales with the range; plain runs, strike rate,
  wickets, economy... are other sorts).
- **Best all-rounder**: batting impact + bowling impact, for players with real workloads in both.
- **Best wicketkeeper**: half keeping (dismissals per match kept) and half batting (impact per match), as z-scores.
  Cricsheet doesn't mark keepers, so they're inferred from stumpings (see `etl/keepers.py`).

**Win probability.** Two team ratings are fitted on the matches in the chosen range: a Bradley–Terry model on results
and a ridge regression on net-run-rate margins (both shrunk towards average, recent games weighted more). Their
average is then nudged by the head-to-head record in the range (a Beta prior worth 12 games).

**Predicted champion.** For every match day (2008-2010 used semi-finals, later seasons the qualifier/eliminator bracket; both are simulated), ratings use only games played so far (plus last season at 35%
weight); the rest of the league and the playoff bracket are simulated 5,000 times. The site shows the favourite on the
eve of the playoffs next to the actual champion, and how the odds moved all season. Every match also has an
out-of-sample pre-match prediction, so the model's hit rate is shown.

**Pitch.** For each completed match: combined run rate and wickets per 20 overs, compared with that season's
average as z-scores. Index = (z run rate − z wickets) / 2; ≥ 0.5 batting pitch, ≤ −0.5 bowling pitch.

## Running it locally

```bash
cd backend
pip install -r requirements.txt -r requirements-etl.txt pytest
python -m pytest tests                       # synthetic fixture, no download needed
python -m etl.build_dataset --zip ipl_json.zip --out data   # real data from cricsheet.org/downloads/ipl_json.zip
DATABASE_URL=postgresql://... uvicorn app.main:app --reload
```

Environment variables for the API: `DATABASE_URL`, or `SUPABASE_PROJECT_REF` + `DB_PASSWORD`
(+ optional `SUPABASE_REGION`, `DB_USER`, `DB_HOSTS`). `FORCE_RELOAD=1` reloads the data on boot.

Frontend: `node frontend/build.mjs` bundles `frontend/src` into `frontend/dist/worker.js`.

Data © Cricsheet, used under the Open Data Commons Attribution License.
