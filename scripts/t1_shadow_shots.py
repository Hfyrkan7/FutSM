"""Create a separate pre-kickoff shadow record from an existing T1 form pilot and a local season CSV."""
import argparse
import csv
import hashlib
import io
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from scripts.t1_opponent_trial import Match, TR, poisson
from scripts.t1_shot_trial import identity, read_shots, shot_rates

ALIASES = {'Galatasaray': 'Galatasaray', 'Çaykur Rizespor': 'Rizespor',
           'FENERBAHÇE A.Ş.': 'Fenerbahce', 'TÜMOSAN KONYASPOR': 'Konyaspor',
           'AMED SPORTİF FAALİYETLER': 'Amedspor', 'SAMSUNSPOR A.Ş.': 'Samsunspor',
           'BEŞİKTAŞ A.Ş.': 'Besiktas', 'TRABZONSPOR A.Ş.': 'Trabzonspor',
           'KOCAELİSPOR': 'Kocaelispor', 'ERZURUMSPOR FK': 'Erzurumspor',
           'KASIMPAŞA A.Ş.': 'Kasimpasa'}


def build(pilot, raw, now):
    f = pilot['fixture']
    cutoff = datetime.fromisoformat(f['scheduled'])
    if now >= cutoff or now < datetime.fromisoformat(pilot['generated_at']):
        raise ValueError('Outside prospective recording window')
    if f['league'] != 'T1' or not date(2026, 7, 1) <= cutoff.date() < date(2027, 7, 1):
        raise ValueError('Expected T1 2026/27')
    slots = list(csv.DictReader(io.StringIO(pilot['input_csv'])))
    teams = [f['home'], f['away']]
    shots = read_shots(raw)
    prior = []
    for (day, home, away), (goals, _) in sorted(shots.items()):
        if not date(2026, 7, 1) <= day < now.astimezone(TR).date():
            raise ValueError('Season CSV contains a result outside the permitted history')
        prior.append(Match('', day, home, away, *goals, now))
    missing = []
    mismatch = False
    for team in teams:
        expected = set()
        for row in (r for r in slots if r['team'] == team):
            key = date.fromisoformat(row['date']), ALIASES[row['home']], ALIASES[row['away']]
            expected.add(key)
            if key not in shots or None in shots[key][1]:
                missing.append(row['match_id'])
            if key in shots and shots[key][0] != (int(row['hg']), int(row['ag'])):
                raise ValueError('Conflicting score: ' + row['match_id'])
        if len(expected) != 5:
            raise ValueError('Invalid five-match window')
        actual = [identity(m) for m in prior if ALIASES[team] in (m.home, m.away)][-5:]
        mismatch |= set(actual) != expected
    report = dict(fixture=f['id'], observed_utc=now.isoformat(),
                  csv_sha256=hashlib.sha256(raw).hexdigest(), league_matches=len(prior),
                  missing_slots=missing, windows_match=not mismatch)
    if missing or mismatch:
        return dict(report, status='insufficient_evidence')
    target = Match(f['id'], cutoff.date(), ALIASES[teams[0]], ALIASES[teams[1]], 0, 0, now)
    variants = shot_rates(prior, target, shots, pilot['expected_goals'])
    if not variants:
        return dict(report, status='insufficient_conversion_data')
    rates = variants['form_plus_both']
    p = [0., 0., 0.]
    home, away = map(poisson, rates)
    for i, a in enumerate(home):
        for j, b in enumerate(away):
            p[0 if i > j else 1 if i == j else 2] += a*b
    return dict(report, status='no_signal', model='form_plus_both_v1',
                baseline=pilot['probabilities'], expected_goals=rates,
                probabilities=[x/sum(p) for x in p])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('journal', 'season_csv', 'output_dir'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--fixture', required=True)
    parser.add_argument('--source', required=True)
    args = parser.parse_args()
    with closing(sqlite3.connect(args.journal.resolve().as_uri()+'?mode=ro', uri=True)) as con:
        row = con.execute("SELECT evidence, hash FROM events WHERE fixture=? AND kind='analiz'",
                          (args.fixture,)).fetchone()
    if row is None:
        raise ValueError('Missing baseline record')
    pilot = json.loads(row[0])
    if pilot['fixture']['id'] != args.fixture or not args.fixture.startswith('TFF-') or not args.fixture[4:].isdigit():
        raise ValueError('Invalid fixture identity')
    raw = args.season_csv.read_bytes()
    report = build(pilot, raw, datetime.now(timezone.utc))
    report.update(baseline_event_hash=row[1], source=args.source)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report['status'] != 'no_signal':
        return
    args.output_dir.mkdir(exist_ok=True, parents=True)
    dest = args.output_dir / (args.fixture + '_shadow_shots.json')
    with tempfile.NamedTemporaryFile(dir=args.output_dir, delete=False) as tmp:
        path = Path(tmp.name)
    try:
        report['csv_evidence'] = raw.decode('utf-8-sig')
        path.write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
        if datetime.now(timezone.utc) >= datetime.fromisoformat(pilot['fixture']['scheduled']):
            raise ValueError('Kickoff cutoff reached')
        os.link(path, dest)
    finally:
        path.unlink()


if __name__ == '__main__':
    main()
