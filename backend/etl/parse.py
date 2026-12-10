"""Parse Cricsheet IPL JSON (one file per match) into flat Python rows.

Format reference: https://cricsheet.org/format/json/
Super-over innings are kept only as innings-level rows (flagged); they are
excluded from ball-by-ball statistics, as in official records.
"""
import json
import sys
import zipfile
from collections import Counter, defaultdict

from app.teams import canon_team, canon_venue

NOT_OUT_KINDS = {"retired hurt", "retired not out"}
BOWLER_KINDS = {"bowled", "caught", "lbw", "stumped", "caught and bowled", "hit wicket"}
STAGE_MAP = {
    "Elimination Final": "Eliminator",
    "Qualifier": "Qualifier 1",
}
PLAYOFF_STAGES = ("Qualifier 1", "Eliminator", "Qualifier 2", "Final")


def canon_stage(stage):
    """Cricsheet's stage label, normalised. League games carry no stage label."""
    if not stage:
        return "League"
    s = " ".join(str(stage).split())
    low = s.lower()
    if "league" in low or "group" in low:
        return "League"
    if "semi" in low:
        return "Semi Final"                      # 2008-2010: 1st v 4th, 2nd v 3rd
    if "3rd" in low or "third" in low:
        return "3rd Place Play-Off"              # 2010 only
    if "elimin" in low:
        return "Eliminator"
    return STAGE_MAP.get(s, s)


def overs_to_balls(o):
    """Cricket notation 13.3 overs = 13 overs and 3 balls = 81 balls."""
    if o is None:
        return None
    o = float(o)
    whole = int(o)
    part = int(round((o - whole) * 10))
    return whole * 6 + min(part, 5)


def phase_of(over_no):
    if over_no <= 6:
        return "Powerplay"
    if over_no <= 15:
        return "Middle"
    return "Death"


def read_zip(path):
    """Yield (match_id, parsed json) for every match file in a Cricsheet zip."""
    with zipfile.ZipFile(path) as zf:
        for name in sorted(zf.namelist()):
            if not name.lower().endswith(".json"):
                continue
            stem = name.rsplit("/", 1)[-1][:-5]
            try:
                mid = int(stem)
            except ValueError:
                continue
            yield mid, json.loads(zf.read(name))


def _fielder_names(w):
    out = []
    for f in w.get("fielders") or []:
        if isinstance(f, str):
            out.append(f)
        elif isinstance(f, dict) and f.get("name"):
            out.append(f["name"])
    return out


def _season_of(info, date_str):
    # Cricsheet labels IPL 2020 (played Sep-Nov 2020) as "2020/21"; the calendar
    # year of the first match day is the season everyone uses.
    return int(str(date_str)[:4])


def parse_match(mid, d):
    info = d.get("info") or {}
    dates = info.get("dates") or []
    teams_raw = info.get("teams") or []
    if not dates or len(teams_raw) != 2:
        return None
    mdate = str(dates[0])
    season = _season_of(info, mdate)
    teams = [canon_team(t) for t in teams_raw]
    event = info.get("event") or {}
    stage = canon_stage(event.get("stage"))
    venue, city = canon_venue(info.get("venue"), info.get("city"))
    toss = info.get("toss") or {}
    outcome = info.get("outcome") or {}

    winner, result, by_runs, by_wkts = None, "normal", None, None
    method = outcome.get("method")
    if outcome.get("winner"):
        winner = canon_team(outcome["winner"])
        by = outcome.get("by") or {}
        by_runs, by_wkts = by.get("runs"), by.get("wickets")
    elif outcome.get("result") == "tie":
        result = "tie"
        el = outcome.get("eliminator") or outcome.get("bowl_out")
        winner = canon_team(el) if el else None
    elif outcome.get("result") in ("no result", "abandoned"):
        result = "no result"
    elif outcome.get("result"):
        result = str(outcome.get("result"))
    loser = None
    if winner:
        loser = teams[1] if winner == teams[0] else teams[0]

    players = []
    for t, ps in (info.get("players") or {}).items():
        for p in ps or []:
            players.append((canon_team(t), p))

    base_balls = int(info.get("overs") or 20) * 6
    all_inn = d.get("innings") or []
    regular = [inn for inn in all_inn if not inn.get("super_over")]
    supers = [inn for inn in all_inn if inn.get("super_over")]

    innings_rows, deliveries, wickets = [], [], []
    for k, inn in enumerate(regular[:2]):
        innings_no = k + 1
        bat = canon_team(inn.get("team"))
        bowl = teams[1] if bat == teams[0] else teams[0]
        target = inn.get("target") or {}
        legal = wk = runs = seq = extras = fours = sixes = 0
        ph_runs, ph_wkts = Counter(), Counter()
        for ov in inn.get("overs") or []:
            over_no = int(ov.get("over", 0)) + 1
            phase = phase_of(over_no)
            for dl in ov.get("deliveries") or []:
                seq += 1
                r = dl.get("runs") or {}
                ex = dl.get("extras") or {}
                wides = int(ex.get("wides", 0) or 0)
                noballs = int(ex.get("noballs", 0) or 0)
                byes = int(ex.get("byes", 0) or 0)
                legbyes = int(ex.get("legbyes", 0) or 0)
                penalty = int(ex.get("penalty", 0) or 0)
                rb = int(r.get("batter", r.get("batsman", 0)) or 0)
                rx = int(r.get("extras", 0) or 0)
                rt = int(r.get("total", rb + rx) or 0)
                is_legal = wides == 0 and noballs == 0
                is_four = rb == 4 and not r.get("non_boundary")
                is_six = rb == 6
                batter = sys.intern(dl.get("batter") or dl.get("batsman") or "")
                bowler = sys.intern(dl.get("bowler") or "")
                legal_before, wk_before, runs_before = legal, wk, runs
                if is_legal:
                    legal += 1
                runs += rt
                extras += rx
                fours += int(is_four)
                sixes += int(is_six)
                ph_runs[phase] += rt

                n_wk, primary = 0, None
                for w in dl.get("wickets") or []:
                    kind = w.get("kind")
                    out = w.get("player_out")
                    fielders = _fielder_names(w)
                    counted = kind not in NOT_OUT_KINDS
                    credited = kind in BOWLER_KINDS
                    if counted:
                        n_wk += 1
                        wk += 1
                        ph_wkts[phase] += 1
                    wickets.append({
                        "match_id": mid, "innings_no": innings_no, "seq": seq,
                        "player_out": out, "kind": kind, "fielders": fielders,
                        "bowler": bowler, "bowler_credited": credited, "counted": counted,
                        "batting_team": bat, "bowling_team": bowl,
                    })
                    if counted and primary is None:
                        primary = (kind, out, (fielders[0] if fielders else (bowler if kind == "caught and bowled" else None)), credited)

                deliveries.append({
                    "match_id": mid, "innings_no": innings_no, "seq": seq,
                    "season": season, "match_date": mdate, "venue": venue,
                    "batting_team": bat, "bowling_team": bowl,
                    "over_no": over_no, "phase": phase,
                    "batter": batter, "non_striker": sys.intern(dl.get("non_striker") or ""), "bowler": bowler,
                    "runs_batter": rb, "runs_extras": rx, "runs_total": rt,
                    "wides": wides, "noballs": noballs, "byes": byes, "legbyes": legbyes, "penalty": penalty,
                    "is_legal": is_legal, "is_four": is_four, "is_six": is_six,
                    "wicket_kind": primary[0] if primary else None,
                    "player_out": primary[1] if primary else None,
                    "fielder": primary[2] if primary else None,
                    "bowler_wicket": bool(primary[3]) if primary else False,
                    "n_wkts": n_wk,
                    "legal_before": legal_before, "wkts_before": wk_before, "runs_before": runs_before,
                })
        innings_rows.append({
            "match_id": mid, "innings_no": innings_no, "season": season, "match_date": mdate, "venue": venue,
            "batting_team": bat, "bowling_team": bowl,
            "runs": runs, "wickets": wk, "legal_balls": legal, "extras": extras, "fours": fours, "sixes": sixes,
            "pp_runs": ph_runs["Powerplay"], "pp_wkts": ph_wkts["Powerplay"],
            "middle_runs": ph_runs["Middle"], "middle_wkts": ph_wkts["Middle"],
            "death_runs": ph_runs["Death"], "death_wkts": ph_wkts["Death"],
            "target_runs": target.get("runs"), "target_balls": overs_to_balls(target.get("overs")),
            "is_super_over": False,
        })

    # Allocation of balls per innings (handles rain-reduced games approximately)
    alloc = {}
    if innings_rows:
        i1 = innings_rows[0]
        i2 = innings_rows[1] if len(innings_rows) > 1 else None
        alloc2 = (i2["target_balls"] or base_balls) if i2 else base_balls
        alloc2 = min(alloc2, base_balls)
        if i1["legal_balls"] >= base_balls:
            alloc1 = base_balls
        elif i1["wickets"] >= 10:
            alloc1 = alloc2 if (i2 and alloc2 < base_balls and not method and i1["legal_balls"] <= alloc2) else base_balls
        elif i2 is not None:
            alloc1 = max(i1["legal_balls"], 1)   # innings cut short by a reduction, not by wickets
        else:
            alloc1 = base_balls                  # no result: first innings truncated
        alloc[1] = alloc1
        alloc[2] = alloc2
        for row in innings_rows:
            row["alloc_balls"] = alloc[row["innings_no"]]
        i1["complete"] = bool(i1["legal_balls"] >= alloc1 or i1["wickets"] >= 10)
        if i2:
            i2["complete"] = True
    for dl in deliveries:
        dl["balls_left"] = max(alloc.get(dl["innings_no"], base_balls) - dl["legal_before"], 0)

    for j, inn in enumerate(supers):
        bat = canon_team(inn.get("team"))
        bowl = teams[1] if bat == teams[0] else teams[0]
        runs = wk = legal = 0
        for ov in inn.get("overs") or []:
            for dl in ov.get("deliveries") or []:
                r = dl.get("runs") or {}
                ex = dl.get("extras") or {}
                runs += int(r.get("total", 0) or 0)
                if not ex.get("wides") and not ex.get("noballs"):
                    legal += 1
                wk += sum(1 for w in dl.get("wickets") or [] if w.get("kind") not in NOT_OUT_KINDS)
        innings_rows.append({
            "match_id": mid, "innings_no": 3 + j, "season": season, "match_date": mdate, "venue": venue,
            "batting_team": bat, "bowling_team": bowl, "runs": runs, "wickets": wk, "legal_balls": legal,
            "alloc_balls": 6, "extras": None, "fours": None, "sixes": None,
            "pp_runs": None, "pp_wkts": None, "middle_runs": None, "middle_wkts": None,
            "death_runs": None, "death_wkts": None, "target_runs": None, "target_balls": None,
            "is_super_over": True, "complete": True,
        })

    reg = [r for r in innings_rows if not r["is_super_over"]]
    batting_first = reg[0]["batting_team"] if reg else (
        toss.get("winner") and (canon_team(toss["winner"]) if toss.get("decision") == "bat"
                                else (teams[1] if canon_team(toss["winner"]) == teams[0] else teams[0])))
    batting_second = None
    if batting_first:
        batting_second = teams[1] if batting_first == teams[0] else teams[0]

    def inn_val(i, key):
        return reg[i][key] if len(reg) > i else None

    match = {
        "match_id": mid, "season": season, "match_date": mdate,
        "match_number": event.get("match_number"), "stage": stage,
        "venue": venue, "city": city, "team1": teams[0], "team2": teams[1],
        "toss_winner": canon_team(toss.get("winner")), "toss_decision": toss.get("decision"),
        "batting_first": batting_first, "batting_second": batting_second,
        "winner": winner, "loser": loser, "result": result,
        "win_by_runs": by_runs, "win_by_wickets": by_wkts, "method": method,
        "super_over": bool(supers), "player_of_match": ", ".join(info.get("player_of_match") or []) or None,
        "inn1_runs": inn_val(0, "runs"), "inn1_wkts": inn_val(0, "wickets"), "inn1_balls": inn_val(0, "legal_balls"),
        "inn2_runs": inn_val(1, "runs"), "inn2_wkts": inn_val(1, "wickets"), "inn2_balls": inn_val(1, "legal_balls"),
        "alloc1": alloc.get(1), "alloc2": alloc.get(2) if len(reg) > 1 else None,
    }
    return {"match": match, "innings": innings_rows, "deliveries": deliveries,
            "wickets": wickets, "players": players}


def batting_cards(parsed):
    """Per-innings batting rows with batting position (order of arrival)."""
    m = parsed["match"]
    rows = {}
    order = defaultdict(list)
    for dl in parsed["deliveries"]:
        inn = dl["innings_no"]
        for p in (dl["batter"], dl["non_striker"]):
            if p and p not in order[inn]:
                order[inn].append(p)
        key = (inn, dl["batter"])
        r = rows.setdefault(key, {"runs": 0, "balls": 0, "fours": 0, "sixes": 0, "dots": 0,
                                  "team": dl["batting_team"], "opponent": dl["bowling_team"]})
        r["runs"] += dl["runs_batter"]
        if dl["wides"] == 0:
            r["balls"] += 1
            if dl["runs_batter"] == 0:
                r["dots"] += 1
        r["fours"] += int(dl["is_four"])
        r["sixes"] += int(dl["is_six"])
    outs = {}
    for w in parsed["wickets"]:
        if w["counted"] and w["player_out"]:
            outs[(w["innings_no"], w["player_out"])] = (w["kind"], w["bowler"] if w["bowler_credited"] else None,
                                                        w["batting_team"], w["bowling_team"])
    out_rows = []
    for inn, players in order.items():
        for pos, p in enumerate(players, start=1):
            r = rows.get((inn, p))
            o = outs.get((inn, p))
            if r is None:
                # reached the crease (non-striker) without facing a ball
                team = o[2] if o else next((dl["batting_team"] for dl in parsed["deliveries"] if dl["innings_no"] == inn), None)
                opp = o[3] if o else next((dl["bowling_team"] for dl in parsed["deliveries"] if dl["innings_no"] == inn), None)
                r = {"runs": 0, "balls": 0, "fours": 0, "sixes": 0, "dots": 0, "team": team, "opponent": opp}
            out_rows.append({
                "match_id": m["match_id"], "innings_no": inn, "season": m["season"], "match_date": m["match_date"],
                "venue": m["venue"], "stage": m["stage"], "team": r["team"], "opponent": r["opponent"],
                "player": p, "position": pos, "runs": r["runs"], "balls": r["balls"],
                "fours": r["fours"], "sixes": r["sixes"], "dots": r["dots"],
                "is_out": o is not None, "dismissal": o[0] if o else None, "dismissed_by": o[1] if o else None,
            })
    return out_rows


def bowling_cards(parsed):
    m = parsed["match"]
    rows = {}
    overs = defaultdict(lambda: {"legal": 0, "runs": 0})
    for dl in parsed["deliveries"]:
        key = (dl["innings_no"], dl["bowler"])
        r = rows.setdefault(key, {"balls": 0, "runs": 0, "wickets": 0, "dots": 0, "fours": 0, "sixes": 0,
                                  "wides": 0, "noballs": 0, "team": dl["bowling_team"], "opponent": dl["batting_team"]})
        charged = dl["runs_batter"] + dl["wides"] + dl["noballs"]
        r["runs"] += charged
        if dl["is_legal"]:
            r["balls"] += 1
            if dl["runs_batter"] == 0:
                r["dots"] += 1
        r["fours"] += int(dl["is_four"])
        r["sixes"] += int(dl["is_six"])
        r["wides"] += int(dl["wides"] > 0)
        r["noballs"] += int(dl["noballs"] > 0)
        o = overs[(dl["innings_no"], dl["over_no"], dl["bowler"])]
        o["legal"] += int(dl["is_legal"])
        o["runs"] += charged
    for w in parsed["wickets"]:
        if w["counted"] and w["bowler_credited"]:
            key = (w["innings_no"], w["bowler"])
            if key in rows:
                rows[key]["wickets"] += 1
    maidens = Counter()
    for (inn, _over, bowler), o in overs.items():
        if o["legal"] == 6 and o["runs"] == 0:
            maidens[(inn, bowler)] += 1
    return [{
        "match_id": m["match_id"], "innings_no": inn, "season": m["season"], "match_date": m["match_date"],
        "venue": m["venue"], "stage": m["stage"], "team": r["team"], "opponent": r["opponent"], "player": p,
        "balls": r["balls"], "runs": r["runs"], "wickets": r["wickets"], "dots": r["dots"],
        "fours": r["fours"], "sixes": r["sixes"], "wides": r["wides"], "noballs": r["noballs"],
        "maidens": maidens[(inn, p)],
    } for (inn, p), r in rows.items()]


def fielding_events(parsed):
    """Counter of (team, player) -> {catches, stumpings, run_outs}."""
    out = defaultdict(Counter)
    for w in parsed["wickets"]:
        if not w["counted"]:
            continue
        team = w["bowling_team"]
        if w["kind"] == "caught":
            for f in w["fielders"][:1]:
                out[(team, f)]["catches"] += 1
        elif w["kind"] == "caught and bowled":
            out[(team, w["bowler"])]["catches"] += 1
        elif w["kind"] == "stumped":
            for f in w["fielders"][:1]:
                out[(team, f)]["stumpings"] += 1
        elif w["kind"] == "run out":
            for f in w["fielders"]:
                out[(team, f)]["run_outs"] += 1
    return out
