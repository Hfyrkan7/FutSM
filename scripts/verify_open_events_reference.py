"""Replay the pinned public dataset used in the FutSM action research report."""
import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from scripts.open_action_values import evaluate as action_values
from scripts.open_prematch_trial import evaluate as prematch
from scripts.statsbomb_tournament_trial import evaluate as profiles


def check(actual, expected):
    if isinstance(expected, dict):
        if actual.keys() != expected.keys():
            raise ValueError('Report fields differ')
        for key, value in expected.items():
            check(actual[key], value)
    elif isinstance(expected, float):
        if not math.isclose(actual, expected, rel_tol=1e-5, abs_tol=1e-8):
            raise ValueError(f'Numeric mismatch: {actual} versus {expected}')
    elif actual != expected:
        raise ValueError(f'Mismatch: {actual} versus {expected}')


def main():
    manifest = Path(__file__).resolve().parents[1] / 'research/t1_elo_and_open_events.json'
    ref = json.loads(manifest.read_bytes())['statsbomb']
    base = 'https://raw.githubusercontent.com/statsbomb/open-data/' + ref['source_commit'] + '/data/'
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / 'events').mkdir()

        def download(item):
            relative, destination, digest = item
            with urlopen(base + relative, timeout=60) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError('Unexpected source digest for ' + relative)
            destination.write_bytes(data)

        matches = root / 'matches.json'
        download((f"matches/{ref['competition_id']}/{ref['season_id']}.json", matches, ref['matches_sha256']))
        inputs = [(f'events/{key}.json', root / 'events' / (key + '.json'), digest)
                  for key, digest in ref['event_file_sha256'].items()]
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(download, inputs))
        result = profiles(matches, root / 'events')
        teams = [p for game in result['matches'].values() for p in game['teams'].values()]
        check(len(result['matches']), ref['match_count'])
        check(len(teams), ref['team_matches'])
        check(sum(game['event_count'] for game in result['matches'].values()), ref['events'])
        check({k: sum(p[k] for p in teams) for k in ref['totals']}, ref['totals'])
        check(prematch(matches, root / 'events'), ref['prematch'])
        check(action_values(matches, root), ref['action_values'])
        print('Verified StatsBomb event profiles, prematch scores and action valuations.')


if __name__ == '__main__':
    main()
