"""F-06 end-to-end offline demonstration. All matches are synthetic.

Nothing is sent to an external service or stored in a production database.
The demo intentionally demonstrates NO_SIGNAL because three historical
comparison fixtures are not sufficient to establish a model advantage.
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
from src.f06_signal_engine import run_f06_signal_engine


class ToyModel:
    """Fixed illustrative probabilities; does not learn football patterns."""

    def fit(self, train_matches):
        return self

    def predict_proba(self, matches, as_of):
        return [(0.45, 0.30, 0.25) for _ in matches]


def historical_data():
    start = datetime(2024, 1, 1, 17, tzinfo=timezone.utc)
    for i, (season, outcome) in enumerate([
        ("S1", "1"), ("S1", "X"), ("S1", "2"),
        ("S2", "X"), ("S2", "1"), ("S3", "2"),
    ]):
        kickoff = start + timedelta(days=10*i)
        yield {
            "fixture_id": f"f06-history-{i}", "source": "synthetic_only",
            "league": "SYNTHETIC", "season": season,
            "kickoff_date": kickoff.date().isoformat(), "kickoff_utc": kickoff,
            "kickoff_tz_basis": "verified", "outcome": outcome,
            "result_available_at": kickoff + timedelta(hours=3),
            "features": {}, "feature_available_at": {},
            "market_snapshots": [{
                "bookmaker": "Bet365", "market_type": "pre_match",
                "captured_at_basis": "recorded", "captured_at": kickoff - timedelta(hours=2),
                "kickoff_utc": kickoff, "odds_1x2": [2.4, 3.3, 3.8],
            }],
        }


def upcoming_data():
    kickoff = datetime(2026, 12, 1, 18, tzinfo=timezone.utc)
    return [{
        "fixture_id": "f06-upcoming-synthetic-1", "source": "synthetic_only",
        "league": "SYNTHETIC", "season": "S4",
        "kickoff_tz_basis": "verified", "kickoff_utc": kickoff,
        "as_of": kickoff - timedelta(hours=6),
        "model_generated_at": kickoff - timedelta(hours=7),
        "model_training_cutoff": kickoff - timedelta(days=3),
        "model_version": "toy-model-not-approved",
        "model_probabilities": {"1": 0.5, "X": 0.3, "2": 0.2},
        "probability_lower_bounds": None,  # No calibrated uncertainty proof exists.
        "uncertainty_method": "none",
        "market_snapshots": [{
            "bookmaker": "Bet365", "market_type": "pre_match",
            "captured_at_basis": "recorded", "captured_at": kickoff - timedelta(hours=8),
            "kickoff_utc": kickoff, "odds_1x2": [2.4, 3.3, 3.8],
        }],
    }]


def main() -> int:
    f05 = run_f05_comparison(historical_data(), ToyModel, min_training_matches=0)
    f06 = run_f06_signal_engine(f05, upcoming_data())
    print(json.dumps({
        "schema_version": f06["schema_version"],
        "f05_status": f05["status"],
        "f06_status": f06["status"],
        "counts": f06["counts"],
        "execution_permitted": f06["execution_permitted"],
        "publication_permitted": f06["publication_permitted"],
        "rows": [{
            "fixture_id": row["fixture_id"], "status": row["status"],
            "selected": row["selected"], "reasons": row["reasons"],
            "market_status": row["market"]["status"],
        } for row in f06["rows"]],
        "warnings": f06["warnings"],
    }, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
