"""Build the IPL dataset from Cricsheet's ipl_json.zip.

    python -m etl.build_dataset --zip ipl_json.zip --out data --from-season 2018

Writes one gzipped CSV per table plus manifest.json; the API loads these
into Supabase on first boot (see app/loader.py).
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

from etl.impact import compute_values
from etl.keepers import infer_keepers
from etl.parse import batting_cards, bowling_cards, fielding_events, parse_match, read_zip
from etl.predictions import match_predictions, title_odds
from etl.source_check import content_sha256

ETL_VERSION = "6"
SOURCE_URL = "https://cricsheet.org/downloads/ipl_json.zip"

INT_COLS = {
    "matches": ["match_id", "season", "match_number", "win_by_runs", "win_by_wickets", "inn1_runs", "inn1_wkts",
                "inn1_balls", "inn2_runs", "inn2_wkts", "inn2_balls", "alloc1", "alloc2"],
    "innings": ["match_id", "innings_no", "season", "runs", "wickets", "legal_balls", "alloc_balls", "extras", "fours",
                "sixes", "pp_runs", "pp_wkts", "middle_runs", "middle_wkts", "death_runs", "death_wkts",
                "target_runs", "target_balls"],
}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pitch_metrics(matches):
    m = matches
    balls = m.inn1_balls.fillna(0) + m.inn2_balls.fillna(0)
    ok = (m.result != "no result") & m.inn2_balls.notna() & (balls >= 120)
    m["run_rate"] = np.where(ok, 6.0 * (m.inn1_runs.fillna(0) + m.inn2_runs.fillna(0)) / balls.replace(0, np.nan), np.nan)
    m["wkts_per_20"] = np.where(ok, 120.0 * (m.inn1_wkts.fillna(0) + m.inn2_wkts.fillna(0)) / balls.replace(0, np.nan), np.nan)
    stats = m[ok].groupby("season").agg(rr_mean=("run_rate", "mean"), rr_sd=("run_rate", "std"),
                                        wk_mean=("wkts_per_20", "mean"), wk_sd=("wkts_per_20", "std"))
    z_rr = (m.run_rate - m.season.map(stats.rr_mean)) / m.season.map(stats.rr_sd)
    z_wk = (m.wkts_per_20 - m.season.map(stats.wk_mean)) / m.season.map(stats.wk_sd)
    idx = (z_rr - z_wk) / 2.0
    m["pitch_index"] = idx.round(2)
    m["pitch_class"] = np.select([idx >= 0.5, idx <= -0.5, idx.notna()], ["Batting", "Bowling", "Balanced"], default=None)
    m.loc[m.pitch_index.isna(), "pitch_class"] = None
    m["run_rate"] = m.run_rate.round(2)
    m["wkts_per_20"] = m.wkts_per_20.round(2)
    return stats


def build(zip_path, out_dir, from_season=2008):
    os.makedirs(out_dir, exist_ok=True)
    parsed, career_stumpings, seasons_seen = [], Counter(), set()
    dcols = defaultdict(list)          # ball-by-ball kept column-wise: far smaller than one dict per ball
    bat_rows, bowl_rows = [], []
    for mid, d in read_zip(zip_path):
        p = parse_match(mid, d)
        if p is None:
            continue
        for w in p["wickets"]:
            if w["kind"] == "stumped" and w["counted"] and w["fielders"]:
                career_stumpings[w["fielders"][0]] += 1
        season = p["match"]["season"]
        seasons_seen.add(season)
        if season >= from_season:
            bat_rows.extend(batting_cards(p))
            bowl_rows.extend(bowling_cards(p))
            for dl in p["deliveries"]:
                for k, v in dl.items():
                    dcols[k].append(v)
        if season >= from_season - 1:   # previous season kept as a prior for predictions
            p["deliveries"] = None
            parsed.append(p)
    print(f"parsed {len(parsed)} matches; seasons in file {min(seasons_seen)}-{max(seasons_seen)}")

    keepers = infer_keepers(parsed, career_stumpings)
    matches = pd.DataFrame([p["match"] for p in parsed]).sort_values(["match_date", "match_id"]).reset_index(drop=True)
    for c in INT_COLS["matches"]:
        matches[c] = pd.array(matches[c], dtype="Int64")

    # --- predictions (use the prior season too), then keep only the requested seasons
    preds = match_predictions(matches)
    keep_seasons = sorted(s for s in matches.season.unique() if s >= from_season)
    odds = title_odds(matches, keep_seasons)
    matches["pred_team1_prob"] = matches.match_id.map(preds).round(4)
    matches["pred_winner"] = np.where(matches.pred_team1_prob >= 0.5, matches.team1, matches.team2)
    has_res = matches.winner.notna()
    matches["pred_correct"] = pd.array(np.where(has_res, matches.pred_winner == matches.winner, None), dtype="boolean")

    parsed = [p for p in parsed if p["match"]["season"] >= from_season]
    matches = matches[matches.season >= from_season].reset_index(drop=True)
    stats = pitch_metrics(matches)

    innings = pd.DataFrame([r for p in parsed for r in p["innings"]])
    deliveries = pd.DataFrame(dcols)
    del dcols
    er_table, scale, er_params, overall = compute_values(deliveries, innings, matches)

    batting = pd.DataFrame(bat_rows)
    bowling = pd.DataFrame(bowl_rows)
    bat_imp = deliveries.groupby(["match_id", "innings_no", "batter"]).bat_value.sum()
    out_imp = deliveries[deliveries.player_out.notna()].groupby(["match_id", "innings_no", "player_out"]).wkt_value.sum()
    bkey = list(zip(batting.match_id, batting.innings_no, batting.player))
    batting["impact"] = (pd.Series(bkey).map(bat_imp).fillna(0) + pd.Series(bkey).map(out_imp).fillna(0)).round(2).values
    bowl_imp = deliveries.groupby(["match_id", "innings_no", "bowler"]).bowl_value.sum()
    bowling["impact"] = pd.Series(list(zip(bowling.match_id, bowling.innings_no, bowling.player))).map(bowl_imp).fillna(0).round(2).values

    # --- match players, fielding, keepers
    byes_against = deliveries.groupby(["match_id", "bowling_team"]).byes.sum().to_dict()
    mp_rows, field_rows = [], []
    for p in parsed:
        m = p["match"]
        fe = fielding_events(p)
        seen = set()
        for team, player in p["players"]:
            if (team, player) in seen:
                continue
            seen.add((team, player))
            opp = m["team2"] if team == m["team1"] else m["team1"]
            is_k = keepers.get((m["match_id"], team)) == player
            mp_rows.append({"match_id": m["match_id"], "season": m["season"], "match_date": m["match_date"],
                            "team": team, "player": player, "is_keeper": is_k})
            c = fe.get((team, player), Counter())
            field_rows.append({"match_id": m["match_id"], "season": m["season"], "match_date": m["match_date"],
                               "venue": m["venue"], "team": team, "opponent": opp, "player": player,
                               "is_keeper": is_k, "catches": c["catches"], "stumpings": c["stumpings"],
                               "run_outs": c["run_outs"],
                               "byes_conceded": int(byes_against.get((m["match_id"], team), 0)) if is_k else None})
        # substitute fielders who are not in the listed XI
        for (team, player), c in fe.items():
            if (team, player) not in seen and player:
                opp = m["team2"] if team == m["team1"] else m["team1"]
                field_rows.append({"match_id": m["match_id"], "season": m["season"], "match_date": m["match_date"],
                                   "venue": m["venue"], "team": team, "opponent": opp, "player": player + " (sub)",
                                   "is_keeper": False, "catches": c["catches"], "stumpings": c["stumpings"],
                                   "run_outs": c["run_outs"], "byes_conceded": None})
    match_players = pd.DataFrame(mp_rows)
    fielding = pd.DataFrame(field_rows)
    fielding["byes_conceded"] = pd.array(fielding.byes_conceded, dtype="Int64")
    fielding = fielding.drop_duplicates(["match_id", "player"])

    # --- season baselines
    finals = matches[matches.stage == "Final"].set_index("season")
    first = innings[(innings.innings_no == 1) & innings.complete.fillna(False) & (innings.alloc_balls == 120)]
    baselines = pd.DataFrame({
        "season": keep_seasons,
        "matches": [int((matches.season == s).sum()) for s in keep_seasons],
        "avg_first_innings": [round(float(first[first.season == s].runs.mean()), 2) if (first.season == s).any() else None for s in keep_seasons],
        "er_scale": [round(float(scale.get(s, 1.0)), 4) for s in keep_seasons],
        "rr_mean": [round(float(stats.rr_mean.get(s, np.nan)), 3) for s in keep_seasons],
        "rr_sd": [round(float(stats.rr_sd.get(s, np.nan)), 3) for s in keep_seasons],
        "wk_mean": [round(float(stats.wk_mean.get(s, np.nan)), 3) for s in keep_seasons],
        "wk_sd": [round(float(stats.wk_sd.get(s, np.nan)), 3) for s in keep_seasons],
        "champion": [finals.winner.get(s) if s in finals.index else None for s in keep_seasons],
        "runner_up": [finals.loser.get(s) if s in finals.index else None for s in keep_seasons],
    })

    # --- tidy & write
    innings = innings.drop(columns=["complete"])
    for c in INT_COLS["innings"]:
        innings[c] = pd.array(innings[c], dtype="Int64")
    deliveries = deliveries.drop(columns=["legal_before", "runs_before", "n_wkts"])
    tables = {
        "matches": matches, "innings": innings, "deliveries": deliveries, "match_players": match_players,
        "batting": batting, "bowling": bowling, "fielding": fielding, "title_odds": odds,
        "expected_runs": er_table, "season_baselines": baselines,
    }
    src_hash = sha256(zip_path)
    content = content_sha256(zip_path)     # same matches => same version, however the zip was packed
    manifest = {
        "version": f"{content[:12]}-e{ETL_VERSION}",
        "etl_version": ETL_VERSION,
        "source": SOURCE_URL,
        "source_sha256": src_hash,
        "content_sha256": content,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "seasons": [int(s) for s in keep_seasons],
        "first_innings_average": round(overall, 2),
        "er_params": {str(k): v for k, v in er_params.items()},
        "tables": {},
    }
    for name, df in tables.items():
        path = os.path.join(out_dir, f"{name}.csv.gz")
        df.to_csv(path, index=False, compression="gzip")
        manifest["tables"][name] = {"file": f"{name}.csv.gz", "rows": int(len(df)), "columns": list(df.columns)}
        print(f"  {name:16s} {len(df):>7d} rows")
    with open(os.path.join(out_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=1, default=str)
    print("version", manifest["version"], "content", content)
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True)
    ap.add_argument("--out", default="data")
    ap.add_argument("--from-season", type=int, default=2008)
    a = ap.parse_args()
    build(a.zip, a.out, a.from_season)
