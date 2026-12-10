"""Out-of-sample pre-match predictions and title-odds simulations.

Training data for any date only uses matches played *before* it:
this season's results count fully, last season's count 35% as a starting
point (squads change at auctions, so old form fades quickly).
"""
import numpy as np
import pandas as pd

from app.ratings import fit_ratings, nrr_margin, simulate_playoffs
from app.standings import points_table

PREV_SEASON_WEIGHT = 0.35
N_SIMS = 5000
PLAYOFFS = ["Qualifier 1", "Eliminator", "Qualifier 2", "Final"]


def rating_rows(matches):
    rows = []
    for m in matches.itertuples():
        if m.result == "no result" or not isinstance(m.winner, str) or not isinstance(m.batting_first, str):
            continue
        a, b = m.batting_first, m.batting_second
        margin = 0.0
        if m.result != "tie" and m.inn1_balls and m.inn2_balls and not pd.isna(m.inn2_balls):
            margin = nrr_margin(m.inn1_runs, m.inn1_balls, m.inn1_wkts, m.alloc1,
                                m.inn2_runs, m.inn2_balls, m.inn2_wkts, m.alloc2)
        rows.append({"a": a, "b": b, "a_won": int(m.winner == a), "margin": margin,
                     "date": m.match_date, "season": int(m.season)})
    return pd.DataFrame(rows, columns=["a", "b", "a_won", "margin", "date", "season"])


def _training(rr, season, before=None, upto=None):
    cur = rr[rr.season == season]
    if before is not None:
        cur = cur[cur.date < before]
    if upto is not None:
        cur = cur[cur.date <= upto]
    cur = cur.assign(w=1.0)
    prev = rr[rr.season == season - 1].assign(w=PREV_SEASON_WEIGHT)
    return pd.concat([cur, prev]).to_dict("records")


def match_predictions(matches):
    """match_id -> P(team1 wins), using only matches before that day."""
    rr = rating_rows(matches)
    out = {}
    for season, sm in matches.groupby("season"):
        for day, games in sm.groupby("match_date"):
            R = fit_ratings(_training(rr, season, before=day))
            for m in games.itertuples():
                out[m.match_id] = R.prob(m.team1, m.team2)
    return out


def title_odds(matches, seasons, n_sims=N_SIMS, seed=2018):
    rr = rating_rows(matches)
    rng = np.random.default_rng(seed)
    out = []
    for season in seasons:
        sm = matches[matches.season == season].sort_values(["match_date", "match_id"])
        if sm.empty:
            continue
        league = sm[sm.stage == "League"].reset_index(drop=True)
        playoffs = sm[sm.stage.isin(PLAYOFFS)]
        teams = sorted(set(sm.team1) | set(sm.team2))
        idx = {t: i for i, t in enumerate(teams)}
        T = len(teams)
        la = league.team1.map(idx).values.astype(int)
        lb = league.team2.map(idx).values.astype(int)
        Ia = np.zeros((len(league), T)); Ia[np.arange(len(league)), la] = 1
        Ib = np.zeros((len(league), T)); Ib[np.arange(len(league)), lb] = 1
        games_total = Ia.sum(0) + Ib.sum(0)
        first_day = pd.Timestamp(sm.match_date.min())
        as_ofs = [(first_day - pd.Timedelta(days=1)).strftime("%Y-%m-%d")] + sorted(sm.match_date.unique())
        for as_of in as_ofs:
            R = fit_ratings(_training(rr, season, upto=as_of))
            P = R.matrix(teams)
            known = (league.match_date <= as_of).values
            table = {r["team"]: r for r in points_table(league[known].to_dict("records"))}
            base = np.array([table.get(t, {}).get("points", 0) for t in teams], dtype=float)
            nrr_now = np.array([table.get(t, {}).get("nrr", 0.0) for t in teams])
            played = np.array([table.get(t, {}).get("played", 0) for t in teams], dtype=float)
            frac = np.divide(played, games_total, out=np.zeros(T), where=games_total > 0)
            strength = np.array([R.margin[R.teams.index(t)] if t in R.teams else 0.0 for t in teams])
            rem = ~known
            if rem.any():
                r = rng.random((n_sims, int(rem.sum()))) < P[la[rem], lb[rem]]
                pts = base + 2.0 * (r.astype(float) @ Ia[rem] + (~r).astype(float) @ Ib[rem])
            else:
                pts = np.tile(base, (n_sims, 1))
            tb = nrr_now * frac + strength * (1 - frac)
            key = pts + 0.01 * (tb + rng.normal(0, 0.35, size=(n_sims, T)))
            top4 = np.argsort(-key, axis=1)[:, :4]
            known_po = {}
            if len(league) and known.all():
                q1 = playoffs[playoffs.stage == "Qualifier 1"]
                el = playoffs[playoffs.stage == "Eliminator"]
                if len(q1) and len(el):
                    fixed = [idx[q1.iloc[0].team1], idx[q1.iloc[0].team2], idx[el.iloc[0].team1], idx[el.iloc[0].team2]]
                    top4 = np.tile(np.array(fixed), (n_sims, 1))
                for pm in playoffs.itertuples():
                    if pm.match_date <= as_of and isinstance(pm.winner, str):
                        known_po[pm.stage] = idx[pm.winner]
            q1w, q2w, champ = simulate_playoffs(P, top4, n_sims, rng, known_po)
            for t, i in idx.items():
                out.append({"season": int(season), "as_of": as_of, "team": t,
                            "p_top4": round(float((top4 == i).any(axis=1).mean()), 4),
                            "p_final": round(float(((q1w == i) | (q2w == i)).mean()), 4),
                            "p_title": round(float((champ == i).mean()), 4)})
    return pd.DataFrame(out)
