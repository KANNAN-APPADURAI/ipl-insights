"""Leaderboards: batting, bowling, all-rounders, wicketkeepers.

"Impact" = runs above an average player of the same season in the same match
situations (see etl/impact.py). Minimum-workload filters scale with the number
of matches in the chosen range so a single season and five seasons both work.
"""
import math

from fastapi import HTTPException

BAT_SORTS = {"impact": "desc", "runs": "desc", "strike_rate": "desc", "average": "desc",
             "sixes": "desc", "impact_per_100": "desc", "fifties": "desc"}
BOWL_SORTS = {"impact": "desc", "wickets": "desc", "economy": "asc", "average": "asc",
              "strike_rate": "asc", "dot_pct": "desc", "impact_per_over": "desc"}
AR_SORTS = {"total_impact": "desc", "bat_impact": "desc", "bowl_impact": "desc", "runs": "desc", "wickets": "desc"}
KEEP_SORTS = {"keeper_index": "desc", "dismissals": "desc", "dismissals_per_match": "desc",
              "stumpings": "desc", "bat_impact": "desc", "runs": "desc"}


def season_equiv(db, d_from, d_to):
    row = db.query("select count(*)::int as n from ipl.matches where match_date between %(f)s and %(t)s",
                   {"f": d_from, "t": d_to})[0]
    return min(max(row["n"] / 70.0, 0.1), 12.0), row["n"]


def _check(sort, allowed):
    if sort not in allowed:
        raise HTTPException(400, f"sort must be one of {sorted(allowed)}")
    return f"{sort} {allowed[sort]} nulls last"


def batting(db, d_from, d_to, sort="impact", min_balls=None, limit=25):
    order = _check(sort, BAT_SORTS)
    se, n = season_equiv(db, d_from, d_to)
    mb = int(min_balls) if min_balls is not None else max(20, round(80 * se))
    rows = db.query(f"""
        select player,
               (array_agg(team order by match_date desc))[1] as team,
               count(distinct match_id)::int as matches, count(*)::int as innings,
               sum(runs)::int as runs, sum(balls)::int as balls,
               sum(case when is_out then 1 else 0 end)::int as outs,
               round(sum(runs)::numeric / nullif(sum(case when is_out then 1 else 0 end), 0), 2)::float as average,
               round(100.0 * sum(runs) / nullif(sum(balls), 0), 2)::float as strike_rate,
               sum(fours)::int as fours, sum(sixes)::int as sixes,
               sum(case when runs >= 50 and runs < 100 then 1 else 0 end)::int as fifties,
               sum(case when runs >= 100 then 1 else 0 end)::int as hundreds,
               (array_agg(runs::text || case when is_out then '' else '*' end order by runs desc, is_out))[1] as high_score,
               round(100.0 * sum(dots) / nullif(sum(balls), 0), 1)::float as dot_pct,
               round(sum(impact)::numeric, 1)::float as impact,
               round((100 * sum(impact) / nullif(sum(balls), 0))::numeric, 2)::float as impact_per_100
        from ipl.batting
        where match_date between %(f)s and %(t)s
        group by player
        having sum(balls) >= %(mb)s
        order by {order}, runs desc
        limit %(lim)s""", {"f": d_from, "t": d_to, "mb": mb, "lim": limit})
    return {"category": "batting", "sort": sort, "min_balls": mb, "matches_in_range": n, "rows": rows}


def bowling(db, d_from, d_to, sort="impact", min_balls=None, limit=25):
    order = _check(sort, BOWL_SORTS)
    se, n = season_equiv(db, d_from, d_to)
    mb = int(min_balls) if min_balls is not None else max(24, round(120 * se))
    rows = db.query(f"""
        select player,
               (array_agg(team order by match_date desc))[1] as team,
               count(distinct match_id)::int as matches, count(*)::int as innings,
               sum(balls)::int as balls,
               (sum(balls) / 6)::int::text || '.' || mod(sum(balls), 6)::int::text as overs,
               sum(runs)::int as runs, sum(wickets)::int as wickets,
               round(6.0 * sum(runs) / nullif(sum(balls), 0), 2)::float as economy,
               round(sum(runs)::numeric / nullif(sum(wickets), 0), 2)::float as average,
               round(sum(balls)::numeric / nullif(sum(wickets), 0), 2)::float as strike_rate,
               round(100.0 * sum(dots) / nullif(sum(balls), 0), 1)::float as dot_pct,
               sum(case when wickets >= 4 then 1 else 0 end)::int as four_fors,
               sum(maidens)::int as maidens,
               (array_agg(wickets::text || '/' || runs::text order by wickets desc, runs asc))[1] as best,
               round(sum(impact)::numeric, 1)::float as impact,
               round((6 * sum(impact) / nullif(sum(balls), 0))::numeric, 2)::float as impact_per_over
        from ipl.bowling
        where match_date between %(f)s and %(t)s
        group by player
        having sum(balls) >= %(mb)s
        order by {order}, wickets desc
        limit %(lim)s""", {"f": d_from, "t": d_to, "mb": mb, "lim": limit})
    return {"category": "bowling", "sort": sort, "min_balls": mb, "matches_in_range": n, "rows": rows}


def allrounders(db, d_from, d_to, sort="total_impact", min_bat_balls=None, min_bowl_balls=None, limit=25):
    order = _check(sort, AR_SORTS)
    se, n = season_equiv(db, d_from, d_to)
    mbat = int(min_bat_balls) if min_bat_balls is not None else max(15, round(50 * se))
    mbowl = int(min_bowl_balls) if min_bowl_balls is not None else max(24, round(90 * se))
    rows = db.query(f"""
        with bat as (
            select player, sum(runs) as runs, sum(balls) as balls, sum(impact) as imp,
                   (array_agg(team order by match_date desc))[1] as team, count(distinct match_id) as m
            from ipl.batting where match_date between %(f)s and %(t)s group by player),
        bowl as (
            select player, sum(wickets) as wkts, sum(balls) as balls, sum(runs) as runs, sum(impact) as imp,
                   count(distinct match_id) as m
            from ipl.bowling where match_date between %(f)s and %(t)s group by player),
        fld as (
            select player, sum(catches) as catches from ipl.fielding
            where match_date between %(f)s and %(t)s group by player)
        select bat.player, bat.team, greatest(bat.m, bowl.m)::int as matches,
               bat.runs::int as runs, bat.balls::int as balls_faced,
               round(100.0 * bat.runs / nullif(bat.balls, 0), 1)::float as strike_rate,
               bowl.wkts::int as wickets, bowl.balls::int as balls_bowled,
               round(6.0 * bowl.runs / nullif(bowl.balls, 0), 2)::float as economy,
               coalesce(fld.catches, 0)::int as catches,
               round(bat.imp::numeric, 1)::float as bat_impact,
               round(bowl.imp::numeric, 1)::float as bowl_impact,
               round((bat.imp + bowl.imp)::numeric, 1)::float as total_impact
        from bat join bowl using (player) left join fld using (player)
        where bat.balls >= %(mbat)s and bowl.balls >= %(mbowl)s
        order by {order}
        limit %(lim)s""", {"f": d_from, "t": d_to, "mbat": mbat, "mbowl": mbowl, "lim": limit})
    return {"category": "allrounder", "sort": sort, "min_bat_balls": mbat, "min_bowl_balls": mbowl,
            "matches_in_range": n, "rows": rows}


def _z(values):
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return [0.0 for _ in values]
    mu = sum(vals) / len(vals)
    sd = math.sqrt(sum((v - mu) ** 2 for v in vals) / (len(vals) - 1)) or 1.0
    return [((v - mu) / sd) if v is not None else 0.0 for v in values]


def keepers(db, d_from, d_to, sort="keeper_index", min_matches=None, limit=25):
    if sort not in KEEP_SORTS:
        raise HTTPException(400, f"sort must be one of {sorted(KEEP_SORTS)}")
    se, n = season_equiv(db, d_from, d_to)
    mk = int(min_matches) if min_matches is not None else max(2, round(5 * se))
    rows = db.query("""
        with k as (
            select player, count(*)::int as matches_kept,
                   sum(catches)::int as catches, sum(stumpings)::int as stumpings, sum(run_outs)::int as run_outs,
                   coalesce(sum(byes_conceded), 0)::int as byes,
                   (array_agg(team order by match_date desc))[1] as team
            from ipl.fielding where is_keeper and match_date between %(f)s and %(t)s group by player),
        b as (
            select b.player, sum(b.runs)::int as runs, sum(b.balls)::int as balls,
                   sum(case when b.is_out then 1 else 0 end)::int as outs, sum(b.impact) as imp
            from ipl.batting b
            join ipl.fielding f on f.match_id = b.match_id and f.player = b.player and f.is_keeper
            where b.match_date between %(f)s and %(t)s group by b.player)
        select k.*, (k.catches + k.stumpings) as dismissals,
               round((k.catches + k.stumpings)::numeric / k.matches_kept, 2)::float as dismissals_per_match,
               round(k.byes::numeric / k.matches_kept, 2)::float as byes_per_match,
               coalesce(b.runs, 0) as runs, coalesce(b.balls, 0) as balls,
               round(100.0 * b.runs / nullif(b.balls, 0), 1)::float as strike_rate,
               round(b.runs::numeric / nullif(b.outs, 0), 1)::float as average,
               round(coalesce(b.imp, 0)::numeric, 1)::float as bat_impact
        from k left join b using (player)
        where k.matches_kept >= %(mk)s""", {"f": d_from, "t": d_to, "mk": mk})
    zk = _z([r["dismissals_per_match"] for r in rows])
    zb = _z([(r["bat_impact"] or 0) / r["matches_kept"] for r in rows])
    for r, a, b in zip(rows, zk, zb):
        r["keeping_z"] = round(a, 2)
        r["batting_z"] = round(b, 2)
        r["keeper_index"] = round(0.5 * a + 0.5 * b, 2)
    rev = KEEP_SORTS[sort] == "desc"
    rows.sort(key=lambda r: (r.get(sort) is None, -(r.get(sort) or 0) if rev else (r.get(sort) or 0)))
    return {"category": "keeper", "sort": sort, "min_matches": mk, "matches_in_range": n, "rows": rows[:limit]}


def leaders(db, category, d_from, d_to, sort=None, minimum=None, limit=25):
    limit = max(1, min(int(limit), 200))
    if category == "batting":
        return batting(db, d_from, d_to, sort or "impact", minimum, limit)
    if category == "bowling":
        return bowling(db, d_from, d_to, sort or "impact", minimum, limit)
    if category == "allrounder":
        return allrounders(db, d_from, d_to, sort or "total_impact", None, None, limit)
    if category == "keeper":
        return keepers(db, d_from, d_to, sort or "keeper_index", minimum, limit)
    raise HTTPException(400, "category must be batting, bowling, allrounder or keeper")
