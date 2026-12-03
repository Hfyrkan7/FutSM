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
from pathlib import Path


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

