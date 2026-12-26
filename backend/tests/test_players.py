from app.players import assign_tiers, min_matches, role_of


def player(name, matches=10, faced=200, bowled=0, bat=0.0, bowl=0.0):
    return {"player": name, "matches": matches, "balls_faced": faced, "balls_bowled": bowled,
            "bat_impact": bat, "bowl_impact": bowl}


def test_roles_follow_workload():
    assert role_of(10, 250, 0) == "batsman"
    assert role_of(10, 250, 30) == "batsman"      # part-time bowler
    assert role_of(10, 30, 220) == "bowler"
    assert role_of(10, 150, 180) == "allrounder"
    assert role_of(10, 0, 0) == "batsman"


def test_tiers_are_ranked_within_each_role():
    rows = [player(f"bat{i:02d}", bat=100 - i) for i in range(20)]
    rows.append(player("bowler", faced=10, bowled=200, bat=-50, bowl=5))
    rows.append(player("newcomer", matches=2, faced=60, bat=500))
    out = {p["player"]: p for p in assign_tiers(rows, 6)}
    tiers = [out[f"bat{i:02d}"]["tier"] for i in range(20)]
    assert tiers == ["S"] + ["A"] * 2 + ["B"] * 4 + ["C"] * 5 + ["D"] * 5 + ["E"] * 3
    assert (out["bowler"]["tier"], out["bowler"]["rank"], out["bowler"]["of"]) == ("S", 1, 1)
    assert out["bowler"]["rating"] == 0.25          # batting is not held against a bowler
    assert out["newcomer"]["tier"] is None


def test_minimum_matches_scales_with_the_range():
    assert (min_matches(0.1), min_matches(1), min_matches(12)) == (3, 6, 20)
