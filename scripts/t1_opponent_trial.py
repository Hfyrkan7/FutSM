"""Read-only T1 2026/27 score-model comparison using documented result bounds."""
import argparse
import csv
import hashlib
import io
import json
import math
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from src.evaluation import match_score_vectors


TR = timezone(timedelta(hours=3))
PRIOR = 5  # Fixed pseudo-match count for shrinking small home/away samples.


@dataclass(frozen=True)
class Match:
    key: str
    day: date
    home: str
    away: str
    hg: int
    ag: int
    public: datetime


def read_matches(raw, season_start=2026):
    rows = []
    ids = set()
    appearances = set()
    for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        day = date.fromisoformat(r['date'])
        public = datetime.fromisoformat(r['result_public_by_utc'].replace('Z', '+00:00'))
        h, a = r['home'].strip(), r['away'].strip()
        m = Match(r['tff_id'], day, h, a, int(r['hg']), int(r['ag']), public)
        if (not m.key.isdigit() or m.key in ids or not h or not a or h == a
                or not date(season_start, 7, 1) <= day < date(season_start + 1, 7, 1)
                or min(m.hg, m.ag) < 0 or public.utcoffset() is None
                or public.astimezone(TR).date() < day
                or (day, h) in appearances or (day, a) in appearances):
            raise ValueError(f'Invalid or duplicate match: {m.key}')
        ids.add(m.key)
        appearances.update(((day, h), (day, a)))
        rows.append(m)
    return sorted(rows, key=lambda m: (m.day, m.key))


def goal_rates(history, target):
    cut = datetime.combine(target.day, time.min, TR)
    played = [m for m in history if m.day < target.day]
    last = [[m for m in played if team in (m.home, m.away)][-5:]
            for team in (target.home, target.away)]
    if any(len(window) < 5 for window in last):
        return 'short_history', None
    if any(m.public >= cut for window in last for m in window):
        return 'missing_evidence', None
    pairs = []
    for team, window in zip((target.home, target.away), last):
        pairs.append([(m.hg, m.ag) if team == m.home else (m.ag, m.hg) for m in window])
    h, a = pairs
    form = ((sum(x for x, _ in h) + sum(y for _, y in a) + 1) / 11,
            (sum(x for x, _ in a) + sum(y for _, y in h) + 1) / 11)
    known = [m for m in played if m.public < cut]
    rates = []
    for side in ('home', 'away'):
        # Index scorer and defender for the same scoring direction throughout.
        games = [(m.home, m.away, m.hg) if side == 'home' else (m.away, m.home, m.ag)
                 for m in known]
        mu = (sum(g for _, _, g in games) + 1) / (len(games) + 1)
        attack, defence = defaultdict(list), defaultdict(list)
        for scorer, defender, goals in games:
            attack[scorer].append(goals)
            defence[defender].append(goals)
        scorer, defender = ((target.home, target.away) if side == 'home'
                            else (target.away, target.home))
        def ratio(observed, expected):
            return (sum(observed) + PRIOR * mu) / (expected + PRIOR * mu)
        def opponent_rate(sample, goals):
            # Leave the match being adjusted out of its opponent's profile.
            return (sum(sample) - goals + PRIOR * mu) / (len(sample) - 1 + PRIOR)
        baseline = mu * ratio(attack[scorer], len(attack[scorer]) * mu) * ratio(
            defence[defender], len(defence[defender]) * mu)
        expected_for = sum(opponent_rate(defence[d], g) for s, d, g in games if s == scorer)
        expected_against = sum(opponent_rate(attack[s], g) for s, d, g in games if d == defender)
        adjusted = mu * ratio(attack[scorer], expected_for) * ratio(defence[defender], expected_against)
        rates.append((baseline, adjusted))
    return 'eligible', dict(form=form, venue=tuple(v for v, _ in rates),
                            opponent=tuple(v for _, v in rates))


def poisson(rate):
    mass = [math.exp(-rate)]
    while 1 - sum(mass) > 1e-12:
        mass.append(mass[-1] * rate / len(mass))
    return mass


def scores(rates, m):
    home, away = map(poisson, rates)
    p = [0., 0., 0.]
    for i, x in enumerate(home):
        for j, y in enumerate(away):
            p[0 if i > j else 1 if i == j else 2] += x*y
    p = [x / sum(p) for x in p]
    return probability_scores(p, m)


def probability_scores(p, m):
    outcome = "1" if m.hg > m.ag else "X" if m.hg == m.ag else "2"
    row = match_score_vectors([outcome], [p])[0]
    return row["log_loss"], row["brier_score"]


def archive_market(path):
    result = {}
    with path.open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            if row['Div'] != 'T1' or row['FTR'] not in ('H', 'D', 'A'):
                continue
            key = (datetime.strptime(row['Date'], '%d/%m/%Y').date(), row['HomeTeam'], row['AwayTeam'])
            if key in result:
                raise ValueError(f'Duplicate market row: {key}')
            odds = [float(row[k]) if row[k] else 0 for k in ('B365H', 'B365D', 'B365A')]
            if all(math.isfinite(v) and v > 1 for v in odds):
                inverse = [1 / v for v in odds]
                result[key] = [v / sum(inverse) for v in inverse]
    return result


def compare(matches, market=None):
    counts = defaultdict(int)
    losses = defaultdict(list)
    for m in matches:
        reason, rates = goal_rates(matches, m)
        key = (m.day, m.home, m.away)
        if rates and market is not None and key not in market:
            counts['missing_market'] += 1
            continue
        counts[reason] += 1
        if rates:
            if market is not None:
                losses['archive_market_proxy'].append(probability_scores(market[key], m))
            for name, pair in rates.items():
                losses[name].append(scores(pair, m))
    return dict(counts=dict(counts), metrics={
        name: dict(log_loss=sum(x for x, _ in values)/len(values),
                   brier=sum(y for _, y in values)/len(values))
        for name, values in losses.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence_csv', type=Path)
    parser.add_argument('--calendar-diagnostic', action='store_true',
                        help='Also compare under an assumed next-calendar-day result availability.')
    parser.add_argument('--market-csv', type=Path, help='Optional same-season Football-Data T1.csv')
    args = parser.parse_args()
    market = archive_market(args.market_csv) if args.market_csv else None
    raw = args.evidence_csv.read_bytes()
    matches = read_matches(raw)
    report = {'documented': compare(matches, market)}
    if args.market_csv:
        report['market_sha256'] = hashlib.sha256(args.market_csv.read_bytes()).hexdigest()
    if args.calendar_diagnostic:
        assumed = [replace(m, public=datetime.combine(m.day, time.max, TR)) for m in matches]
        report['calendar_assumption_only'] = compare(assumed, market)
    print(json.dumps(dict(input_sha256=hashlib.sha256(raw).hexdigest(),
                          **report), indent=2))
