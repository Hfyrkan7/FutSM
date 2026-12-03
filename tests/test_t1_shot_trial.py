from datetime import date, datetime, time, timedelta

import pytest

from scripts.t1_opponent_trial import Match, TR
from scripts.t1_shot_trial import identity, read_shots, run, shot_rates


def inputs():
    games = []
    shots = {}
    for i in range(6):
        day = date(2026, 8, 1) + timedelta(days=i)
        h, a = ("A", "B") if i % 2 == 0 else ("B", "A")
        hg, ag = (2, 1) if h == "A" else (1, 2)
        m = Match(str(i), day, h, a, hg, ag, datetime.combine(day, time.max, TR))
        games.append(m)
        shots[identity(m)] = (hg, ag), ((10, 5, 4, 1) if h == "A" else (5, 10, 1, 4))
    return games, shots


def test_attack_and_concessions_follow_target_side():
    games, shots = inputs()
    r = shot_rates(games[:-1], games[-1], shots, (1, 2))
    assert r["form_plus_shots"] == pytest.approx((1, 2))
    assert r["form_plus_on_target"] == pytest.approx((0.8, 2.2))
    assert r["form_plus_both"] == pytest.approx((0.9, 2.1))


def test_target_stats_do_not_leak_and_missing_history_excludes_all_models():
    games, shots = inputs()
    key = identity(games[-1])
    market = {key: (0.25, 0.25, 0.5)}
    before = run(games, shots, market)
    assert before["eligible_ids"] == ["5"]
    shots[key] = shots[key][0], (None, None, None, None)
    assert run(games, shots, market) == before
    del shots[identity(games[0])]
    report = run(games, shots, market)
    assert report["metrics"] == {}
    assert report["excluded"]["missing_history_stats_or_market"] == 1


def test_zero_missing_and_inconsistent_on_target():
    header = b"Div,Date,HomeTeam,AwayTeam,FTR,FTHG,FTAG,HS,AS,HST,AST\n"
    row = b"T1,01/08/2026,A,B,D,0,0,0,2,0,"
    assert next(iter(read_shots(header + row).values()))[1] == (0, 2, 0, None)
    with pytest.raises(ValueError, match="exceeds total"):
        read_shots(header + row + b"3")
