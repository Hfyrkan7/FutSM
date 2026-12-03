"""Frozen rolling-history diagnostic on two reserved T1 seasons (not formal acceptance)."""
import argparse
import csv
import hashlib
import io
import json
import random
from collections import defaultdict
from datetime import date, datetime, time
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from scripts.t1_shot_seasons import season_trial
from scripts.t1_opponent_trial import Match, TR, goal_rates, scores
from scripts.t1_shot_trial import read_shots, shot_rates


def evaluate(bundle, guards):
    seasons = []
    blocks = defaultdict(list)
    models = ('form', 'form_plus_both', 'archive_market_proxy')
    with ZipFile(bundle) as archive, TemporaryDirectory() as tmp:
        for season in ('2425', '2526'):
            with ZipFile(io.BytesIO(archive.read(season + '.zip'))) as inner:
                report, _ = season_trial(season, inner.read('T1.csv'), guards, Path(tmp))
            ids = report.pop('eligible_ids')
            selected = set(ids)
            assert len(selected) == len(ids)
            report.update(n=len(ids), cohort_sha256=hashlib.sha256('\n'.join(ids).encode()).hexdigest())
            report['metrics'] = {k: report['metrics'][k] for k in models}
            seasons.append(report)
            path = Path(tmp) / 'T1.csv'
            shots = read_shots(path.read_bytes())
            history = []
            for row in csv.DictReader(io.StringIO(path.read_text(encoding='utf8'))):
                day = datetime.strptime(row['Date'], '%d/%m/%Y').date()
                h, a = row['HomeTeam'], row['AwayTeam']
                key = '|'.join((day.isoformat(), h, a))
                history.append(Match(key, day, h, a, int(row['FTHG']), int(row['FTAG']),
                                     datetime.combine(day, time.max, TR)))
            history.sort(key=lambda m: (m.day, m.key))
            for m in history:
                if m.key not in selected:
                    continue
                form = goal_rates(history, m)[1]['form']
                adjusted = shot_rates([g for g in history if g.day < m.day], m, shots, form)['form_plus_both']
                blocks[m.day.isocalendar()[:2]].append(scores(adjusted, m)[0] - scores(form, m)[0])
    n = sum(s['n'] for s in seasons)
    pooled = {k: {metric: sum(s['n'] * s['metrics'][k][metric] for s in seasons)/n
                  for metric in ('log_loss', 'brier')} for k in models}
    totals = [(sum(v), len(v)) for v in blocks.values()]
    assert sum(c for _, c in totals) == n
    delta = pooled['form_plus_both']['log_loss'] - pooled['form']['log_loss']
    assert abs(sum(t for t, _ in totals)/n - delta) < 1e-10
    rng = random.Random(718)
    samples = []
    for _ in range(2000):
        draw = rng.choices(totals, k=len(totals))
        samples.append(sum(t for t, _ in draw)/sum(c for _, c in draw))
    samples.sort()
    return dict(mode='rolling_calendar_diagnostic', seasons=seasons, matched=n, weighted=pooled,
                weeks=len(totals), paired_log_loss_delta=delta, bootstrap95=[samples[49], samples[1949]])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('protected_json', type=Path)
    args = parser.parse_args()
    guards = set(map(tuple, json.loads(args.protected_json.read_bytes())))
    print(json.dumps(evaluate(args.bundle, guards), indent=2))
