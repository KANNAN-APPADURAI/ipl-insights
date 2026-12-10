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
    manifest = build(str(z), str(d / "data"), 2018)
    read = lambda t: pd.read_csv(d / "data" / f"{t}.csv.gz")  # noqa: E731
    return manifest, read


def test_seasons_and_renames(data):
    manifest, read = data
    assert manifest["seasons"] == [2018, 2019]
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
