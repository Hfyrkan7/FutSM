import csv
import io
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone

import pytest

from scripts.t1_shadow_shots import build, main, verified_baseline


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



def make_journal(path, pilot):
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY, fixture, kind, ts, payload, evidence, prev, hash)")
    prev = '0' * 64
    for op, body in [('oran', b'quote'), ('analiz', json.dumps(pilot).encode())]:
        fields = [prev, 'TFF-1', op, pilot['generated_at'], '{}', hashlib.sha256(body).hexdigest()]
        digest = hashlib.sha256(json.dumps(fields, separators=(',', ':')).encode()).hexdigest()
        con.execute("INSERT INTO events VALUES(NULL,?,?,?,?,?,?,?)",
                    ('TFF-1', op, fields[3], '{}', body, prev, digest))
        prev = digest
    con.commit()
    return con


def test_shadow_rejects_modified_earlier_event(tmp_path):
    p, _, _ = case()
    con = make_journal(tmp_path / 'journal', p)
    try:
        assert verified_baseline(con, 'TFF-1')[0] == p
        con.execute("UPDATE events SET evidence=? WHERE kind='oran'", (b'changed',))
        with pytest.raises(ValueError, match='chain'):
            verified_baseline(con, 'TFF-1')
    finally:
        con.close()


def test_cli_preserves_evidence_bytes_and_first_record(tmp_path, monkeypatch):
    p, raw, now = case()

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr('scripts.t1_shadow_shots.datetime', FixedClock)
    db, season, dest = tmp_path/'db', tmp_path/'T1.csv', tmp_path/'out'
    make_journal(db, p).close()
    raw = b'\xef\xbb\xbf' + raw
    season.write_bytes(raw)
    monkeypatch.setattr(sys, 'argv', ['shadow', str(db), str(season), str(dest),
                                     '--fixture', 'TFF-1', '--source', 'test'])
    main()
    file = dest / 'TFF-1_shadow_shots.json'
    original = file.read_bytes()
    record = json.loads(original)
    assert record['csv_evidence'].encode() == raw
    assert hashlib.sha256(raw).hexdigest() == record['csv_sha256']
    with pytest.raises(FileExistsError):
        main()
    assert file.read_bytes() == original
