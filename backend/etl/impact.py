"""Expected-runs model and ball-by-ball impact ("runs above average").

ER(u, w): runs a side is expected to add from a state with u legal balls left
and w wickets down. Fitted on complete first innings with a DLS-style resource
curve per wicket count:  ER(u, w) = Z_w * (1 - exp(-k_w * u)),
then forced to fall as wickets fall. Each season is rescaled to its own
average first-innings score, so 2018 and 2025 batting are judged against
their own era.

For every ball:
  ball cost   = ER(u-1, w) - ER(u, w)          (negative: a ball was used up)
  wicket cost = ER(u', w+1) - ER(u', w)        (negative: a wicket was lost)
  batter value = runs off the bat + ball cost  (+ wicket cost when out)
  bowler value = -ball cost - runs charged     (+ |wicket cost| when credited)
Values are then centred per season so an average batter/bowler sums to 0.
"""
import numpy as np
import pandas as pd

MAX_BALLS = 120


def fit_expected_runs(obs):
    """obs: DataFrame with columns u (balls left), w (wickets down), y (runs still to come, era-normalised)."""
    E = np.zeros((MAX_BALLS + 1, 11))
    us = np.arange(MAX_BALLS + 1, dtype=float)
    cells = obs.groupby(["w", "u"]).y.agg(["mean", "count"]).reset_index()
    ks = np.exp(np.linspace(np.log(2e-4), np.log(0.4), 320))
    params, prev = {}, None
    for wk in range(10):
        c = cells[cells.w == wk]
        n = int(c["count"].sum())
        uu = c.u.values.astype(float)
        yy = c["mean"].values
        nn = c["count"].values.astype(float)
        if n >= 150 and len(c) >= 8:
            best = None
            for k in ks:
                g = 1.0 - np.exp(-k * uu)
                Z = (nn * yy * g).sum() / max((nn * g * g).sum(), 1e-9)
                sse = (nn * (yy - Z * g) ** 2).sum()
                if best is None or sse < best[0]:
                    best = (sse, Z, k)
            Z, k = best[1], best[2]
        elif prev is not None and n >= 10:
            k = prev[1]
            g = 1.0 - np.exp(-k * uu)
            Z = (nn * yy * g).sum() / max((nn * g * g).sum(), 1e-9)
        elif prev is not None:
            Z, k = prev[0] * 0.75, prev[1]
        else:
            Z, k = 200.0, 0.01
        params[wk] = (float(Z), float(k), n)
        prev = (Z, k)
        E[:, wk] = Z * (1.0 - np.exp(-k * us))
    for wk in range(1, 10):
        E[:, wk] = np.minimum(E[:, wk], E[:, wk - 1])
    E = np.maximum(E, 0.0)
    E[:, 10] = 0.0
    E[0, :] = 0.0
    return E, params


def compute_values(deliv, innings, matches):
    """Adds exp_runs, bat_value, wkt_value, bowl_value to deliveries (in place) and
    returns (E table DataFrame, season scale Series)."""
    inn = innings[~innings.is_super_over].copy()
    m_ok = matches.set_index("match_id")
    first = inn[(inn.innings_no == 1)].copy()
    first = first[first.complete.fillna(False) & (first.alloc_balls == MAX_BALLS)]
    first = first[first.match_id.map(m_ok["method"]).isna()]
    season_avg = first.groupby("season").runs.mean()
    overall = first.runs.mean() if len(first) else 170.0
    scale = (season_avg / overall).reindex(sorted(deliv.season.unique())).fillna(1.0)

    key = deliv.match_id.astype(str) + "-" + deliv.innings_no.astype(str)
    fit_keys = set(first.match_id.astype(str) + "-1")
    totals = dict(zip(first.match_id.astype(str) + "-1", first.runs))
    sel = key.isin(fit_keys) & deliv.is_legal
    obs = pd.DataFrame({
        "u": deliv.loc[sel, "balls_left"].clip(0, MAX_BALLS).values,
        "w": deliv.loc[sel, "wkts_before"].clip(0, 9).values,
        "y": (key[sel].map(totals) - deliv.loc[sel, "runs_before"]).values
             / deliv.loc[sel, "season"].map(scale).values,
    })
    E, params = fit_expected_runs(obs)

    s = deliv.season.map(scale).values
    b0 = deliv.balls_left.clip(0, MAX_BALLS).values.astype(int)
    w0 = deliv.wkts_before.clip(0, 10).values.astype(int)
    legal = deliv.is_legal.values
    b1 = np.where(legal, np.maximum(b0 - 1, 0), b0)
    w1 = np.minimum(w0 + deliv.n_wkts.values.astype(int), 10)
    er0 = E[b0, w0] * s
    ball_cost = np.where(legal, (E[b1, w0] - E[b0, w0]) * s, 0.0)
    wicket_cost = (E[b1, w1] - E[b1, w0]) * s           # <= 0, 0 when no wicket
    faced = deliv.wides.values == 0
    bat_val = np.where(faced, deliv.runs_batter.values + ball_cost, 0.0)
    charged = deliv.runs_batter.values + deliv.wides.values + deliv.noballs.values
    bowl_val = -ball_cost - charged + np.where(deliv.bowler_wicket.values, -wicket_cost, 0.0)
    wkt_val = np.where(deliv.player_out.notna().values, wicket_cost, 0.0)

    # centre per season: average batter / bowler = 0
    df = pd.DataFrame({"season": deliv.season.values, "bat": bat_val, "wkt": wkt_val,
                       "faced": faced, "bowl": bowl_val, "legal": legal})
    g = df.groupby("season")
    bat_mean = (g.bat.sum() + g.wkt.sum()) / g.faced.sum()
    bowl_mean = g.bowl.sum() / g.legal.sum()
    bat_val = bat_val - np.where(faced, deliv.season.map(bat_mean).values, 0.0)
    bowl_val = bowl_val - np.where(legal, deliv.season.map(bowl_mean).values, 0.0)

    deliv["exp_runs"] = np.round(er0, 2)
    deliv["bat_value"] = np.round(bat_val, 3)
    deliv["wkt_value"] = np.round(wkt_val, 3)
    deliv["bowl_value"] = np.round(bowl_val, 3)

    # stored in "average season" runs; multiply by a season's er_scale for that season
    rows = [{"balls_left": u, "wickets_lost": w, "exp_runs": round(float(E[u, w]), 2)}
            for u in range(MAX_BALLS + 1) for w in range(11)]
    er_table = pd.DataFrame(rows)
    return er_table, scale, params, float(overall)
