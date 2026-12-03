"""Chronological xT and VAEP research trial on a local StatsBomb tournament."""
import argparse
import contextlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from socceraction import spadl, xthreat
from socceraction.data.statsbomb import StatsBombLoader
from socceraction.spadl.statsbomb import convert_to_actions
from socceraction.vaep import VAEP, features, formula


def evaluate(match_file, data_root):
    games = sorted(json.loads(match_file.read_bytes()), key=lambda m: (m['match_date'], m['kick_off']))
    loader = StatsBombLoader(getter='local', root=str(data_root))
    vaep = VAEP(xfns=[features.actiontype_onehot, features.result_onehot,
                      features.startlocation, features.endlocation, features.team])
    train, test = [], []
    for m in games:
        game_id = m['match_id']
        home = m['home_team']['home_team_id']
        events = loader.events(game_id)
        actions = convert_to_actions(events[events.period_id <= 4].copy(), home)
        game = pd.Series({'home_team_id': home})
        row = (m['match_date'], actions, spadl.play_left_to_right(actions.copy(), home),
               vaep.compute_features(game, actions), vaep.compute_labels(game, actions))
        (train if m['competition_stage']['name'] == 'Group Stage' else test).append(row)
    if max(row[0] for row in train) >= min(row[0] for row in test):
        raise ValueError('Group and knockout date ranges overlap')
    with contextlib.redirect_stdout(sys.stderr):
        xt = xthreat.ExpectedThreat(l=12, w=8).fit(pd.concat([r[2] for r in train]))
    X = pd.concat([r[3] for r in train])
    labels = pd.concat([r[4] for r in train])
    models = {label: make_pipeline(StandardScaler(), LogisticRegression(max_iter=500)).fit(X, labels[label])
              for label in ('scores', 'concedes')}
    briers = {label: [] for label in models}
    benchmarks = {label: [] for label in models}
    valued = xt_valued = 0
    for _, actions, directed, inputs, outcomes in test:
        xt_valued += int(np.isfinite(xt.rate(directed)).sum())
        prob = {}
        for label, model in models.items():
            pred = model.predict_proba(inputs)[:, 1]
            prob[label] = pd.Series(pred, index=actions.index)
            briers[label].extend((outcomes[label] - pred) ** 2)
            benchmarks[label].extend((outcomes[label] - labels[label].mean()) ** 2)
        values = formula.value(spadl.add_names(actions), prob['scores'], prob['concedes'])
        if not np.isfinite(values.vaep_value).all():
            raise ValueError('Nonfinite action valuation')
        valued += len(values)
    return dict(group_games=len(train), knockout_games=len(test), train_actions=len(labels),
                knockout_actions=valued, xt_valued_moves=xt_valued,
                brier={k: float(np.mean(v)) for k,v in briers.items()},
                group_frequency_brier={k: float(np.mean(v)) for k,v in benchmarks.items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('match_file', type=Path)
    parser.add_argument('data_root', type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.match_file, args.data_root), indent=2))
