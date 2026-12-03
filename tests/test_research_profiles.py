from dataclasses import replace
from datetime import date, datetime, time

import pytest
from scripts.FutSM_Cift_Kaynak_Pilot import action_profiles
from scripts.t1_elo_trial import predict, probabilities
from scripts.t1_opponent_trial import Match, TR


def event(idx, team, kind, **fields):
    return dict(index=idx, period=1, possession=idx, possession_team={'name': team},
                team={'name': team}, type={'name': kind}, timestamp=f'00:00:{idx:02}',
                play_pattern={'name': 'Regular Play'}, **fields)


def test_profiles_respect_actor_period_restarts_and_missing_xg():
    p = event(1, 'A', 'Pass', location=[72, 20],
              **{'pass': {'end_location': [81, 25], 'outcome': {'name': 'Incomplete'}}})
    gain = event(2, 'B', 'Carry', location=[78, 22], carry={'end_location': [82, 20]})
    regain = event(3, 'A', 'Shot', shot={'statsbomb_xg': 0.2})
    other = dict(event(4, 'B', 'Shot', shot={}), possession=3, possession_team={'name': 'A'})
    restart = dict(event(5, 'B', 'Shot', shot={}), play_pattern={'name': 'From Corner'})
    shootout = dict(event(6, 'A', 'Shot', shot={}), period=5)
    profiles = action_profiles([shootout, restart, other, regain, gain, p])
    assert profiles['A']['completed_pass_entries'] == 0
    assert profiles['A']['median_regain_seconds'] == 1
    assert profiles['A']['gains_with_shot_within_10s'] == 1
    assert profiles['B']['carry_entries'] == 1
    assert profiles['B']['shots'] == 2 and profiles['B']['shots_with_xg'] == 0
    assert profiles['B']['corner_or_free_kick_possession_shots'] == 1
    assert profiles['A']['shots'] == 1
    assert action_profiles([{'team': {'name':'A'}}]) is None
    with pytest.raises(ValueError):
        action_profiles([p, p])


def test_elo_uses_published_prior_results_only():
    day = date(2026, 8, 3)
    target = Match('3', day, 'A', 'B', 0, 0, datetime.combine(day, time.max, TR))
    past = replace(target, key='1', day=date(2026, 8, 1), hg=2,
                   public=datetime(2026, 8, 2, tzinfo=TR))
    late = replace(past, public=datetime.combine(day, time.min, TR))
    assert predict([late, target], target) == probabilities(1500, 1500)
    known = predict([past], target)
    assert sum(known) == pytest.approx(1)
    assert known[0] > probabilities(1500, 1500)[0]
    assert predict([past, replace(target, hg=9)], target) == known
