"""F-05 integration regression tests; use only in-memory synthetic fixtures."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json

import pytest

from src.f05_comparison import F05Error, run_f05_comparison
from src.backtest import BacktestError

UTC = timezone.utc
T0 = datetime(2024, 7, 1, 17, 0, tzinfo=UTC)


class FixedModel:
    def fit(self, train_matches):
        self.training_ids = [m["fixture_id"] for m in train_matches]
        return self

    def predict_proba(self, matches, as_of):
        assert len(matches) == 1
        assert "outcome" not in matches[0]
        assert "result_available_at" not in matches[0]
        assert "market_snapshots" not in matches[0]
        return [(0.6, 0.25, 0.15)]


def fixture(fid, *, day, season, outcome, basis="recorded", league="T1",
            odds=(2.0, 3.5, 4.0), capture_delta=-1, result_delta=3,
            bookmaker="Bet365", market_type="pre_match"):
    kickoff = T0 + timedelta(days=day)
    market = [{
        "bookmaker": bookmaker, "market_type": market_type,
        "captured_at_basis": basis,
        "captured_at": kickoff + timedelta(hours=capture_delta) if basis == "recorded" else None,
        "kickoff_utc": kickoff,
        "odds_1x2": odds,
    }]
    return {
        "fixture_id": fid, "source": "synthetic", "league": league,
        "season": season, "kickoff_date": kickoff.date().isoformat(),
        "kickoff_utc": kickoff, "kickoff_tz_basis": "verified",
        "outcome": outcome, "result_available_at": kickoff + timedelta(hours=result_delta),
        "features": {}, "feature_available_at": {},
        "market_snapshots": market,
    }


def sample():
    return [
        fixture("a", day=0, season="S1", outcome="1"),
        fixture("b", day=1, season="S1", outcome="X"),
        fixture("c", day=2, season="S1", outcome="2"),
        fixture("d", day=10, season="S2", outcome="1"),
        fixture("e", day=11, season="S2", outcome="X"),
    ]


def run(rows=None, **opts):
    opts.setdefault("min_training_matches", 0)
    return run_f05_comparison(sample() if rows is None else rows, FixedModel, **opts)


def test_all_four_comparisons_use_exact_same_fixture_ids_and_metrics():
    output = run()
    assert output["counts"]["input_matches"] == 5
    assert output["counts"]["model_predictions"] == 2
    assert output["comparison"]["fixture_ids"] == ["d", "e"]
    assert output["counts"]["common_matches"] == 2
    assert set(output["comparison"]["metrics"]) == {
        "model", "market", "league_prior", "equal_probability"
    }
    for key, metrics in output["comparison"]["metrics"].items():
        assert metrics["n_matches"] == 2, key
        assert metrics["rps"] >= 0
        assert metrics["brier_score"] >= 0
        assert metrics["log_loss"] >= 0
    assert json.loads(json.dumps(output))["comparison"]["fixture_ids"] == ["d", "e"]
    assert output["performance_claim_allowed"] is False
    assert output["comparison"]["paired_rps"] is None


def test_market_provenance_contains_bookmaker_type_capture_and_vig_removal():
    output = run()
    market = output["comparison"]["rows"][0]["market"]
    assert market["status"] == "available"
    assert market["bookmaker"] == "Bet365"
    assert market["market_type"] == "pre_match"
    assert market["captured_at_basis"] == "recorded"
    assert market["is_proxy"] is False
    assert market["odds_1x2"] == [2.0, 3.5, 4.0]
    assert sum(market["probabilities"]) == pytest.approx(1.0)
    assert market["timestamp_used"] != output["comparison"]["rows"][0]["kickoff_utc"]


def test_strict_excludes_kickoff_proxy_and_reports_missing_market():
    rows = sample()
    rows[3]["market_snapshots"][0]["captured_at_basis"] = "kickoff_proxy"
    rows[3]["market_snapshots"][0]["captured_at"] = None
    out = run(rows)
    assert out["comparison"]["fixture_ids"] == ["e"]
    assert out["counts"]["excluded_from_comparison"]["market_no_temporally_eligible_odds"] == 1
    assert out["counts"]["market_available"] == 1


def test_kickoff_convention_can_use_proxy_but_never_approves_claim():
    rows = sample()
    rows[3]["market_snapshots"][0]["captured_at_basis"] = "kickoff_proxy"
    rows[3]["market_snapshots"][0]["captured_at"] = None
    out = run(rows, odds_time_policy="kickoff_convention", source_evidence_approved=True)
    assert out["comparison"]["fixture_ids"] == ["d", "e"]
    assert out["comparison"]["rows"][0]["market"]["is_proxy"]
    assert out["performance_claim_allowed"] is False
    assert any("diagnostic" in s for s in out["warnings"])


@pytest.mark.parametrize("basis", ["unknown", "invalid", None])
def test_unknown_timestamp_cannot_enter_market_even_under_convention(basis):
    rows = sample()
    rows[3]["market_snapshots"][0]["captured_at_basis"] = basis
    out = run(rows, odds_time_policy="kickoff_convention")
    assert out["comparison"]["fixture_ids"] == ["e"]


@pytest.mark.parametrize("hours", [0, 1, 5])
def test_recorded_odds_at_or_after_kickoff_are_rejected(hours):
    rows = sample()
    rows[3]["market_snapshots"][0]["captured_at"] = rows[3]["kickoff_utc"] + timedelta(hours=hours)
    out = run(rows)
    assert out["comparison"]["fixture_ids"] == ["e"]


def test_incomplete_or_invalid_odds_never_imputed():
    rows = sample()
    rows[3]["market_snapshots"][0]["odds_1x2"] = {"1": 2.0, "X": 3.0}
    rows[4]["market_snapshots"][0]["odds_1x2"] = [float("nan"), 3, 4]
    out = run(rows)
    assert out["counts"]["common_matches"] == 0
    assert out["comparison"]["metrics"] is None
    assert out["counts"]["excluded_from_comparison"]["market_no_complete_valid_eligible_market"] == 2


def test_latest_recorded_snapshot_is_selected_deterministically():
    rows = sample()
    first = rows[3]["market_snapshots"][0]
    rows[3]["market_snapshots"] = [
        first, {**first, "captured_at": rows[3]["kickoff_utc"] - timedelta(minutes=3),
                "odds_1x2": [2.2, 3.2, 3.6]},
    ]
    out = run(rows)
    assert out["comparison"]["rows"][0]["market"]["odds_1x2"] == [2.2, 3.2, 3.6]


def test_bookmaker_and_market_type_preference_are_explicit():
    rows = sample()
    first = rows[3]["market_snapshots"][0]
    rows[3]["market_snapshots"] = [
        first,
        {**first, "bookmaker": "Pinnacle", "market_type": "closing", "odds_1x2": (1.9, 3.4, 4.2)},
    ]
    out = run(rows)
    assert out["comparison"]["rows"][0]["market"]["bookmaker"] == "Pinnacle"
    assert out["comparison"]["rows"][0]["market"]["market_type"] == "closing"
    out2 = run(rows, bookmaker_preferences=("Bet365",))
    assert out2["comparison"]["rows"][0]["market"]["bookmaker"] == "Bet365"


def test_unknown_odds_type_keeps_diagnostic_status():
    rows = sample()
    rows[3]["market_snapshots"][0]["market_type"] = "unknown"
    out = run(rows, source_evidence_approved=True)
    assert out["comparison"]["fixture_ids"] == ["d", "e"]
    assert out["performance_claim_allowed"] is False
    assert any("unknown" in w for w in out["warnings"])


def test_training_only_league_prior_excludes_future_and_unfinished_results():
    rows = sample()
    rows[1]["result_available_at"] = rows[3]["kickoff_utc"] + timedelta(days=1)
    out = run(rows)
    # For d, only a=1 and c=2 were known; b's X result was learned later.
    row = out["comparison"]["rows"][0]
    assert row["league_prior"] == pytest.approx([0.5, 0.0, 0.5])
    assert row["equal_probability"] == pytest.approx([1/3, 1/3, 1/3])


def test_unseen_league_prior_excludes_from_four_way_common_set():
    rows = sample()
    rows[3]["league"] = "D1"
    out = run(rows)
    assert out["comparison"]["fixture_ids"] == ["e"]
    assert out["counts"]["excluded_from_comparison"]["league_prior_unavailable"] == 1


def test_unverified_kickoff_and_date_only_do_not_turn_into_fabricated_utc():
    rows = sample()
    rows[3]["kickoff_utc"] = None
    rows[3]["kickoff_tz_basis"] = "unknown"
    out = run(rows)
    assert out["counts"]["excluded_before_backtest"]["kickoff_not_verified"] == 1
    assert out["comparison"]["fixture_ids"] == ["e"]


def test_missing_result_timestamp_excluded_instead_of_inventing_three_hour_lag():
    rows = sample()
    rows[3]["result_available_at"] = None
    out = run(rows)
    assert out["counts"]["excluded_before_backtest"]["result_timestamp_missing"] == 1
    assert out["comparison"]["fixture_ids"] == ["e"]


def test_scheduled_match_is_excluded_from_outcome_evaluation():
    rows = sample()
    rows[3]["outcome"] = None
    assert run(rows)["counts"]["excluded_before_backtest"]["result_not_available"] == 1


def test_insufficient_seasons_return_structured_no_claim_result():
    rows = sample()[:3]
    output = run(rows)
    assert output["status"] == "insufficient_data"
    assert output["performance_claim_allowed"] is False
    assert output["comparison"]["metrics"] is None


def test_future_feature_is_rejected_by_existing_backtest_guard():
    rows = sample()
    rows[3]["features"] = {"future_form": 0.8}
    rows[3]["feature_available_at"] = {"future_form": rows[3]["kickoff_utc"] + timedelta(days=1)}
    with pytest.raises(BacktestError, match="Feature leakage"):
        run(rows)


def test_model_invalid_probability_cannot_enter_comparison():
    class Broken(FixedModel):
        def predict_proba(self, matches, as_of):
            return [(0.8, 0.7, -0.5)]
    with pytest.raises(BacktestError):
        run_f05_comparison(sample(), Broken, min_training_matches=0)


@pytest.mark.parametrize("kwargs", [
    {"odds_time_policy": "unverified"},
    {"market_method": "invalid"},
    {"min_training_matches": True},
    {"source_evidence_approved": "yes"},
    {"bootstrap_repetitions": 0},
    {"bookmaker_preferences": ("Bet365", "bet365")},
    {"league_prior_alpha": float("nan")},
])
def test_invalid_parameters_are_rejected(kwargs):
    with pytest.raises(F05Error):
        run(**kwargs)


def test_duplicate_ids_and_false_result_timestamps_are_rejected():
    rows = sample()
    rows[4]["fixture_id"] = rows[3]["fixture_id"]
    with pytest.raises(F05Error, match="Duplicate"):
        run(rows)
    rows = sample()
    rows[3]["result_available_at"] = rows[3]["kickoff_utc"] - timedelta(seconds=1)
    with pytest.raises(F05Error, match="precedes kickoff"):
        run(rows)


def test_unverified_source_cannot_claim_model_outperformance():
    out = run(source_evidence_approved=False)
    assert out["performance_claim_allowed"] is False
    assert out["sample_sufficiency"]["sufficient"] is False
    assert out["comparison"]["paired_rps"] is None


def test_deterministic_read_only_output_does_not_mutate_inputs():
    rows = sample()
    before = deepcopy(rows)
    assert run(rows) == run(rows)
    assert rows == before
