"""Season overview: champion vs the model's pick, title-odds race, standings, awards."""
import datetime as dt
from collections import Counter

from fastapi import HTTPException

from app import leaders
from app.standings import league_games_per_team, points_table
from app.teams import team_color, team_short



def _snapshot(odds, as_of):
    rows = [o for o in odds if o["as_of"] == as_of]
    rows.sort(key=lambda o: -o["p_title"])
    return [{"team": o["team"], "short": team_short(o["team"]), "p_title": o["p_title"],
             "p_final": o["p_final"], "p_top4": o["p_top4"]} for o in rows]


def _games_per_team(league):
    counts = Counter([m["team1"] for m in league] + [m["team2"] for m in league])
    return league_games_per_team(len(counts), list(counts.values()))


def season_summary(db, season):
    matches = db.query("select * from ipl.matches where season = %(s)s order by match_date, match_id", {"s": season})
    if not matches:
        raise HTTPException(404, f"No matches for season {season}")
    league = [m for m in matches if m["stage"] == "League"]
    playoffs = [m for m in matches if m["stage"] != "League"]
    final = next((m for m in matches if m["stage"] == "Final"), None)
    odds = db.query("select as_of, team, p_top4, p_final, p_title from ipl.title_odds "
                    "where season = %(s)s order by as_of, team", {"s": season})
    as_ofs = sorted({o["as_of"] for o in odds})
    first_po = min((m["match_date"] for m in playoffs), default=None)
    pre_playoff = max((a for a in as_ofs if first_po is None or a < first_po), default=None)
    pre_season = as_ofs[0] if as_ofs else None

    teams = sorted({o["team"] for o in odds})
    timeline = {
        "dates": [a.isoformat() for a in as_ofs],
        "series": [{"team": t, "short": team_short(t), "color": team_color(t),
                    "p_title": [next((o["p_title"] for o in odds if o["as_of"] == a and o["team"] == t), None)
                                for a in as_ofs]} for t in teams],
    }
    pre_playoff_odds = _snapshot(odds, pre_playoff) if pre_playoff else []
    pre_season_odds = _snapshot(odds, pre_season) if pre_season else []
    champion = final["winner"] if final else None
    in_progress = not champion
    # A season still running is shown with the model's latest view, not the eve of the playoffs.
    pick_as_of = as_ofs[-1] if in_progress and as_ofs else pre_playoff
    pick_odds = _snapshot(odds, pick_as_of) if pick_as_of else []
    predicted = pick_odds[0] if pick_odds else None

    graded = [m for m in matches if m["pred_correct"] is not None]
    accuracy = {
        "matches": len(graded),
        "correct": sum(1 for m in graded if m["pred_correct"]),
        "pct": round(100.0 * sum(1 for m in graded if m["pred_correct"]) / len(graded), 1) if graded else None,
    }
    start, end = matches[0]["match_date"], matches[-1]["match_date"]
    awards = {
        "batting": leaders.batting(db, start, end, limit=3)["rows"],
        "bowling": leaders.bowling(db, start, end, limit=3)["rows"],
        "allrounder": leaders.allrounders(db, start, end, limit=3)["rows"],
        "keeper": leaders.keepers(db, start, end, limit=3)["rows"],
    }
    caps = {
        "orange": db.query("select player, (array_agg(team order by match_date desc))[1] as team, sum(runs)::int as runs "
                           "from ipl.batting where season = %(s)s group by player order by runs desc limit 1", {"s": season}),
        "purple": db.query("select player, (array_agg(team order by match_date desc))[1] as team, sum(wickets)::int as wickets, "
                           "sum(runs)::int as runs from ipl.bowling where season = %(s)s group by player "
                           "order by wickets desc, runs asc limit 1", {"s": season}),
    }
    playoff_rows = [{"stage": m["stage"], "date": m["match_date"], "team1": m["team1"], "team2": m["team2"],
                     "winner": m["winner"], "venue": m["venue"], "margin": _margin(m)} for m in playoffs]
    return {
        "season": season,
        "start": start, "end": end, "matches": len(matches),
        "champion": champion, "runner_up": final["loser"] if final else None,
        "in_progress": in_progress,
        "final": playoff_rows[-1] if playoff_rows and playoff_rows[-1]["stage"] == "Final" else None,
        "predicted": predicted,
        "predicted_as_of": pick_as_of,
        "model_called_it": bool(predicted and champion and predicted["team"] == champion),
        "champion_odds_pre_playoffs": next((o for o in pre_playoff_odds if o["team"] == champion), None),
        "pre_playoff_odds": pre_playoff_odds,
        "pre_season_odds": pre_season_odds,
        "timeline": timeline,
        "standings": points_table(league, games_per_team=_games_per_team(league) if playoffs else None),
        "playoffs": playoff_rows,
        "accuracy": accuracy,
        "awards": awards,
        "caps": {"orange": caps["orange"][0] if caps["orange"] else None,
                 "purple": caps["purple"][0] if caps["purple"] else None},
    }


def _margin(m):
    if m["result"] == "no result":
        return "No result"
    if m["result"] == "tie":
        return "Tie (won super over)" if m["winner"] else "Tie"
    if m["win_by_runs"]:
        return f"won by {m['win_by_runs']} runs" + (" (DLS)" if m["method"] else "")
    if m["win_by_wickets"]:
        return f"won by {m['win_by_wickets']} wickets" + (" (DLS)" if m["method"] else "")
    return ""


def season_bounds(db, season):
    row = db.query("select min(match_date) as f, max(match_date) as t from ipl.matches where season = %(s)s",
                   {"s": season})[0]
    if not row["f"]:
        raise HTTPException(404, f"No matches for season {season}")
    return row["f"], row["t"]


def parse_range(db, season=None, d_from=None, d_to=None):
    if season:
        return season_bounds(db, int(season))
    try:
        f = dt.date.fromisoformat(d_from) if d_from else dt.date(2008, 1, 1)
        t = dt.date.fromisoformat(d_to) if d_to else dt.date(2100, 1, 1)
    except ValueError:
        raise HTTPException(400, "from/to must be YYYY-MM-DD")
    if f > t:
        f, t = t, f
    return f, t
