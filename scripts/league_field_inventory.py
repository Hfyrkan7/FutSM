"""Emit season/league coverage and units for FutSM research inputs."""
import argparse
import csv
import hashlib
import io
import sys
from pathlib import Path
from zipfile import ZipFile

from scripts.audit_football_data_archive import decode_bytes, read_valid_rows

LEAGUES = ('T1', 'E0', 'D1', 'SP1', 'I1', 'F1')
UNITS = {field: 'count' for field in 'FTHG FTAG HTHG HTAG HS AS HST AST HC AC HF AF HY AY HR AR'.split()}
UNITS.update(dict(HxG='expected_goals', AxG='expected_goals', Date='date', Time='clock',
                  FTR='outcome', HTR='outcome'))
UNITS.update({field: 'decimal_odds' for field in 'B365H B365D B365A B365CH B365CD B365CA'.split()})


def inventory(bundle_path):
    with ZipFile(bundle_path) as bundle:
        for season_zip in sorted(name for name in bundle.namelist() if name.endswith('.zip')):
            with ZipFile(io.BytesIO(bundle.read(season_zip))) as inner:
                for league in LEAGUES:
                    raw = inner.read(league + '.csv')
                    text, _ = decode_bytes(raw)
                    header, rows = read_valid_rows(text)
                    digest = hashlib.sha256(raw).hexdigest()
                    for field, unit in UNITS.items():
                        yield dict(source='Football-Data.co.uk', season=Path(season_zip).stem,
                                   league=league, field=field, unit=unit, rows=len(rows),
                                   column_present=int(field in header),
                                   populated=sum(bool(r.get(field)) for r in rows), csv_sha256=digest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    rows = inventory(parser.parse_args().bundle)
    first = next(rows)
    writer = csv.DictWriter(sys.stdout, fieldnames=list(first))
    writer.writeheader()
    writer.writerow(first)
    writer.writerows(rows)
