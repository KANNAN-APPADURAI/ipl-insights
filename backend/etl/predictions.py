"""Out-of-sample pre-match predictions and title-odds simulations.

Training data for any date only uses matches played *before* it:
this season's results count fully, last season's count 35% as a starting
point (squads change at auctions, so old form fades quickly).
"""
from collections import Counter

import numpy as np
import pandas as pd

from app.ratings import fit_ratings, nrr_margin, simulate_playoffs, simulate_semis
from app.standings import league_games_per_team, points_table

PREV_SEASON_WEIGHT = 0.35
N_SIMS = 5000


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


def _league_counts(league):
    return Counter(list(league.team1) + list(league.team2))


def _season_teams(matches, season, sm):
    """Sides in a season. Early in a running season some have not played yet, so last
    season's sides are assumed until there have been enough games for everyone to appear."""
    teams = set(sm.team1) | set(sm.team2)
    prev = matches[(matches.season == season - 1) & (matches.stage == "League")]
    prev_teams = set(prev.team1) | set(prev.team2)
    if prev_teams and int((sm.stage == "League").sum()) < len(prev_teams):
        teams |= prev_teams
    return sorted(teams)


def _expected_games(matches, season, n_teams):
    """League games per side for a season still running: last season's usual number when the
    number of sides is unchanged, otherwise the IPL format for that many sides."""
    prev = matches[(matches.season == season - 1) & (matches.stage == "League")]
    counts = _league_counts(prev)
    if len(counts) == n_teams:
        freq = Counter(counts.values())
        return max(freq, key=lambda g: (freq[g], g))       # most common; ignores void games
    return league_games_per_team(n_teams, [99])


def remaining_fixtures(league, teams, games_per_team):
    """A plausible list of the league games still to come (the published fixture list is not in
    the data): each side gets its remaining number of games, pairing sides that have met least.
    Results are simulated, so only the shape of the schedule matters."""
    played = _league_counts(league)
    met = Counter(frozenset(p) for p in zip(league.team1, league.team2))
    left = {t: max(0, games_per_team - played[t]) for t in teams}
    out = []
    while True:
        open_ = sorted((t for t in teams if left[t] > 0), key=lambda t: (-left[t], t))
        if len(open_) < 2:
            return out
        a = open_[0]
        b = min(open_[1:], key=lambda t: (met[frozenset((a, t))], -left[t], t))
        out.append((a, b))
        left[a] -= 1
        left[b] -= 1
        met[frozenset((a, b))] += 1


def title_odds(matches, seasons, n_sims=N_SIMS, seed=2018):
    rr = rating_rows(matches)
    rng = np.random.default_rng(seed)
    out = []
    for season in seasons:
        sm = matches[matches.season == season].sort_values(["match_date", "match_id"])
        if sm.empty:
            continue
        league = sm[sm.stage == "League"].reset_index(drop=True)
        playoffs = sm[sm.stage != "League"]
        semis = playoffs[playoffs.stage == "Semi Final"]      # 2008-2010 format
        teams = _season_teams(matches, season, sm)
        idx = {t: i for i, t in enumerate(teams)}
        T = len(teams)
        fixtures = list(zip(league.team1, league.team2))
        dates = list(league.match_date)
        if playoffs.empty:
            # League still running: add the games still to come, which are never "known".
            for a, b in remaining_fixtures(league, teams, _expected_games(matches, season, T)):
                fixtures.append((a, b))
                dates.append("9999-12-31")
        la = np.array([idx[a] for a, _ in fixtures], dtype=int)
        lb = np.array([idx[b] for _, b in fixtures], dtype=int)
        dates = np.array(dates)
        G = len(fixtures)
        Ia = np.zeros((G, T)); Ia[np.arange(G), la] = 1
        Ib = np.zeros((G, T)); Ib[np.arange(G), lb] = 1
        games_total = Ia.sum(0) + Ib.sum(0)
        first_day = pd.Timestamp(sm.match_date.min())
        as_ofs = [(first_day - pd.Timedelta(days=1)).strftime("%Y-%m-%d")] + sorted(sm.match_date.unique())
        for as_of in as_ofs:
            R = fit_ratings(_training(rr, season, upto=as_of))
            P = R.matrix(teams)
            known = dates <= as_of
            table = {r["team"]: r for r in points_table(league[league.match_date <= as_of].to_dict("records"))}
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
            league_done = not playoffs.empty and bool(len(league)) and known.all()
            if len(semis):
                if league_done and len(semis) == 2:
                    a, b = semis.iloc[0], semis.iloc[1]
                    top4 = np.tile(np.array([idx[a.team1], idx[b.team1], idx[b.team2], idx[a.team2]]), (n_sims, 1))
                played = [(idx[pm.team1], idx[pm.team2], idx[pm.winner]) for pm in playoffs.itertuples()
                          if pm.stage in ("Semi Final", "Final") and pm.match_date <= as_of and isinstance(pm.winner, str)]
                q1w, q2w, champ = simulate_semis(P, top4, n_sims, rng, played)
            else:
                known_po = {}
                if league_done:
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
