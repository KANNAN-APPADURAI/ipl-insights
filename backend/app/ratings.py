"""Team-strength models shared by the ETL (pre-match predictions, title odds)
and the API (match-up predictor).

Two complementary ratings are fitted on the same matches:

* Results rating  - Bradley-Terry: P(A beats B) = logistic(theta_A - theta_B),
                    fitted by penalised maximum likelihood (Gaussian prior).
* Margin rating   - ridge regression on each match's net-run-rate difference:
                    margin(A vs B) ~ Normal(r_A - r_B, sigma^2),
                    so P(A beats B) = Phi((r_A - r_B) / sigma).

The published probability is the average of the two. Both priors pull teams
towards "average", which matters in T20 where single results are noisy.
"""
import math
from dataclasses import dataclass, field

import numpy as np

BT_PRIOR_VAR = 0.25       # prior sd 0.5 on the logit scale
MARGIN_PRIOR_VAR = 0.25   # prior sd 0.5 runs-per-over
DEFAULT_SIGMA = 2.2       # typical sd of a match's run-rate difference
SIGMA_FLOOR = 1.5


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def _phi(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


@dataclass
class TeamRatings:
    teams: list
    theta: np.ndarray            # results rating (logit units)
    margin: np.ndarray           # margin rating (runs per over)
    sigma: float                 # margin noise
    n_matches: int = 0
    games: dict = field(default_factory=dict)

    def _i(self, team):
        try:
            return self.teams.index(team)
        except ValueError:
            return None

    def components(self, a, b):
        ia, ib = self._i(a), self._i(b)
        ta = self.theta[ia] if ia is not None else 0.0
        tb = self.theta[ib] if ib is not None else 0.0
        ra = self.margin[ia] if ia is not None else 0.0
        rb = self.margin[ib] if ib is not None else 0.0
        p_bt = float(_sigmoid(ta - tb))
        p_m = float(_phi((ra - rb) / self.sigma))
        return p_bt, p_m

    def prob(self, a, b):
        p_bt, p_m = self.components(a, b)
        return 0.5 * p_bt + 0.5 * p_m

    def matrix(self, order):
        n = len(order)
        P = np.full((n, n), 0.5)
        for i, a in enumerate(order):
            for j, b in enumerate(order):
                if i != j:
                    P[i, j] = self.prob(a, b)
        return P

    def strength(self, team):
        """Win probability against a perfectly average team."""
        i = self._i(team)
        if i is None:
            return 0.5
        return 0.5 * float(_sigmoid(self.theta[i])) + 0.5 * _phi(self.margin[i] / self.sigma)


def nrr_margin(runs1, balls1, wkts1, alloc1, runs2, balls2, wkts2, alloc2):
    """Run-rate difference from the batting-first side's point of view, using the
    net-run-rate convention (a side bowled out is charged its full allocation)."""
    if not balls1 or not balls2:
        return 0.0
    b1 = alloc1 if (wkts1 is not None and wkts1 >= 10 and alloc1) else balls1
    b2 = alloc2 if (wkts2 is not None and wkts2 >= 10 and alloc2) else balls2
    rr1 = 6.0 * runs1 / max(b1, 1)
    rr2 = 6.0 * runs2 / max(b2, 1)
    return float(np.clip(rr1 - rr2, -6.0, 6.0))


def fit_ratings(matches, bt_prior_var=BT_PRIOR_VAR, margin_prior_var=MARGIN_PRIOR_VAR):
    """matches: iterable of dicts with keys a, b, a_won (1/0), margin (from a's view), w (weight)."""
    matches = [m for m in matches if m.get("w", 1.0) > 0]
    teams = sorted({m["a"] for m in matches} | {m["b"] for m in matches})
    n = len(teams)
    games = {t: 0.0 for t in teams}
    if n == 0:
        return TeamRatings([], np.zeros(0), np.zeros(0), DEFAULT_SIGMA, 0, games)
    idx = {t: i for i, t in enumerate(teams)}
    A = np.array([idx[m["a"]] for m in matches])
    B = np.array([idx[m["b"]] for m in matches])
    y = np.array([float(m["a_won"]) for m in matches])
    mg = np.array([float(m.get("margin", 0.0)) for m in matches])
    w = np.array([float(m.get("w", 1.0)) for m in matches])
    for m in matches:
        games[m["a"]] += m.get("w", 1.0)
        games[m["b"]] += m.get("w", 1.0)

    # --- Bradley-Terry, Newton-Raphson with ridge penalty
    lam = 1.0 / bt_prior_var
    theta = np.zeros(n)
    for _ in range(60):
        p = _sigmoid(theta[A] - theta[B])
        r = w * (y - p)
        g = np.zeros(n)
        np.add.at(g, A, r)
        np.add.at(g, B, -r)
        g -= lam * theta
        h = w * p * (1 - p)
        H = np.zeros((n, n))
        np.add.at(H, (A, A), h)
        np.add.at(H, (B, B), h)
        np.add.at(H, (A, B), -h)
        np.add.at(H, (B, A), -h)
        H += lam * np.eye(n)
        step = np.linalg.solve(H, g)
        theta += step
        if np.max(np.abs(step)) < 1e-9:
            break

    # --- Margin ratings (ridge), noise re-estimated once
    X = np.zeros((len(matches), n))
    X[np.arange(len(matches)), A] = 1.0
    X[np.arange(len(matches)), B] = -1.0
    sigma = DEFAULT_SIGMA
    r_m = np.zeros(n)
    for _ in range(2):
        lam_m = sigma ** 2 / margin_prior_var
        XtW = X.T * w
        r_m = np.linalg.solve(XtW @ X + lam_m * np.eye(n), XtW @ mg)
        resid = mg - X @ r_m
        if w.sum() >= 12:
            sigma = max(SIGMA_FLOOR, math.sqrt(float((w * resid ** 2).sum() / w.sum())))
    return TeamRatings(teams, theta, r_m, sigma, len(matches), games)


def simulate_playoffs(P, top4, n, rng, known=None):
    """Vectorised IPL playoff bracket (Qualifier 1, Eliminator, Qualifier 2, Final).

    P      : square matrix of win probabilities, P[i, j] = P(i beats j)
    top4   : int array (n, 4) of team indices in table order (1st..4th)
    known  : optional dict stage -> winner index for playoff games already played
    Returns arrays (finalists_a, finalists_b, champion) of shape (n,).
    """
    known = known or {}
    s1, s2, s3, s4 = top4[:, 0], top4[:, 1], top4[:, 2], top4[:, 3]

    def play(x, y, stage):
        if stage in known:
            wi = known[stage]
            win = np.where(x == wi, x, np.where(y == wi, y, np.where(rng.random(n) < P[x, y], x, y)))
        else:
            win = np.where(rng.random(n) < P[x, y], x, y)
        lose = np.where(win == x, y, x)
        return win, lose

    q1w, q1l = play(s1, s2, "Qualifier 1")
    ew, _ = play(s3, s4, "Eliminator")
    q2w, _ = play(q1l, ew, "Qualifier 2")
    champ, _ = play(q1w, q2w, "Final")
    return q1w, q2w, champ


def simulate_semis(P, top4, n, rng, known_pairs=()):
    """2008-2010 format: semi-finals 1st v 4th and 2nd v 3rd, then the final.
    known_pairs: (team_a, team_b, winner) for games already played; applied wherever that pairing occurs."""
    s1, s2, s3, s4 = top4[:, 0], top4[:, 1], top4[:, 2], top4[:, 3]

    def play(x, y):
        win = np.where(rng.random(n) < P[x, y], x, y)
        for a, b, w in known_pairs:
            win = np.where(((x == a) & (y == b)) | ((x == b) & (y == a)), w, win)
        return win

    f1 = play(s1, s4)
    f2 = play(s2, s3)
    return f1, f2, play(f1, f2)
