from datetime import date
import pytest
from scripts.t1_weekly_targets import market, timestamp, targets, evaluate, profiles, matchup

def test_independent_targets_and_evaluation():
    model=targets(dict(lambda_home=1,lambda_away=2,p1=.2,px=.3,p2=.5,btts=.55),dict(over25=.7))
    assert model['most_likely_scores']==[[0,1],[0,2],[1,1],[1,2]]
    now=timestamp('2026-12-04T11:00:00Z')
    row=dict(over_odds=2,under_odds=2,observed_at=now.isoformat(),kickoff='2026-12-04T17:00:00Z',
             source='test',market='FT_OU_2.5')
    q=market(row,now)
    result=dict(ft_home=2,ft_away=1,status='final')
    score=evaluate(model,q,result)
    assert score['market_over25_brier']==.25
    assert score['over25_brier']==pytest.approx(.09)
    assert evaluate(model,None,result)['over25_brier']==score['over25_brier']
    for change in [dict(observed_at='2026-12-04T12:00:00Z'),dict(market='1X2'),dict(under_odds='nan')]:
        with pytest.raises(ValueError):
            market(dict(row,**change),now)
    with pytest.raises(ValueError):
        evaluate(model,None,dict(result,status='live'))

def test_context_uses_prior_games_and_preserves_missing():
    rows=[dict(date=f'2026-11-{d:02}',home='A',away='B',home_shots='10',away_shots='8',
               home_target='0',away_target='',home_corners='3',away_corners='4') for d in range(1,7)]
    context=profiles(rows,date(2026,11,6))
    assert context==profiles(rows[:5],date(2026,11,6))
    assert matchup(context['A'],context['B'])['shots']['difference']==0
    assert matchup(context['B'],context['A'])['target'] is None
