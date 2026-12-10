"""Point-and-click query builder.

The client sends a JSON spec (dataset, group-by fields, metrics, filters, sort);
every identifier is looked up in the whitelists below and every value is a
bound parameter, so no client text ever becomes SQL. Queries run in a
read-only transaction with an 8 s time limit.
"""
import datetime as dt
import json

from fastapi import HTTPException

LEGAL = "sum(case when is_legal then 1 else 0 end)"
FACED = "sum(case when wides = 0 then 1 else 0 end)"

DATASETS = {
    "batting": {
        "label": "Batting (per innings)", "table": "ipl.batting",
        "dims": {"player": ("Player", "player"), "team": ("Team", "team"), "opponent": ("Opponent", "opponent"),
                 "season": ("Season", "season"), "venue": ("Venue", "venue"), "stage": ("Stage", "stage"),
                 "position": ("Batting position", "position"), "innings_no": ("Innings", "innings_no"),
                 "dismissal": ("How out", "dismissal")},
        "metrics": {
            "innings": ("Innings", "count(*)"),
            "matches": ("Matches", "count(distinct match_id)"),
            "runs": ("Runs", "sum(runs)"),
            "balls": ("Balls", "sum(balls)"),
            "outs": ("Dismissals", "sum(case when is_out then 1 else 0 end)"),
            "average": ("Average", "round(sum(runs)::numeric / nullif(sum(case when is_out then 1 else 0 end), 0), 2)"),
            "strike_rate": ("Strike rate", "round(100.0 * sum(runs) / nullif(sum(balls), 0), 2)"),
            "fours": ("4s", "sum(fours)"), "sixes": ("6s", "sum(sixes)"),
            "boundary_pct": ("Boundary %", "round(100.0 * (sum(fours) + sum(sixes)) / nullif(sum(balls), 0), 1)"),
            "dot_pct": ("Dot %", "round(100.0 * sum(dots) / nullif(sum(balls), 0), 1)"),
            "fifties": ("50s", "sum(case when runs >= 50 and runs < 100 then 1 else 0 end)"),
            "hundreds": ("100s", "sum(case when runs >= 100 then 1 else 0 end)"),
            "high_score": ("High score", "max(runs)"),
            "impact": ("Impact (runs above avg)", "round(sum(impact)::numeric, 1)"),
            "impact_per_100": ("Impact per 100 balls", "round((100 * sum(impact) / nullif(sum(balls), 0))::numeric, 2)"),
        },
        "columns": ["match_date", "season", "player", "team", "opponent", "venue", "stage", "innings_no", "position",
                    "runs", "balls", "fours", "sixes", "dots", "is_out", "dismissal", "dismissed_by", "impact"],
        "filters": {"team": "team", "opponent": "opponent", "venue": "venue", "stage": "stage",
                    "innings_no": "innings_no", "player": "player"},
        "default": {"group_by": ["player"], "metrics": ["innings", "runs", "strike_rate", "average"], "sort": "runs"},
    },
    "bowling": {
        "label": "Bowling (per innings)", "table": "ipl.bowling",
        "dims": {"player": ("Player", "player"), "team": ("Team", "team"), "opponent": ("Opponent", "opponent"),
                 "season": ("Season", "season"), "venue": ("Venue", "venue"), "stage": ("Stage", "stage"),
                 "innings_no": ("Innings", "innings_no")},
        "metrics": {
            "innings": ("Innings", "count(*)"),
            "matches": ("Matches", "count(distinct match_id)"),
            "balls": ("Balls", "sum(balls)"),
            "overs": ("Overs", "(sum(balls) / 6)::int::text || '.' || mod(sum(balls), 6)::int::text"),
            "runs": ("Runs conceded", "sum(runs)"),
            "wickets": ("Wickets", "sum(wickets)"),
            "economy": ("Economy", "round(6.0 * sum(runs) / nullif(sum(balls), 0), 2)"),
            "average": ("Average", "round(sum(runs)::numeric / nullif(sum(wickets), 0), 2)"),
            "strike_rate": ("Strike rate", "round(sum(balls)::numeric / nullif(sum(wickets), 0), 2)"),
            "dot_pct": ("Dot %", "round(100.0 * sum(dots) / nullif(sum(balls), 0), 1)"),
            "fours": ("4s conceded", "sum(fours)"), "sixes": ("6s conceded", "sum(sixes)"),
            "wides": ("Wides", "sum(wides)"), "noballs": ("No-balls", "sum(noballs)"),
            "maidens": ("Maidens", "sum(maidens)"),
            "four_fors": ("4+ wicket hauls", "sum(case when wickets >= 4 then 1 else 0 end)"),
            "best": ("Best", "(array_agg(wickets::text || '/' || runs::text order by wickets desc, runs asc))[1]"),
            "impact": ("Impact (runs saved)", "round(sum(impact)::numeric, 1)"),
            "impact_per_over": ("Impact per over", "round((6 * sum(impact) / nullif(sum(balls), 0))::numeric, 2)"),
        },
        "columns": ["match_date", "season", "player", "team", "opponent", "venue", "stage", "innings_no",
                    "balls", "runs", "wickets", "dots", "fours", "sixes", "wides", "noballs", "maidens", "impact"],
        "filters": {"team": "team", "opponent": "opponent", "venue": "venue", "stage": "stage",
                    "innings_no": "innings_no", "player": "player"},
        "default": {"group_by": ["player"], "metrics": ["innings", "wickets", "economy", "average"], "sort": "wickets"},
    },
    "fielding": {
        "label": "Fielding & keeping", "table": "ipl.fielding",
        "dims": {"player": ("Player", "player"), "team": ("Team", "team"), "season": ("Season", "season"),
                 "venue": ("Venue", "venue"), "is_keeper": ("Kept wicket", "is_keeper")},
        "metrics": {
            "matches": ("Matches", "count(*)"),
            "catches": ("Catches", "sum(catches)"),
            "stumpings": ("Stumpings", "sum(stumpings)"),
            "run_outs": ("Run-outs", "sum(run_outs)"),
            "dismissals": ("Dismissals", "sum(catches + stumpings + run_outs)"),
            "matches_kept": ("Matches kept", "sum(case when is_keeper then 1 else 0 end)"),
            "byes": ("Byes conceded (as keeper)", "sum(byes_conceded)"),
        },
        "columns": ["match_date", "season", "player", "team", "opponent", "venue", "is_keeper",
                    "catches", "stumpings", "run_outs", "byes_conceded"],
        "filters": {"team": "team", "opponent": "opponent", "venue": "venue", "player": "player"},
        "default": {"group_by": ["player"], "metrics": ["matches", "catches", "dismissals"], "sort": "catches"},
    },
    "matches": {
        "label": "Matches", "table": "ipl.matches",
        "dims": {"season": ("Season", "season"), "venue": ("Venue", "venue"), "city": ("City", "city"),
                 "stage": ("Stage", "stage"), "winner": ("Winner", "winner"), "toss_winner": ("Toss winner", "toss_winner"),
                 "toss_decision": ("Toss decision", "toss_decision"), "batting_first": ("Batted first", "batting_first"),
                 "pitch_class": ("Pitch type", "pitch_class"), "result": ("Result type", "result"),
                 "month": ("Month", "to_char(match_date, 'YYYY-MM')")},
        "metrics": {
            "matches": ("Matches", "count(*)"),
            "avg_first_innings": ("Avg 1st-innings score", "round(avg(inn1_runs), 1)"),
            "avg_second_innings": ("Avg 2nd-innings score", "round(avg(inn2_runs), 1)"),
            "highest_first_innings": ("Highest 1st innings", "max(inn1_runs)"),
            "bat_first_win_pct": ("Bat-first win %", "round(100.0 * avg(case when result = 'normal' and winner = batting_first then 1 when result = 'normal' and winner is not null then 0 end), 1)"),
            "toss_winner_win_pct": ("Toss-winner win %", "round(100.0 * avg(case when winner is null then null when winner = toss_winner then 1 else 0 end), 1)"),
            "chose_field_pct": ("Chose to field %", "round(100.0 * avg(case when toss_decision = 'field' then 1 else 0 end), 1)"),
            "avg_run_rate": ("Avg run rate", "round(avg(run_rate)::numeric, 2)"),
            "avg_wickets_per_20": ("Avg wickets per 20 overs", "round(avg(wkts_per_20)::numeric, 2)"),
            "avg_pitch_index": ("Avg pitch index", "round(avg(pitch_index)::numeric, 2)"),
            "batting_pitches": ("Batting pitches", "sum(case when pitch_class = 'Batting' then 1 else 0 end)"),
            "balanced_pitches": ("Balanced pitches", "sum(case when pitch_class = 'Balanced' then 1 else 0 end)"),
            "bowling_pitches": ("Bowling pitches", "sum(case when pitch_class = 'Bowling' then 1 else 0 end)"),
            "model_accuracy_pct": ("Model accuracy %", "round(100.0 * avg(case when pred_correct then 1 when pred_correct is not null then 0 end), 1)"),
            "super_overs": ("Super overs", "sum(case when super_over then 1 else 0 end)"),
        },
        "columns": ["match_date", "season", "stage", "venue", "team1", "team2", "toss_winner", "toss_decision",
                    "batting_first", "inn1_runs", "inn1_wkts", "inn2_runs", "inn2_wkts", "winner", "result",
                    "win_by_runs", "win_by_wickets", "method", "player_of_match", "pitch_class", "pitch_index",
                    "pred_winner", "pred_team1_prob", "pred_correct"],
        "filters": {"team": ("team1", "team2"), "venue": "venue", "stage": "stage", "pitch_class": "pitch_class"},
        "default": {"group_by": ["season"], "metrics": ["matches", "avg_first_innings", "bat_first_win_pct"], "sort": "season", "dir": "asc"},
    },
    "team_innings": {
        "label": "Team innings", "table": "ipl.innings", "base_where": "not is_super_over",
        "dims": {"team": ("Team", "batting_team"), "opponent": ("Opponent", "bowling_team"),
                 "season": ("Season", "season"), "venue": ("Venue", "venue"), "innings_no": ("Innings", "innings_no")},
        "metrics": {
            "innings": ("Innings", "count(*)"),
            "avg_score": ("Avg score", "round(avg(runs), 1)"),
            "highest": ("Highest", "max(runs)"),
            "lowest": ("Lowest", "min(runs)"),
            "avg_wickets": ("Avg wickets lost", "round(avg(wickets), 2)"),
            "run_rate": ("Run rate", "round(6.0 * sum(runs) / nullif(sum(legal_balls), 0), 2)"),
            "avg_powerplay": ("Avg powerplay runs", "round(avg(pp_runs), 1)"),
            "avg_middle": ("Avg middle-overs runs", "round(avg(middle_runs), 1)"),
            "avg_death": ("Avg death-overs runs", "round(avg(death_runs), 1)"),
            "sixes": ("6s", "sum(sixes)"), "fours": ("4s", "sum(fours)"),
            "scores_200_plus": ("200+ totals", "sum(case when runs >= 200 then 1 else 0 end)"),
        },
        "columns": ["match_date", "season", "venue", "innings_no", "batting_team", "bowling_team", "runs", "wickets",
                    "legal_balls", "pp_runs", "middle_runs", "death_runs", "fours", "sixes", "extras", "target_runs"],
        "filters": {"team": "batting_team", "opponent": "bowling_team", "venue": "venue", "innings_no": "innings_no"},
        "default": {"group_by": ["team"], "metrics": ["innings", "avg_score", "run_rate", "highest"], "sort": "avg_score"},
    },
    "deliveries": {
        "label": "Ball by ball", "table": "ipl.deliveries",
        "dims": {"batter": ("Batter", "batter"), "bowler": ("Bowler", "bowler"),
                 "batting_team": ("Batting team", "batting_team"), "bowling_team": ("Bowling team", "bowling_team"),
                 "season": ("Season", "season"), "venue": ("Venue", "venue"), "phase": ("Phase", "phase"),
                 "over_no": ("Over", "over_no"), "innings_no": ("Innings", "innings_no"),
                 "wicket_kind": ("Wicket type", "wicket_kind")},
        "metrics": {
            "balls": ("Legal balls", LEGAL),
            "runs": ("Runs", "sum(runs_total)"),
            "batter_runs": ("Runs off the bat", "sum(runs_batter)"),
            "run_rate": ("Run rate", f"round(6.0 * sum(runs_total) / nullif({LEGAL}, 0), 2)"),
            "strike_rate": ("Batter strike rate", f"round(100.0 * sum(runs_batter) / nullif({FACED}, 0), 1)"),
            "dot_pct": ("Dot %", f"round(100.0 * sum(case when is_legal and runs_total = 0 then 1 else 0 end) / nullif({LEGAL}, 0), 1)"),
            "boundary_pct": ("Boundary %", f"round(100.0 * sum(case when is_four or is_six then 1 else 0 end) / nullif({FACED}, 0), 1)"),
            "fours": ("4s", "sum(case when is_four then 1 else 0 end)"),
            "sixes": ("6s", "sum(case when is_six then 1 else 0 end)"),
            "wickets": ("Wickets (all)", "sum(case when player_out is not null then 1 else 0 end)"),
            "bowler_wickets": ("Bowler's wickets", "sum(case when bowler_wicket then 1 else 0 end)"),
            "balls_per_wicket": ("Balls per wicket", f"round({LEGAL}::numeric / nullif(sum(case when player_out is not null then 1 else 0 end), 0), 1)"),
            "extras": ("Extras", "sum(runs_extras)"),
        },
        "columns": ["match_date", "season", "innings_no", "over_no", "seq", "batting_team", "bowling_team", "batter",
                    "bowler", "non_striker", "runs_batter", "runs_extras", "runs_total", "wicket_kind", "player_out",
                    "fielder", "phase", "exp_runs", "bat_value", "bowl_value"],
        "filters": {"team": "batting_team", "opponent": "bowling_team", "venue": "venue", "phase": "phase",
                    "innings_no": "innings_no", "batter": "batter", "bowler": "bowler", "wicket_kind": "wicket_kind"},
        "default": {"group_by": ["phase"], "metrics": ["balls", "run_rate", "dot_pct", "boundary_pct"], "sort": "phase", "dir": "asc"},
    },
}

TEXT_SEARCH = {"player", "batter", "bowler"}
COUNT_LIKE = {"innings", "matches", "balls", "outs"}
SORT_EXPR = {"phase": "case phase when 'Powerplay' then 1 when 'Middle' then 2 when 'Death' then 3 end"}
MAX_LIMIT = 1000


def schema():
    """Public description of the datasets for the UI."""
    out = {}
    for key, d in DATASETS.items():
        out[key] = {
            "label": d["label"],
            "dims": [{"key": k, "label": v[0]} for k, v in d["dims"].items()],
            "metrics": [{"key": k, "label": v[0]} for k, v in d["metrics"].items()],
            "columns": d["columns"],
            "filters": list(d["filters"].keys()),
            "default": d["default"],
        }
    return out


def _date(v, name):
    if v in (None, ""):
        return None
    try:
        return dt.date.fromisoformat(str(v))
    except ValueError:
        raise HTTPException(400, f"{name} must be YYYY-MM-DD")


def build_sql(spec):
    ds_key = spec.get("dataset")
    if ds_key not in DATASETS:
        raise HTTPException(400, f"dataset must be one of {list(DATASETS)}")
    ds = DATASETS[ds_key]
    mode = spec.get("mode", "summary")
    flt = spec.get("filters") or {}
    params, where = {}, []
    if ds.get("base_where"):
        where.append(ds["base_where"])
    f, t = _date(flt.get("from"), "from"), _date(flt.get("to"), "to")
    if f:
        where.append("match_date >= %(from)s"); params["from"] = f
    if t:
        where.append("match_date <= %(to)s"); params["to"] = t
    seasons = flt.get("seasons")
    if seasons:
        try:
            params["seasons"] = [int(s) for s in seasons][:30]
        except (TypeError, ValueError):
            raise HTTPException(400, "seasons must be a list of years")
        where.append("season = any(%(seasons)s)")
    for name, col in ds["filters"].items():
        val = flt.get(name)
        if val in (None, "", []):
            continue
        p = f"f_{name}"
        if name in TEXT_SEARCH:
            params[p] = f"%{str(val)[:60]}%"
            where.append(f"{col} ilike %({p})s")
        elif name == "innings_no":
            try:
                params[p] = int(val)
            except (TypeError, ValueError):
                raise HTTPException(400, "innings_no must be 1 or 2")
            where.append(f"{col} = %({p})s")
        else:
            vals = val if isinstance(val, list) else [val]
            params[p] = [str(x)[:80] for x in vals][:40]
            if isinstance(col, tuple):
                where.append("(" + " or ".join(f"{c} = any(%({p})s)" for c in col) + ")")
            else:
                where.append(f"{col} = any(%({p})s)")
    where_sql = (" where " + " and ".join(where)) if where else ""
    try:
        limit = max(1, min(int(spec.get("limit", 50)), MAX_LIMIT))
    except (TypeError, ValueError):
        limit = 50
    direction = "asc" if str(spec.get("dir", "desc")).lower() == "asc" else "desc"

    if mode == "rows":
        cols = [c for c in (spec.get("columns") or ds["columns"][:10]) if c in ds["columns"]]
        if not cols:
            raise HTTPException(400, "pick at least one column")
        sort = spec.get("sort") if spec.get("sort") in ds["columns"] else "match_date"
        sql = (f"select {', '.join(cols)} from {ds['table']}{where_sql} "
               f"order by {sort} {direction} nulls last limit {limit}")
        return sql, params, cols, {c: c.replace("_", " ").capitalize() for c in cols}

    dims = [d for d in (spec.get("group_by") or []) if d in ds["dims"]][:3]
    mets = [m for m in (spec.get("metrics") or []) if m in ds["metrics"]][:8]
    if not mets:
        raise HTTPException(400, "pick at least one metric")
    if spec.get("sort") not in mets:
        # Sorted by a group-by field (e.g. season): lead with a rate or total rather than a plain count,
        # because the page charts the first measure column.
        mets = [m for m in mets if m not in COUNT_LIKE] + [m for m in mets if m in COUNT_LIKE]
    select = [f"{ds['dims'][d][1]} as {d}" for d in dims] + [f"{ds['metrics'][m][1]} as {m}" for m in mets]
    sql = f"select {', '.join(select)} from {ds['table']}{where_sql}"
    if dims:
        sql += " group by " + ", ".join(str(i + 1) for i in range(len(dims)))
    having = spec.get("min") or {}
    if dims and having.get("metric") in ds["metrics"] and having.get("value") not in (None, ""):
        try:
            params["min_value"] = float(having["value"])
        except (TypeError, ValueError):
            raise HTTPException(400, "minimum must be a number")
        sql += f" having {ds['metrics'][having['metric']][1]} >= %(min_value)s"
    sort = spec.get("sort")
    if sort not in dims and sort not in mets:
        sort = mets[0]
    order_expr = SORT_EXPR.get(sort, sort) if sort in dims else sort
    sql += f" order by {order_expr} {direction} nulls last limit {limit}"
    labels = {d: ds["dims"][d][0] for d in dims} | {m: ds["metrics"][m][0] for m in mets}
    return sql, params, dims + mets, labels


def run(db, spec_json):
    try:
        spec = json.loads(spec_json) if isinstance(spec_json, str) else spec_json
    except json.JSONDecodeError:
        raise HTTPException(400, "spec must be JSON")
    if not isinstance(spec, dict):
        raise HTTPException(400, "spec must be a JSON object")
    sql, params, keys, labels = build_sql(spec)
    try:
        cols, rows = db.query_readonly(sql, params)
    except Exception as e:  # noqa: BLE001
        msg = str(e).split("\n")[0][:200]
        raise HTTPException(400, f"query failed: {msg}")
    for r in rows:
        for k, v in r.items():
            if hasattr(v, "is_finite"):       # Decimal -> float for JSON
                r[k] = float(v)
    shown = {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in params.items()}
    return {"columns": [{"key": c, "label": labels.get(c, c)} for c in cols], "rows": rows,
            "sql": sql, "params": shown, "row_count": len(rows)}
