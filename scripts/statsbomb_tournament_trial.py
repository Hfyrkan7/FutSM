"""Summarize a local StatsBomb Open Data matches file and its matching event files."""
import argparse
import hashlib
import json
from pathlib import Path

from scripts.FutSM_Cift_Kaynak_Pilot import events


def evaluate(matches_file, events_dir):
    raw = matches_file.read_bytes()
    matches = json.loads(raw)
    reports = {}
    for m in matches:
        key = str(m['match_id'])
        if key in reports:
            raise ValueError('Duplicate match ID: ' + key)
        report = events(events_dir / (key + '.json'))
        profiles = report['action_profiles']
        teams = {m[side][side + '_name'] for side in ('home_team', 'away_team')}
        if profiles is None or set(profiles) != teams:
            raise ValueError('Incomplete event profiles: ' + key)
        reports[key] = dict(sha256=report['sha256'], event_count=report['olay'], teams=profiles)
    return dict(matches_sha256=hashlib.sha256(raw).hexdigest(), matches=reports)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('matches_file', type=Path)
    parser.add_argument('events_dir', type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(args.matches_file, args.events_dir), ensure_ascii=False, indent=2))
