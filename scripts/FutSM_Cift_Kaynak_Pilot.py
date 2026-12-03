"""FutSM: T1 sezon kapsami, StatsBomb olay ozeti ve mevcut motorla salt okunur prova."""
import argparse
import csv
import hashlib
import io
import json
import math
import zipfile
from collections import Counter
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from statistics import median


def season(path):
    if path.suffix.lower() == '.csv':
        raw = path.read_bytes()
    else:
        with zipfile.ZipFile(path) as archive:
            if '2627.zip' in archive.namelist():
                with zipfile.ZipFile(io.BytesIO(archive.read('2627.zip'))) as inner:
                    raw = inner.read('T1.csv')
            else:
                raw = archive.read('T1.csv')
    rows = [r for r in csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
            if r['Div'] == 'T1' and r['FTR'] in ('H', 'D', 'A')]
    if not rows:
        raise ValueError('Oynanmis T1 maci bulunamadi')
    dates = [datetime.strptime(r['Date'], '%d/%m/%Y').date() for r in rows]
    fields = 'FTHG FTAG HS AS HST AST HC AC HY AY HR AR'.split()
    return dict(mac=len(rows), son_tarih=max(dates).isoformat(),
                dolu_satir={k: sum(bool((r.get(k) or '').strip()) for r in rows) for k in fields},
                sha256=hashlib.sha256(raw).hexdigest())


def seconds_in_period(timestamp):
    hour, minute, second = timestamp.split(':')
    return 3600 * int(hour) + 60 * int(minute) + float(second)


def action_profiles(records):
    """StatsBomb units, periods 1-4. Omit profiles when the event feed is partial."""
    required = ('period', 'possession', 'possession_team', 'index', 'timestamp', 'play_pattern')
    if any(any(field not in event for field in required) for event in records):
        return None

    def empty_profile():
        return dict(possessions=0, completed_pass_entries=0,
            carry_entries=0, shots=0, shots_with_xg=0, xg_sum_observed=0.0,
            corner_or_free_kick_possession_shots=0, open_play_gains=0,
            gains_with_shot_within_10s=0)

    profiles = {e['team']['name']: empty_profile() for e in records}
    regain_times = {}
    previous = None
    last_loss = {}
    ordered = sorted(records, key=lambda event: event['index'])
    if len({event['index'] for event in records}) != len(records):
        raise ValueError('Duplicate StatsBomb event index')
    for (period, _), group in groupby(ordered, key=lambda e: (e['period'], e['possession'])):
        if period not in (1, 2, 3, 4):
            continue
        possession = list(group)
        first = possession[0]
        team = first['possession_team']['name']
        start = seconds_in_period(first['timestamp'])
        profile = profiles[team]
        profile['possessions'] += 1
        pattern = first['play_pattern']['name']
        gain = (previous is not None and period == previous[0] and team != previous[1]
                and pattern in ('Regular Play', 'From Counter'))
        if gain:
            profile['open_play_gains'] += 1
            if team in last_loss:
                regain_times.setdefault(team, []).append(start - last_loss[team])
            last_loss = {previous[1]: start}
        else:
            last_loss.clear()
        quick_shot = False
        for event in possession:
            actor = event['team']['name']
            action_profile = profiles[actor]
            kind = event['type']['name']
            if kind in ('Pass', 'Carry'):
                action = event.get(kind.lower(), {})
                end = action.get('end_location')
                origin = event.get('location')
                if origin and end and origin[0] < 80 <= end[0]:
                    if kind == 'Carry':
                        action_profile['carry_entries'] += 1
                    elif 'outcome' not in action:
                        action_profile['completed_pass_entries'] += 1
            if kind == 'Shot':
                action_profile['shots'] += 1
                xg = event['shot'].get('statsbomb_xg')
                if xg is not None:
                    if not math.isfinite(xg) or not 0 <= xg <= 1:
                        raise ValueError('Invalid shot xG')
                    action_profile['shots_with_xg'] += 1
                    action_profile['xg_sum_observed'] += xg
                if actor == team and pattern in ('From Corner', 'From Free Kick'):
                    action_profile['corner_or_free_kick_possession_shots'] += 1
                elapsed = seconds_in_period(event['timestamp']) - start
                quick_shot |= actor == team and gain and 0 <= elapsed <= 10
        profile['gains_with_shot_within_10s'] += int(quick_shot)
        previous = (period, team)
    for team, profile in profiles.items():
        times = regain_times.get(team, [])
        profile['observed_regain_intervals'] = len(times)
        profile['median_regain_seconds'] = median(times) if times else None
    return profiles


def events(path):
    raw = path.read_bytes()
    records = json.loads(raw)
    if not isinstance(records, list) or not records:
        raise ValueError('StatsBomb events/<mac_id>.json gerekli')
    counts = {}
    ids = set()
    for r in records:
        if not isinstance(r['id'], str) or not r['id'].strip() or r['id'] in ids:
            raise ValueError('Eksik veya yinelenen olay kimligi')
        ids.add(r['id'])
        team = r['team']['name']
        kind = r['type']['name']
        if not all(isinstance(v, str) and v.strip() for v in (team, kind)):
            raise ValueError('Bos takim veya olay turu')
        counts.setdefault(team, Counter())[kind] += 1
    return dict(dosya=path.name, olay=len(ids), takim_olaylari=counts,
                action_profiles=action_profiles(records),
                sha256=hashlib.sha256(raw).hexdigest())


def forecast(engine, form):
    import sys
    sys.path.insert(0, str(engine.resolve()))
    with zipfile.ZipFile(engine) as archive:
        code = archive.read('__main__.py')
    # Use the user's installed T1 pilot validators and model without appending an event.
    namespace = {'__name__': 'pilot_preview'}
    exec(compile(code, str(engine), 'exec'), namespace)
    fixture = dict(id='TFF-317907', league='T1', home='Galatasaray',
                   away='Çaykur Rizespor', scheduled='2026-12-04T17:00:00+00:00')
    with zipfile.ZipFile(form) as archive:
        raw = archive.read('form.csv')
    at = datetime.now(timezone.utc)
    rows = namespace['read_form'](raw, fixture, at)
    prediction = namespace['model'].predict(rows, fixture, at)
    home, away = prediction['expected_goals']
    total = home + away
    under = math.exp(-total) * (1 + total + total**2 / 2)
    return dict(mac=fixture['id'], hesap_utc=at.isoformat(), model=prediction['version'],
                form_sha256=hashlib.sha256(raw).hexdigest(),
                beklenen_goller=[home, away], bir_x_iki=prediction['probabilities'],
                alt_2_5=under, ust_2_5=1-under, karsilikli_gol=(1-math.exp(-home))*(1-math.exp(-away)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('sezon', 'olay', 'motor', 'form'):
        parser.add_argument('--'+flag, type=Path)
    a = parser.parse_args()
    if bool(a.motor) != bool(a.form) or not any((a.sezon, a.olay, a.motor)):
        parser.error('--sezon, --olay veya birlikte --motor ve --form kullanin')
    report = {}
    if a.sezon:
        report['football_data_kapsam'] = season(a.sezon)
    if a.olay:
        report['statsbomb_olay_ozeti'] = events(a.olay)
    if a.motor:
        report['form_modeli_prova'] = forecast(a.motor, a.form)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

