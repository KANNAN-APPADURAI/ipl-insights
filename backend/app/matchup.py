"""Head-to-head win probability for any two teams over a date range.

1. Team ratings (results + margins, see ratings.py) fitted on every match in the
   range, recent matches weighted more (half-life, default one year).
2. The rating-based probability is then nudged by the direct head-to-head
   record in the range: Beta prior worth 12 matches centred on the rating
   probability, updated with the head-to-head wins.
"""
from fastapi import HTTPException

from app.ratings import fit_ratings, nrr_margin
from app.standings import points_table
from app.teams import team_color, team_short

H2H_PRIOR_STRENGTH = 12.0


def _rating_rows(rows, end, half_life):
    out = []
    for r in rows:
        if r["result"] == "no result" or not r["winner"] or not r["batting_first"]:
            continue
        a, b = r["batting_first"], r["batting_second"]
        margin = 0.0
        if r["result"] != "tie" and r["inn1_balls"] and r["inn2_balls"]:
            margin = nrr_margin(r["inn1_runs"], r["inn1_balls"], r["inn1_wkts"], r["alloc1"],
                                r["inn2_runs"], r["inn2_balls"], r["inn2_wkts"], r["alloc2"])
        age = max((end - r["match_date"]).days, 0)
        out.append({"a": a, "b": b, "a_won": int(r["winner"] == a), "margin": margin,
                    "w": 0.5 ** (age / half_life) if half_life else 1.0})
    return out


def _result_text(r, team):
    if r["result"] == "no result" or not r["winner"]:
        return "N"
    return "W" if r["winner"] == team else "L"


def matchup(db, team_a, team_b, d_from, d_to, half_life=365):
    if team_a == team_b:
        raise HTTPException(400, "Pick two different teams")
    rows = db.query("""
        select match_id, match_date, season, stage, venue, team1, team2, batting_first, batting_second,
               winner, loser, result, win_by_runs, win_by_wickets, method, super_over,
               inn1_runs, inn1_wkts, inn1_balls, inn2_runs, inn2_wkts, inn2_balls, alloc1, alloc2,
               pitch_class
        from ipl.matches where match_date between %(f)s and %(t)s order by match_date, match_id""",
                    {"f": d_from, "t": d_to})
    if not rows:
        raise HTTPException(404, "No matches in that date range")
    end = rows[-1]["match_date"]
    R = fit_ratings(_rating_rows(rows, end, half_life))
    p_bt, p_margin = R.components(team_a, team_b)
    p_model = 0.5 * p_bt + 0.5 * p_margin

    h2h = [r for r in rows if {r["team1"], r["team2"]} == {team_a, team_b}]
    wa = sum(1 for r in h2h if r["winner"] == team_a)
    wb = sum(1 for r in h2h if r["winner"] == team_b)
    p_final = (H2H_PRIOR_STRENGTH * p_model + wa) / (H2H_PRIOR_STRENGTH + wa + wb)

    played = {t: [r for r in rows if t in (r["team1"], r["team2"])] for t in (team_a, team_b)}
    table = {t["team"]: t for t in points_table(rows)}

    def team_block(t):
        games = played[t]
        last5 = games[-5:]
        rec = table.get(t, {})
        return {
            "team": t, "short": team_short(t), "color": team_color(t),
            "matches": len(games), "won": rec.get("won", 0), "lost": rec.get("lost", 0),
            "no_result": rec.get("no_result", 0), "nrr": rec.get("nrr"),
            "form": [{"result": _result_text(r, t), "opponent": team_short(r["team2"] if r["team1"] == t else r["team1"]),
                      "date": r["match_date"]} for r in last5],
            "strength": round(R.strength(t), 4) if t in R.teams else None,
        }

    ratings_table = sorted(
        ({"team": t, "short": team_short(t), "color": team_color(t), "strength": round(R.strength(t), 4),
          "results_rating": round(float(R.theta[i]), 3), "margin_rating": round(float(R.margin[i]), 3)}
         for i, t in enumerate(R.teams)), key=lambda x: -x["strength"])

    notes = []
    for t in (team_a, team_b):
        if not played[t]:
            notes.append(f"{t} played no matches in this range, so it is treated as an average side.")
    return {
        "team_a": team_block(team_a), "team_b": team_block(team_b),
        "from": d_from, "to": d_to, "half_life_days": half_life,
        "matches_used": R.n_matches,
        "probability": {"team_a": round(p_final, 4), "team_b": round(1 - p_final, 4)},
        "favourite": team_a if p_final >= 0.5 else team_b,
        "components": {
            "results_model": round(p_bt, 4), "margin_model": round(p_margin, 4),
            "rating_blend": round(p_model, 4), "h2h_prior_strength": H2H_PRIOR_STRENGTH,
        },
        "head_to_head": {
            "played": len(h2h), "team_a_wins": wa, "team_b_wins": wb,
            "no_result": len(h2h) - wa - wb,
            "matches": [{"match_id": r["match_id"], "date": r["match_date"], "season": r["season"],
                         "stage": r["stage"], "venue": r["venue"], "winner": r["winner"],
                         "score": _score(r), "pitch_class": r["pitch_class"]} for r in reversed(h2h)],
        },
        "ratings": ratings_table,
        "notes": notes,
    }


def _score(r):
    if not r["inn1_runs"] and r["inn1_runs"] != 0:
        return ""
    s = f"{team_short(r['batting_first'])} {r['inn1_runs']}/{r['inn1_wkts']}"
    if r["inn2_runs"] is not None:
        s += f" · {team_short(r['batting_second'])} {r['inn2_runs']}/{r['inn2_wkts']}"
    return s
