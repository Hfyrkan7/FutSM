"""Compare last-five goal form with shot proxies under a next-day availability assumption."""
import argparse
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from datetime import datetime, time
from dataclasses import replace
from pathlib import Path

from scripts.t1_opponent_trial import TR, archive_market, goal_rates, probability_scores, read_matches, scores


def identity(m):
    return m.day, m.home, m.away


def read_shots(raw):
    data = {}
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
        if row["Div"] != "T1" or row["FTR"] not in ("H", "D", "A"):
            continue
        key = datetime.strptime(row["Date"], "%d/%m/%Y").date(), row["HomeTeam"], row["AwayTeam"]
        if key in data:
            raise ValueError(f"Duplicate fixture {key}")
        values = [row[k].strip() for k in ("HS", "AS", "HST", "AST")]
        if any(v and not v.isdecimal() for v in values):
            raise ValueError(f"Invalid shot count {key}")
        goals = (int(row["FTHG"]), int(row["FTAG"]))
        stats = tuple(int(v) if v else None for v in values)
        if any(s is not None and t is not None and t > s for s, t in zip(stats[:2], stats[2:])):
            raise ValueError(f"On-target count exceeds total {key}")
        data[key] = goals, stats
    return data


def shot_rates(prior, target, shots, form):
    windows = [[m for m in prior if team in (m.home, m.away)][-5:]
               for team in (target.home, target.away)]
    required = {m for window in windows for m in window}
    if any(identity(m) not in shots or None in shots[identity(m)][1] for m in required):
        return None
    complete = [m for m in prior if identity(m) in shots and None not in shots[identity(m)][1]]
    goals = sum(m.hg + m.ag for m in complete)
    proxies = []
    for offset in (0, 2):
        volume = sum(sum(shots[identity(m)][1][offset:offset + 2]) for m in complete)
        if not volume:
            return None
        conversion = goals / volume
        estimates = []
        for side in (0, 1):
            total = 0
            for i, team in enumerate((target.home, target.away)):
                for m in windows[i]:
                    team_side = 0 if team == m.home else 1
                    # Scoring team's production, opposing team's concessions.
                    column = team_side if i == side else 1 - team_side
                    total += shots[identity(m)][1][offset + column]
            estimates.append(total * conversion / 10)
        proxies.append(estimates)
    volume, on_target = proxies
    # Fixed half-weight for goal form in every variant; no fitted coefficients.
    return {
        "form_plus_shots": tuple((f + s) / 2 for f, s in zip(form, volume)),
        "form_plus_on_target": tuple((f + s) / 2 for f, s in zip(form, on_target)),
        "form_plus_both": tuple(f / 2 + (s + t) / 4 for f, s, t in zip(form, volume, on_target)),
    }


def run(matches, shots, market):
    for m in matches:
        key = identity(m)
        if key in shots and shots[key][0] != (m.hg, m.ag):
            raise ValueError(f"Source score mismatch {key}")
    games = sorted((replace(m, public=datetime.combine(m.day, time.max, TR)) for m in matches),
                   key=lambda m: (m.day, m.key))
    counts = Counter()
    eligible = []
    losses = defaultdict(list)
    for target in games:
        reason, base = goal_rates(games, target)
        if not base:
            counts[reason] += 1
            continue
        prior = [m for m in games if m.day < target.day]
        variants = shot_rates(prior, target, shots, base["form"])
        if variants is None or identity(target) not in market:
            counts["missing_history_stats_or_market"] += 1
            continue
        eligible.append(target.key)
        for name, pair in {"form": base["form"], **variants}.items():
            losses[name].append(scores(pair, target))
        losses["archive_market_proxy"].append(probability_scores(market[identity(target)], target))
    return dict(mode="calendar_assumption_only", excluded=dict(counts), eligible_ids=eligible,
                metrics={name: dict(log_loss=sum(x for x, _ in v)/len(v),
                                    brier=sum(y for _, y in v)/len(v)) for name, v in losses.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence_csv", type=Path)
    parser.add_argument("season_csv", type=Path)
    args = parser.parse_args()
    evidence = args.evidence_csv.read_bytes()
    season = args.season_csv.read_bytes()
    report = run(read_matches(evidence), read_shots(season), archive_market(args.season_csv))
    report.update(evidence_sha256=hashlib.sha256(evidence).hexdigest(),
                  season_sha256=hashlib.sha256(season).hexdigest())
    print(json.dumps(report, indent=2))
