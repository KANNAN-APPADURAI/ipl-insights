"""Infer who kept wicket for each side in each match.

Cricsheet marks no wicketkeeper, so we infer it:
  1. A player who made a stumping in the match kept wicket.
  2. Otherwise, among the XI, players with stumpings anywhere in IPL history
     are candidates; prefer the one who kept most for that team that season,
     then most career stumpings, then most catches in the match.
  3. Still unresolved: the team's most frequent keeper that season, if playing.
"""
from collections import Counter, defaultdict


def infer_keepers(parsed_list, career_stumpings):
    xi = defaultdict(set)                 # (mid, team) -> players
    stump = defaultdict(Counter)          # (mid, team) -> stumpings in match
    catches = defaultdict(Counter)
    meta = {}
    for p in parsed_list:
        m = p["match"]
        mid = m["match_id"]
        for team in (m["team1"], m["team2"]):
            meta[(mid, team)] = m["season"]
        for team, player in p["players"]:
            xi[(mid, team)].add(player)
        for w in p["wickets"]:
            if not w["counted"]:
                continue
            key = (mid, w["bowling_team"])
            if w["kind"] == "stumped" and w["fielders"]:
                stump[key][w["fielders"][0]] += 1
            elif w["kind"] == "caught" and w["fielders"]:
                catches[key][w["fielders"][0]] += 1

    season_team_stumps = defaultdict(Counter)
    for (mid, team), c in stump.items():
        for pl, n in c.items():
            if pl in xi[(mid, team)]:
                season_team_stumps[(meta[(mid, team)], team)][pl] += n

    keeper = {}
    for key, players in xi.items():
        season = meta.get(key)
        in_match = [pl for pl in stump[key] if pl in players]
        if in_match:
            keeper[key] = max(in_match, key=lambda pl: stump[key][pl])
            continue
        cands = [pl for pl in players if career_stumpings.get(pl, 0) > 0]
        if cands:
            sts = season_team_stumps[(season, key[1])]
            keeper[key] = max(cands, key=lambda pl: (sts.get(pl, 0), career_stumpings.get(pl, 0), catches[key].get(pl, 0)))
        else:
            keeper[key] = None

    # pass 3: most frequent keeper of the side that season
    freq = defaultdict(Counter)
    for key, k in keeper.items():
        if k:
            freq[(meta[key], key[1])][k] += 1
    for key, k in keeper.items():
        if k is None:
            for cand, _n in freq[(meta[key], key[1])].most_common():
                if cand in xi[key]:
                    keeper[key] = cand
                    break
    return keeper
