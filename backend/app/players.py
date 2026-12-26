"""Player roles, S and A-E tiers, and two-player comparison.

Role comes from workload per match in the chosen range. The tier ranks a player
only against others in the same role, on impact (runs above average) per match,
shrunk towards zero so a few big games cannot put someone in tier S.
"""
from fastapi import HTTPException

from app.leaders import season_equiv

BOWL_BALLS = 9.0      # bowls at least 1.5 overs a match
BAT_BALLS = 8.0       # faces at least 8 balls a match
SHRINK = 10           # "average" matches mixed into every rating
# tier -> share of the role's ranked players at or above its lower edge
TIERS = [("S", 0.05), ("A", 0.15), ("B", 0.35), ("C", 0.60), ("D", 0.85), ("E", 1.0)]
ROLES = ("batsman", "bowler", "allrounder")


def role_of(matches, balls_faced, balls_bowled):
    faced, bowled = balls_faced / matches, balls_bowled / matches
    if bowled >= BOWL_BALLS:
        return "allrounder" if faced >= BAT_BALLS else "bowler"
    return "batsman" if balls_faced >= balls_bowled else "bowler"


def min_matches(season_equivalents):
    return min(20, max(3, round(6 * season_equivalents)))


def assign_tiers(players, minimum):
    """Add role, rating, tier and rank in place. Players under `minimum` matches are unranked."""
    for p in players:
        p["role"] = role_of(p["matches"], p["balls_faced"], p["balls_bowled"])
        impact = {"batsman": p["bat_impact"], "bowler": p["bowl_impact"],
                  "allrounder": p["bat_impact"] + p["bowl_impact"]}[p["role"]]
        p["rating"] = round(impact / (p["matches"] + SHRINK), 2)
        p["tier"] = p["rank"] = p["of"] = None
    for role in ROLES:
        group = sorted((p for p in players if p["role"] == role and p["matches"] >= minimum),
                       key=lambda p: (-p["rating"], p["player"]))
        for i, p in enumerate(group):
            share = i / len(group)          # 0 for the best player, so there is always an S
            p["tier"] = next(t for t, edge in TIERS if share < edge)
            p["rank"], p["of"] = i + 1, len(group)
    return players


def rated_players(db, d_from, d_to):
    rows = db.query("""
        with m as (
            select player, count(distinct match_id)::int as matches,
                   (array_agg(team order by match_date desc))[1] as team
            from ipl.match_players where match_date between %(f)s and %(t)s group by player),
        bat as (
            select player, sum(runs)::int as runs, sum(balls)::int as balls, sum(impact) as imp,
                   sum(case when is_out then 1 else 0 end)::int as outs,
                   sum(fours)::int as fours, sum(sixes)::int as sixes
            from ipl.batting where match_date between %(f)s and %(t)s group by player),
        bowl as (
            select player, sum(wickets)::int as wickets, sum(balls)::int as balls, sum(runs)::int as runs,
                   sum(dots)::int as dots, sum(impact) as imp
            from ipl.bowling where match_date between %(f)s and %(t)s group by player)
        select m.player, m.team, m.matches,
               coalesce(bat.runs, 0) as runs, coalesce(bat.balls, 0) as balls_faced,
               coalesce(bat.fours, 0) as fours, coalesce(bat.sixes, 0) as sixes,
               round(bat.runs::numeric / nullif(bat.outs, 0), 2)::float as batting_average,
               round(100.0 * bat.runs / nullif(bat.balls, 0), 2)::float as strike_rate,
               coalesce(bowl.wickets, 0) as wickets, coalesce(bowl.balls, 0) as balls_bowled,
               round(6.0 * bowl.runs / nullif(bowl.balls, 0), 2)::float as economy,
               round(bowl.runs::numeric / nullif(bowl.wickets, 0), 2)::float as bowling_average,
               round(100.0 * bowl.dots / nullif(bowl.balls, 0), 1)::float as dot_pct,
               round(coalesce(bat.imp, 0)::numeric, 1)::float as bat_impact,
               round(coalesce(bowl.imp, 0)::numeric, 1)::float as bowl_impact
        from m left join bat using (player) left join bowl using (player)""", {"f": d_from, "t": d_to})
    minimum = min_matches(season_equiv(db, d_from, d_to)[0])
    return assign_tiers(rows, minimum), minimum


def tiers(db, d_from, d_to):
    rows, minimum = rated_players(db, d_from, d_to)
    ranked = sorted((r for r in rows if r["tier"]), key=lambda r: (r["role"], r["rank"]))
    keep = ("player", "team", "matches", "role", "rating", "tier", "rank", "of")
    return {"min_matches": minimum, "rows": [{k: r[k] for k in keep} for r in ranked]}


def duel(db, batter, bowler, d_from, d_to):
    """What happened when `bowler` bowled to `batter` (super overs excluded)."""
    return db.query("""
        select count(*) filter (where wides = 0)::int as balls,
               coalesce(sum(runs_batter), 0)::int as runs,
               count(*) filter (where bowler_wicket and player_out = batter)::int as dismissals,
               count(*) filter (where is_four)::int as fours,
               count(*) filter (where is_six)::int as sixes,
               count(*) filter (where is_legal and runs_total = 0)::int as dots
        from ipl.deliveries
        where batter = %(bat)s and bowler = %(bowl)s and innings_no <= 2
              and match_date between %(f)s and %(t)s""",
                    {"bat": batter, "bowl": bowler, "f": d_from, "t": d_to})[0]


def compare(db, a, b, d_from, d_to):
    if a == b:
        raise HTTPException(400, "Pick two different players")
    rows, minimum = rated_players(db, d_from, d_to)
    by_name = {r["player"]: r for r in rows}
    for name in (a, b):
        if name not in by_name:
            raise HTTPException(404, f"{name} did not play in this range")
    seasons = db.query("""
        select player, season::int as season, round(sum(impact)::numeric, 1)::float as impact
        from (select player, season, impact from ipl.batting
               where player = any(%(p)s) and match_date between %(f)s and %(t)s
              union all
              select player, season, impact from ipl.bowling
               where player = any(%(p)s) and match_date between %(f)s and %(t)s) x
        group by player, season order by season""", {"p": [a, b], "f": d_from, "t": d_to})
    return {"min_matches": minimum, "a": by_name[a], "b": by_name[b], "seasons": seasons,
            "a_batting": duel(db, a, b, d_from, d_to), "b_batting": duel(db, b, a, d_from, d_to)}
