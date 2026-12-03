import csv
import io
from datetime import datetime, timezone

import pytest

from scripts.t1_shadow_shots import build


def case():
    now = datetime(2026, 12, 3, tzinfo=timezone.utc)
    text = io.StringIO()
    w = csv.writer(text)
    w.writerow('team date match_id home away hg ag'.split())
    raw = 'Div,Date,HomeTeam,AwayTeam,FTR,FTHG,FTAG,HS,AS,HST,AST\n'
    for day in range(1, 6):
        for team in ('Galatasaray', 'Çaykur Rizespor'):
            w.writerow([team, f'2026-11-{day:02}', str(day), 'Galatasaray', 'Çaykur Rizespor', 2, 1])
        raw += f'T1,{day:02}/11/2026,Galatasaray,Rizespor,H,2,1,10,5,3,2\n'
    f = dict(id='TFF-1', home='Galatasaray', away='Çaykur Rizespor', league='T1',
             scheduled='2026-12-04T17:00:00+00:00')
    pilot = dict(fixture=f, input_csv=text.getvalue(), generated_at=now.isoformat(),
                 expected_goals=[2, 1], probabilities=[0.6, 0.2, 0.2])
    return pilot, raw.encode(), now


def test_shadow_complete_and_missing():
    p, raw, now = case()
    result = build(p, raw, now)
    assert result['status'] == 'no_signal'
    assert sum(result['probabilities']) == pytest.approx(1)
    assert build(p, raw.replace(b',3,2', b',,2'), now)['status'] == 'insufficient_evidence'


def test_shadow_rejects_late_and_conflicting_score():
    p, raw, now = case()
    with pytest.raises(ValueError, match='window'):
        build(p, raw, datetime.fromisoformat(p['fixture']['scheduled']))
    with pytest.raises(ValueError, match='Conflicting score'):
        build(p, raw.replace(b',2,1,10', b',3,1,10'), now)
