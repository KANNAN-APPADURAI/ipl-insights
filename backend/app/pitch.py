"""Pitch report: was each match played on a batting or a bowling pitch?

For every completed match: combined run rate and wickets per 20 overs, each
compared with that season's average (z-scores, so 2018 and 2025 are judged
against their own era).  pitch index = (z_runrate - z_wickets) / 2
  >= +0.5  Batting pitch      <= -0.5  Bowling pitch      otherwise Balanced
"""
from collections import defaultdict

from app.teams import team_short

VENUE_THRESHOLD = 0.3   # venue averages shrink towards 0, so a softer cut-off


def pitch_report(db, d_from, d_to, venue=None, team_a=None, team_b=None, only_h2h=False):
    where = ["m.match_date between %(f)s and %(t)s", "m.pitch_class is not null"]
    params = {"f": d_from, "t": d_to}
    if venue:
        where.append("m.venue = %(v)s")
        params["v"] = venue
    teams = [t for t in (team_a, team_b) if t]
    if teams and only_h2h and len(teams) == 2:
        where.append("m.team1 in (%(a)s, %(b)s) and m.team2 in (%(a)s, %(b)s)")
        params.update({"a": teams[0], "b": teams[1]})
    elif teams:
        where.append("(m.team1 = any(%(ts)s) or m.team2 = any(%(ts)s))")
        params["ts"] = teams
    rows = db.query(f"""
        select m.match_id, m.match_date, m.season, m.stage, m.venue, m.team1, m.team2, m.winner, m.result,
               m.batting_first, m.batting_second, m.inn1_runs, m.inn1_wkts, m.inn1_balls,
               m.inn2_runs, m.inn2_wkts, m.inn2_balls, m.run_rate, m.wkts_per_20, m.pitch_index, m.pitch_class,
               b.avg_first_innings as season_par, b.rr_mean as season_rr, b.wk_mean as season_wk,
               i1.pp_runs as pp1, i1.death_runs as death1, i2.pp_runs as pp2, i2.death_runs as death2
        from ipl.matches m
        left join ipl.season_baselines b on b.season = m.season
        left join ipl.innings i1 on i1.match_id = m.match_id and i1.innings_no = 1
        left join ipl.innings i2 on i2.match_id = m.match_id and i2.innings_no = 2
        where {' and '.join(where)}
        order by m.match_date desc, m.match_id desc""", params)

    counts = {"Batting": 0, "Balanced": 0, "Bowling": 0}
    for r in rows:
        counts[r["pitch_class"]] += 1
        r["teams"] = f"{team_short(r['team1'])} v {team_short(r['team2'])}"
        r["first_innings"] = f"{r['inn1_runs']}/{r['inn1_wkts']}" if r["inn1_runs"] is not None else None
        r["second_innings"] = f"{r['inn2_runs']}/{r['inn2_wkts']}" if r["inn2_runs"] is not None else None
        r["vs_par"] = round(r["inn1_runs"] - r["season_par"], 1) if r["inn1_runs"] is not None and r["season_par"] else None

    by_venue = defaultdict(list)
    for r in rows:
        by_venue[r["venue"]].append(r)
    venues = []
    for v, rs in by_venue.items():
        idx = sum(r["pitch_index"] for r in rs) / len(rs)
        decided = [r for r in rs if r["winner"] and r["result"] == "normal"]
        bat_first_wins = sum(1 for r in decided if r["winner"] == r["batting_first"])
        venues.append({
            "venue": v, "matches": len(rs), "avg_index": round(idx, 2),
            "verdict": "Batting" if idx >= VENUE_THRESHOLD else "Bowling" if idx <= -VENUE_THRESHOLD else "Balanced",
            "batting": sum(1 for r in rs if r["pitch_class"] == "Batting"),
            "balanced": sum(1 for r in rs if r["pitch_class"] == "Balanced"),
            "bowling": sum(1 for r in rs if r["pitch_class"] == "Bowling"),
            "avg_first_innings": round(sum(r["inn1_runs"] for r in rs) / len(rs), 1),
            "avg_run_rate": round(sum(r["run_rate"] for r in rs) / len(rs), 2),
            "bat_first_win_pct": round(100.0 * bat_first_wins / len(decided), 1) if decided else None,
        })
    venues.sort(key=lambda x: (-x["matches"], -x["avg_index"]))
    n = len(rows)
    avg_idx = round(sum(r["pitch_index"] for r in rows) / n, 2) if n else None
    verdict = None
    if n:
        top = max(counts, key=counts.get)
        verdict = {"Batting": "Mostly batting-friendly", "Bowling": "Mostly bowler-friendly",
                   "Balanced": "Mostly balanced"}[top]
        if avg_idx is not None and abs(avg_idx) < 0.15 and top != "Balanced":
            verdict = "Evenly split"
    return {"from": d_from, "to": d_to, "venue": venue, "matches": n, "counts": counts,
            "avg_index": avg_idx, "verdict": verdict, "venues": venues, "rows": rows}
