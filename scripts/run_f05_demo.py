"""F-05 read-only demonstration using 100% synthetic matches and a toy model.

Run from project root: python scripts/run_f05_demo.py
NO production DB, CSV, network or external service is accessed.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.f05_comparison import run_f05_comparison


class ToyModel:
    """An illustrative fixed predictor, NOT a trained FutSM football model."""

    def fit(self, train_matches):
        return self

    def predict_proba(self, matches, as_of):
        return [(0.45, 0.30, 0.25) for _ in matches]


def synthetic_matches():
    base = datetime(2024, 1, 1, 17, tzinfo=timezone.utc)
    for i, (season, outcome) in enumerate([
        ("S1", "1"), ("S1", "X"), ("S1", "2"),
        ("S2", "X"), ("S2", "1"), ("S3", "2"),
    ]):
        kickoff = base + timedelta(days=i * 10)
        yield {
            "fixture_id": f"synthetic-{i}",
            "league": "SYNTHETIC", "season": season, "source": "test_only",
            "kickoff_date": kickoff.date().isoformat(), "kickoff_utc": kickoff,
            "kickoff_tz_basis": "verified", "outcome": outcome,
            "result_available_at": kickoff + timedelta(hours=3),
            "features": {}, "feature_available_at": {},
            "market_snapshots": [{
                "bookmaker": "Bet365", "market_type": "pre_match",
                "captured_at_basis": "recorded",
                "captured_at": kickoff - timedelta(hours=2),
                "kickoff_utc": kickoff,
                "odds_1x2": [2.3, 3.2, 3.5],
            }],
        }


def main():
    result = run_f05_comparison(synthetic_matches(), ToyModel, min_training_matches=0)
    print(json.dumps({
        "schema_version": result["schema_version"],
        "status": result["status"],
        "performance_claim_allowed": result["performance_claim_allowed"],
        "counts": result["counts"],
        "common_fixture_ids": result["comparison"]["fixture_ids"],
        "metrics": {
            key: {m: val[m] for m in ("brier_score", "log_loss", "rps")}
            for key, val in (result["comparison"]["metrics"] or {}).items()
        },
        "warnings": result["warnings"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
