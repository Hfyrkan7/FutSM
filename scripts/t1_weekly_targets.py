"""Weekly T1 shadow report from frozen venue-trial CSVs. Run with python -m scripts.t1_weekly_targets."""
import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import mean

from src.evaluation import match_score_vectors


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def key(row):
    return date.fromisoformat(row['date']), row['home'], row['away']


def timestamp(value):
    t = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if t.utcoffset() is None:
        raise ValueError('Expected timezone-aware timestamp')
    return t


def market(row, prediction_time):
    observed = timestamp(row['observed_at'])
    if not (observed <= prediction_time < timestamp(row['kickoff'])):
        raise ValueError('Quote unavailable at prediction cutoff or prediction after kickoff')
    if not row['source'].strip() or row['market'] != 'FT_OU_2.5':
        raise ValueError('Expected sourced full-time 2.5 quote')
    over, under = (float(row[k]) for k in ('over_odds', 'under_odds'))
    if not all(math.isfinite(o) and o > 1 for o in (over, under)):
        raise ValueError('Invalid decimal odds')
    return dict(row, p_over=under/(under+over))


def profiles(history, cutoff):
    teams = defaultdict(list)
    seen = set()
    fields = ('shots', 'target', 'corners')
    for r in sorted(history, key=lambda r:r['date']):
        if date.fromisoformat(r['date']) >= cutoff:
            continue
        for side, other in [('home','away'), ('away','home')]:
            identity = r['date'], r[side]
            if identity in seen:
                raise ValueError('Duplicate team appearance')
            seen.add(identity)
            data = {}
            for field in fields:
                for role, prefix in [('for',side),('against',other)]:
                    raw = r.get(prefix+'_'+field)
                    value = int(raw) if raw and raw.strip() else None
                    if value is not None and value < 0:
                        raise ValueError('Negative match statistic')
                    data[field+'_'+role] = value
            teams[r[side]].append(data)
    output = {}
    for team, games in teams.items():
        window = games[-5:]
        metrics = {}
        for field in window[0]:
            values = [g[field] for g in window if g[field] is not None]
            metrics[field] = dict(n=len(values), mean=mean(values) if values else None)
        output[team] = dict(matches=len(window), per_match=metrics)
    return output


def matchup(team, opponent):
    if not team or not opponent:
        return None
    output = {}
    for field in ('shots','target','corners'):
        attack = team['per_match'][field+'_for']
        allowed = opponent['per_match'][field+'_against']
        if min(attack['n'],allowed['n']) < 5:
            output[field] = None
        else:
            output[field] = dict(team_for=attack['mean'],opponent_against=allowed['mean'],
                                 difference=attack['mean']-allowed['mean'])
    return output


def targets(form, shot):
    h,a = [float(form[k]) for k in ('lambda_home','lambda_away')]
    probs = [float(form[k]) for k in ('p1','px','p2')]
    btts, over = float(form['btts']),float(shot['over25'])
    if not (all(math.isfinite(v) and v > 0 for v in (h,a)) and
            all(0 <= v <= 1 for v in (*probs,btts,over)) and math.isclose(sum(probs),1)):
        raise ValueError('Invalid frozen model output')
    # For an integer Poisson rate, both adjacent counts are modes.
    def modes(rate):
        n = math.floor(rate)
        return [n-1,n] if rate==n else [n]
    return dict(result_1x2=probs, over25=over, under25=1-over, btts=btts,
                score_rates=[h,a], most_likely_scores=[[i,j] for i in modes(h) for j in modes(a)])


def evaluate(model, quote, result):
    h,a = (int(result[k]) for k in ('ft_home','ft_away'))
    if min(h,a)<0 or result['status']!='final':
        raise ValueError('Expected confirmed final score in regulation time')
    label = '1' if h>a else '2' if a>h else 'X'
    scores = match_score_vectors([label],[model['result_1x2']])[0]
    exact = sum(rate-count*math.log(rate)+math.lgamma(count+1)
                for rate,count in zip(model['score_rates'],(h,a)))
    return dict(final_score=[h,a], result_logloss=scores['log_loss'], score_logloss=exact,
                over25_brier=(model['over25']-(h+a>=3))**2,
                btts_brier=(model['btts']-(min(h,a)>0))**2,
                market_over25_brier=(quote['p_over']-(h+a>=3))**2 if quote else None)


def index(rows):
    mapped = {key(r):r for r in rows}
    if len(mapped)!=len(rows):
        raise ValueError('Duplicate fixture')
    return mapped


def report(forecasts, history, quotes, results, prediction_time):
    form=index([r for r in forecasts if r['model']=='gol'])
    shots=index([r for r in forecasts if r['model']=='sut_saha'])
    quotes, results = index(quotes),index(results)
    if not form or form.keys()!=shots.keys() or (quotes.keys()|results.keys())-form.keys():
        raise ValueError('Unmatched fixtures')
    context=profiles(history,min(k[0] for k in form))
    matches=[]
    for k,r in sorted(form.items()):
        model=targets(r,shots[k])
        ref=market(quotes[k],prediction_time) if k in quotes else None
        matches.append(dict(date=r['date'],home=k[1],away=k[2],targets=model,market=ref,
                       model_minus_market_pp=100*(model['over25']-ref['p_over']) if ref else None,
                       previous_five={t:context.get(t) for t in k[1:]},
                       matchup={team:matchup(context.get(team),context.get(other))
                                for team,other in ((k[1],k[2]),(k[2],k[1]))},
                       evaluation=evaluate(model,ref,results[k]) if k in results else None))
    return matches


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('forecasts','history','manifest'):
        parser.add_argument(arg,type=Path)
    for arg in ('quotes','results'):
        parser.add_argument('--'+arg,type=Path)
    args=parser.parse_args()
    manifest=json.loads(args.manifest.read_text())
    digest=hashlib.sha256(args.forecasts.read_bytes()).hexdigest()
    if manifest['hashes'][args.forecasts.name]!=digest:
        raise ValueError('Frozen predictions hash mismatch')
    when=timestamp(manifest['created_utc'])
    matches=report(read(args.forecasts),read(args.history),read(args.quotes) if args.quotes else [],
                   read(args.results) if args.results else [],when)
    print(json.dumps(dict(forecast_sha256=digest,prediction_time=when.isoformat(),
                          target_models=dict(result_1x2='gol',btts='gol',score='gol',over_under25='sut_saha'),
                          matches=matches),ensure_ascii=False,allow_nan=False,indent=2))


if __name__=='__main__':
    main()
