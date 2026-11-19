"""Integration with *real* F-05 output, no production inputs."""

from src.f05_comparison import run_f05_comparison
from src.f06_signal_engine import run_f06_signal_engine

from scripts.run_f05_demo import ToyModel, synthetic_matches


def test_real_f05_report_never_authorizes_signal_on_tiny_synthetic_backtest():
    historical = run_f05_comparison(synthetic_matches(), ToyModel, min_training_matches=0)
    upcoming = {
        "fixture_id": "new-synthetic", "source": "test_only", "league": "SYNTHETIC",
        "season": "S4", "kickoff_tz_basis": "verified",
        "kickoff_utc": "2026-12-01T18:00:00Z", "as_of": "2026-12-01T12:00:00Z",
        "model_generated_at": "2026-12-01T11:00:00Z", "model_training_cutoff": "2026-11-29T00:00:00Z",
        "model_version": "toy-1", "model_probabilities": [0.5, 0.3, 0.2],
        "probability_lower_bounds": [0.46, 0.23, 0.17],
        "uncertainty_method": "synthetic_only",
        "market_snapshots": [{"bookmaker": "Bet365", "market_type": "pre_match",
                              "captured_at_basis": "recorded", "captured_at": "2026-12-01T09:00:00Z",
                              "kickoff_utc": "2026-12-01T18:00:00Z", "odds_1x2": [2.4, 3.3, 3.8]}],
    }
    out = run_f06_signal_engine(historical, [upcoming], approved_model_version="toy-1",
                                model_identity_verified=True, uncertainty_evidence_verified=True)
    assert out["status"] == "no_signal"
    assert out["counts"]["manual_review_candidates"] == 0
    assert out["rows"][0]["selected"] is None
    assert "f05_performance_not_approved" in out["rows"][0]["reasons"]
    assert "historical_sample_insufficient" in out["rows"][0]["reasons"]
