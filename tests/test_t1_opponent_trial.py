from dataclasses import replace
from datetime import date, datetime, time, timedelta

from scripts.t1_opponent_trial import Match, TR, compare, goal_rates, scores


def sample():
    start = date(2026, 8, 1)
    matches = []
    for i in range(6):
        day = start + timedelta(days=i)
        matches.append(Match(str(i), day, 'A', 'B', 2, 1, datetime.combine(day, time.max, TR)))
    return matches


def test_no_target_or_future_information():
    games = sample()
    target = games[-1]
    _, original = goal_rates(games, target)
    assert original['form'] == (21/11, 11/11)
    changed = replace(target, hg=0, ag=9)
    future = replace(changed, day=changed.day + timedelta(days=1))
    assert goal_rates(games[:-1] + [changed, future], changed)[1] == original
    assert compare(games)['counts'] == {'short_history': 5, 'eligible': 1}
    for pair in original.values():
        assert min(pair) > 0
        assert all(x >= 0 for x in scores(pair, target))


def test_late_result_is_not_replaced_by_an_older_game():
    games = sample()
    target = games[-1]
    old = replace(games[0], key='old', day=games[0].day - timedelta(days=1))
    late = replace(games[1], public=datetime.combine(target.day, time.min, TR))
    assert goal_rates([old, games[0], late, *games[2:]], target) == ('missing_evidence', None)
