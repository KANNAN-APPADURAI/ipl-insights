"""Smoke tests on a synthetic Cricsheet-format fixture (run: python -m pytest tests)."""
import pandas as pd
import pytest
from fastapi import HTTPException

from app.explorer import build_sql
from etl.build_dataset import build
from tests.make_fixture import main as make_fixture


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    d = tmp_path_factory.mktemp("ipl")
    z = d / "fixture.zip"
    make_fixture(str(z))
    manifest = build(str(z), str(d / "data"), 2009)
    read = lambda t: pd.read_csv(d / "data" / f"{t}.csv.gz")  # noqa: E731
    return manifest, read


def test_seasons_and_renames(data):
    manifest, read = data
    assert manifest["seasons"] == [2009, 2017, 2018, 2019, 2020]
    m = read("matches")
    teams = set(m.team1) | set(m.team2)
    assert "Delhi Capitals" in teams and "Delhi Daredevils" not in teams
    assert "Royal Challengers Bengaluru" in teams
    assert "Arun Jaitley Stadium" in set(m.venue) and "M Chinnaswamy Stadium" in set(m.venue)


def test_title_odds_are_probabilities(data):
    _, read = data
    o = read("title_odds")
    assert (o.groupby(["season", "as_of"]).p_title.sum().round(3) == 1.0).all()
    assert (o.groupby(["season", "as_of"]).p_top4.sum().round(2) == 4.0).all()


def test_champion_certain_after_final(data):
    _, read = data
    o, m = read("title_odds"), read("matches")
    for season, sm in m.groupby("season"):
        if "Final" not in set(sm.stage):
            continue
        champ = sm[sm.stage == "Final"].winner.iloc[0]
        last = o[(o.season == season) & (o.as_of == o[o.season == season].as_of.max())]
        assert last.set_index("team").p_title[champ] == 1.0, season
    assert set(m[m.season == 2009].stage) >= {"Semi Final", "3rd Place Play-Off", "Final"}


def test_running_season_keeps_the_title_open(data):
    _, read = data
    o, m = read("title_odds"), read("matches")
    assert set(m[m.season == 2020].stage) == {"League"} and (m.season == 2020).sum() == 12
    last = o[(o.season == 2020) & (o.as_of == o[o.season == 2020].as_of.max())]
    assert len(last) == 8
    assert round(last.p_title.sum(), 3) == 1.0 and round(last.p_top4.sum(), 2) == 4.0
    assert last.p_title.max() < 0.9                  # 16 league games still to come
    assert (last.p_top4 > 0).sum() > 4               # the top four is not settled


def test_remaining_fixtures_fill_each_sides_quota():
    from etl.predictions import remaining_fixtures
    teams = list("ABCDEFGH")
    league = pd.DataFrame({"team1": ["A", "B", "C"], "team2": ["B", "C", "D"]})
    rest = remaining_fixtures(league, teams, 7)
    games = pd.Series([t for g in rest for t in g]).value_counts()
    assert len(rest) == 28 - 3
    assert games["A"] == 6 and games["B"] == 5 and games["H"] == 7
    assert ("A", "B") not in rest and ("B", "A") not in rest    # unplayed pairings come first


def test_points_table_counts_abandoned_games():
    from app.standings import league_games_per_team, points_table
    rows = [{"team1": "A", "team2": "B", "winner": "A", "result": None},
            {"team1": "B", "team2": "C", "winner": "B", "result": None}]   # A v C washed out
    g = league_games_per_team(3, [1, 2, 1])
    t = {r["team"]: r for r in points_table(rows, games_per_team=g)}
    assert g == 2
    assert (t["A"]["played"], t["A"]["no_result"], t["A"]["points"]) == (2, 1, 3)
    assert (t["C"]["played"], t["C"]["points"]) == (2, 1)
    assert t["B"]["no_result"] == 0


def test_impact_is_centred_per_season(data):
    _, read = data
    assert read("batting").groupby("season").impact.sum().abs().max() < 1.0
    assert read("bowling").groupby("season").impact.sum().abs().max() < 1.0


def test_keepers_inferred(data):
    _, read = data
    f = read("fielding")
    keepers = f[f.is_keeper]
    assert len(keepers) == 2 * read("matches").shape[0]
    assert keepers.player.str.startswith("E ").all()     # the fixture's designated keepers


def test_expected_runs_monotone(data):
    _, read = data
    er = read("expected_runs").pivot(index="balls_left", columns="wickets_lost", values="exp_runs")
    assert (er.diff(axis=0).iloc[1:] >= -1e-9).all().all()     # more balls left -> more runs
    assert (er.diff(axis=1).iloc[:, 1:] <= 1e-9).all().all()   # more wickets down -> fewer runs


def test_explorer_rejects_injection():
    sql, params, _, _ = build_sql({"dataset": "batting", "group_by": ["player; drop table x"],
                                   "metrics": ["runs"], "sort": "runs; drop", "filters": {"player": "x' or 1=1"}})
    assert "drop" not in sql.lower()
    assert params["f_player"] == "%x' or 1=1%"
    with pytest.raises(HTTPException):
        build_sql({"dataset": "pg_catalog"})


def test_release_fingerprint_ignores_repacking(tmp_path):
    import zipfile
    from etl.source_check import content_sha256, describe
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    with zipfile.ZipFile(a, "w") as z:
        z.writestr(zipfile.ZipInfo("1.json", (2024, 1, 1, 0, 0, 0)), '{"info": {"dates": ["2024-04-01"]}}')
        z.writestr("README.txt", "built today")
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("1.json", (2025, 6, 1, 0, 0, 0)), '{"info": {"dates": ["2024-04-01"]}}')
        z.writestr("README.txt", "built tomorrow")
    assert content_sha256(a) == content_sha256(b)
    assert describe(a)["matches"] == 1 and describe(a)["latest_match"] == "2024-04-01"
