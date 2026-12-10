"""Generate a small synthetic Cricsheet-format IPL zip for tests.

It is NOT real data: it only exercises the pipeline's code paths (renamed
franchises, venue spellings, super-over ties, washouts, rain-reduced chases,
stumpings by keepers, run-outs, wides/no-balls...).
"""
import io
import json
import random
import sys
import zipfile

TEAMS_2018 = ["Chennai Super Kings", "Delhi Daredevils", "Kings XI Punjab", "Kolkata Knight Riders",
              "Mumbai Indians", "Rajasthan Royals", "Royal Challengers Bangalore", "Sunrisers Hyderabad"]
RENAMED = {"Delhi Daredevils": "Delhi Capitals"}
VENUES = ["Wankhede Stadium, Mumbai", "M.Chinnaswamy Stadium", "MA Chidambaram Stadium, Chepauk, Chennai",
          "Feroz Shah Kotla", "Eden Gardens", "Sawai Mansingh Stadium, Jaipur",
          "Rajiv Gandhi International Stadium, Uppal", "Punjab Cricket Association IS Bindra Stadium, Mohali"]


def squad(team):
    code = "".join(w[0] for w in team.split())
    return [f"{chr(65 + i)} {code}Player{i + 1}" for i in range(11)]


def simulate_innings(rng, bat_xi, bowl_xi, keeper, balls_alloc, target=None, strength=0.0):
    overs, legal, wk, runs = [], 0, 0, 0
    order = list(bat_xi)
    striker, non_striker, nxt = order[0], order[1], 2
    bowlers = bowl_xi[6:] + bowl_xi[4:6]
    over = 0
    while legal < balls_alloc and wk < 10 and (target is None or runs < target):
        bowler = bowlers[over % len(bowlers)]
        dels, this_legal = [], 0
        while this_legal < 6 and legal < balls_alloc and wk < 10 and (target is None or runs < target):
            d = {"batter": striker, "bowler": bowler, "non_striker": non_striker,
                 "runs": {"batter": 0, "extras": 0, "total": 0}}
            u = rng.random()
            if u < 0.03:
                d["extras"] = {"wides": 1}; d["runs"] = {"batter": 0, "extras": 1, "total": 1}
                if rng.random() < 0.05 and wk < 9:
                    d["wickets"] = [{"player_out": striker, "kind": "stumped", "fielders": [{"name": keeper}]}]
            elif u < 0.036:
                d["extras"] = {"noballs": 1}; rb = rng.choice([0, 1, 4]); d["runs"] = {"batter": rb, "extras": 1, "total": rb + 1}
            else:
                v = rng.random() + strength * 0.03
                if v < 0.052:
                    kind = rng.choices(["caught", "bowled", "lbw", "run out", "stumped", "caught and bowled"],
                                       [55, 15, 10, 8, 6, 6])[0]
                    w = {"player_out": striker, "kind": kind}
                    if kind == "caught":
                        w["fielders"] = [{"name": keeper if rng.random() < 0.25 else rng.choice(bowl_xi)}]
                    elif kind == "run out":
                        w["fielders"] = [{"name": rng.choice(bowl_xi)}]
                        if rng.random() < 0.3:
                            w["player_out"] = non_striker
                    elif kind == "stumped":
                        w["fielders"] = [{"name": keeper}]
                    d["wickets"] = [w]
                elif v < 0.40:
                    pass
                elif v < 0.74:
                    d["runs"] = {"batter": 1, "extras": 0, "total": 1}
                elif v < 0.81:
                    d["runs"] = {"batter": 2, "extras": 0, "total": 2}
                elif v < 0.825:
                    d["extras"] = {"legbyes": 1}; d["runs"] = {"batter": 0, "extras": 1, "total": 1}
                elif v < 0.945:
                    d["runs"] = {"batter": 4, "extras": 0, "total": 4}
                else:
                    d["runs"] = {"batter": 6, "extras": 0, "total": 6}
            dels.append(d)
            runs += d["runs"]["total"]
            ex = d.get("extras", {})
            if not ex.get("wides") and not ex.get("noballs"):
                legal += 1; this_legal += 1
            if d.get("wickets"):
                wk += 1
                out = d["wickets"][0]["player_out"]
                if nxt < 11:
                    if out == striker:
                        striker = order[nxt]
                    else:
                        non_striker = order[nxt]
                    nxt += 1
            elif d["runs"]["batter"] % 2 == 1:
                striker, non_striker = non_striker, striker
        overs.append({"over": over, "deliveries": dels})
        striker, non_striker = non_striker, striker
        over += 1
    return overs, runs, wk, legal


def make_match(rng, mid, season, date, t1, t2, venue, stage=None, number=None, special=None, strengths=None):
    xi = {t: squad(RENAMED.get(t, t)) for t in (t1, t2)}
    keeper = {t: xi[t][4] for t in (t1, t2)}
    toss_w = rng.choice([t1, t2]); dec = rng.choice(["bat", "field"])
    bat1 = toss_w if dec == "bat" else (t2 if toss_w == t1 else t1)
    bat2 = t2 if bat1 == t1 else t1
    s = strengths or {}
    info = {"balls_per_over": 6, "city": None, "dates": [date], "gender": "male", "match_type": "T20",
            "overs": 20, "teams": [t1, t2], "venue": venue, "season": str(season),
            "toss": {"winner": toss_w, "decision": dec}, "players": xi, "registry": {"people": {}},
            "event": {"name": "Indian Premier League", **({"stage": stage} if stage else {"match_number": number})},
            "player_of_match": [xi[t1][0]]}
    info.pop("city")
    innings = []
    alloc = 120
    if special == "noresult":
        o1, r1, w1, l1 = simulate_innings(rng, xi[bat1], xi[bat2], keeper[bat2], 50)
        innings.append({"team": bat1, "overs": o1})
        info["outcome"] = {"result": "no result"}
        return {"meta": {"data_version": "1.1.0"}, "info": info, "innings": innings}
    o1, r1, w1, l1 = simulate_innings(rng, xi[bat1], xi[bat2], keeper[bat2], alloc, strength=s.get(bat1, 0))
    innings.append({"team": bat1, "overs": o1})
    tgt_balls = 90 if special == "dls" else 120
    target = r1 + 1 if special != "dls" else int(r1 * 0.8) + 1
    o2, r2, w2, l2 = simulate_innings(rng, xi[bat2], xi[bat1], keeper[bat1], tgt_balls, target=target, strength=s.get(bat2, 0))
    innings.append({"team": bat2, "overs": o2, "target": {"runs": target, "overs": tgt_balls / 6}})
    if special == "tie" or r2 == target - 1:
        info["outcome"] = {"result": "tie", "eliminator": bat2}
        so, _, _, _ = simulate_innings(rng, xi[bat2], xi[bat1], keeper[bat1], 6)
        so1, _, _, _ = simulate_innings(rng, xi[bat1], xi[bat2], keeper[bat2], 6)
        innings.append({"team": bat1, "overs": so1, "super_over": True})
        innings.append({"team": bat2, "overs": so, "super_over": True})
    elif r2 >= target:
        info["outcome"] = {"winner": bat2, "by": {"wickets": 10 - w2}}
    else:
        info["outcome"] = {"winner": bat1, "by": {"runs": target - 1 - r2}}
    if special == "dls":
        info["outcome"]["method"] = "D/L"
    return {"meta": {"data_version": "1.1.0"}, "info": info, "innings": innings}


def main(path, seed=11):
    rng = random.Random(seed)
    files = {}
    mid = 1000000
    for season in (2009, 2017, 2018, 2019, 2020):     # 2020: a season still running
        teams = [RENAMED.get(t, t) if season >= 2019 else t for t in TEAMS_2018]
        strengths = {t: rng.uniform(-1, 1) for t in teams}
        pairs = [(a, b) for i, a in enumerate(teams) for b in teams[i + 1:]]
        rng.shuffle(pairs)
        day = 0
        for k, (a, b) in enumerate(pairs):
            if season == 2020 and k >= 12:
                break
            date = f"{season}-04-{1 + day // 2:02d}" if day // 2 < 30 else f"{season}-05-{day // 2 - 29:02d}"
            special = None
            if season == 2018 and k == 5:
                special = "tie"
            elif season == 2018 and k == 9:
                special = "noresult"
            elif season == 2019 and k == 3:
                special = "dls"
            mid += 1
            files[mid] = make_match(rng, mid, season, date, a, b, rng.choice(VENUES), number=k + 1,
                                    special=special, strengths=strengths)
            day += 1
        if season == 2020:
            mid += 10
            continue
        # playoffs between 4 random teams
        top = rng.sample(teams, 4)
        dates = [f"{season}-05-2{i}" for i in range(4)]
        def w_of(m):
            o = m["info"]["outcome"]; return o.get("winner") or o.get("eliminator")
        if season <= 2010:   # 2008-2010 format: semi-finals, 3rd place, final
            sf1 = make_match(rng, mid + 1, season, dates[0], top[0], top[3], VENUES[0], stage="Semi Final")
            sf2 = make_match(rng, mid + 2, season, dates[1], top[1], top[2], VENUES[1], stage="Semi Final")
            l1 = top[3] if w_of(sf1) == top[0] else top[0]
            l2 = top[2] if w_of(sf2) == top[1] else top[1]
            third = make_match(rng, mid + 3, season, dates[2], l1, l2, VENUES[2], stage="3rd Place Play-Off")
            fi = make_match(rng, mid + 4, season, dates[3], w_of(sf1), w_of(sf2), VENUES[3], stage="Final")
            for j, m in enumerate([sf1, sf2, third, fi], start=1):
                files[mid + j] = m
            mid += 10
            continue
        q1 = make_match(rng, mid + 1, season, dates[0], top[0], top[1], VENUES[0], stage="Qualifier 1")
        el = make_match(rng, mid + 2, season, dates[1], top[2], top[3], VENUES[1], stage="Eliminator")
        q1w = w_of(q1); q1l = top[1] if q1w == top[0] else top[0]
        q2 = make_match(rng, mid + 3, season, dates[2], q1l, w_of(el), VENUES[2], stage="Qualifier 2")
        fi = make_match(rng, mid + 4, season, dates[3], q1w, w_of(q2), VENUES[3], stage="Final")
        for j, m in enumerate([q1, el, q2, fi], start=1):
            files[mid + j] = m
        mid += 10
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for k, v in files.items():
            zf.writestr(f"{k}.json", json.dumps(v))
        zf.writestr("README.txt", "synthetic fixture")
    print(f"wrote {len(files)} matches to {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/ipl_fixture.zip")
