"""Run the frozen shot diagnostic on development seasons only (module entry point)."""
import argparse
import csv
import hashlib
import io
import json
from datetime import datetime, time
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from scripts.t1_opponent_trial import Match, TR, archive_market
from scripts.t1_shot_trial import read_shots, run

SEASONS = ('1718', '1819', '1920', '2021', '2122', '2223', '2324')


def season_trial(season, raw, protected, directory):
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    clean = io.StringIO()
    writer = csv.DictWriter(clean, reader.fieldnames)
    writer.writeheader()
    matches = []
    excluded = set()
    for row in reader:
        if not row['HomeTeam'] and not row['AwayTeam']:
            continue
        value = row['Date']
        day = datetime.strptime(value, '%d/%m/%y' if len(value.split('/')[-1]) == 2 else '%d/%m/%Y').date()
        h, a = row['HomeTeam'], row['AwayTeam']
        hg, ag = int(row['FTHG']), int(row['FTAG'])
        key = (day.isoformat(), h, a, hg, ag)
        if key in protected:
            excluded.add(key)
            continue
        if row['Div'] != 'T1' or row['FTR'] != ('H' if hg > ag else 'A' if hg < ag else 'D'):
            raise ValueError(f'Fixture identity or score mismatch: {key}')
        row['Date'] = day.strftime('%d/%m/%Y')
        writer.writerow(row)
        matches.append(Match('|'.join(key[:3]), day, h, a, hg, ag, datetime.combine(day, time.max, TR)))
    csv_path = directory / 'T1.csv'
    csv_path.write_text(clean.getvalue(), encoding='utf-8')
    result = run(matches, read_shots(csv_path.read_bytes()), archive_market(csv_path))
    result.update(season=season, csv_sha256=hashlib.sha256(raw).hexdigest(),
                  matches=len(matches), protected=len(excluded))
    assert len(result['eligible_ids']) + sum(result['excluded'].values()) == len(matches)
    return result, excluded


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('bundle', type=Path)
    p.add_argument('protected_json', type=Path)
    args = p.parse_args()
    protected = set(map(tuple, json.loads(args.protected_json.read_bytes())))
    found = set()
    reports = []
    with ZipFile(args.bundle) as bundle, TemporaryDirectory() as tmp:
        for season in SEASONS:
            with ZipFile(io.BytesIO(bundle.read(season + '.zip'))) as inner:
                report, excluded = season_trial(season, inner.read('T1.csv'), protected, Path(tmp))
            reports.append(report)
            found.update(excluded)
    if len(protected) != 29 or found != protected:
        raise ValueError('Protected fixture manifest mismatch')
    for report in reports:
        ids = report.pop('eligible_ids')
        report['n'] = len(ids)
        report['cohort_sha256'] = hashlib.sha256('\n'.join(ids).encode()).hexdigest()
    n = sum(r['n'] for r in reports)
    weighted = {model: {metric: sum(r['n'] * r['metrics'][model][metric] for r in reports) / n
                        for metric in ('log_loss', 'brier')}
                for model in reports[0]['metrics']}
    print(json.dumps(dict(seasons=reports, matched=n, weighted=weighted), indent=2))


if __name__ == '__main__':
    main()
