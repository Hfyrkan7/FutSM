"""Frozen three-outcome Elo comparator. Run as python -m scripts.t1_elo_trial evidence.csv."""
import argparse
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, time
from pathlib import Path
from statistics import mean

from scripts.t1_opponent_trial import TR, goal_rates, probability_scores, read_matches, scores

PARAMETERS = dict(initial_rating=1500, home_advantage=60, k=20, draw_weight=0.7)


def probabilities(home, away):
    strength = 10 ** ((home + PARAMETERS['home_advantage'] - away) / 400)
    draw = PARAMETERS['draw_weight'] * math.sqrt(strength)
    total = strength + draw + 1
    return [strength / total, draw / total, 1 / total]


def predict(history, target):
    cutoff = datetime.combine(target.day, time.min, TR)
    ratings = defaultdict(lambda: PARAMETERS['initial_rating'])
    for m in sorted(history, key=lambda row: (row.day, row.key)):
        if m.day >= target.day or m.public >= cutoff:
            continue
        win, draw, _ = probabilities(ratings[m.home], ratings[m.away])
        actual = 1 if m.hg > m.ag else 0.5 if m.hg == m.ag else 0
        update = PARAMETERS['k'] * (actual - win - draw / 2)
        ratings[m.home] += update
        ratings[m.away] -= update
    return probabilities(ratings[target.home], ratings[target.away])


def evaluate(matches):
    losses = defaultdict(list)
    for m in matches:
        _, rates = goal_rates(matches, m)
        if rates:
            losses['elo'].append(probability_scores(predict(matches, m), m))
            for name, pair in rates.items():
                losses[name].append(scores(pair, m))
    return {name: dict(matches=len(rows), log_loss=mean(x for x, _ in rows),
                       brier=mean(y for _, y in rows)) for name, rows in losses.items()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence_csv', type=Path)
    parser.add_argument('--season-start', type=int, default=2026)
    args = parser.parse_args()
    raw = args.evidence_csv.read_bytes()
    print(json.dumps(dict(input_sha256=hashlib.sha256(raw).hexdigest(), parameters=PARAMETERS,
                          metrics=evaluate(read_matches(raw, args.season_start))), indent=2))
