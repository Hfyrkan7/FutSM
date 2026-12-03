"""Compare prior goals and prior shot xG in a 90-minute tournament forecast."""
import argparse
import json
from collections import defaultdict
from datetime import date
from math import exp
from pathlib import Path

from scripts.t1_opponent_trial import scores
from types import SimpleNamespace


def evaluate(matches_file, events_dir):
    history = defaultdict(list)
    losses = defaultdict(list)
    for game in sorted(json.loads(matches_file.read_bytes()), key=lambda g: (g['match_date'], g['match_id'])):
        day = date.fromisoformat(game['match_date'])
        teams = [game[side][side + '_name'] for side in ('home_team', 'away_team')]
        past = [[r for d, r in history[t] if d < day] for t in teams]
        rates = {}
        if game['competition_stage']['name'] != 'Group Stage' and all(past):
            for field in ('goals', 'xg'):
                rates[field] = [(sum(row[field][0] for row in own) + sum(row[field][1] for row in opp) + 1)
                                / (len(own) + len(opp) + 1) for own, opp in (past, past[::-1])]
        actual = {t: {'goals': 0, 'xg': 0.} for t in teams}
        records = json.loads((events_dir / f"{game['match_id']}.json").read_bytes())
        for event in records:
            if event['period'] not in (1, 2):
                continue
            actor = actual[event['team']['name']]
            if event['type']['name'] == 'Shot':
                actor['xg'] += event['shot']['statsbomb_xg']
                actor['goals'] += event['shot']['outcome']['name'] == 'Goal'
            elif event['type']['name'] == 'Own Goal For':
                actor['goals'] += 1
        a, b = (actual[t]['goals'] for t in teams)
        if not any(e['period'] in (3, 4, 5) for e in records):
            if [a,b] != [game['home_score'], game['away_score']]:
                raise ValueError(f"Score mismatch for {game['match_id']}")
        for field, pair in rates.items():
            ll, brier = scores(pair, SimpleNamespace(hg=a, ag=b))
            total = sum(pair)
            under = exp(-total) * (1 + total + total**2 / 2)
            losses[field].append((ll, brier, (under - int(a+b <= 2))**2))
        for t, opp in (teams, teams[::-1]):
            history[t].append((day, {k: (v, actual[opp][k]) for k,v in actual[t].items()}))
    return {field: dict(matches=len(rows), **dict(zip(('log_loss','brier','under25_brier'),
                        (sum(x)/len(x) for x in zip(*rows))))) for field,rows in losses.items()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('matches_file', type=Path)
    parser.add_argument('events_dir', type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.matches_file, args.events_dir), indent=2))
