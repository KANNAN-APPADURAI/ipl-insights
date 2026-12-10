"""Points table with net run rate (NRR), shared by the ETL and the API."""


def _get(row, key):
    v = row.get(key) if isinstance(row, dict) else getattr(row, key, None)
    try:
        if v != v:  # NaN
            return None
    except Exception:
        pass
    return v


def league_games_per_team(n_teams, counts):
    """League games each side plays. IPL formats so far: a double round robin for up to
    9 teams, 14 games each with 10 teams. Capped by the most any side has played, so a
    change of format never invents games."""
    if not counts:
        return 0
    fmt = 2 * (n_teams - 1) if n_teams <= 9 else 14
    return min(fmt, max(counts))


def points_table(rows, games_per_team=None):
    """rows: league matches (dicts) with team1, team2, winner, result, batting_first,
    batting_second, inn1_runs/balls/wkts, inn2_runs/balls/wkts, alloc1, alloc2.
    games_per_team: for a finished league. Games abandoned without a ball bowled are not in
    the ball-by-ball data; each side's shortfall is counted as no-results (1 point each)."""
    tab = {}

    def get(t):
        return tab.setdefault(t, {"team": t, "played": 0, "won": 0, "lost": 0, "no_result": 0,
                                  "points": 0, "_rf": 0, "_bf": 0, "_ra": 0, "_bb": 0})

    for m in rows:
        a, b = _get(m, "team1"), _get(m, "team2")
        ta, tb = get(a), get(b)
        ta["played"] += 1
        tb["played"] += 1
        winner = _get(m, "winner")
        if _get(m, "result") == "no result" or not winner:
            for t in (ta, tb):
                t["no_result"] += 1
                t["points"] += 1
            continue
        w = get(winner)
        loser = tb if winner == a else ta
        w["won"] += 1
        w["points"] += 2
        loser["lost"] += 1
        bf, bs = _get(m, "batting_first"), _get(m, "batting_second")
        r1, n1, w1 = _get(m, "inn1_runs"), _get(m, "inn1_balls"), _get(m, "inn1_wkts")
        r2, n2, w2 = _get(m, "inn2_runs"), _get(m, "inn2_balls"), _get(m, "inn2_wkts")
        if bf and bs and n1 and n2:
            b1 = (_get(m, "alloc1") or n1) if (w1 or 0) >= 10 else n1
            b2 = (_get(m, "alloc2") or n2) if (w2 or 0) >= 10 else n2
            get(bf)["_rf"] += r1; get(bf)["_bf"] += b1; get(bf)["_ra"] += r2; get(bf)["_bb"] += b2
            get(bs)["_rf"] += r2; get(bs)["_bf"] += b2; get(bs)["_ra"] += r1; get(bs)["_bb"] += b1
    if games_per_team:
        for t in tab.values():
            short = games_per_team - t["played"]
            if short > 0:
                t["played"] += short
                t["no_result"] += short
                t["points"] += short
    out = []
    for t in tab.values():
        nrr = 0.0
        if t["_bf"] and t["_bb"]:
            nrr = 6.0 * t["_rf"] / t["_bf"] - 6.0 * t["_ra"] / t["_bb"]
        out.append({k: v for k, v in t.items() if not k.startswith("_")} | {"nrr": round(nrr, 3)})
    out.sort(key=lambda r: (-r["points"], -r["nrr"], r["team"]))
    for i, r in enumerate(out, start=1):
        r["position"] = i
    return out
