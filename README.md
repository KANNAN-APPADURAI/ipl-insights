# IPL Insights

Interactive IPL statistics from **2018 to the latest season**, built on
[Cricsheet](https://cricsheet.org)'s free ball-by-ball data.

- **Season**: the champion next to the model's pre-playoff favourite, a title-odds race, the points table and the
  season's best batter, bowler, all-rounder and wicketkeeper.
- **Players**: leaderboards for batting, bowling, all-rounders and keepers over any season or date range.
- **Match-up**: drag a date range, pick two teams, get each side's win probability, with a pitch report
  (batting / balanced / bowling pitch) for the same range underneath.
- **Explore**: pick a category (batting, bowling, fielding, matches, team innings, ball-by-ball), group-by fields,
  metrics and filters, and see the result as a table, a chart or CSV.

```
Cricsheet zip ──(Docker build on Render)──▶ ETL ─▶ CSVs baked into image
                                                        │ first boot: COPY
Browser ─▶ Cloudflare Worker (ipl.kannanappadurai.com) ─▶ FastAPI on Render ─▶ Supabase Postgres (schema `ipl`)
           static site + /api proxy with edge cache
```

| Part | Where | Code |
|---|---|---|
| Database | Supabase (Singapore), schema `ipl`, role `ipl_app` | `db/migrations/` |
| Data pipeline | runs inside the Docker build | `backend/etl/` |
| API | Render web service (Docker, Singapore) | `backend/app/` |
| Frontend | Cloudflare Worker with custom domain | `frontend/` |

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

**Predicted champion.** For every match day, ratings use only games played so far (plus last season at 35%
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
